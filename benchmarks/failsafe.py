"""Fail-safe check against a running stack (requirement 4.2, Data quality & fail-safe; FR-07).

Sends seriously invalid transactions through the gateway (a required field
missing, a wrong type, a value out of range, an empty string) and, optionally,
valid transactions while the ML service is made to fail or to exceed its
timeout. Every one of them must end as MANUAL_FALLBACK_UNSCORED and appear in
the manual-review queue; none may be routed LOW. Valid controls and a payload
that leaks ``is_fraud`` must be scored normally (the label is dropped at the API).

    python -m benchmarks.failsafe --copies 10            # input faults only
    python -m benchmarks.failsafe --copies 10 --ml-faults

``--ml-faults`` injects failures for every scoring job in the stack, so run it
while no other traffic is being replayed. Rows created here are deleted afterwards.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Callable

import httpx

from simulator.replay import clear_ml_faults, set_ml_faults

from .live_system import API_KEY, DEFAULT_DB, cleanup, connect, read_rows, wait_for_results

REQUIRED = ["trans_num", "trans_date_trans_time", "cc_num", "merchant", "category",
            "amt", "lat", "long", "merch_lat", "merch_long"]


def _drop(field: str) -> Callable[[dict], dict]:
    return lambda row: {key: value for key, value in row.items() if key != field}


def _set(field: str, value: Any) -> Callable[[dict], dict]:
    return lambda row: {**row, field: value}


INPUT_FAULTS: list[tuple[str, str, Callable[[dict], dict]]] = (
    [(f"missing {field}", "missing field", _drop(field)) for field in REQUIRED]
    + [
        ("amt is text", "wrong type", _set("amt", "abc")),
        ("time is not a date", "wrong type", _set("trans_date_trans_time", "not-a-date")),
        ("lat is text", "wrong type", _set("lat", "north")),
        ("cc_num too short", "out of range", _set("cc_num", "1234")),
        ("amt negative", "out of range", _set("amt", -50.0)),
        ("amt zero", "out of range", _set("amt", 0)),
        ("amt above 1,000,000", "out of range", _set("amt", 5_000_000)),
        ("lat 999", "out of range", _set("lat", 999)),
        ("long -500", "out of range", _set("long", -500)),
        ("merch_lat 95", "out of range", _set("merch_lat", 95)),
        ("merchant empty", "empty value", _set("merchant", "")),
        ("category blank", "empty value", _set("category", "   ")),
    ]
)
CONTROLS: list[tuple[str, str, Callable[[dict], dict]]] = [
    ("valid control", "control", lambda row: row),
    ("valid + is_fraud leaked", "label leak", _set("is_fraud", 1)),
]


async def send(client: httpx.AsyncClient, payload: dict) -> tuple[int, str | None]:
    response = await client.post("/api/v1/transactions", json=payload)
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
    return response.status_code, body.get("txn_id")


async def run_cases(client, cases, rows, copies, sent: dict[str, dict[str, Any]]) -> None:
    rows_iter = iter(rows)
    for name, group, mutate in cases:
        for _ in range(copies):
            row = dict(next(rows_iter))
            row.pop("is_fraud", None)
            status, txn_id = await send(client, mutate(row))
            sent[f"{name}#{len(sent)}"] = {"case": name, "group": group, "http": status, "txn_id": txn_id}


async def measure(args: argparse.Namespace) -> dict[str, Any]:
    ml_cases = [("ML service fails every attempt", "ML failure", lambda row: row),
                ("ML slower than ML_JOB_TIMEOUT_S", "ML timeout", lambda row: row)]
    needed = (len(INPUT_FAULTS) + len(CONTROLS) + (len(ml_cases) if args.ml_faults else 0)) * args.copies
    rows = read_rows(args.csv, args.start_row, needed)
    sent: dict[str, dict[str, Any]] = {}
    headers = {"X-API-Key": API_KEY, "X-Data-Version": args.data_version}
    conn = await connect(args.db_url)
    try:
        async with httpx.AsyncClient(base_url=args.url, headers=headers, timeout=10.0) as client:
            await run_cases(client, INPUT_FAULTS + CONTROLS, rows, args.copies, sent)
            if args.ml_faults:
                remaining = rows[(len(INPUT_FAULTS) + len(CONTROLS)) * args.copies:]
                try:
                    await set_ml_faults(client, 1.0, 0)
                    await asyncio.sleep(3)                        # workers cache the config ~2 s
                    await run_cases(client, ml_cases[:1], remaining, args.copies, sent)
                    await wait_for_results(conn, [s["txn_id"] for s in sent.values()
                                                  if s["group"] == "ML failure"], timeout_s=args.timeout)
                    await set_ml_faults(client, 0.0, args.timeout_latency_ms)
                    await asyncio.sleep(3)
                    await run_cases(client, ml_cases[1:], remaining[args.copies:], args.copies, sent)
                    await wait_for_results(conn, [s["txn_id"] for s in sent.values()
                                                  if s["group"] == "ML timeout"], timeout_s=args.timeout)
                finally:
                    await clear_ml_faults(client)
        txn_ids = [s["txn_id"] for s in sent.values() if s["txn_id"]]
        await wait_for_results(conn, txn_ids, timeout_s=args.timeout)
        outcome = {row["txn_id"]: row for row in await conn.fetch(
            """SELECT s.txn_id, s.status, s.risk_level, s.validation_errors,
                      EXISTS (SELECT 1 FROM unscored_queue u WHERE u.txn_id = s.txn_id) AS in_manual_queue
               FROM scoring_results s WHERE s.txn_id = ANY($1::text[])""", txn_ids)}
    finally:
        if not args.keep:
            print(f"cleaned up: {await cleanup(conn, args.data_version)}")
        await conn.close()

    table: dict[str, dict[str, Any]] = {}
    for item in sent.values():
        entry = table.setdefault(item["case"], {"group": item["group"], "sent": 0, "accepted": 0, "unscored": 0,
                                                "in_manual_queue": 0, "scored_low": 0, "scored_review": 0,
                                                "no_result": 0, "error_fields": set()})
        entry["sent"] += 1
        entry["accepted"] += item["http"] == 202
        row = outcome.get(item["txn_id"])
        if row is None:
            entry["no_result"] += 1
            continue
        if row["status"] == "SCORED":
            entry["scored_low" if row["risk_level"] == "LOW" else "scored_review"] += 1
        else:
            entry["unscored"] += 1
            entry["in_manual_queue"] += bool(row["in_manual_queue"])
            errors = row["validation_errors"]
            errors = json.loads(errors) if isinstance(errors, str) else errors or []
            entry["error_fields"].update(str(error.get("field")) for error in errors)
    for entry in table.values():
        entry["error_fields"] = sorted(entry["error_fields"])
    faults = {name: entry for name, entry in table.items() if entry["group"] not in ("control", "label leak")}
    return {
        "copies_per_case": args.copies,
        "cases": table,
        "summary": {
            "fault_cases": len(faults),
            "faults_sent": sum(entry["sent"] for entry in faults.values()),
            "faults_unscored": sum(entry["unscored"] for entry in faults.values()),
            "faults_routed_low": sum(entry["scored_low"] for entry in faults.values()),
            "faults_scored_any_level": sum(entry["scored_low"] + entry["scored_review"] for entry in faults.values()),
            "faults_without_result": sum(entry["no_result"] for entry in faults.values()),
            "detected_rate": round(sum(entry["unscored"] for entry in faults.values())
                                   / max(sum(entry["sent"] for entry in faults.values()), 1), 4),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--csv", default="data/fraudTest.csv")
    ap.add_argument("--start-row", type=int, default=500000)
    ap.add_argument("--copies", type=int, default=10, help="transactions per fault case")
    ap.add_argument("--ml-faults", action="store_true", help="also inject ML failures and timeouts")
    ap.add_argument("--timeout-latency-ms", type=float, default=2500, help="above ML_JOB_TIMEOUT_S (2 s)")
    ap.add_argument("--data-version", default="bench-failsafe")
    ap.add_argument("--db-url", default=DEFAULT_DB)
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    report = asyncio.run(measure(args))
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
