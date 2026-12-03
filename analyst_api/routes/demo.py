"""Demo controls for feeding the test dataset into the normal scoring queue."""
from __future__ import annotations

import asyncio
import csv
import errno
import json
import logging
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fraud_common.data_version import file_data_version
from fraud_common.schemas import JOB_SCORE_TRANSACTION, JobEnvelope, ScoreTransactionPayload, Role
from simulator.history import HISTORY_TRACE_ID, PREVIOUS_NEEDED, parse_time, select_history, write_history

from ..auth import User, require_roles
from ..state import state
from .ingest import store_labels

router = APIRouter(prefix="/demo", tags=["demo"])
RENUMBER_CASES_SQL = """
    UPDATE cases c SET run_number = n.rn
    FROM (SELECT case_id, row_number() OVER (ORDER BY created_at, case_id) AS rn FROM cases) n
    WHERE c.case_id = n.case_id AND c.run_number IS DISTINCT FROM n.rn;
    SELECT setval('cases_run_number_seq', (SELECT coalesce(max(run_number), 0) + 1 FROM cases), false);
"""
demo_user = require_roles(Role.ADMIN)
logger = logging.getLogger(__name__)
DATASET_PATH = Path(__file__).resolve().parents[2] / "data" / "fraudTest.csv"
TRAIN_PATH = DATASET_PATH.parent / "fraudTrain.csv"
HISTORY_DAYS = 7.0
# Set once the card history before the replay start is in the database (or
# could not be loaded); the replay waits for it before its first batch.
history_ready = asyncio.Event()
SIMULATOR_STATE_KEY = "demo:simulator:state"
SIMULATOR_LOCK_KEY = "demo:simulator:producer-lock"
SIMULATOR_MAX_TPS = 1000
OPEN_CASE_RATE_WINDOW_SECONDS = 5
OPEN_CASE_RATE_CACHE_SECONDS = 1
OPEN_CASE_RATE_HISTORY_CACHE_SECONDS = 5
SIMULATOR_CHART_WINDOW_SECONDS = 300
NUMERIC_FIELDS = {
    "amt": float,
    "lat": float,
    "long": float,
    "merch_lat": float,
    "merch_long": float,
    "city_pop": int,
    "unix_time": int,
}
_RESET_DEMO_QUEUES_LUA = """
local function is_demo_job(raw)
  local ok, job = pcall(cjson.decode, raw)
  if not ok or type(job) ~= 'table' or type(job['payload']) ~= 'table' then
    return false
  end
  return job['trace_id'] ~= nil
     and job['payload']['txn_id'] ~= nil
     and job['trace_id'] == job['payload']['txn_id']
end

local active = 0
local processing = redis.call('HVALS', KEYS[2])
for _, value in ipairs(processing) do
  local separator = string.find(value, '|', 1, true)
  if separator and is_demo_job(string.sub(value, separator + 1)) then
    active = active + 1
  end
end

local removed = 0
local jobs = redis.call('ZRANGE', KEYS[1], 0, -1)
for _, raw in ipairs(jobs) do
  if is_demo_job(raw) then
    removed = removed + redis.call('ZREM', KEYS[1], raw)
  end
end
return {removed, active}
"""


LABEL_FRAUDS_PER_RELEASE = 100
LABEL_CANDIDATE_CHUNK = 20000
_fraud_ids_cache: dict[str, object] = {"key": None, "ids": frozenset()}
_fraud_ids_lock = threading.Lock()

# Oldest scored demo transactions that still have no label, in data-time order.
_UNLABELLED_DEMO_SQL = """SELECT t.txn_id, t.txn_time
    FROM transactions t
    JOIN scoring_results s ON s.txn_id = t.txn_id
    LEFT JOIN ground_truth_labels g ON g.txn_id = t.txn_id
    WHERE t.trace_id = t.txn_id AND t.txn_time IS NOT NULL AND g.txn_id IS NULL
      AND (t.txn_time, t.txn_id) > ($1, $2)
    ORDER BY t.txn_time, t.txn_id
    LIMIT $3"""


class LabelRelease(BaseModel):
    frauds: int = Field(LABEL_FRAUDS_PER_RELEASE, ge=1, le=1000)


class SimulatorControl(BaseModel):
    action: Literal["start", "stop", "set_speed"]
    tps: int | None = Field(default=None, ge=1, le=SIMULATOR_MAX_TPS)


@router.post("/test-batch")
async def enqueue_test_batch(
    batch_size: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: User = Depends(demo_user),
) -> dict[str, int | bool]:
    return await _enqueue_test_batch(batch_size, offset)


async def _enqueue_test_batch(batch_size: int, offset: int) -> dict[str, int | bool]:
    if not DATASET_PATH.exists():
        raise HTTPException(503, "Không tìm thấy data/fraudTest.csv")
    if state.ml_queue is None or state.redis is None:
        raise HTTPException(503, "Hệ thống chưa sẵn sàng")

    if offset > 0:
        # An emptied database restarts the replay. EXISTS stops at the first
        # row, where count(*) scanned the whole table on every batch.
        has_rows = await state.db.rfetchval("SELECT EXISTS (SELECT 1 FROM transactions)")
        if has_rows is False:
            offset = 0

    rows = await _read_batch_with_retry(offset, batch_size)
    data_version = await asyncio.to_thread(file_data_version, DATASET_PATH)
    candidates: list[tuple[str, dict[str, object]]] = []
    skipped = 0
    for row in rows:
        txn_id = str(row.get("trans_num") or "")
        if not txn_id:
            skipped += 1
            continue
        row.pop("is_fraud", None)
        candidates.append((txn_id, row))

    # The whole batch in two Redis round trips: reserve every idempotency key
    # in one pipeline, then publish every new job with one ZADD.
    acquired: list[object] = []
    if candidates:
        async with state.redis.pipeline(transaction=False) as pipe:
            for txn_id, _ in candidates:
                pipe.set(f"idem:txn:{txn_id}", "1", nx=True, ex=3600)
            acquired = await pipe.execute()
    fresh = [item for item, ok in zip(candidates, acquired) if ok]
    skipped += len(candidates) - len(fresh)
    envelopes = [
        JobEnvelope(
            job_type=JOB_SCORE_TRANSACTION,
            priority=1,
            trace_id=txn_id,
            payload=ScoreTransactionPayload(txn_id=txn_id, raw=row,
                                            data_version=data_version).model_dump(mode="json"),
        )
        for txn_id, row in fresh
    ]
    try:
        await state.ml_queue.publish_many(envelopes)
    except Exception:
        if fresh:
            await state.redis.delete(*(f"idem:txn:{txn_id}" for txn_id, _ in fresh))
        raise HTTPException(503, "Không đẩy được batch vào hàng đợi")

    next_offset = offset + len(rows)
    return {
        "queued": len(envelopes),
        "skipped": skipped,
        "next_offset": next_offset,
        "has_more": len(rows) == batch_size,
    }


@router.get("/simulator")
async def get_simulator_state(
    initial_offset: int = Query(0, ge=0),
    initial_tps: int = Query(10, ge=1, le=SIMULATOR_MAX_TPS),
    _: User = Depends(demo_user),
) -> dict[str, int | float | bool | str | list[dict[str, float]]]:
    if state.redis is None:
        raise HTTPException(503, "Hệ thống chưa sẵn sàng")

    await _initialize_simulator_state(initial_offset, initial_tps)
    return await _read_simulator_state()


def _fraud_transaction_ids() -> frozenset[str]:
    """``trans_num`` of every fraud in the replayed dataset; cached until the file changes.

    Reading the 555k-row file takes several seconds, so the API warms this at
    startup (``warm_label_cache``) and the lock stops two presses reading it twice.
    """
    stat = DATASET_PATH.stat()
    key = f"{stat.st_mtime_ns}:{stat.st_size}"
    with _fraud_ids_lock:
        if _fraud_ids_cache["key"] != key:
            _fraud_ids_cache.update(key=key, ids=_read_fraud_ids())
    return _fraud_ids_cache["ids"]  # type: ignore[return-value]


def _read_fraud_ids() -> frozenset[str]:
    with DATASET_PATH.open(newline="", encoding="utf-8") as source:
        reader = csv.reader(source)
        header = next(reader)
        txn, label = header.index("trans_num"), header.index("is_fraud")
        return frozenset(row[txn] for row in reader
                         if len(row) > label and row[label].strip() in {"1", "1.0"})


def _replay_start() -> datetime:
    """Time of the first transaction the web replay sends (offset 0)."""
    with DATASET_PATH.open(newline="", encoding="utf-8") as source:
        return parse_time(next(csv.DictReader(source))["trans_date_trans_time"])


HISTORY_RULE_KEY = "demo:history:rule"
HISTORY_RULE = f"{HISTORY_DAYS:g}d+prev{PREVIOUS_NEEDED}"


async def _history_rule_current() -> bool:
    """Without Redis there is no marker to compare: keep what is loaded."""
    if state.redis is None:
        return True
    return await state.redis.get(HISTORY_RULE_KEY) == HISTORY_RULE


async def ensure_demo_history() -> int:
    """Load the card history that precedes the web replay, once per database.

    Training computed history features over each card's full past (fraudTest
    rows see fraudTrain). The replay starts at the first fraudTest row on an
    empty database, where every card would look new. This writes the last
    ``HISTORY_DAYS`` of fraudTrain before that row, plus enough earlier rows for
    every card to have its two previous transactions (simulator.history). The
    rows are history only: not scored, no case, and Reset keeps them. A Redis
    marker records the selection rule, so history loaded under an older rule is
    topped up once (existing rows are skipped).
    """
    try:
        if state.db is None or not DATASET_PATH.exists() or not TRAIN_PATH.exists():
            logger.warning("Card history not loaded: dataset or database is missing")
            return 0
        start = await asyncio.to_thread(_replay_start)
        window_start = start - timedelta(days=HISTORY_DAYS)
        loaded = await state.db.rfetchval(
            """SELECT EXISTS (SELECT 1 FROM transactions
                              WHERE trace_id = $1 AND txn_time >= $2 AND txn_time < $3)""",
            HISTORY_TRACE_ID, window_start, start)
        if loaded and await _history_rule_current():
            return 0
        rows = await asyncio.to_thread(select_history, [TRAIN_PATH], start, HISTORY_DAYS)
        written = await write_history(state.db, rows)
        if state.redis is not None:
            await state.redis.set(HISTORY_RULE_KEY, HISTORY_RULE)
        logger.info("Loaded card history for the web replay",
                    extra={"ctx": {"rows": written, "before": start.isoformat()}})
        return written
    except Exception:
        logger.exception("Could not load card history for the web replay")
        return 0
    finally:
        history_ready.set()


async def warm_label_cache() -> None:
    """Read the fraud ids in the background at startup so the first press is fast."""
    if not DATASET_PATH.exists():
        return
    try:
        await asyncio.to_thread(_fraud_transaction_ids)
    except Exception:
        logger.exception("Could not preload fraud labels for the demo dataset")


@router.post("/labels")
async def release_delayed_labels(
    body: LabelRelease | None = None,
    user: User = Depends(demo_user),
) -> dict[str, int | str | bool | None]:
    """Simulate delayed ground truth for the web replay.

    Labels the oldest scored demo transactions that have no label yet, in
    transaction-time order, up to and including the N-th fraud (default 100).
    Legit transactions in that period are labelled too; otherwise false alerts
    could never be counted. Labels go to ``ground_truth_labels`` only, which
    scoring and the LLM never read.
    """
    if state.db is None:
        raise HTTPException(503, "Hệ thống chưa sẵn sàng")
    if not DATASET_PATH.exists():
        raise HTTPException(503, "Không tìm thấy data/fraudTest.csv")
    target = (body or LabelRelease()).frauds
    fraud_ids = await asyncio.to_thread(_fraud_transaction_ids)

    picked: list[tuple[str, bool]] = []
    frauds = 0
    first = last = None
    cursor = (datetime(1970, 1, 1, tzinfo=timezone.utc), "")
    exhausted = False
    while frauds < target:
        rows = await state.db.rfetch(_UNLABELLED_DEMO_SQL, *cursor, LABEL_CANDIDATE_CHUNK)
        for row in rows:
            is_fraud = row["txn_id"] in fraud_ids
            picked.append((row["txn_id"], is_fraud))
            first = first or row["txn_time"]
            last = row["txn_time"]
            frauds += is_fraud
            if frauds >= target:
                break
        if len(rows) < LABEL_CANDIDATE_CHUNK:
            exhausted = frauds < target
            break
        cursor = (rows[-1]["txn_time"], rows[-1]["txn_id"])

    if picked:
        async with state.db.write_tx() as conn:
            await store_labels(conn, picked, actor=user.username, source="web-simulator")
    return {
        "labelled": len(picked),
        "frauds": frauds,
        "legit": len(picked) - frauds,
        "from": first.isoformat() if first else None,
        "to": last.isoformat() if last else None,
        "exhausted": exhausted,
    }


@router.post("/reset")
async def reset_demo_data(
    _: User = Depends(demo_user),
) -> dict[str, int | float | bool | str | list[dict[str, float]]]:
    if state.redis is None or state.db is None:
        raise HTTPException(503, "Hệ thống chưa sẵn sàng")
    queues = (state.ml_queue, state.events_queue, state.llm_queue)
    if any(queue is None for queue in queues):
        raise HTTPException(503, "Hàng đợi chưa sẵn sàng")

    await _initialize_simulator_state(0, 10)
    await state.redis.hset(SIMULATOR_STATE_KEY, mapping={"running": "0"})
    await state.redis.hincrby(SIMULATOR_STATE_KEY, "version", 1)

    lock_token = secrets.token_urlsafe(16)
    await _acquire_simulator_lock(lock_token)

    heartbeat = asyncio.create_task(_renew_simulator_lock(lock_token))
    try:
        async with state.db.write_tx() as conn:
            demo_transactions = await conn.fetch(
                "SELECT txn_id FROM transactions WHERE trace_id = txn_id"
            )

        txn_ids = {row["txn_id"] for row in demo_transactions}
        queue_keys = (
            state.ml_queue.ready, state.ml_queue.processing,
            state.events_queue.ready, state.events_queue.processing,
            state.llm_queue.ready, state.llm_queue.processing,
        )
        for ready_key, processing_key in zip(queue_keys[::2], queue_keys[1::2]):
            ready_jobs = await state.redis.zrange(ready_key, 0, -1)
            processing_values = await state.redis.hvals(processing_key)
            txn_ids.update(_queued_demo_transaction_ids(ready_jobs))
            txn_ids.update(
                _queued_demo_transaction_ids(
                    [value.split("|", 1)[1] for value in processing_values if "|" in value]
                )
            )
            while True:
                _removed, active = await state.redis.eval(
                    _RESET_DEMO_QUEUES_LUA,
                    2,
                    ready_key,
                    processing_key,
                )
                if active == 0:
                    break
                await asyncio.sleep(0.1)

        async with state.db.write_tx() as conn:
            demo_transactions = await conn.fetch(
                "SELECT txn_id FROM transactions WHERE trace_id = txn_id"
            )
            deleted_case_count = await conn.fetchval(
                """SELECT count(*)
                   FROM cases c
                   JOIN transactions t ON t.txn_id = c.txn_id
                   WHERE t.trace_id = t.txn_id"""
            )
        txn_ids.update(row["txn_id"] for row in demo_transactions)
        if txn_ids:
            await state.redis.delete(*(f"idem:txn:{txn_id}" for txn_id in txn_ids))

        async with state.db.write_tx() as conn:
            await conn.execute(
                """DELETE FROM case_actions ca
                   USING cases c, transactions t
                   WHERE ca.case_id = c.case_id
                     AND c.txn_id = t.txn_id
                     AND t.trace_id = t.txn_id"""
            )
            await conn.execute(
                """DELETE FROM case_briefs cb
                   USING cases c, transactions t
                   WHERE cb.case_id = c.case_id
                     AND c.txn_id = t.txn_id
                     AND t.trace_id = t.txn_id"""
            )
            await conn.execute(
                """DELETE FROM cases c
                   USING transactions t
                   WHERE c.txn_id = t.txn_id
                     AND t.trace_id = t.txn_id"""
            )
            await conn.execute(
                """DELETE FROM unscored_queue uq
                   USING transactions t
                   WHERE uq.txn_id = t.txn_id
                     AND t.trace_id = t.txn_id"""
            )
            await conn.execute(
                """DELETE FROM ground_truth_labels g
                   USING transactions t
                   WHERE g.txn_id = t.txn_id
                     AND t.trace_id = t.txn_id"""
            )
            await conn.execute(
                """DELETE FROM scoring_results sr
                   USING transactions t
                   WHERE sr.txn_id = t.txn_id
                     AND t.trace_id = t.txn_id"""
            )
            deleted_transactions = await conn.execute(
                "DELETE FROM transactions WHERE trace_id = txn_id"
            )
            # Remaining cases are numbered 1..n again and new ones continue from there,
            # as the queue numbering did when it was computed per request.
            await conn.execute(RENUMBER_CASES_SQL)

        await state.redis.hset(
            SIMULATOR_STATE_KEY,
            mapping={
                "running": "1",
                "ever_started": "1",
                "offset": "0",
                "open_cases_per_second": "0",
                "open_case_rate_sampled_at": "0",
                "open_case_rate_history": "[]",
                "open_case_rate_history_sampled_at": "0",
                "error": "",
            },
        )
        await state.redis.hincrby(SIMULATOR_STATE_KEY, "version", 1)
        return {
            "deleted_cases": int(deleted_case_count or 0),
            "deleted_transactions": int(deleted_transactions.rsplit(" ", 1)[-1]),
            **(await _read_simulator_state()),
        }
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)
        await state.redis.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end",
            1,
            SIMULATOR_LOCK_KEY,
            lock_token,
        )


async def _acquire_simulator_lock(lock_token: str, timeout_s: float = 35) -> None:
    deadline = asyncio.get_running_loop().time() + timeout_s
    while not await state.redis.set(SIMULATOR_LOCK_KEY, lock_token, nx=True, ex=30):
        if asyncio.get_running_loop().time() >= deadline:
            raise HTTPException(
                409, "Không thể dừng simulator an toàn; chưa xóa dữ liệu, vui lòng thử lại"
            )
        await asyncio.sleep(0.1)


@router.post("/simulator")
async def control_simulator(
    command: SimulatorControl,
    _: User = Depends(demo_user),
) -> dict[str, int | float | bool | str | list[dict[str, float]]]:
    if state.redis is None:
        raise HTTPException(503, "Hệ thống chưa sẵn sàng")
    if command.action == "set_speed" and command.tps is None:
        raise HTTPException(422, "Cần chọn tốc độ từ 1 đến 1000 giao dịch/giây")

    await _initialize_simulator_state(0, command.tps or 10)
    if command.action == "start":
        updates = {"running": "1", "ever_started": "1", "error": ""}
        if command.tps is not None:
            updates["tps"] = str(command.tps)
        await state.redis.hset(SIMULATOR_STATE_KEY, mapping=updates)
    elif command.action == "stop":
        await state.redis.hset(
            SIMULATOR_STATE_KEY, mapping={"running": "0", "ever_started": "1"}
        )
    else:
        await state.redis.hset(SIMULATOR_STATE_KEY, mapping={"tps": str(command.tps)})
    await state.redis.hincrby(SIMULATOR_STATE_KEY, "version", 1)
    return await _read_simulator_state()


async def _initialize_simulator_state(initial_offset: int, initial_tps: int) -> None:
    is_new_state = await state.redis.hsetnx(SIMULATOR_STATE_KEY, "running", "0")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "offset", str(initial_offset))
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "tps", str(initial_tps))
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "open_cases_per_second", "0")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "open_case_rate_sampled_at", "0")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "open_case_rate_history", "[]")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "open_case_rate_history_sampled_at", "0")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "ever_started", "0" if is_new_state else "1")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "error", "")
    await state.redis.hsetnx(SIMULATOR_STATE_KEY, "version", "0")


async def _read_simulator_state() -> dict[str, int | float | bool | str | list[dict[str, float]]]:
    stored = await state.redis.hgetall(SIMULATOR_STATE_KEY)
    open_cases_per_second = float(stored.get("open_cases_per_second", "0"))
    sampled_at = float(stored.get("open_case_rate_sampled_at", "0"))
    open_case_rate_history = json.loads(stored.get("open_case_rate_history", "[]"))
    history_sampled_at = float(stored.get("open_case_rate_history_sampled_at", "0"))
    now = time.time()
    if state.db is not None and now - sampled_at >= OPEN_CASE_RATE_CACHE_SECONDS:
        recent_open_cases = await state.db.rfetchval(
            """SELECT count(*)
               FROM cases
               WHERE status IN ('OPEN', 'IN_REVIEW', 'NEEDS_MORE_INFO', 'ESCALATED', 'RETURNED')
                 AND risk_level IN ('LOW', 'MEDIUM', 'HIGH')
                 AND created_at >= now() - make_interval(secs => $1)""",
            OPEN_CASE_RATE_WINDOW_SECONDS,
        )
        open_cases_per_second = round(
            int(recent_open_cases or 0) / OPEN_CASE_RATE_WINDOW_SECONDS, 1
        )
        await state.redis.hset(
            SIMULATOR_STATE_KEY,
            mapping={
                "open_cases_per_second": str(open_cases_per_second),
                "open_case_rate_sampled_at": str(now),
            },
        )
    if state.db is not None and now - history_sampled_at >= OPEN_CASE_RATE_HISTORY_CACHE_SECONDS:
        history_rows = await state.db.rfetch(
            """WITH buckets AS (
                   SELECT generate_series(
                       date_bin('5 seconds', now() - ($1 * interval '1 second'), 'epoch'::timestamptz),
                       date_bin('5 seconds', now(), 'epoch'::timestamptz) - interval '5 seconds',
                       interval '5 seconds'
                   ) AS bucket_start
               ), recent_cases AS (
                   SELECT date_bin('5 seconds', created_at, 'epoch'::timestamptz) AS bucket_start,
                          count(*) FILTER (WHERE risk_level = 'LOW') AS low_count,
                          count(*) FILTER (WHERE risk_level = 'MEDIUM') AS medium_count,
                          count(*) FILTER (WHERE risk_level = 'HIGH') AS high_count
                   FROM cases
                   WHERE created_at >= now() - (($1 + 5) * interval '1 second')
                     AND created_at < date_bin('5 seconds', now(), 'epoch'::timestamptz)
                     AND status IN ('OPEN', 'IN_REVIEW', 'NEEDS_MORE_INFO', 'ESCALATED', 'RETURNED')
                     AND risk_level IN ('LOW', 'MEDIUM', 'HIGH')
                   GROUP BY bucket_start
               )
               SELECT extract(epoch FROM buckets.bucket_start) AS timestamp,
                      coalesce(recent_cases.low_count, 0)::double precision / 5 AS low,
                      coalesce(recent_cases.medium_count, 0)::double precision / 5 AS medium,
                      coalesce(recent_cases.high_count, 0)::double precision / 5 AS high,
                      (coalesce(recent_cases.low_count, 0)
                       + coalesce(recent_cases.medium_count, 0)
                       + coalesce(recent_cases.high_count, 0))::double precision / 5 AS value
               FROM buckets
               LEFT JOIN recent_cases USING (bucket_start)
               ORDER BY buckets.bucket_start""",
            SIMULATOR_CHART_WINDOW_SECONDS,
        )
        open_case_rate_history = [
            {
                "timestamp": float(row["timestamp"]),
                "value": float(row["value"]),
                "low": float(row["low"]),
                "medium": float(row["medium"]),
                "high": float(row["high"]),
            }
            for row in history_rows
        ]
        await state.redis.hset(
            SIMULATOR_STATE_KEY,
            mapping={
                "open_case_rate_history": json.dumps(open_case_rate_history),
                "open_case_rate_history_sampled_at": str(now),
            },
        )
    return {
        "running": stored.get("running") == "1",
        "ever_started": stored.get("ever_started") == "1",
        "offset": int(stored.get("offset", "0")),
        "tps": int(stored.get("tps", "10")),
        "open_cases_per_second": open_cases_per_second,
        "open_case_rate_history": open_case_rate_history,
        "error": stored.get("error", ""),
        "history_loading": not history_ready.is_set(),
        "version": int(stored.get("version", "0")),
    }


async def run_simulator(stop: asyncio.Event) -> None:
    while not stop.is_set():
        if state.redis is None:
            await _wait(stop, 0.5)
            continue
        current = await _read_simulator_state()
        if not current["running"]:
            await _wait(stop, 0.5)
            continue
        if current["offset"] == 0 and not history_ready.is_set():
            # The first replayed transactions need their card history in place.
            await _wait(stop, 0.5)
            continue

        lock_token = secrets.token_urlsafe(16)
        acquired = await state.redis.set(SIMULATOR_LOCK_KEY, lock_token, nx=True, ex=30)
        if not acquired:
            await _wait(stop, 0.25)
            continue

        heartbeat = asyncio.create_task(_renew_simulator_lock(lock_token))
        cycle_started = asyncio.get_running_loop().time()
        try:
            simulator = await _read_simulator_state()
            if not simulator["running"]:
                await _wait(stop, 0.25)
                continue
            result = await _enqueue_test_batch(
                int(simulator["tps"]), int(simulator["offset"])
            )
            updates = {
                "offset": str(result["next_offset"]),
                "error": "",
            }
            if not result["has_more"]:
                updates["running"] = "0"
            await state.redis.hset(SIMULATOR_STATE_KEY, mapping=updates)
            await state.redis.hincrby(SIMULATOR_STATE_KEY, "version", 1)
        except Exception as error:
            message = error.detail if isinstance(error, HTTPException) else str(error)
            logger.exception("Shared demo simulator stopped after a batch error")
            await state.redis.hset(
                SIMULATOR_STATE_KEY,
                mapping={"running": "0", "error": message[:500]},
            )
            await state.redis.hincrby(SIMULATOR_STATE_KEY, "version", 1)
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
            await state.redis.eval(
                "if redis.call('get', KEYS[1]) == ARGV[1] then "
                "return redis.call('del', KEYS[1]) else return 0 end",
                1,
                SIMULATOR_LOCK_KEY,
                lock_token,
            )

        elapsed = asyncio.get_running_loop().time() - cycle_started
        await _wait(stop, max(0, 1 - elapsed))


async def _renew_simulator_lock(lock_token: str) -> None:
    while True:
        await asyncio.sleep(5)
        renewed = await state.redis.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('expire', KEYS[1], 30) else return 0 end",
            1,
            SIMULATOR_LOCK_KEY,
            lock_token,
        )
        if not renewed:
            return


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


def _parse_row(raw: dict[str, str]) -> dict[str, object]:
    row: dict[str, object] = {key: value for key, value in raw.items() if key and value != ""}
    for key, cast in NUMERIC_FIELDS.items():
        if key in row:
            row[key] = cast(row[key])  # type: ignore[arg-type]
    return row


class _DatasetCursor:
    """Keeps the replay file open between batches and remembers the next row.

    The replay asks for consecutive batches (offset, offset + n, ...). Opening
    the file and skipping ``offset`` rows for every batch made one batch at row
    200,000 take ~2.6 s, so the real rate fell far below the chosen TPS. Now a
    batch reads only its own rows; the file is reopened only when the replay
    goes back (Reset), when the file changes, or after a read error.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.key: tuple[str, int, int] | None = None
        self.handle = None
        self.reader: csv.DictReader | None = None
        self.position = 0          # index of the next row the reader returns
        self.opened = 0            # how often the file was (re)opened; for tests/logs

    def close(self) -> None:
        if self.handle is not None:
            self.handle.close()
        self.key = self.handle = self.reader = None
        self.position = 0

    def _open(self, key: tuple[str, int, int]) -> None:
        self.close()
        self.handle = DATASET_PATH.open(newline="", encoding="utf-8")
        self.reader = csv.DictReader(self.handle)
        self.key = key
        self.opened += 1

    def read(self, offset: int, batch_size: int) -> list[dict[str, object]]:
        if batch_size <= 0:
            return []
        stat = DATASET_PATH.stat()
        key = (str(DATASET_PATH), stat.st_mtime_ns, stat.st_size)
        with self.lock:
            try:
                if self.key != key or offset < self.position:
                    self._open(key)
                assert self.reader is not None
                while self.position < offset and next(self.reader, None) is not None:
                    self.position += 1
                rows: list[dict[str, object]] = []
                if self.position == offset:
                    for raw in self.reader:
                        self.position += 1
                        rows.append(_parse_row(raw))
                        if len(rows) >= batch_size:
                            break
                return rows
            except Exception:
                self.close()          # an interrupted read leaves the position unknown
                raise


_dataset_cursor = _DatasetCursor()


def _read_batch(offset: int, batch_size: int) -> list[dict[str, object]]:
    return _dataset_cursor.read(offset, batch_size)


async def _read_batch_with_retry(offset: int, batch_size: int) -> list[dict[str, object]]:
    for attempt in range(3):
        try:
            return await asyncio.to_thread(_read_batch, offset, batch_size)
        except OSError as error:
            if error.errno != errno.EIO or attempt == 2:
                raise
            logger.warning(
                "Transient I/O error reading demo dataset; retrying",
                extra={"ctx": {"attempt": attempt + 1}},
            )
            await asyncio.sleep(0.25 * (attempt + 1))
    raise RuntimeError("Demo dataset read retry loop exited unexpectedly")


def _queued_demo_transaction_ids(jobs: list[str]) -> set[str]:
    transaction_ids = set()
    for raw in jobs:
        try:
            job = json.loads(raw)
        except (TypeError, ValueError):
            continue
        payload = job.get("payload", {})
        txn_id = payload.get("txn_id") if isinstance(payload, dict) else None
        if txn_id and job.get("trace_id") == txn_id:
            transaction_ids.add(txn_id)
    return transaction_ids
