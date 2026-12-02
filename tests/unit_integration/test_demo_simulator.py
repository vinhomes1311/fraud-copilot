import asyncio
import errno
import json
from contextlib import asynccontextmanager

import pytest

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
    assert len(database.connection.executed) == 7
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
        assert await demo.ensure_demo_history() == 2
    finally:
        state.db = previous
    # 7 days before 2020-06-21 12:14:25; card 111 already has a row in that window.
    assert written == ["w2", "w1"]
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
