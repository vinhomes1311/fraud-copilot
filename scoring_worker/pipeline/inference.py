"""Bước 4 - ML inference backed by the versioned XGBoost artifact."""
from __future__ import annotations

import logging
import os
import threading
import time

import pandas as pd

from fraud_common.config import get_settings
from fraud_common.schemas import Explanation, ScoringOutput

from ml_pipeline.explain import explain_prediction
from ml_pipeline.model import load_artifact

log = logging.getLogger(__name__)

# The loaded model and the (mtime, size) of the file it came from. A new file is
# picked up on the next check, so replacing data/models/fraud_xgboost.joblib swaps
# the model without restarting the worker. In-flight predictions keep the object
# they already hold; new ones get the new model.
_loaded: dict = {"artifact": None, "file_key": None, "checked_at": 0.0}
_reload_lock = threading.Lock()


def _file_key(path: str) -> tuple[int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _load(path: str) -> dict:
    artifact = load_artifact(path)
    # n_jobs=-1 (mọi nhân CPU) chỉ có lợi khi train trên hàng triệu dòng. Lúc phục vụ
    # mỗi lần chỉ chấm 1 giao dịch, chia việc cho 20 luồng tốn hơn chính phần tính
    # (đo được ~40 ms so với 0.2 ms). Chỉ đổi số luồng, điểm số không đổi.
    artifact["pipeline"].named_steps["model"].set_params(n_jobs=1)
    return artifact


def _artifact() -> dict:
    """The current model, reloaded when the artifact file changes on disk."""
    current = _loaded["artifact"]
    interval = get_settings().model_reload_interval_s
    if current is not None and (interval <= 0 or time.monotonic() - _loaded["checked_at"] < interval):
        return current
    # Only one thread checks/loads; the others keep scoring with the current model.
    if not _reload_lock.acquire(blocking=current is None):
        return current
    try:
        current = _loaded["artifact"]
        if current is not None and 0 < interval and time.monotonic() - _loaded["checked_at"] < interval:
            return current
        path = get_settings().model_artifact_path
        key = _file_key(path)
        _loaded["checked_at"] = time.monotonic()
        if current is not None and (key is None or key == _loaded["file_key"]):
            return current
        try:
            artifact = _load(path)
        except Exception:
            if current is None:
                raise
            # Usually a file still being copied: keep serving the old model and
            # try again at the next check (file_key is left unchanged).
            log.exception("model_reload_failed", extra={"ctx": {"path": path}})
            return current
        _loaded.update(artifact=artifact, file_key=key)
        if current is not None:
            log.warning("model_reloaded", extra={"ctx": {
                "old_version": str(current.get("model_version")),
                "new_version": str(artifact.get("model_version"))}})
        return artifact
    finally:
        _reload_lock.release()


def _clear_cache() -> None:
    _loaded.update(artifact=None, file_key=None, checked_at=0.0)


_artifact.cache_clear = _clear_cache  # type: ignore[attr-defined]  # kept for tests


def warm_up() -> str:
    """Nạp model trước khi có job, để các luồng chấm điểm không cùng nạp một lúc."""
    return str(_artifact()["model_version"])


def predict(features: dict[str, float | str | None]) -> ScoringOutput:
    artifact = _artifact()
    frame = pd.DataFrame([features]).reindex(columns=artifact["feature_columns"])
    pipeline = artifact["pipeline"]
    steps = pipeline.named_steps
    transformed = None
    if tuple(steps) == ("preprocessor", "model"):
        transformed = steps["preprocessor"].transform(frame)
        raw_scores = steps["model"].predict_proba(transformed)
    else:
        raw_scores = pipeline.predict_proba(frame)
    raw_probability = float(raw_scores[0, 1])
    calibrated_probability = float(artifact["calibrator"].transform([raw_probability])[0])
    factors = explain_prediction(artifact, frame, features, transformed=transformed)
    explanations = [Explanation(**factor) for factor in factors] or [
        Explanation(feature="model_probability", value=calibrated_probability,
                    contribution=calibrated_probability)
    ]
    return ScoringOutput(
        raw_model_score=raw_probability,
        calibrated_prob=calibrated_probability,
        model_version=str(artifact["model_version"]),
        explanations=explanations,
    )
