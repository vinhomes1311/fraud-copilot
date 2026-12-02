"""Delayed ground-truth labels (2.2, ASM-03): stored apart from scoring, used only
to measure online detection quality."""
from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import ValidationError

from analyst_api.auth import User
from analyst_api.routes import demo, ingest, monitoring
from analyst_api.state import state
from fraud_common.metrics import LABEL_COVERAGE, LABELLED_FRAUDS, LABELS_RECEIVED, ONLINE_RECALL
from fraud_common.performance import evaluate_performance
from fraud_common.schemas import Role
from simulator import labels as label_sim
from simulator import replay

ROOT = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _row(risk, fraud, status="SCORED", lag_s=60):
    return {"status": status, "risk_level": risk if status == "SCORED" else None, "scored_at": T0,
            "is_fraud": fraud, "observed_at": None if fraud is None else T0 + timedelta(seconds=lag_s)}


# ------------------------------------------------------------------ the maths
def test_recall_precision_and_pending_labels():
    rows = ([_row("HIGH", True)] * 15 + [_row("MEDIUM", True)] * 3 + [_row("LOW", True)] * 2
            + [_row("MEDIUM", False)] * 4 + [_row("LOW", False)] * 76
            + [_row("LOW", None)] * 20                                   # label not arrived yet
            + [_row(None, True, status="MANUAL_FALLBACK_UNSCORED")])
    report = evaluate_performance(rows, target_recall=0.9, min_frauds=20)
    routing = report["routing"]
    assert (routing["frauds"], routing["true_positives"], routing["false_negatives"]) == (20, 18, 2)
    assert routing["false_positives"] == 4 and routing["true_negatives"] == 76
    assert routing["recall"] == 0.9 and routing["precision"] == pytest.approx(18 / 22, abs=1e-5)
    assert routing["high_recall"] == 0.75
    assert report["status"] == "ok"                     # 0.9 is not below a 0.9 target
    assert report["labels"] == {"evaluated": 101, "labelled": 101, "pending": 20,
                                "coverage": pytest.approx(101 / 121, abs=1e-5),
                                "lag_seconds": {"p50": 60.0, "p95": 60.0}}
    # The unscored fraud went to manual review: neither caught nor missed by the model.
    assert report["unscored"] == {"labelled": 1, "frauds": 1}


def test_status_needs_enough_labelled_frauds_before_judging_recall():
    few = [_row("LOW", True)] * 5 + [_row("LOW", False)] * 50
    assert evaluate_performance(few, 0.9, min_frauds=20)["status"] == "insufficient_labels"
    many = [_row("LOW", True)] * 5 + [_row("HIGH", True)] * 20
    assert evaluate_performance(many, 0.9, min_frauds=20)["status"] == "below_target"
    empty = evaluate_performance([], 0.9)
    assert empty["routing"]["recall"] is None and empty["labels"]["coverage"] is None


def test_table_totals_override_the_window_counts():
    rows = [_row("HIGH", True)] * 20 + [_row("LOW", False)] * 80
    labels = evaluate_performance(rows, 0.9, pending=300, labelled_total=700)["labels"]
    assert (labels["evaluated"], labels["labelled"], labels["pending"]) == (100, 700, 300)
    assert labels["coverage"] == 0.7


# ------------------------------------------------------------------ ingestion
def _fake_write_db():
    conn = AsyncMock()

    @asynccontextmanager
    async def write_tx():
        yield conn

    return MagicMock(write_tx=write_tx), conn


@pytest.mark.asyncio
async def test_labels_endpoint_upserts_into_the_separate_table_and_audits():
    db, conn = _fake_write_db()
    previous, state.db = state.db, db
    fraud_before = LABELS_RECEIVED.labels("fraud")._value.get()
    try:
        body = ingest.LabelBatch(labels=[{"txn_id": "t1", "is_fraud": True},
                                         {"txn_id": "t2", "is_fraud": False}])
        assert await ingest.ingest_labels(body, actor="simulator") == {"received": 2, "frauds": 1}
    finally:
        state.db = previous
    sql, records = conn.executemany.await_args.args
    assert "INSERT INTO ground_truth_labels" in sql and "ON CONFLICT (txn_id)" in sql
    assert records == [("t1", True, "simulator"), ("t2", False, "simulator")]
    audit = conn.execute.await_args.args
    assert "audit_log" in audit[0] and audit[2] == "labels.received" and audit[5] == {"count": 2, "frauds": 1}
    assert LABELS_RECEIVED.labels("fraud")._value.get() == fraud_before + 1


def test_label_batches_are_validated():
    with pytest.raises(ValidationError):
        ingest.LabelBatch(labels=[])
    with pytest.raises(ValidationError):
        ingest.LabelBatch(labels=[{"txn_id": "", "is_fraud": True}])
    with pytest.raises(ValidationError):
        ingest.LabelBatch(labels=[{"txn_id": "t", "is_fraud": True}] * (ingest.MAX_LABEL_BATCH + 1))


def test_scoring_llm_and_case_views_never_read_the_labels():
    """Labels must not leak into inference, the brief or what the analyst sees."""
    sources = [*ROOT.glob("scoring_worker/**/*.py"), *ROOT.glob("llm_worker/**/*.py"),
               *ROOT.glob("model_service/**/*.py"), ROOT / "analyst_api/routes/cases.py",
               ROOT / "analyst_api/events.py"]
    assert sources
    for path in sources:
        assert "ground_truth_labels" not in path.read_text(encoding="utf-8"), path


# ------------------------------------------------------------------ monitoring
@pytest.mark.asyncio
async def test_performance_endpoint_uses_labelled_rows_and_exports_gauges():
    # Labels often arrive oldest-first, so the report reads labelled rows, not the newest scores.
    rows = [_row("HIGH", True)] * 18 + [_row("LOW", True)] * 2 + [_row("LOW", False)] * 80
    db = MagicMock()
    db.rfetch = AsyncMock(return_value=rows)
    db.rfetchrow = AsyncMock(return_value={"scored": 200, "labelled": 100})
    previous, state.db = state.db, db
    try:
        report = await monitoring.get_performance(None, window=1000)
    finally:
        state.db = previous
    sql, window = db.rfetch.await_args.args
    assert "FROM ground_truth_labels g JOIN scoring_results" in sql and window == 1000
    assert report["window"] == {"requested_rows": 1000}
    assert report["routing"]["recall"] == 0.9
    assert (report["labels"]["labelled"], report["labels"]["pending"]) == (100, 100)
    assert ONLINE_RECALL._value.get() == 0.9
    assert LABELLED_FRAUDS._value.get() == 20
    assert LABEL_COVERAGE._value.get() == 0.5


# ------------------------------------------------------------------ simulator
class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.mark.asyncio
async def test_feeder_holds_each_label_until_its_delay_has_passed():
    posted = []

    def handler(request):
        posted.append(json.loads(request.content))
        return httpx.Response(202, json={})

    clock = FakeClock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://x") as client:
        feeder = label_sim.LabelFeeder(client, delay_s=30, clock=clock)
        feeder.add("t1", "1")
        clock.now += 10
        feeder.add("t2", "0")
        feeder.add("t3", "")                    # no label -> not sent
        await feeder.flush_due()
        assert posted == []                     # nothing is 30 s old yet
        clock.now += 20
        await feeder.flush_due()
        assert posted[0]["labels"] == [{"txn_id": "t1", "is_fraud": True}]
        clock.now += 10
        await feeder.flush_due()
        assert posted[1]["labels"] == [{"txn_id": "t2", "is_fraud": False}]
    assert (feeder.sent, feeder.failed, len(feeder.pending)) == (2, 0, 0)


@pytest.mark.asyncio
async def test_feeder_counts_failures_without_stopping_the_replay():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)),
                                 base_url="http://x") as client:
        feeder = label_sim.LabelFeeder(client, delay_s=0)
        feeder.add("t1", 1)
        await feeder.flush_due()
    assert (feeder.sent, feeder.failed) == (0, 1)


def test_parse_label_and_read_labels_file(tmp_path):
    assert [label_sim.parse_label(v) for v in ("1", "0", 1.0, "true", "", None, "x")] == \
        [True, False, True, True, None, None, None]
    path = tmp_path / "labels.csv"
    path.write_text("txn_id,is_fraud\na,1\nb,0\nc,\n", encoding="utf-8")
    assert label_sim.read_labels(str(path)) == [("a", True), ("b", False)]


@pytest.mark.asyncio
async def test_replay_sends_labels_only_after_the_transactions_and_never_in_them(tmp_path, monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(202, json={})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(replay.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    path = tmp_path / "replay.csv"
    path.write_text("trans_num,trans_date_trans_time,amt,is_fraud\n"
                    "r1,2020-06-21 12:00:00,10,0\nr2,2020-06-21 12:00:05,20,1\n", encoding="utf-8")
    await replay.run(Namespace(url="http://gateway", csv=str(path), tps=1000, limit=0, fault_rate=0.0,
                               concurrency=1, labels=str(tmp_path / "labels.csv"), label_delay_s=0.05))
    transactions = [body for route, body in seen if route == "/api/v1/transactions"]
    label_posts = [body for route, body in seen if route == label_sim.LABELS_PATH]
    assert len(transactions) == 2 and all("is_fraud" not in body for body in transactions)
    assert [item for post in label_posts for item in post["labels"]] == [
        {"txn_id": "r1", "is_fraud": False}, {"txn_id": "r2", "is_fraud": True}]
    first_label = next(i for i, (route, _) in enumerate(seen) if route == label_sim.LABELS_PATH)
    assert all(route == "/api/v1/transactions" for route, _ in seen[:first_label])


# ------------------------------------------------------------ web simulator button
ANALYST = User("analyst1", Role.ANALYST)


@pytest.fixture
def demo_dataset(tmp_path, monkeypatch):
    """The endpoint refuses to run without fraudTest.csv, which CI does not have."""
    path = tmp_path / "fraudTest.csv"
    path.write_text("trans_num,is_fraud\n", encoding="utf-8")
    monkeypatch.setattr(demo, "DATASET_PATH", path)
    return path


def _demo_candidates(n, fraud_every):
    rows = [{"txn_id": f"d{i:05d}", "txn_time": T0 + timedelta(minutes=i)} for i in range(n)]
    frauds = frozenset(row["txn_id"] for i, row in enumerate(rows) if i % fraud_every == fraud_every - 1)
    return rows, frauds


def _fake_candidate_db(rows):
    """Serves the unlabelled-candidate query with keyset paging, as Postgres would."""
    db, conn = _fake_write_db()
    calls = []

    async def rfetch(sql, after_time, after_id, limit):
        calls.append(after_id)
        later = [row for row in rows if (row["txn_time"], row["txn_id"]) > (after_time, after_id)]
        return later[:limit]

    db.rfetch = rfetch
    return db, conn, calls


async def _release(db, body=None):
    previous, state.db = state.db, db
    try:
        return await demo.release_delayed_labels(body, user=ANALYST)
    finally:
        state.db = previous


@pytest.mark.asyncio
async def test_button_labels_oldest_transactions_until_the_hundredth_fraud(monkeypatch, demo_dataset):
    rows, frauds = _demo_candidates(2500, fraud_every=20)          # 125 frauds waiting
    db, conn, calls = _fake_candidate_db(rows)
    monkeypatch.setattr(demo, "_fraud_transaction_ids", lambda: frauds)
    monkeypatch.setattr(demo, "LABEL_CANDIDATE_CHUNK", 700)         # force several pages
    result = await _release(db)
    # The 100th fraud is the 2000th oldest transaction; the legit ones before it are labelled too.
    assert result == {"labelled": 2000, "frauds": 100, "legit": 1900, "exhausted": False,
                      "from": T0.isoformat(), "to": (T0 + timedelta(minutes=1999)).isoformat()}
    assert calls == ["", "d00699", "d01399"]
    labelled = conn.executemany.await_args.args[1]
    assert labelled[0] == ("d00000", False, "web-simulator")
    assert labelled[19] == ("d00019", True, "web-simulator")
    assert sum(label for _, label, _ in labelled) == 100


@pytest.mark.asyncio
async def test_button_labels_everything_left_when_fewer_frauds_are_waiting(monkeypatch, demo_dataset):
    rows, frauds = _demo_candidates(300, fraud_every=50)            # only 6 frauds left
    db, _, _ = _fake_candidate_db(rows)
    monkeypatch.setattr(demo, "_fraud_transaction_ids", lambda: frauds)
    result = await _release(db, demo.LabelRelease(frauds=100))
    assert (result["labelled"], result["frauds"], result["exhausted"]) == (300, 6, True)


@pytest.mark.asyncio
async def test_button_with_nothing_waiting_writes_nothing(monkeypatch, demo_dataset):
    db, conn, _ = _fake_candidate_db([])
    monkeypatch.setattr(demo, "_fraud_transaction_ids", lambda: frozenset())
    result = await _release(db)
    assert result["labelled"] == 0 and result["from"] is None
    conn.executemany.assert_not_awaited()


def test_fraud_ids_come_from_the_dataset_and_are_cached(tmp_path, monkeypatch):
    path = tmp_path / "fraudTest.csv"
    path.write_text(",trans_num,amt,is_fraud\n0,a,1,0\n1,b,2,1\n2,c,3,1\n", encoding="utf-8")
    monkeypatch.setattr(demo, "DATASET_PATH", path)
    monkeypatch.setattr(demo, "_fraud_ids_cache", {"key": None, "ids": frozenset()})
    assert demo._fraud_transaction_ids() == {"b", "c"}
    assert demo._fraud_ids_cache["key"] is not None


@pytest.mark.asyncio
async def test_fraud_ids_are_warmed_at_startup_and_a_missing_dataset_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "_fraud_ids_cache", {"key": None, "ids": frozenset()})
    monkeypatch.setattr(demo, "DATASET_PATH", tmp_path / "missing.csv")
    await demo.warm_label_cache()                       # no file: nothing to do, no error
    assert demo._fraud_ids_cache["key"] is None
    path = tmp_path / "fraudTest.csv"
    path.write_text("trans_num,is_fraud\na,1\nb,0\n", encoding="utf-8")
    monkeypatch.setattr(demo, "DATASET_PATH", path)
    await demo.warm_label_cache()
    assert demo._fraud_ids_cache["ids"] == {"a"}
