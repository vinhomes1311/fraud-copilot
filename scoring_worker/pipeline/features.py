"""Bước 3 - Temporal feature engineering. Chỉ dùng lịch sử với t_history < t_current (chống leakage)."""
from __future__ import annotations

import math
from typing import Any

from fraud_common.db import Database
from fraud_common.schemas import TransactionValidated


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


async def compute_features(db: Database, tx: TransactionValidated, account_hash_id: str) -> dict[str, Any]:
    timestamp = tx.trans_date_trans_time
    if timestamp.tzinfo is None:
        from datetime import timezone
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    # Đọc từ Replica qua PgBouncer-read. Điều kiện txn_time < thời điểm hiện tại là bắt buộc.
    hist = await db.rfetchrow(
        """SELECT
               count(*) FILTER (WHERE txn_time >= $2::timestamptz - interval '1 hour') AS n_1h,
               count(*) FILTER (WHERE txn_time >= $2::timestamptz - interval '24 hours') AS n_24h,
               count(*) AS n_7d,
               COALESCE(sum((payload_masked->>'amt')::float)
                        FILTER (WHERE txn_time >= $2::timestamptz - interval '24 hours'), 0) AS sum_amt_24h,
               COALESCE(avg((payload_masked->>'amt')::float), 0) AS avg_amt_7d,
               COALESCE(stddev_samp((payload_masked->>'amt')::float), 0) AS std_amt_7d,
               COALESCE(max((payload_masked->>'amt')::float), 0) AS max_amt_7d
           FROM transactions
           WHERE account_hash_id = $1 AND txn_time < $2::timestamptz
             AND txn_time >= $2::timestamptz - interval '7 days'""",
        account_hash_id, timestamp)
    # Hai giao dịch gần nhất của thẻ, không giới hạn 7 ngày (lúc train dùng shift/diff
    # trên toàn bộ lịch sử thẻ). Dùng index (account_hash_id, txn_time).
    previous = await db.rfetch(
        """SELECT txn_time, (payload_masked->>'amt')::float AS amt,
                  (payload_masked->>'merch_lat')::float AS merch_lat,
                  (payload_masked->>'merch_long')::float AS merch_long
           FROM transactions
           WHERE account_hash_id = $1 AND txn_time < $2::timestamptz
           ORDER BY txn_time DESC LIMIT 2""",
        account_hash_id, timestamp)
    n_1h = float(hist["n_1h"] or 0)
    n_24h = float(hist["n_24h"] or 0)
    n_7d = float(hist["n_7d"] or 0)
    sum_amt_24h = float(hist["sum_amt_24h"] or 0)
    avg_amt_7d = float(hist["avg_amt_7d"] or 0)
    std_amt_7d = float(hist["std_amt_7d"] or 0)
    max_amt_7d = float(hist["max_amt_7d"] or 0)
    distance = haversine_km(tx.lat, tx.long, tx.merch_lat, tx.merch_long)
    dob = tx.dob
    if dob is not None and dob.tzinfo is None:
        from datetime import timezone
        dob = dob.replace(tzinfo=timezone.utc)
    customer_age = (
        (timestamp - dob).total_seconds() / (365.25 * 24 * 3600)
        if dob is not None else None
    )
    if customer_age is not None:
        customer_age = round(customer_age, 1)
    last = _with_utc(previous[0]["txn_time"]) if previous else None
    time_since_last = (timestamp - last).total_seconds() if last is not None else -1.0
    prev = _previous_transaction_features(tx, previous, timestamp, time_since_last)
    return {
        "merchant": tx.merchant,
        "category": tx.category,
        "amt": tx.amt,
        "city_pop": tx.city_pop,
        "customer_age": customer_age,
        "customer_merchant_distance_km": distance,
        "time_since_last_trans_sec": time_since_last,
        "trans_count_1h": n_1h,
        "trans_count_24h": n_24h,
        "trans_count_7d": n_7d,
        "sum_amt_24h": sum_amt_24h,
        "avg_amt_7d": avg_amt_7d,
        "std_amt_7d": std_amt_7d,
        "max_amt_7d": max_amt_7d,
        "amt_to_avg_7d_ratio": tx.amt / (avg_amt_7d + 1.0),
        "amt_to_max_7d_ratio": tx.amt / (max_amt_7d + 1.0),
        "transaction_hour": float(timestamp.hour),
        "transaction_dayofweek": float(timestamp.weekday()),
        "is_weekend": float(timestamp.weekday() in (5, 6)),
        **prev,
    }


def _with_utc(value):
    if value is not None and value.tzinfo is None:
        from datetime import timezone
        return value.replace(tzinfo=timezone.utc)
    return value


def _previous_transaction_features(tx: TransactionValidated, previous, timestamp,
                                   time_since_last: float) -> dict[str, float]:
    """Same definitions as ml_pipeline.preprocessing.compute_historical_features (-1 = none)."""
    features = {"prev_amt": -1.0, "amt_to_prev_ratio": -1.0, "time_since_prev2_sec": -1.0,
                "prev_merchant_distance_km": -1.0, "speed_from_prev_kmh": -1.0}
    if not previous:
        return features
    last = previous[0]
    if last["amt"] is not None:
        features["prev_amt"] = float(last["amt"])
        features["amt_to_prev_ratio"] = tx.amt / (float(last["amt"]) + 1.0)
    if len(previous) > 1:
        features["time_since_prev2_sec"] = (timestamp - _with_utc(previous[1]["txn_time"])).total_seconds()
    if last["merch_lat"] is not None and last["merch_long"] is not None:
        distance = haversine_km(tx.merch_lat, tx.merch_long, float(last["merch_lat"]), float(last["merch_long"]))
        features["prev_merchant_distance_km"] = distance
        if time_since_last > 0:
            features["speed_from_prev_kmh"] = distance / max(time_since_last / 3600.0, 1 / 60)
    return features
