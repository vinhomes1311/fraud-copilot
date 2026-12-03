"""Build the production features plus candidate features, memory-light, and cache them.

All candidate features use only transactions strictly before the current one and
bounded windows (30 days or the last few transactions), so they can be computed
online from the database once 30 days of history are preloaded.
"""
import gc
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
sys.path.insert(0, str(ROOT))
from ml_pipeline.preprocessing import compute_historical_features  # noqa: E402

t0 = time.time()
COLS = ["trans_date_trans_time", "cc_num", "merchant", "category", "amt", "city_pop", "dob",
        "lat", "long", "merch_lat", "merch_long", "is_fraud"]
DTYPES = {"cc_num": "int64", "merchant": "str", "category": "str", "amt": "float64", "city_pop": "int32",
          "lat": "float64", "long": "float64", "merch_lat": "float64", "merch_long": "float64", "is_fraud": "int8"}
parts = []
for tag, name in ((0, "fraudTrain.csv"), (1, "fraudTest.csv")):
    frame = pd.read_csv(ROOT / "data" / name, usecols=COLS, dtype=DTYPES)
    frame["source"] = np.int8(tag)
    parts.append(frame)
df = pd.concat(parts, ignore_index=True)
del parts
gc.collect()
df["merchant"] = df["merchant"].astype("category")
df["category"] = df["category"].astype("category")
df["_sort_time"] = pd.to_datetime(df["trans_date_trans_time"])
df = df.drop(columns="trans_date_trans_time")
df["rid"] = np.arange(len(df), dtype=np.int64)
print(f"read {len(df):,} rows in {time.time()-t0:.0f}s", flush=True)

# ------------------------------------------------------------- production features
ts = df["_sort_time"]
df["transaction_hour"] = ts.dt.hour.astype("int8")
df["transaction_dayofweek"] = ts.dt.dayofweek.astype("int8")
df["transaction_month"] = ts.dt.month.astype("int8")
df["transaction_day"] = ts.dt.day.astype("int8")
df["is_weekend"] = ts.dt.dayofweek.isin([5, 6]).astype("int8")
dob = pd.to_datetime(df["dob"], errors="coerce")
df["customer_age"] = ((ts - dob).dt.days / 365.25).round(1).astype("float32")
df = df.drop(columns="dob")


def haversine(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, dtype="float64")) for v in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


df["customer_merchant_distance_km"] = haversine(df["lat"], df["long"], df["merch_lat"], df["merch_long"]).astype("float32")

hist = compute_historical_features(df[["rid", "cc_num", "_sort_time", "amt"]])
hist = hist.set_index("rid").drop(columns=["cc_num", "_sort_time", "amt"])
df = df.join(hist, on="rid")
del hist
gc.collect()
print(f"production features in {time.time()-t0:.0f}s", flush=True)

# ------------------------------------------------------------- candidate features
df = df.sort_values(["cc_num", "_sort_time", "rid"], kind="mergesort").reset_index(drop=True)
card = df.groupby("cc_num", sort=False)
secs = df["_sort_time"].astype("int64") // 10**9

# previous transactions of the card (bounded: last two)
df["prev_amt"] = card["amt"].shift(1).astype("float32")
df["amt_to_prev_ratio"] = (df["amt"] / (df["prev_amt"] + 1.0)).astype("float32")
df["time_since_prev2_sec"] = (secs - card["_sort_time"].shift(2).astype("int64").where(
    card["_sort_time"].shift(2).notna()) // 10**9).astype("float32")
prev_lat, prev_lon = card["merch_lat"].shift(1), card["merch_long"].shift(1)
df["prev_merchant_distance_km"] = haversine(df["merch_lat"], df["merch_long"], prev_lat, prev_lon).astype("float32")
hours = df["time_since_last_trans_sec"].where(df["time_since_last_trans_sec"] > 0) / 3600.0
df["speed_from_prev_kmh"] = (df["prev_merchant_distance_km"] / hours.clip(lower=1 / 60)).astype("float32")
df["z_amt_7d"] = ((df["amt"] - df["avg_amt_7d"]) / (df["std_amt_7d"] + 1.0)).astype("float32")
print(f"previous-transaction features in {time.time()-t0:.0f}s", flush=True)

# 30-day card windows (closed='left': strictly before the transaction)
indexed = df[["cc_num", "_sort_time", "amt", "transaction_hour"]].copy()
indexed["night"] = indexed["transaction_hour"].isin([22, 23, 0, 1, 2, 3]).astype("float64")
indexed["hour"] = indexed["transaction_hour"].astype("float64")
indexed = indexed.set_index("_sort_time")
grp = indexed.groupby("cc_num", sort=False)
roll = grp["amt"].rolling("30D", closed="left")
df["trans_count_30d"] = roll.count().to_numpy().astype("float32")
df["avg_amt_30d"] = roll.mean().to_numpy().astype("float32")
df["hour_mean_30d"] = grp["hour"].rolling("30D", closed="left").mean().to_numpy().astype("float32")
df["night_share_30d"] = grp["night"].rolling("30D", closed="left").mean().to_numpy().astype("float32")
df["trans_count_30d"] = df["trans_count_30d"].fillna(0)
df["amt_to_avg_30d_ratio"] = (df["amt"] / (df["avg_amt_30d"].fillna(0) + 1.0)).astype("float32")
df["hour_dev_30d"] = (df["transaction_hour"] - df["hour_mean_30d"]).abs().astype("float32")
del indexed, grp, roll
gc.collect()
print(f"30-day card features in {time.time()-t0:.0f}s", flush=True)

# 30-day card x category windows
df = df.sort_values(["cc_num", "category", "_sort_time", "rid"], kind="mergesort").reset_index(drop=True)
cat_indexed = df[["cc_num", "category", "_sort_time", "amt"]].set_index("_sort_time")
cat_grp = cat_indexed.groupby(["cc_num", "category"], sort=False, observed=True)["amt"]
cat_roll = cat_grp.rolling("30D", closed="left")
df["cat_count_30d"] = cat_roll.count().to_numpy().astype("float32")
df["cat_avg_amt_30d"] = cat_roll.mean().to_numpy().astype("float32")
df["cat_count_30d"] = df["cat_count_30d"].fillna(0)
df["amt_to_cat_avg_30d_ratio"] = (df["amt"] / (df["cat_avg_amt_30d"].fillna(0) + 1.0)).astype("float32")
df["cat_share_30d"] = (df["cat_count_30d"] / df["trans_count_30d"].where(df["trans_count_30d"] > 0)).astype("float32")
cat_prev = df.groupby(["cc_num", "category"], sort=False, observed=True)["_sort_time"].shift(1)
gap = (df["_sort_time"] - cat_prev).dt.total_seconds()
df["cat_time_since_last_sec"] = gap.where(gap <= 30 * 86400).astype("float32")
del cat_indexed, cat_grp, cat_roll, cat_prev, gap
gc.collect()
print(f"30-day card x category features in {time.time()-t0:.0f}s", flush=True)

# ------------------------------------------------------------- tidy and save
df = df.sort_values("rid", kind="mergesort").reset_index(drop=True)
df = df.drop(columns=["lat", "long", "merch_lat", "merch_long", "cc_num"])
for column in df.columns:
    if df[column].dtype == "float64":
        df[column] = df[column].astype("float32")
df.to_pickle(OUT)
print(f"saved {df.shape} to {OUT} in {time.time()-t0:.0f}s; memory {df.memory_usage(deep=True).sum()/1e6:.0f} MB")
