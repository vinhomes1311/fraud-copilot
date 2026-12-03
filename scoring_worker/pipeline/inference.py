"""Bước 4 - ML inference backed by the versioned XGBoost artifact."""
from __future__ import annotations

from functools import lru_cache

import pandas as pd

from fraud_common.config import get_settings
from fraud_common.schemas import Explanation, ScoringOutput

from ml_pipeline.explain import explain_prediction
from ml_pipeline.model import load_artifact


@lru_cache(maxsize=1)
def _artifact() -> dict:
    artifact = load_artifact(get_settings().model_artifact_path)
    # n_jobs=-1 (mọi nhân CPU) chỉ có lợi khi train trên hàng triệu dòng. Lúc phục vụ
    # mỗi lần chỉ chấm 1 giao dịch, chia việc cho 20 luồng tốn hơn chính phần tính
    # (đo được ~40 ms so với 0.2 ms). Chỉ đổi số luồng, điểm số không đổi.
    artifact["pipeline"].named_steps["model"].set_params(n_jobs=1)
    return artifact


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
