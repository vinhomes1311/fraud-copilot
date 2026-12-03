"""Routing quality (requirement 4.2) and false-negative analysis (requirement 6).

Applies the Low/Medium/High thresholds chosen on validation to the validation
and test splits, reports the review workload against the common 1% capacity,
and describes the frauds the routing misses (routed LOW).

    python -m ml_pipeline.routing_report --output reports/routing-report.json

Uses the processed splits written by the training run (data/processed), so the
features are exactly the ones the model was evaluated on.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import load_config
from .explain import explain_prediction
from .model import load_artifact, top_k_metrics

LEVELS = ("LOW", "MEDIUM", "HIGH")
AMOUNT_BUCKETS = [0, 20, 100, 500, 1000, np.inf]
AMOUNT_LABELS = ["< $20", "$20–100", "$100–500", "$500–1,000", "≥ $1,000"]
HOUR_BUCKETS = {"00–05": range(0, 6), "06–11": range(6, 12), "12–17": range(12, 18), "18–23": range(18, 24)}


def route(scores: np.ndarray, low_max: float, high_min: float) -> np.ndarray:
    """Same rule as scoring_worker.pipeline.routing.route."""
    return np.where(scores >= high_min, "HIGH", np.where(scores >= low_max, "MEDIUM", "LOW"))


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(float(numerator) / float(denominator), 5) if denominator else None


def routing_quality(labels: np.ndarray, scores: np.ndarray, levels: np.ndarray, days: float,
                    top_fraction: float = 0.01) -> dict[str, Any]:
    labels = np.asarray(labels).astype(int)
    frauds = int(labels.sum())
    by_level = {}
    for level in LEVELS:
        mask = levels == level
        by_level[level] = {
            "transactions": int(mask.sum()),
            "share": _ratio(mask.sum(), len(levels)),
            "frauds": int(labels[mask].sum()),
            "legit": int((labels[mask] == 0).sum()),
            "fraud_rate": _ratio(labels[mask].sum(), mask.sum()),
        }
    review = levels != "LOW"
    high = levels == "HIGH"
    tp = int(labels[review].sum())
    budget = int(np.ceil(len(labels) * top_fraction))
    return {
        "transactions": int(len(labels)),
        "frauds": frauds,
        "days": round(days, 1),
        "levels": by_level,
        "review": {
            "cases": int(review.sum()),
            "share": _ratio(review.sum(), len(labels)),
            "cases_per_day": round(review.sum() / days, 1) if days else None,
            "capacity_cases": budget,
            "within_capacity": bool(review.sum() <= budget),
            "recall": _ratio(tp, frauds),
            "precision": _ratio(tp, review.sum()),
            "frauds_found": tp,
            "false_positives": int(review.sum() - tp),
            "frauds_missed": frauds - tp,
        },
        "high": {
            "recall": _ratio(labels[high].sum(), frauds),
            "precision": _ratio(labels[high].sum(), high.sum()),
        },
        "top_capacity_ranking": top_k_metrics(labels, scores, top_fraction),
    }


def _bucket_recall(groups: pd.Series, caught: pd.Series) -> list[dict[str, Any]]:
    table = pd.DataFrame({"group": groups, "caught": caught})
    rows = []
    for name, part in table.groupby("group", observed=True, sort=False):
        rows.append({"group": str(name), "frauds": int(len(part)), "caught": int(part["caught"].sum()),
                     "recall": _ratio(part["caught"].sum(), len(part))})
    return sorted(rows, key=lambda row: (row["recall"] if row["recall"] is not None else 1, -row["frauds"]))


def _profile(frame: pd.DataFrame, scores: np.ndarray) -> dict[str, Any]:
    if frame.empty:
        return {"frauds": 0}
    hours = frame["transaction_hour"].astype(int)
    return {
        "frauds": int(len(frame)),
        "median_probability": round(float(np.median(scores)), 5),
        "median_amount": round(float(frame["amt"].median()), 2),
        "share_amount_below_20": _ratio((frame["amt"] < 20).sum(), len(frame)),
        "share_night_22_to_03": _ratio(hours.isin([22, 23, 0, 1, 2, 3]).sum(), len(frame)),
        "share_no_previous_transaction": _ratio((frame["time_since_last_trans_sec"] < 0).sum(), len(frame)),
        "median_transactions_24h": float(frame["trans_count_24h"].median()),
        "median_amount_vs_7d_average": round(float(frame["amt_to_avg_7d_ratio"].median()), 2),
        "top_categories": Counter(frame["category"].astype(str)).most_common(5),
    }


def false_negative_analysis(artifact: dict[str, Any], test: pd.DataFrame, scores: np.ndarray,
                            levels: np.ndarray, f1_threshold: float) -> dict[str, Any]:
    fraud = test["is_fraud"].to_numpy().astype(bool)
    frauds = test[fraud]
    fraud_scores, fraud_levels = scores[fraud], levels[fraud]
    caught = pd.Series(fraud_levels != "LOW", index=frauds.index)

    missed = frauds[fraud_levels == "LOW"]
    factor_counts: Counter = Counter()
    missed_rows = []
    columns = artifact["feature_columns"]
    for (index, row), probability in zip(missed.iterrows(), scores[fraud][fraud_levels == "LOW"]):
        features = row[columns].to_dict()
        factors = explain_prediction(artifact, pd.DataFrame([features]).reindex(columns=columns), features)
        lowering = [factor for factor in factors if factor["contribution"] < 0]
        for factor in lowering[:3]:
            factor_counts[factor["feature"]] += 1
        missed_rows.append({
            "time": str(row["_sort_time"]),
            "amount": round(float(row["amt"]), 2),
            "category": str(row["category"]),
            "hour": int(row["transaction_hour"]),
            "probability": round(float(probability), 5),
            "transactions_24h": float(row["trans_count_24h"]),
            "lowering_factors": [factor["feature"] for factor in lowering[:3]],
        })

    hour_group = frauds["transaction_hour"].astype(int).map(
        {hour: name for name, hours in HOUR_BUCKETS.items() for hour in hours})
    below_f1 = fraud_scores < f1_threshold
    return {
        "frauds": int(fraud.sum()),
        "routed_low": int(len(missed)),
        "below_f1_threshold": {
            "threshold": f1_threshold,
            "frauds": int(below_f1.sum()),
            "of_which_still_reviewed_as_medium": int((below_f1 & (fraud_levels == "MEDIUM")).sum()),
        },
        "profiles": {
            "high": _profile(frauds[fraud_levels == "HIGH"], fraud_scores[fraud_levels == "HIGH"]),
            "medium": _profile(frauds[fraud_levels == "MEDIUM"], fraud_scores[fraud_levels == "MEDIUM"]),
            "missed_low": _profile(missed, fraud_scores[fraud_levels == "LOW"]),
        },
        "recall_by_category": _bucket_recall(frauds["category"].astype(str), caught),
        "recall_by_amount": _bucket_recall(
            pd.cut(frauds["amt"], AMOUNT_BUCKETS, labels=AMOUNT_LABELS, right=False), caught),
        "recall_by_hour": _bucket_recall(hour_group, caught),
        "factors_lowering_missed_scores": factor_counts.most_common(8),
        "missed": sorted(missed_rows, key=lambda row: row["probability"], reverse=True),
    }


def load_split(processed_dir: Path, name: str) -> pd.DataFrame:
    frame = pd.read_csv(processed_dir / f"{name}.csv", parse_dates=["_sort_time"])
    return frame


def _days(frame: pd.DataFrame) -> float:
    span = frame["_sort_time"].max() - frame["_sort_time"].min()
    return max(span.total_seconds() / 86400, 1e-9)


def build_report(artifact_path: Path, processed_dir: Path, low_max: float | None = None,
                 high_min: float | None = None) -> dict[str, Any]:
    artifact = load_artifact(artifact_path)
    triage = artifact.get("recommended_triage") or artifact.get("lineage", {}).get("recommended_triage", {})
    low = float(low_max if low_max is not None else triage["low_max"])
    high = float(high_min if high_min is not None else triage["high_min"])
    report: dict[str, Any] = {
        "model_version": artifact["model_version"],
        "thresholds": {"low_max": low, "high_min": high, "source": "recommended_triage (validation)"},
        "splits": {},
    }
    columns = artifact["feature_columns"]
    for name in ("validation", "test"):
        frame = load_split(processed_dir, name)
        features = frame.reindex(columns=columns)
        raw = artifact["pipeline"].predict_proba(features)[:, 1]
        scores = artifact["calibrator"].transform(raw)
        levels = route(scores, low, high)
        report["splits"][name] = routing_quality(frame["is_fraud"].to_numpy(), raw, levels, _days(frame))
        report["splits"][name]["period"] = [str(frame["_sort_time"].min()), str(frame["_sort_time"].max())]
        if name == "test":
            report["false_negatives"] = false_negative_analysis(
                artifact, frame, scores, levels, float(artifact["threshold"]))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--artifact", default=None, help="defaults to model.artifact_path")
    parser.add_argument("--low-max", type=float, default=None)
    parser.add_argument("--high-min", type=float, default=None)
    parser.add_argument("--output", default="reports/routing-report.json")
    args = parser.parse_args()
    config = load_config(args.config)
    artifact = Path(args.artifact or config.model["artifact_path"])
    report = build_report(artifact, Path(config.data["processed_dir"]), args.low_max, args.high_min)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    test = report["splits"]["test"]
    print(f"model {report['model_version']} · thresholds {report['thresholds']}")
    print(f"test review rate {test['review']['share']} · recall {test['review']['recall']} · "
          f"precision {test['review']['precision']} · missed {test['review']['frauds_missed']}")
    print(f"written to {destination}")


if __name__ == "__main__":
    main()
