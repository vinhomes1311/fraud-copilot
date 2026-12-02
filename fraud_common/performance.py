"""Online detection quality from delayed ground-truth labels.

In the simulation the true label of a transaction (``is_fraud``) is not known
when it is scored. The simulator sends it later, to ``POST /api/v1/labels``,
which stores it in ``ground_truth_labels``. Scoring and the LLM never read that
table; only this report does, joining labels to the routing decisions that were
already made.

The report covers the most recently scored transactions that already have a
label. Transactions still waiting for their label are counted as ``pending``
instead of being guessed.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

REVIEW_LEVELS = {"MEDIUM", "HIGH"}
MIN_LABELLED_FRAUDS = 20      # fewer frauds than this make recall too noisy to alert on


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 5) if denominator else None


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def evaluate_performance(rows: Iterable[dict[str, Any]], target_recall: float,
                         min_frauds: int = MIN_LABELLED_FRAUDS, *, pending: int = 0,
                         labelled_total: int | None = None) -> dict[str, Any]:
    """``rows``: scoring results with ``status``, ``risk_level``, ``scored_at`` and,
    once the label has arrived, ``is_fraud`` and ``observed_at``. Rows without a
    label add to ``pending``. ``pending``/``labelled_total`` carry counts for the
    whole table when ``rows`` is only the evaluated window."""
    rows = list(rows)
    labelled = [row for row in rows if row.get("is_fraud") is not None]
    pending += len(rows) - len(labelled)
    total = len(labelled) if labelled_total is None else labelled_total

    def is_scored(row):
        return row.get("status") == "SCORED" and bool(row.get("risk_level"))

    scored = [row for row in labelled if is_scored(row)]
    unscored = [row for row in labelled if not is_scored(row)]

    def flagged(row):
        return row["risk_level"] in REVIEW_LEVELS

    frauds = [row for row in scored if row["is_fraud"]]
    legit = [row for row in scored if not row["is_fraud"]]
    tp = sum(flagged(row) for row in frauds)
    fp = sum(flagged(row) for row in legit)
    high = sum(row["risk_level"] == "HIGH" for row in frauds)
    recall = _ratio(tp, len(frauds))

    lags = [(row["observed_at"] - row["scored_at"]).total_seconds() for row in labelled
            if isinstance(row.get("observed_at"), datetime) and isinstance(row.get("scored_at"), datetime)]
    if len(frauds) < min_frauds:
        status = "insufficient_labels"
    elif recall is not None and recall < target_recall:
        status = "below_target"
    else:
        status = "ok"
    return {
        "status": status,
        "target_recall": target_recall,
        "min_labelled_frauds": min_frauds,
        "labels": {
            "evaluated": len(labelled),
            "labelled": total,
            "pending": pending,
            "coverage": _ratio(total, total + pending),
            "lag_seconds": {"p50": _percentile(lags, 0.5), "p95": _percentile(lags, 0.95)},
        },
        "routing": {
            "labelled_scored": len(scored),
            "frauds": len(frauds),
            "legit": len(legit),
            "true_positives": tp,
            "false_negatives": len(frauds) - tp,
            "false_positives": fp,
            "true_negatives": len(legit) - fp,
            "recall": recall,
            "precision": _ratio(tp, tp + fp),
            "high_recall": _ratio(high, len(frauds)),
            "review_rate": _ratio(tp + fp, len(scored)),
        },
        # Unscored rows went to manual review, so they are neither caught nor missed by the model.
        "unscored": {
            "labelled": len(unscored),
            "frauds": sum(bool(row["is_fraud"]) for row in unscored),
        },
    }
