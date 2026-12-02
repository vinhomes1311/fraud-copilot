"""Scoring latency and capacity against a running stack (requirement 4.2, System latency).

Sends ``--rows`` fraudTest transactions through the gateway at ``--tps`` and
records when each one was accepted. It then reports, per transaction:

* worker latency: validation -> features -> ML -> routing, measured inside the
  scoring worker (``scoring_results.latency_ms``, the dashboard's p95). It does
  not include time waiting in the queue;
* end-to-end latency: from the API accepting the transaction to the scoring
  result being committed, including the queue wait;
* throughput while transactions were being processed, and brief latency (case
  created -> brief READY) for the configured LLM provider, measured separately.

    python -m benchmarks.scoring_load --start-row 400000 --rows 2000 --tps 20

Card history before the first row is preloaded (simulator.history) and every
row the run created is deleted afterwards unless ``--keep`` is given.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx

from simulator.history import TIME_FIELD, parse_time, preload_history

from .live_system import API_KEY, DEFAULT_DB, clock_offset, cleanup, connect, percentiles, read_rows, wait_for_results


async def send_all(url: str, rows: list[dict[str, Any]], tps: float, data_version: str,
                   concurrency: int = 100) -> dict[str, float]:
    accepted: dict[str, float] = {}
    statuses: dict[int, int] = {}
    semaphore = asyncio.Semaphore(concurrency)
    headers = {"X-API-Key": API_KEY, "X-Data-Version": data_version}
    async with httpx.AsyncClient(base_url=url, headers=headers, timeout=10.0) as client:
        async def send(row):
            async with semaphore:
                response = await client.post("/api/v1/transactions", json=row)
                statuses[response.status_code] = statuses.get(response.status_code, 0) + 1
                if response.status_code == 202:
                    accepted[response.json()["txn_id"]] = time.time()

        tasks, next_at = [], time.perf_counter()
        for row in rows:
            payload = {key: value for key, value in row.items() if key != "is_fraud"}
            tasks.append(asyncio.create_task(send(payload)))
            next_at += 1.0 / tps
            delay = next_at - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
        await asyncio.gather(*tasks)
    if statuses.get(202, 0) != len(rows):
        print(f"HTTP statuses: {statuses}")
    return accepted


async def measure(args: argparse.Namespace) -> dict[str, Any]:
    rows = read_rows(args.csv, args.start_row, args.rows)
    conn = await connect(args.db_url)
    try:
        if args.history:
            start = parse_time(rows[0][TIME_FIELD])
            loaded = await preload_history(args.history, start, exclude={row["trans_num"] for row in rows},
                                           db_url=args.db_url)
            print(f"preloaded {loaded} history rows before {start.isoformat()}")
        offset = await clock_offset(conn)
        started = time.time()
        accepted = await send_all(args.url, rows, args.tps, args.data_version)
        send_seconds = time.time() - started
        done = await wait_for_results(conn, list(accepted), timeout_s=args.timeout)
        results = await conn.fetch(
            """SELECT s.txn_id, s.status, s.risk_level, s.latency_ms,
                      extract(epoch FROM s.scored_at) AS scored_epoch, c.created_at AS case_created,
                      b.status AS brief_status, b.updated_at AS brief_updated
               FROM scoring_results s
               LEFT JOIN cases c ON c.txn_id = s.txn_id
               LEFT JOIN case_briefs b ON b.case_id = c.case_id
               WHERE s.txn_id = ANY($1::text[])""", list(accepted))
        # Give briefs of the last cases a moment, then re-read their status.
        await asyncio.sleep(args.brief_wait)
        briefs = await conn.fetch(
            """SELECT b.status, extract(epoch FROM b.updated_at - c.created_at) AS seconds
               FROM cases c JOIN case_briefs b ON b.case_id = c.case_id
               WHERE c.txn_id = ANY($1::text[])""", list(accepted))
        provider = args.llm_provider
        scored = [row for row in results if row["status"] == "SCORED"]
        end_to_end = [(float(row["scored_epoch"]) - offset - accepted[row["txn_id"]]) * 1000 for row in results]
        times = sorted(float(row["scored_epoch"]) for row in results)
        report = {
            "rows": len(rows), "target_tps": args.tps, "accepted": len(accepted), "finished": done,
            "send_rate_tps": round(len(accepted) / send_seconds, 1),
            "processing_rate_tps": round(len(times) / max(times[-1] - times[0], 1e-9), 1) if len(times) > 1 else None,
            "drain_seconds_after_last_send": round(times[-1] - offset - (started + send_seconds), 1) if times else None,
            "worker_latency_ms": percentiles(row["latency_ms"] for row in scored),
            "end_to_end_latency_ms": percentiles(end_to_end),
            "routing": {level: sum(row["risk_level"] == level for row in scored) for level in ("LOW", "MEDIUM", "HIGH")},
            "unscored": len(results) - len(scored),
            "briefs": {
                "provider": provider,
                "cases": len(briefs),
                "by_status": {status: sum(row["status"] == status for row in briefs)
                              for status in sorted({row["status"] for row in briefs})},
                "case_to_ready_seconds": percentiles(
                    float(row["seconds"]) for row in briefs if row["status"] == "READY"),
            },
            "clock_offset_s": round(offset, 3),
        }
    finally:
        if not args.keep:
            removed = await cleanup(conn, args.data_version)
            print(f"cleaned up: {removed}")
        await conn.close()
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--csv", default="data/fraudTest.csv")
    ap.add_argument("--start-row", type=int, default=400000)
    ap.add_argument("--rows", type=int, default=2000)
    ap.add_argument("--tps", type=float, default=20)
    ap.add_argument("--history", action="append", default=None,
                    help="CSV files to preload card history from (repeatable)")
    ap.add_argument("--data-version", default="bench-latency")
    ap.add_argument("--db-url", default=DEFAULT_DB)
    ap.add_argument("--llm-provider", default="stub", help="label only: the provider the stack runs")
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--brief-wait", type=float, default=15)
    ap.add_argument("--keep", action="store_true", help="keep the created rows")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    report = asyncio.run(measure(args))
    text = json.dumps(report, indent=2)
    print(text)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
