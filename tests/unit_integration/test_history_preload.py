"""Card history before a replay, and the unbounded time-since-last feature.

Training computes history features over each card's full past (fraudTest rows
see fraudTrain). Serving only sees the ``transactions`` table, so a replay into
an empty DB makes every card look new unless that history is preloaded.
"""
from __future__ import annotations

from argparse import Namespace
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx
import pytest

from fraud_common.schemas import TransactionValidated
from scoring_worker.pipeline.features import compute_features
from scoring_worker.pipeline.pii import hash_account
from simulator import history, replay

START = datetime(2020, 6, 21, 12, 0, tzinfo=timezone.utc)
HEADER = "trans_num,trans_date_trans_time,cc_num,merchant,category,amt,is_fraud\n"


def _csv(tmp_path, name, rows):
    path = tmp_path / name
    lines = [f"{num},{(START + offset).strftime('%Y-%m-%d %H:%M:%S')},{card},m,grocery_pos,{amt},{label}\n"
             for num, offset, card, amt, label in rows]
    path.write_text(HEADER + "".join(lines), encoding="utf-8")
    return path


def test_selects_the_window_plus_the_two_previous_transactions_of_each_card(tmp_path):
    days = timedelta(days=1)
    train = _csv(tmp_path, "train.csv", [
        ("a-old", -40 * days, "111", 5, 0),
        ("a-older-but-later", -30 * days, "111", 6, 0),   # A's last before the window
        ("b-old", -20 * days, "222", 7, 0),               # B only has old history
        ("c-old", -10 * days, "333", 8, 0),               # C also has a window row
    ])
    test = _csv(tmp_path, "test.csv", [
        ("c-window", -2 * days, "333", 9, 1),
        ("a-window", -timedelta(hours=1), "111", 10, 0),
        ("replayed", -timedelta(minutes=5), "111", 11, 0),  # part of the replay itself
        ("at-start", timedelta(0), "111", 12, 0),           # not strictly before start
        ("future", days, "222", 13, 0),
    ])
    rows = history.select_history([train, test], START, days=7, exclude={"replayed"})
    ids = [item.row["trans_num"] for item in rows]
    # Each card needs its two previous transactions: A and C have one in the window, so each
    # gets its newest older row (A's newest is "a-older-but-later", not "a-old"); B has only one.
    assert ids == ["a-older-but-later", "b-old", "c-old", "c-window", "a-window"]
    assert all(item.txn_time < START for item in rows)
    assert rows[0].source.startswith("history:train.csv@sha256:")


def test_history_record_is_masked_and_hashed_like_the_worker(tmp_path):
    path = _csv(tmp_path, "train.csv", [("t1", -timedelta(hours=2), "4111111111111111", 42.5, 1)])
    (item,) = history.select_history([path], START)
    txn_id, account, payload, txn_time, trace_id, version = history.to_record(item)
    assert txn_id == "t1"
    assert account == hash_account("4111111111111111")    # same key the worker queries
    assert payload["amt"] == 42.5 and "is_fraud" not in payload and "cc_num" not in payload
    assert payload["masked_cc_num"].endswith("1111")
    assert txn_time == START - timedelta(hours=2)
    assert trace_id == history.HISTORY_TRACE_ID
    assert version.startswith("history:")


@pytest.mark.asyncio
async def test_history_is_written_in_batches_without_scoring(tmp_path):
    path = _csv(tmp_path, "train.csv", [(f"t{i}", -timedelta(minutes=i + 1), "111", 1, 0) for i in range(5)])
    rows = history.select_history([path], START)
    conn = AsyncMock()

    @asynccontextmanager
    async def write_tx():
        yield conn

    db = Namespace(write_tx=write_tx)
    assert await history.write_history(db, rows, batch_size=2) == 5
    assert conn.executemany.await_count == 3
    for call in conn.executemany.await_args_list:
        assert call.args[0] == history.INSERT_SQL
        assert "ON CONFLICT (txn_id) DO NOTHING" in call.args[0]
    assert sum(len(call.args[1]) for call in conn.executemany.await_args_list) == 5


@pytest.mark.asyncio
async def test_replay_preloads_history_before_the_first_transaction(tmp_path, monkeypatch):
    calls, seen = [], []

    async def fake_preload(paths, start, days, exclude=None, db_url=None):
        calls.append((paths, start, days, exclude, len(seen)))
        return 3

    def handler(request):
        seen.append(request)
        return httpx.Response(202, json={})

    monkeypatch.setattr(replay, "preload_history", fake_preload)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(replay.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    path = _csv(tmp_path, "replay.csv", [("r2", timedelta(minutes=5), "111", 1, 0),
                                          ("r1", timedelta(0), "111", 2, 0)])
    await replay.run(Namespace(url="http://gateway", csv=str(path), tps=1000, limit=0, fault_rate=0.0,
                               concurrency=1, labels=str(tmp_path / "labels.csv"),
                               history_csv=["train.csv"], history_days=7.0))
    assert calls == [(["train.csv"], START, 7.0, {"r1", "r2"}, 0)]  # before any POST
    assert len(seen) == 2


@pytest.mark.asyncio
async def test_time_since_last_is_not_capped_at_seven_days():
    db = AsyncMock()
    db.rfetchrow.return_value = {
        "n_1h": 0, "n_24h": 0, "n_7d": 0, "sum_amt_24h": 0, "avg_amt_7d": 0, "std_amt_7d": 0,
        "max_amt_7d": 0,
    }
    db.rfetch.return_value = [{"txn_time": START - timedelta(days=30), "amt": 5.0,
                               "merch_lat": 10.0, "merch_long": 20.0}]
    tx = TransactionValidated(trans_num="t", cc_num="4111111111111111", amt=10, trans_date_trans_time=START,
                              merchant="m", category="grocery_pos", lat=10, long=20,
                              merch_lat=10, merch_long=20)
    features = await compute_features(db, tx, "acct")
    assert features["trans_count_7d"] == 0
    assert features["time_since_last_trans_sec"] == 30 * 24 * 3600
    previous_sql = db.rfetch.await_args.args[0]
    assert "interval" not in previous_sql and "LIMIT 2" in previous_sql  # the 7-day window only applies to the aggregates
    assert features["prev_amt"] == 5.0
