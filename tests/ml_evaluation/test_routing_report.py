"""Routing report maths (ml_pipeline.routing_report): same rule as the scoring worker."""
import numpy as np
import pytest

from fraud_common.schemas import ThresholdConfig
from ml_pipeline.routing_report import route, routing_quality
from scoring_worker.pipeline.routing import route as worker_route


def test_route_matches_the_scoring_worker():
    scores = np.array([0.0, 0.0071, 0.0072, 0.2999, 0.3, 0.99])
    cfg = ThresholdConfig(version=1, low_max=0.0072, high_min=0.3)
    assert list(route(scores, 0.0072, 0.3)) == [worker_route(float(s), cfg).value for s in scores]


def test_routing_quality_counts_workload_recall_and_capacity():
    labels = np.array([1, 1, 1, 0, 0, 0, 0, 0, 0, 0] * 10)
    levels = np.array(["HIGH", "MEDIUM", "LOW", "HIGH", "MEDIUM", "LOW", "LOW", "LOW", "LOW", "LOW"] * 10)
    scores = np.where(levels == "HIGH", 0.9, np.where(levels == "MEDIUM", 0.1, 0.001))
    report = routing_quality(labels, scores, levels, days=10, top_fraction=0.01)
    review = report["review"]
    assert (review["cases"], review["frauds_found"], review["false_positives"], review["frauds_missed"]) == (40, 20, 20, 10)
    assert review["recall"] == pytest.approx(20 / 30, abs=1e-5)
    assert review["precision"] == 0.5 and review["cases_per_day"] == 4.0
    assert review["capacity_cases"] == 1 and review["within_capacity"] is False
    assert report["levels"]["HIGH"]["frauds"] == 10 and report["high"]["precision"] == 0.5
