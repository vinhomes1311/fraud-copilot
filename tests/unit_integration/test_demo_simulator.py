import asyncio
import errno
import json
from contextlib import asynccontextmanager

import pytest
from fastapi import HTTPException

from analyst_api.auth import User
from analyst_api.routes import demo
from analyst_api.state import state
from fraud_common.schemas import Role


class FakeRedis:
    def __init__(self):
        self.hashes = {}
        self.values = {}
        self.deleted = []
        self.lock_conflicts = 0

    async def hset(self, key, mapping):
        self.hashes.setdefault(key, {}).update(mapping)

    async def hsetnx(self, key, field, value):
        entry = self.hashes.setdefault(key, {})
        if field in entry:
            return 0
        entry[field] = value
        return 1

    async def hgetall(self, key):
        return self.hashes.get(key, {}).copy()

    async def hvals(self, _key):
        return []

    async def hset(self, key, mapping):
        self.hashes.setdefault(key, {}).update(mapping)

    async def hincrby(self, key, field, amount):
        entry = self.hashes.setdefault(key, {})
        entry[field] = str(int(entry.get(field, "0")) + amount)
        return int(entry[field])

    async def set(self, key, value, nx=False, ex=None):
        if key == demo.SIMULATOR_LOCK_KEY and self.lock_conflicts:
            self.lock_conflicts -= 1
            return False
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    async def eval(self, script, _key_count, *args):
        if "is_demo_job" in script:
            return [0, 0]
        key, token = args[-2:]
        if self.values.get(key) == token:
            del self.values[key]
            return 1
        return 0

    async def zrange(self, _key, _start, _stop):
        return []

    async def delete(self, *keys):
        self.deleted.extend(keys)
        return len(keys)


class FakeResetConnection:
    def __init__(self):
        self.executed = []

    async def fetch(self, _query):
        return [{"txn_id": "demo-transaction"}]

    async def fetchval(self, _query):
        return 2

    async def execute(self, query):
        self.executed.append(query)
        return "DELETE 3" if query.startswith("DELETE FROM transactions") else "DELETE 2"


class FakeResetDatabase:
    def __init__(self):
        self.connection = FakeResetConnection()

    @asynccontextmanager
    async def write_tx(self):
        yield self.connection

    async def rfetchval(self, _query, *_args):
        return 0

    async def rfetch(self, _query, *_args):
        return []


class FakeCaseRateDatabase:
    def __init__(self, recent_case_count, rate_history=None):
        self.recent_case_count = recent_case_count
        self.rate_history = rate_history or []
        self.queries = []

    async def rfetchval(self, query, *args):
        self.queries.append((query, args))
        return self.recent_case_count

    async def rfetch(self, query, *args):
        self.queries.append((query, args))
        return self.rate_history


class FakeQueue:
    def __init__(self, name):
        self.ready = f"{name}:ready"
        self.processing = f"{name}:processing"


@pytest.mark.asyncio
async def test_read_batch_retries_transient_io_error(monkeypatch):
    attempts = 0

    def read_batch(_offset, _batch_size):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError(errno.EIO, "temporary I/O error")
        return [{"trans_num": "transaction-1"}]

    monkeypatch.setattr(demo, "_read_batch", read_batch)

    assert await demo._read_batch_with_retry(0, 1) == [{"trans_num": "transaction-1"}]
    assert attempts == 2


@pytest.mark.asyncio
async def test_read_batch_propagates_persistent_io_error(monkeypatch):
    attempts = 0

    def read_batch(_offset, _batch_size):
        nonlocal attempts
        attempts += 1
        raise OSError(errno.EIO, "persistent I/O error")

    monkeypatch.setattr(demo, "_read_batch", read_batch)

    with pytest.raises(OSError, match="persistent I/O error"):
        await demo._read_batch_with_retry(0, 1)
    assert attempts == 3


@pytest.mark.asyncio
async def test_simulator_controls_share_state_and_preserve_progress():
    """#sym:test_simulator_controls_share_state_and_preserve_progress
    Kiem tra: start/set_speed/stop dung chung state.
    @param Khong co tham so.
    Dung khi: offset duoc giu, running va version chuyen dung.
    Sai khi: state bi reset, offset doi hoac version sai.
    """
    fake_redis = FakeRedis()
    previous_redis = state.redis
    state.redis = fake_redis
    user = User("analyst1", Role.ANALYST)
    try:
        initial = await demo.get_simulator_state(initial_offset=42, initial_tps=5, _=user)
        revisited = await demo.get_simulator_state(initial_offset=100, initial_tps=90, _=user)
        started = await demo.control_simulator(
            demo.SimulatorControl(action="start", tps=7), _=user
        )
        updated = await demo.control_simulator(
            demo.SimulatorControl(action="set_speed", tps=20), _=user
        )
        stopped = await demo.control_simulator(
            demo.SimulatorControl(action="stop"), _=user
        )
    finally:
        state.redis = previous_redis

    assert initial == {
        "running": False,
        "ever_started": False,
        "offset": 42,
        "tps": 5,
        "open_cases_per_second": 0.0,
        "open_case_rate_history": [],
        "error": "",
        "history_loading": not demo.history_ready.is_set(),
        "version": 0,
    }
    assert revisited == initial
    assert started["running"] is True
    assert started["ever_started"] is True
    assert started["tps"] == 7
    assert started["version"] == 1
    assert updated["tps"] == 20
    assert updated["version"] == 2
    assert stopped["running"] is False
    assert stopped["ever_started"] is True
    assert stopped["offset"] == 42
    assert stopped["version"] == 3


@pytest.mark.asyncio
async def test_simulator_runner_publishes_one_shared_batch(monkeypatch):
    """#sym:test_simulator_runner_publishes_one_shared_batch
    Kiem tra: runner publish batch theo Redis state.
    @param monkeypatch: fixture thay ham enqueue.
    Dung khi: batch size/offset dung, offset moi dung va lock duoc tha.
    Sai khi: publish sai batch/offset hoac lock con sot.
    """
    fake_redis = FakeRedis()
    fake_redis.hashes[demo.SIMULATOR_STATE_KEY] = {
        "running": "1",
        "offset": "12",
        "tps": "7",
        "open_cases_per_second": "0",
        "error": "",
    }
    previous_redis = state.redis
    state.redis = fake_redis
    stop = asyncio.Event()
    calls = []

    async def enqueue(batch_size, offset):
        calls.append((batch_size, offset))
        stop.set()
        return {"queued": batch_size, "skipped": 0, "next_offset": offset + batch_size, "has_more": True}

    monkeypatch.setattr(demo, "_enqueue_test_batch", enqueue)
    try:
        await demo.run_simulator(stop)
    finally:
        state.redis = previous_redis

    assert calls == [(7, 12)]
    assert fake_redis.hashes[demo.SIMULATOR_STATE_KEY]["offset"] == "19"
    assert fake_redis.hashes[demo.SIMULATOR_STATE_KEY]["offset"] == "19"
    assert fake_redis.hashes[demo.SIMULATOR_STATE_KEY]["version"] == "1"
    assert demo.SIMULATOR_LOCK_KEY not in fake_redis.values


@pytest.mark.asyncio
async def test_reset_demo_data_clears_only_simulator_records_and_restarts():
    fake_redis = FakeRedis()
    fake_redis.hashes[demo.SIMULATOR_STATE_KEY] = {
        "running": "0",
        "offset": "150",
        "tps": "25",
        "open_cases_per_second": "10",
        "ever_started": "1",
        "error": "",
        "version": "4",
    }
    fake_redis.lock_conflicts = 2
    database = FakeResetDatabase()
    previous = (state.redis, state.db, state.ml_queue, state.events_queue, state.llm_queue)
    state.redis = fake_redis
    state.db = database
    state.ml_queue = FakeQueue("ml_jobs")
    state.events_queue = FakeQueue("case_events")
    state.llm_queue = FakeQueue("llm_jobs")
    try:
        result = await demo.reset_demo_data(_=User("analyst1", Role.ANALYST))
    finally:
        state.redis, state.db, state.ml_queue, state.events_queue, state.llm_queue = previous

    assert result["deleted_cases"] == 2
    assert result["deleted_transactions"] == 3
    assert result["offset"] == 0
    assert result["tps"] == 25
    assert result["running"] is True
    assert result["open_cases_per_second"] == 0
    assert result["open_case_rate_history"] == []
    assert fake_redis.deleted == ["idem:txn:demo-transaction"]
    assert len(database.connection.executed) == 8
    assert database.connection.executed[-1] == demo.RENUMBER_CASES_SQL   # numbering restarts at #1
    assert all("audit_log" not in query for query in database.connection.executed)
    # Delayed labels of simulator transactions are removed with them.
    assert any("DELETE FROM ground_truth_labels" in query and "t.trace_id = t.txn_id" in query
               for query in database.connection.executed)


def test_queued_demo_transaction_ids_rejects_non_demo_jobs():
    demo_job = {
        "trace_id": "demo-transaction",
        "payload": {"txn_id": "demo-transaction"},
    }
    unrelated_job = {
        "trace_id": "request-id",
        "payload": {"txn_id": "unrelated-transaction"},
    }
    assert demo._queued_demo_transaction_ids(
        [json.dumps(demo_job), json.dumps(unrelated_job), "invalid-json"]
    ) == {"demo-transaction"}


@pytest.mark.asyncio
async def test_simulator_runner_does_not_take_lock_while_stopped(monkeypatch):
    fake_redis = FakeRedis()
    fake_redis.hashes[demo.SIMULATOR_STATE_KEY] = {
        "running": "0",
        "offset": "12",
        "tps": "7",
        "open_cases_per_second": "0",
        "error": "",
    }
    previous_redis = state.redis
    state.redis = fake_redis
    stop = asyncio.Event()

    async def stop_after_idle_wait(_stop, _seconds):
        stop.set()

    monkeypatch.setattr(demo, "_wait", stop_after_idle_wait)
    try:
        await demo.run_simulator(stop)
    finally:
        state.redis = previous_redis

    assert fake_redis.values == {}


@pytest.mark.asyncio
async def test_simulator_reports_open_cases_created_per_second_and_caches_sample():
    fake_redis = FakeRedis()
    history = [
        {"timestamp": 1_800_000_000, "value": 0.2, "low": 0.1, "medium": 0.05, "high": 0.05},
        {"timestamp": 1_800_000_005, "value": 0.0, "low": 0.0, "medium": 0.0, "high": 0.0},
    ]
    database = FakeCaseRateDatabase(recent_case_count=18, rate_history=history)
    previous = (state.redis, state.db)
    state.redis = fake_redis
    state.db = database
    try:
        first = await demo.get_simulator_state(initial_offset=0, initial_tps=10, _=User("analyst1", Role.ANALYST))
        second = await demo.get_simulator_state(initial_offset=0, initial_tps=10, _=User("analyst1", Role.ANALYST))
    finally:
        state.redis, state.db = previous

    assert first["open_cases_per_second"] == 3.6
    assert second["open_cases_per_second"] == 3.6
    assert first["open_case_rate_history"] == history
    assert second["open_case_rate_history"] == history
    assert len(database.queries) == 2
    rate_query, rate_args = database.queries[0]
    assert "FROM cases" in rate_query
    assert "created_at >=" in rate_query
    assert "status IN ('OPEN', 'IN_REVIEW', 'NEEDS_MORE_INFO', 'ESCALATED', 'RETURNED')" in rate_query
    assert rate_args == (demo.OPEN_CASE_RATE_WINDOW_SECONDS,)
    history_query, history_args = database.queries[1]
    assert "date_bin('5 seconds', created_at" in history_query
    assert "count(*) FILTER (WHERE risk_level = 'LOW')" in history_query
    assert "count(*) FILTER (WHERE risk_level = 'MEDIUM')" in history_query
    assert "count(*) FILTER (WHERE risk_level = 'HIGH')" in history_query
    assert "generate_series(" in history_query
    assert "date_bin('5 seconds', now(), 'epoch'::timestamptz) - interval '5 seconds'" in history_query
    assert "created_at < date_bin('5 seconds', now(), 'epoch'::timestamptz)" in history_query
    assert history_args == (demo.SIMULATOR_CHART_WINDOW_SECONDS,)


# ----------------------------------------------------- card history before the replay
class FakeHistoryDatabase:
    def __init__(self, loaded):
        self.loaded = loaded
        self.checked = []

    async def rfetchval(self, sql, *args):
        self.checked.append(args)
        return self.loaded


def _history_files(tmp_path):
    test = tmp_path / "fraudTest.csv"
    test.write_text("trans_num,trans_date_trans_time,cc_num,amt,is_fraud\n"
                    "t1,2020-06-21 12:14:25,111,10,0\n", encoding="utf-8")
    train = tmp_path / "fraudTrain.csv"
    train.write_text("trans_num,trans_date_trans_time,cc_num,amt,is_fraud\n"
                     "old,2020-05-01 10:00:00,111,5,0\n"
                     "w1,2020-06-20 09:00:00,111,7,1\n"
                     "w2,2020-06-15 08:00:00,222,9,0\n", encoding="utf-8")
    return test, train


@pytest.mark.asyncio
async def test_web_replay_loads_card_history_before_its_first_transaction(tmp_path, monkeypatch):
    test, train = _history_files(tmp_path)
    monkeypatch.setattr(demo, "DATASET_PATH", test)
    monkeypatch.setattr(demo, "TRAIN_PATH", train)
    monkeypatch.setattr(demo, "history_ready", asyncio.Event())
    written = []

    async def write_history(db, rows):
        written.extend(item.row["trans_num"] for item in rows)
        return len(rows)

    monkeypatch.setattr(demo, "write_history", write_history)
    database = FakeHistoryDatabase(loaded=False)
    previous, state.db = state.db, database
    try:
        assert await demo.ensure_demo_history() == 3
    finally:
        state.db = previous
    # 7 days before 2020-06-21 12:14:25; card 111 has one row in that window, so its newest
    # earlier row ("old") is added to give it two previous transactions.
    assert written == ["old", "w2", "w1"]
    trace_id, window_start, start = database.checked[0]
    assert trace_id == "history-preload" and start.isoformat() == "2020-06-21T12:14:25+00:00"
    assert (start - window_start).days == 7
    assert demo.history_ready.is_set()


@pytest.mark.asyncio
async def test_history_is_loaded_once_and_failures_still_release_the_replay(tmp_path, monkeypatch):
    test, train = _history_files(tmp_path)
    monkeypatch.setattr(demo, "DATASET_PATH", test)
    monkeypatch.setattr(demo, "TRAIN_PATH", train)
    monkeypatch.setattr(demo, "history_ready", asyncio.Event())
    previous, state.db = state.db, FakeHistoryDatabase(loaded=True)
    try:
        assert await demo.ensure_demo_history() == 0          # already in the database
        monkeypatch.setattr(demo, "history_ready", asyncio.Event())
        monkeypatch.setattr(demo, "TRAIN_PATH", tmp_path / "missing.csv")
        assert await demo.ensure_demo_history() == 0          # no fraudTrain: skip, don't block
    finally:
        state.db = previous
    assert demo.history_ready.is_set()


@pytest.mark.asyncio
async def test_replay_from_the_start_waits_for_the_card_history(monkeypatch):
    fake_redis = FakeRedis()
    fake_redis.hashes[demo.SIMULATOR_STATE_KEY] = {
        "running": "1", "offset": "0", "tps": "5", "open_cases_per_second": "0", "error": "",
    }
    monkeypatch.setattr(demo, "history_ready", asyncio.Event())
    calls = []

    async def enqueue(batch_size, offset):
        calls.append(offset)
        stop.set()
        return {"queued": batch_size, "skipped": 0, "next_offset": offset + batch_size, "has_more": True}

    monkeypatch.setattr(demo, "_enqueue_test_batch", enqueue)
    previous_redis, state.redis = state.redis, fake_redis
    stop = asyncio.Event()
    try:
        runner = asyncio.create_task(demo.run_simulator(stop))
        await asyncio.sleep(0.2)
        assert calls == []                                   # still loading history
        assert (await demo._read_simulator_state())["history_loading"] is True
        demo.history_ready.set()
        await asyncio.wait_for(runner, timeout=3)
    finally:
        state.redis = previous_redis
    assert calls == [0]


# ------------------------------------------------- the replay remembers its place in the file
def _replay_file(tmp_path, rows=25):
    path = tmp_path / "fraudTest.csv"
    lines = [",trans_num,amt,city_pop,job"]          # like fraudTest.csv: unnamed index column
    lines += [f'{i},t{i:03d},{i}.5,{1000 + i},"Engineer, {i}"' for i in range(rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _read_from_the_start(path, offset, batch_size):
    """The old behaviour: open the file and skip ``offset`` rows every time."""
    import csv
    with path.open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))[offset:offset + batch_size]
    return [demo._parse_row(row) for row in rows]


@pytest.fixture
def cursor(tmp_path, monkeypatch):
    path = _replay_file(tmp_path)
    monkeypatch.setattr(demo, "DATASET_PATH", path)
    fresh = demo._DatasetCursor()
    monkeypatch.setattr(demo, "_dataset_cursor", fresh)
    yield fresh, path
    fresh.close()


def test_consecutive_batches_continue_without_reopening_the_file(cursor):
    state_, path = cursor
    batches = [demo._read_batch(offset, 7) for offset in (0, 7, 14, 21)]
    assert batches == [_read_from_the_start(path, offset, 7) for offset in (0, 7, 14, 21)]
    assert [len(batch) for batch in batches] == [7, 7, 7, 4]
    assert batches[0][0] == {"trans_num": "t000", "amt": 0.5, "city_pop": 1000, "job": "Engineer, 0"}
    assert state_.opened == 1 and state_.position == 25
    assert demo._read_batch(25, 7) == []          # end of the file: has_more becomes false


def test_going_back_reopens_and_jumping_ahead_skips(cursor):
    state_, path = cursor
    demo._read_batch(0, 10)
    assert demo._read_batch(3, 2) == _read_from_the_start(path, 3, 2)      # Reset / earlier offset
    assert state_.opened == 2
    assert demo._read_batch(20, 3) == _read_from_the_start(path, 20, 3)    # skip forward, same handle
    assert state_.opened == 2 and state_.position == 23
    assert demo._read_batch(40, 3) == []                                    # past the end
    assert demo._read_batch(0, 0) == []


def test_a_changed_file_is_reopened(cursor):
    state_, path = cursor
    demo._read_batch(0, 5)
    path.write_text("trans_num,amt\nnew-0,1\nnew-1,2\n", encoding="utf-8")
    assert [row["trans_num"] for row in demo._read_batch(0, 5)] == ["new-0", "new-1"]
    assert state_.opened == 2


def test_a_failed_read_forgets_the_position(cursor, monkeypatch):
    state_, path = cursor
    demo._read_batch(0, 5)

    def broken(raw):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(demo, "_parse_row", broken)
    with pytest.raises(OSError):
        demo._read_batch(5, 5)
    assert state_.handle is None and state_.position == 0
    monkeypatch.undo()
    monkeypatch.setattr(demo, "DATASET_PATH", path)
    monkeypatch.setattr(demo, "_dataset_cursor", state_)
    assert demo._read_batch(5, 5) == _read_from_the_start(path, 5, 5)     # the retry reopens


# ------------------------------------------------------------ one batch, two Redis round trips
class FakePipeline:
    def __init__(self, redis):
        self.redis, self.commands = redis, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def set(self, key, value, nx=False, ex=None):
        self.commands.append((key, value, nx, ex))
        return self

    async def execute(self):
        self.redis.round_trips += 1
        results = []
        for key, value, nx, ex in self.commands:
            fresh = not (nx and key in self.redis.values)
            if fresh:
                self.redis.values[key] = value
            results.append(True if fresh else None)
        return results


class BatchRedis:
    def __init__(self, existing=()):
        self.values = {key: "1" for key in existing}
        self.round_trips = 0
        self.deleted = []

    def pipeline(self, transaction=True):
        assert transaction is False
        return FakePipeline(self)

    async def delete(self, *keys):
        self.deleted.extend(keys)
        for key in keys:
            self.values.pop(key, None)


class BatchQueue:
    def __init__(self, fail=False):
        self.batches, self.fail = [], fail
        self.ready = "ml_jobs:ready"

    async def publish_many(self, envs):
        if self.fail:
            raise ConnectionError("redis down")
        self.batches.append(envs)


class ExistsDb:
    def __init__(self, has_rows=True):
        self.has_rows = has_rows

    async def rfetchval(self, sql):
        assert "EXISTS" in sql
        return self.has_rows


def _batch_file(tmp_path):
    path = tmp_path / "fraudTest.csv"
    path.write_text(",trans_num,amt,is_fraud\n0,a,1,0\n1,,2,0\n2,b,3,1\n3,c,4,0\n4,a,5,0\n5,d,6,1\n",
                    encoding="utf-8")
    return path


@pytest.fixture
def batch_env(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "DATASET_PATH", _batch_file(tmp_path))
    monkeypatch.setattr(demo, "_dataset_cursor", demo._DatasetCursor())
    previous = (state.redis, state.db, state.ml_queue)
    yield
    demo._dataset_cursor.close()
    state.redis, state.db, state.ml_queue = previous


@pytest.mark.asyncio
async def test_batch_is_reserved_and_published_in_two_round_trips(batch_env):
    state.redis, state.db, state.ml_queue = BatchRedis(existing={"idem:txn:c"}), ExistsDb(), BatchQueue()
    result = await demo._enqueue_test_batch(6, 0)
    # No trans_num (row 1), already sent (c) and a repeat inside the batch (second a) are skipped.
    assert result == {"queued": 3, "skipped": 3, "next_offset": 6, "has_more": True}
    assert state.redis.round_trips == 1 and len(state.ml_queue.batches) == 1
    jobs = state.ml_queue.batches[0]
    assert [job.payload["txn_id"] for job in jobs] == ["a", "b", "d"]        # file order kept
    assert all("is_fraud" not in job.payload["raw"] for job in jobs)
    assert all(job.trace_id == job.payload["txn_id"] and job.priority == 1 for job in jobs)


@pytest.mark.asyncio
async def test_failed_publish_releases_the_reserved_keys(batch_env):
    state.redis, state.db, state.ml_queue = BatchRedis(), ExistsDb(), BatchQueue(fail=True)
    with pytest.raises(HTTPException) as exc:
        await demo._enqueue_test_batch(3, 0)
    assert exc.value.status_code == 503
    assert sorted(state.redis.deleted) == ["idem:txn:a", "idem:txn:b"]
    assert "idem:txn:a" not in state.redis.values                            # can be sent again


@pytest.mark.asyncio
async def test_an_emptied_database_restarts_the_replay_from_the_first_row(batch_env):
    state.redis, state.db, state.ml_queue = BatchRedis(), ExistsDb(has_rows=False), BatchQueue()
    result = await demo._enqueue_test_batch(2, 4)
    assert result["next_offset"] == 2
    assert [job.payload["txn_id"] for job in state.ml_queue.batches[0]] == ["a"]


@pytest.mark.asyncio
async def test_publish_many_keeps_the_batch_in_order_with_one_zadd(monkeypatch):
    from fraud_common.queues import PRIORITY_STEP, ReliableQueue
    from fraud_common.schemas import JobEnvelope

    calls = []

    class ZaddRedis:
        def register_script(self, _script):
            return None

        async def zadd(self, key, mapping):
            calls.append((key, mapping))

    queue = ReliableQueue(ZaddRedis(), "ml_jobs")
    monkeypatch.setattr("fraud_common.queues.time.time", lambda: 1000.0)
    envs = [JobEnvelope(job_type="score_transaction", priority=1, trace_id=f"t{i}", payload={"i": i})
            for i in range(3)]
    await queue.publish_many(envs)
    await queue.publish_many([])                                             # nothing to send
    assert len(calls) == 1 and calls[0][0] == "ml_jobs:ready"
    scores = list(calls[0][1].values())
    assert scores == [PRIORITY_STEP + 1_000_000 + i for i in range(3)]
