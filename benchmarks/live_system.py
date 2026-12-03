"""Helpers for measurements against a running stack (benchmarks.scoring_load, benchmarks.failsafe).

They send transactions through the real gateway, read the outcome from the
database and delete everything they created afterwards, so a measurement does
not leave test data in the dashboard.
"""
from __future__ import annotations

import asyncio
import csv
import os
import time
from datetime import datetime, timezone
from typing import Any, Iterable

import asyncpg
import numpy as np

from simulator.history import HISTORY_TRACE_ID, NUM_FIELDS

DEFAULT_DB = os.getenv("DB_WRITE_URL", "postgresql://fraud:fraud@localhost:6432/fraud")
DEFAULT_REDIS = os.getenv("REDIS_URL", "redis://localhost:6379/0")
API_KEY = os.getenv("SIMULATOR_API_KEY", "dev-sim-key")
# The web replay starts at the first fraudTest row; history rows before it belong to it.
WEB_REPLAY_START = datetime(2020, 6, 21, 12, 14, 25, tzinfo=timezone.utc)


def read_rows(path: str, start_row: int, count: int) -> list[dict[str, Any]]:
    """Data rows ``start_row`` .. ``start_row + count - 1`` (0-based, header excluded)."""
    rows = []
    with open(path, newline="", encoding="utf-8") as handle:
        for index, raw in enumerate(csv.DictReader(handle)):
            if index < start_row:
                continue
            if len(rows) >= count:
                break
            row = {key: value for key, value in raw.items() if key and key != "Unnamed: 0"}
            for key, cast in NUM_FIELDS.items():
                if row.get(key) not in (None, ""):
                    row[key] = cast(float(row[key])) if cast is int else cast(row[key])
            rows.append(row)
    return rows


async def connect(db_url: str = DEFAULT_DB) -> asyncpg.Connection:
    return await asyncpg.connect(db_url, statement_cache_size=0)


async def clock_offset(conn: asyncpg.Connection) -> float:
    """Database clock minus host clock, in seconds (Docker's VM clock can drift)."""
    samples = []
    for _ in range(5):
        before = time.time()
        db_now = float(await conn.fetchval("SELECT extract(epoch FROM clock_timestamp())"))
        after = time.time()
        samples.append((after - before, db_now - (before + after) / 2))
    return min(samples)[1]                       # the fastest round trip is the most precise


async def wait_for_results(conn: asyncpg.Connection, txn_ids: list[str], timeout_s: float = 600,
                           poll_s: float = 2.0) -> int:
    deadline = time.monotonic() + timeout_s
    done = 0
    while time.monotonic() < deadline:
        done = await conn.fetchval("SELECT count(*) FROM scoring_results WHERE txn_id = ANY($1::text[])", txn_ids)
        if done >= len(txn_ids):
            break
        await asyncio.sleep(poll_s)
    return int(done)


def percentiles(values: Iterable[float]) -> dict[str, float | None]:
    data = np.asarray([value for value in values if value is not None], dtype=float)
    if not len(data):
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None}
    return {"n": int(len(data)), "p50": round(float(np.percentile(data, 50)), 1),
            "p95": round(float(np.percentile(data, 95)), 1), "p99": round(float(np.percentile(data, 99)), 1),
            "max": round(float(data.max()), 1)}


async def cleanup(conn: asyncpg.Connection, data_version: str, redis_url: str = DEFAULT_REDIS) -> dict[str, int]:
    """Delete every row a measurement created, plus history it preloaded outside the web replay's range."""
    async with conn.transaction():
        ids = [row["txn_id"] for row in await conn.fetch(
            "SELECT txn_id FROM transactions WHERE data_version = $1", data_version)]
        cases = [row["case_id"] for row in await conn.fetch(
            "SELECT case_id FROM cases WHERE txn_id = ANY($1::text[])", ids)]
        await conn.execute("DELETE FROM case_actions WHERE case_id = ANY($1::bigint[])", cases)
        await conn.execute("DELETE FROM case_briefs WHERE case_id = ANY($1::bigint[])", cases)
        await conn.execute("DELETE FROM cases WHERE case_id = ANY($1::bigint[])", cases)
        for table in ("unscored_queue", "scoring_results", "ground_truth_labels", "transactions"):
            await conn.execute(f"DELETE FROM {table} WHERE txn_id = ANY($1::text[])", ids)
        history = await conn.execute(
            """DELETE FROM transactions t WHERE t.trace_id = $1 AND t.txn_time >= $2
               AND NOT EXISTS (SELECT 1 FROM scoring_results s WHERE s.txn_id = t.txn_id)""",
            HISTORY_TRACE_ID, WEB_REPLAY_START)
    try:
        from redis.asyncio import Redis
        redis = Redis.from_url(redis_url, decode_responses=True)
        for start in range(0, len(ids), 1000):
            chunk = ids[start:start + 1000]
            if chunk:
                await redis.delete(*(f"idem:txn:{txn_id}" for txn_id in chunk))
        await redis.aclose()
    except Exception:
        pass                                     # keys expire after an hour anyway
    return {"transactions": len(ids), "cases": len(cases), "history_rows": int(history.split()[-1])}
