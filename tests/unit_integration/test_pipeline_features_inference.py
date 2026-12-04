"""Tests for scoring_worker/pipeline/features.py and scoring_worker/pipeline/inference.py."""
import math
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pandas as pd
import pytest

from fraud_common.schemas import TransactionValidated
from scoring_worker.pipeline.features import compute_features, haversine_km
from ml_pipeline.explain import _numeric_value as _explanation_value
from scoring_worker.pipeline.inference import predict


def test_haversine_distance():
    # Same point should be 0 km
    assert haversine_km(10.0, 20.0, 10.0, 20.0) == 0.0

    # Distance between Hanoi (21.0285, 105.8542) and HCMC (10.8231, 106.6297) is ~1130-1160 km
    dist = haversine_km(21.0285, 105.8542, 10.8231, 106.6297)
    assert 1100 < dist < 1200


@pytest.mark.asyncio
async def test_compute_features_temporal_aggregation():
    mock_db = AsyncMock()
    mock_db.rfetchrow = AsyncMock(return_value={
        "n_1h": 2,
        "n_24h": 5,
        "n_7d": 10,
        "sum_amt_24h": 250.0,
        "avg_amt_7d": 45.0,
        "std_amt_7d": 12.5,
        "max_amt_7d": 120.0,
    })
    # The card's two previous transactions, newest first.
    mock_db.rfetch = AsyncMock(return_value=[
        {"txn_time": datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc), "amt": 49.0,
         "merch_lat": 39.8000, "merch_long": -89.6000},
        {"txn_time": datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc), "amt": 20.0,
         "merch_lat": 40.0, "merch_long": -89.0},
    ])

    tx = TransactionValidated(
        trans_num="tx_test_feat",
        cc_num=1234567890123456,
        amt=150.0,
        trans_date_trans_time=datetime(2026, 11, 10, 12, 0, 0, tzinfo=timezone.utc),
        merchant="fraud_test_shop",
        category="shopping_net",
        first="John",
        last="Doe",
        gender="M",
        street="123 Main St",
        city="Springfield",
        state="IL",
        zip="62701",
        lat=39.7817,
        long=-89.6501,
        city_pop=116000,
        job="Engineer",
        dob=datetime(1990, 5, 15, tzinfo=timezone.utc),
        unix_time=1794312000,
        merch_lat=39.8000,
        merch_long=-89.6000,
    )

    feat = await compute_features(mock_db, tx, "hash_acc_123")

    assert feat["amt"] == 150.0
    assert feat["merchant"] == "fraud_test_shop"
    assert feat["category"] == "shopping_net"
    assert feat["trans_count_1h"] == 2.0
    assert feat["trans_count_24h"] == 5.0
    assert feat["trans_count_7d"] == 10.0
    assert feat["sum_amt_24h"] == 250.0
    assert feat["avg_amt_7d"] == 45.0
    assert feat["max_amt_7d"] == 120.0
    assert feat["time_since_last_trans_sec"] == 7200.0  # 12:00 - 10:00 = 2h = 7200s
    assert feat["customer_age"] is not None
    assert feat["customer_merchant_distance_km"] > 0
    assert feat["is_weekend"] == 0.0  # 2026-11-10 is Tuesday
    assert feat["prev_amt"] == 49.0
    assert feat["amt_to_prev_ratio"] == 150.0 / 50.0
    assert feat["time_since_prev2_sec"] == 24 * 3600.0
    assert feat["prev_merchant_distance_km"] == 0.0           # same merchant location as before
    assert feat["speed_from_prev_kmh"] == 0.0
    assert "transaction_month" not in feat and "transaction_day" not in feat


@pytest.mark.asyncio
async def test_first_transaction_of_a_card_gets_minus_one_for_previous_features():
    mock_db = AsyncMock()
    mock_db.rfetchrow = AsyncMock(return_value={"n_1h": 0, "n_24h": 0, "n_7d": 0, "sum_amt_24h": 0,
                                                "avg_amt_7d": 0, "std_amt_7d": 0, "max_amt_7d": 0})
    mock_db.rfetch = AsyncMock(return_value=[])
    tx = TransactionValidated(trans_num="t", cc_num="4111111111111111", amt=10,
                              trans_date_trans_time=datetime(2026, 11, 10, 12, tzinfo=timezone.utc),
                              merchant="m", category="grocery_pos", lat=10, long=20, merch_lat=10, merch_long=20)
    feat = await compute_features(mock_db, tx, "acct")
    assert feat["time_since_last_trans_sec"] == -1.0
    for name in ("prev_amt", "amt_to_prev_ratio", "time_since_prev2_sec", "prev_merchant_distance_km",
                 "speed_from_prev_kmh"):
        assert feat[name] == -1.0, name


def test_explanation_value_formatting():
    assert _explanation_value(None) == 0.0
    assert _explanation_value("sample_str") == 1.0
    assert _explanation_value(123.456) == 123.456
    assert _explanation_value(42) == 42.0




def test_served_model_scores_on_one_thread(monkeypatch):
    # Training uses every core (n_jobs=-1); one row per call is faster on one.
    from unittest.mock import MagicMock
    from scoring_worker.pipeline import inference

    model = MagicMock()
    artifact = {"pipeline": MagicMock(named_steps={"model": model}), "model_version": "v1"}
    monkeypatch.setattr(inference, "load_artifact", lambda path: artifact)
    inference._artifact.cache_clear()
    try:
        assert inference.warm_up() == "v1"
        model.set_params.assert_called_once_with(n_jobs=1)
    finally:
        inference._artifact.cache_clear()


def test_inference_predict_with_artifact():
    from scoring_worker.pipeline.inference import _artifact

    sample_features = {
        "amt": 95.0,
        "category": "grocery_pos",
        "city_pop": 50000,
        "customer_age": 35.0,
        "customer_merchant_distance_km": 15.2,
        "time_since_last_trans_sec": 3600.0,
        "trans_count_1h": 1.0,
        "trans_count_24h": 3.0,
        "trans_count_7d": 8.0,
        "sum_amt_24h": 120.0,
        "avg_amt_7d": 40.0,
        "std_amt_7d": 15.0,
        "max_amt_7d": 85.0,
        "amt_to_avg_7d_ratio": 2.3,
        "amt_to_max_7d_ratio": 1.1,
        "transaction_hour": 14.0,
        "transaction_dayofweek": 2.0,
        "transaction_month": 11.0,
        "transaction_day": 10.0,
        "is_weekend": 0.0,
    }

    with patch.dict("os.environ", {"MODEL_ARTIFACT_PATH": "data/models/fraud_xgboost.joblib"}):
        _artifact.cache_clear()
        try:
            artifact = _artifact()
            pipeline = artifact["pipeline"]
            frame = pd.DataFrame([sample_features]).reindex(columns=artifact["feature_columns"])
            expected_score = float(pipeline.predict_proba(frame)[0, 1])
            preprocessor = pipeline.named_steps["preprocessor"]
            with patch.object(preprocessor, "transform", wraps=preprocessor.transform) as transform:
                out = predict(sample_features)
            assert transform.call_count == 1
            assert out.raw_model_score == expected_score
            assert out.calibrated_prob == float(artifact["calibrator"].transform([expected_score])[0])
            assert out.model_version == artifact["model_version"]
            assert out.explanations
        except FileNotFoundError:
            pytest.skip("Model artifact not found; skipping live artifact prediction test")
        finally:
            _artifact.cache_clear()


def _reload_settings(monkeypatch, path, interval=5.0):
    from unittest.mock import MagicMock
    from scoring_worker.pipeline import inference

    settings = MagicMock(model_artifact_path=str(path), model_reload_interval_s=interval)
    monkeypatch.setattr(inference, "get_settings", lambda: settings)
    return inference


def _fake_artifact(version):
    from unittest.mock import MagicMock
    return {"pipeline": MagicMock(named_steps={"model": MagicMock()}), "model_version": version}


def test_model_is_reloaded_when_the_artifact_file_changes(tmp_path, monkeypatch):
    import os
    path = tmp_path / "model.joblib"
    path.write_text("v1")
    inference = _reload_settings(monkeypatch, path)
    monkeypatch.setattr(inference, "load_artifact", lambda p: _fake_artifact(open(p).read()))
    inference._artifact.cache_clear()
    try:
        assert inference.warm_up() == "v1"
        path.write_text("v2-new")
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 10**9))
        assert inference.warm_up() == "v1"            # not checked again before the interval
        inference._loaded["checked_at"] -= 10
        assert inference.warm_up() == "v2-new"        # swapped without a restart
    finally:
        inference._artifact.cache_clear()


def test_broken_new_artifact_keeps_serving_the_old_model(tmp_path, monkeypatch):
    import os
    path = tmp_path / "model.joblib"
    path.write_text("v1")
    inference = _reload_settings(monkeypatch, path)

    def load(p):
        content = open(p).read()
        if content.startswith("partial"):
            raise EOFError("truncated file")
        return _fake_artifact(content)

    monkeypatch.setattr(inference, "load_artifact", load)
    inference._artifact.cache_clear()
    try:
        assert inference.warm_up() == "v1"
        path.write_text("partial copy")
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 10**9))
        inference._loaded["checked_at"] -= 10
        assert inference.warm_up() == "v1"            # old model still serves
        path.write_text("v2")                         # copy finished
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 2 * 10**9))
        inference._loaded["checked_at"] -= 10
        assert inference.warm_up() == "v2"
    finally:
        inference._artifact.cache_clear()


def test_missing_model_at_startup_still_raises(tmp_path, monkeypatch):
    import pytest
    inference = _reload_settings(monkeypatch, tmp_path / "absent.joblib")

    def load(p):
        raise FileNotFoundError(p)

    monkeypatch.setattr(inference, "load_artifact", load)
    inference._artifact.cache_clear()
    try:
        with pytest.raises(FileNotFoundError):
            inference.warm_up()
    finally:
        inference._artifact.cache_clear()


def test_save_artifact_leaves_no_temporary_files(tmp_path):
    from ml_pipeline.model import save_artifact

    artifact = {"model_version": "v9", "metrics": {}, "threshold": 0.5, "calibrator": None,
                "calibration": {"method": "none"}, "feature_columns": ["amt"], "pipeline": None}
    save_artifact(artifact, tmp_path / "m.joblib")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.joblib", "m.json"]
