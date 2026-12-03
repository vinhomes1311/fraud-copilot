"""Nạp sẵn lịch sử thẻ trước khi replay.

Lúc train, feature của một giao dịch được tính trên toàn bộ lịch sử thẻ đó
(test còn nhìn thấy lịch sử từ fraudTrain). Lúc chạy, scoring-worker chỉ thấy
những gì đã có trong bảng ``transactions``. Replay vào DB rỗng thì mọi thẻ trông
như thẻ mới (trans_count_7d = 0, time_since_last = -1) và tỉ lệ review tăng vọt.

Module này ghi vào ``transactions`` các giao dịch trước thời điểm replay bắt đầu:
* mọi giao dịch trong ``days`` ngày cuối (đủ cho các cửa sổ 1h/24h/7d);
* với mỗi thẻ, tối đa 2 giao dịch gần nhất trước cửa sổ đó, đủ để thẻ có 2 giao dịch
  liền trước (cho time_since_last_trans_sec và các feature prev_*).

Các dòng này chỉ là lịch sử: không chấm điểm, không tạo case, không vào hàng đợi.
Chúng mang ``trace_id = history-preload`` và ``data_version = history:<file>``.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from fraud_common.config import get_settings
from fraud_common.data_version import file_data_version
from scoring_worker.pipeline.pii import mask_pii

HISTORY_TRACE_ID = "history-preload"
DEFAULT_DAYS = 7.0
PREVIOUS_NEEDED = 2            # prev_amt, time_since_prev2_sec need the last two transactions
TIME_FIELD = "trans_date_trans_time"
NUM_FIELDS = {"amt": float, "lat": float, "long": float, "merch_lat": float, "merch_long": float,
              "city_pop": int, "unix_time": int}

INSERT_SQL = """INSERT INTO transactions
    (txn_id, account_hash_id, payload_masked, txn_time, trace_id, data_version)
    VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (txn_id) DO NOTHING"""


@dataclass
class HistoryRow:
    row: dict
    txn_time: datetime
    source: str


def parse_row(raw: dict) -> dict:
    """Bỏ cột index của pandas và ép kiểu số, giống simulator.replay."""
    row = dict(raw)
    row.pop("", None)
    row.pop("Unnamed: 0", None)
    for key, cast in NUM_FIELDS.items():
        if row.get(key) not in (None, ""):
            row[key] = cast(float(row[key])) if cast is int else cast(row[key])
    return row


def parse_time(value: str) -> datetime:
    ts = datetime.fromisoformat(str(value).strip())
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def select_history(paths: Iterable[str | Path], start: datetime, days: float = DEFAULT_DAYS,
                   exclude: set[str] | None = None) -> list[HistoryRow]:
    """Các dòng trong ``[start - days, start)`` cộng, cho mỗi thẻ có dưới 2 dòng trong
    cửa sổ, các dòng gần nhất trước đó để thẻ có đủ 2 giao dịch liền trước."""
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    window_start = start - timedelta(days=days)
    exclude = exclude or set()
    in_window: list[HistoryRow] = []
    last_before: dict[str, list[HistoryRow]] = {}   # newest two per card
    for path in paths:
        source = f"history:{file_data_version(path)}"
        with open(path, newline="", encoding="utf-8") as handle:
            for raw in csv.DictReader(handle):
                txn_time = parse_time(raw[TIME_FIELD])
                if txn_time >= start or raw.get("trans_num") in exclude:
                    continue
                item = HistoryRow(raw, txn_time, source)
                if txn_time >= window_start:
                    in_window.append(item)
                else:
                    kept = last_before.setdefault(raw["cc_num"], [])
                    kept.append(item)
                    kept.sort(key=lambda row: row.txn_time, reverse=True)
                    del kept[PREVIOUS_NEEDED:]
    in_window_count: dict[str, int] = {}
    for item in in_window:
        in_window_count[item.row["cc_num"]] = in_window_count.get(item.row["cc_num"], 0) + 1
    # Một thẻ cần 2 giao dịch liền trước; phần thiếu lấy từ trước cửa sổ.
    older = [row for card, kept in last_before.items()
             for row in kept[:max(0, PREVIOUS_NEEDED - in_window_count.get(card, 0))]]
    rows = older + in_window
    rows.sort(key=lambda item: item.txn_time)
    return rows


def to_record(item: HistoryRow) -> tuple:
    row = parse_row(item.row)
    row.pop("is_fraud", None)                      # nhãn không bao giờ vào DB
    safe = mask_pii(row)
    return (row["trans_num"], safe.get("account_hash_id"), safe, item.txn_time,
            HISTORY_TRACE_ID, item.source)


async def write_history(db, rows: list[HistoryRow], batch_size: int = 2000) -> int:
    for offset in range(0, len(rows), batch_size):
        records = [to_record(item) for item in rows[offset:offset + batch_size]]
        async with db.write_tx() as conn:
            await conn.executemany(INSERT_SQL, records)
    return len(rows)


async def preload_history(paths: list[str], start: datetime, days: float = DEFAULT_DAYS,
                          exclude: set[str] | None = None, db_url: str | None = None) -> int:
    """Đọc CSV, chọn lịch sử trước ``start`` và ghi vào DB. Trả về số dòng đã gửi."""
    from fraud_common.db import Database

    rows = await asyncio.to_thread(select_history, paths, start, days, exclude)
    url = db_url or get_settings().db_write_url
    db = Database(url, url)
    await db.connect(retries=3)
    try:
        return await write_history(db, rows)
    finally:
        await db.close()


def first_replay_time(csv_path: str) -> datetime:
    with open(csv_path, newline="", encoding="utf-8") as handle:
        return min(parse_time(raw[TIME_FIELD]) for raw in csv.DictReader(handle))


def main() -> None:
    ap = argparse.ArgumentParser(description="Nạp lịch sử thẻ vào DB trước khi replay")
    ap.add_argument("--history-csv", action="append", required=True,
                    help="CSV chứa lịch sử (lặp lại được, vd fraudTrain.csv và fraudTest.csv)")
    ap.add_argument("--before", help="thời điểm replay bắt đầu, vd '2020-06-21 12:14:25'")
    ap.add_argument("--replay-csv", help="hoặc lấy thời điểm đầu tiên trong CSV sẽ replay")
    ap.add_argument("--days", type=float, default=DEFAULT_DAYS)
    ap.add_argument("--db-url", default=None, help="mặc định DB_WRITE_URL")
    args = ap.parse_args()
    if not args.before and not args.replay_csv:
        ap.error("cần --before hoặc --replay-csv")
    start = parse_time(args.before) if args.before else first_replay_time(args.replay_csv)
    n = asyncio.run(preload_history(args.history_csv, start, args.days, db_url=args.db_url))
    print(f"Đã nạp {n} giao dịch lịch sử trước {start.isoformat()}")


if __name__ == "__main__":
    main()
