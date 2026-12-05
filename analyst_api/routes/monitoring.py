"""Model monitoring: data/score drift against the training baseline (FR-10).

Live rows come from ``scoring_results`` (most recent first). Feature drift uses
every scored row in the window; score drift and the review rate use only rows
scored by the model version the baseline belongs to, since another version's
scores are not comparable.

``/monitoring/performance`` joins the same recent rows to delayed ground-truth
labels (see fraud_common.performance) to report online recall and precision.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from fraud_common.config import get_settings
from fraud_common.drift import coverage_hours, evaluate_drift
from fraud_common.metrics import (
    DEPENDENCY_UP, DRIFT_ALERT, FEATURE_PSI, LABEL_COVERAGE, LABELLED_FRAUDS, ONLINE_PRECISION,
    ONLINE_RECALL, SCORE_PSI, UNSCORED_RATE,
)
from fraud_common.performance import evaluate_performance
from fraud_common.queues import QUEUE_CASE_EVENTS, QUEUE_LLM_JOBS, QUEUE_ML_JOBS
from fraud_common.schemas import Role, ScoringStatus

from ..auth import User, require_roles
from ..state import state

router = APIRouter(prefix="/monitoring", tags=["monitoring"])
monitor_reader = require_roles(Role.ADMIN)
# Data drift is also shown on the Risk Lead overview.
drift_reader = require_roles(Role.ADMIN, Role.RISK_LEAD)
log = logging.getLogger(__name__)

DEFAULT_WINDOW = 5000
PERFORMANCE_WINDOW = 50000   # most recent labelled transactions; ~200 frauds at Sparkov's rate
PROMETHEUS_JOBS = {
    "analyst-api": "Analyst API",
    "scoring-worker": "Scoring worker",
    "llm-worker": "LLM worker",
}
DEPENDENCY_LABELS = {"postgres": "PostgreSQL", "redis": "Redis"}
_baseline_cache: dict[str, Any] = {"key": None, "value": None}
for dependency in DEPENDENCY_LABELS:
    DEPENDENCY_UP.labels(dependency).set(0)


async def dependency_health() -> dict[str, dict[str, str]]:
    async def check_redis() -> None:
        if state.redis is None:
            raise RuntimeError("Redis client is not initialized")
        await asyncio.wait_for(state.redis.ping(), timeout=2)

    async def check_database() -> None:
        if state.db is None:
            raise RuntimeError("Database client is not initialized")
        await asyncio.wait_for(state.db.ping(), timeout=2)

    checks = await asyncio.gather(check_database(), check_redis(), return_exceptions=True)
    result: dict[str, dict[str, str]] = {}
    for name, check in zip(("postgres", "redis"), checks):
        if check is None:
            DEPENDENCY_UP.labels(name).set(1)
            result[name] = {"status": "healthy"}
            continue
        if isinstance(check, Exception):
            DEPENDENCY_UP.labels(name).set(0)
            log.warning("dependency_health_check_failed", extra={"ctx": {
                "dependency": name, "error_type": type(check).__name__}})
            result[name] = {"status": "unhealthy"}
        else:
            raise check
    return result


def target_health(job: str, targets: list[bool], expected: int = 0) -> dict[str, Any]:
    """Status of one Prometheus job. ``expected`` replicas that Prometheus no longer
    sees (a stopped container leaves Docker DNS) count as down."""
    healthy = sum(targets)
    total = max(len(targets), expected)
    if not total:
        status = "unknown"
    elif healthy == total:
        status = "healthy"
    elif healthy:
        status = "degraded"
    else:
        status = "unhealthy"
    return {
        "name": job,
        "label": PROMETHEUS_JOBS[job],
        "status": status,
        "instances_up": healthy,
        "instances_total": total,
    }


async def prometheus_service_health() -> list[dict[str, Any]]:
    settings = get_settings()
    url = f"{settings.prometheus_url.rstrip('/')}/api/v1/query"
    query = 'up{job=~"analyst-api|scoring-worker|llm-worker"}'
    async with httpx.AsyncClient(timeout=2) as client:
        response = await client.get(url, params={"query": query})
        response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise ValueError("Prometheus returned an unsuccessful query")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("Prometheus returned an invalid query result")
    rows = data.get("result")
    if not isinstance(rows, list):
        raise ValueError("Prometheus returned an invalid query result")

    targets: dict[str, list[bool]] = {job: [] for job in PROMETHEUS_JOBS}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Prometheus returned an invalid target")
        metric = row.get("metric", {})
        value = row.get("value")
        if not isinstance(metric, dict) or not isinstance(value, list) or len(value) < 2:
            raise ValueError("Prometheus returned an invalid target")
        job = metric.get("job")
        if job not in targets:
            continue
        try:
            targets[job].append(float(value[1]) == 1)
        except (TypeError, ValueError) as exc:
            raise ValueError("Prometheus returned a non-numeric target status") from exc
    expected = {"scoring-worker": settings.expected_scoring_workers}
    return [target_health(job, targets[job], expected.get(job, 0)) for job in PROMETHEUS_JOBS]


def overall_service_status(services: list[dict[str, Any]]) -> str:
    statuses = {service["status"] for service in services}
    if statuses.intersection({"unhealthy", "degraded"}):
        return "degraded"
    if "unknown" in statuses:
        return "unknown"
    return "healthy"


@router.get("/services")
async def get_service_health(_: User = Depends(monitor_reader)):
    dependencies = await dependency_health()
    try:
        workers = await prometheus_service_health()
        prometheus_status = "healthy"
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        log.warning("prometheus_service_health_unavailable", extra={"ctx": {
            "error_type": type(exc).__name__}})
        # Prometheus did not answer, so it is down; the workers it reports on are
        # unknown (they may well still be scoring).
        workers = [target_health(job, []) for job in PROMETHEUS_JOBS]
        prometheus_status = "unhealthy"

    services = [
        {"name": name, "label": DEPENDENCY_LABELS[name], **details}
        for name, details in dependencies.items()
    ]
    services.extend(workers)
    services.append({
        "name": "prometheus",
        "label": "Prometheus",
        "status": prometheus_status,
    })
    return {
        "status": overall_service_status(services),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "services": services,
    }


@router.get("/pipeline")
async def get_pipeline_overview(_: User = Depends(monitor_reader)):
    top_features = await state.db.rfetch(
        """SELECT item.data->>'feature' AS feature,
                  count(*)::int AS occurrences,
                  coalesce(avg(abs((item.data->>'contribution')::double precision)), 0)::double precision
                      AS average_impact
           FROM scoring_results s
           CROSS JOIN LATERAL jsonb_array_elements(
               CASE WHEN jsonb_typeof(s.explanations) = 'array'
                    THEN s.explanations ELSE '[]'::jsonb END
           ) AS item(data)
           WHERE s.status = 'SCORED'
             AND s.scored_at >= now() - interval '24 hours'
             AND item.data->>'feature' IS NOT NULL
             AND item.data->>'feature' <> 'model_probability'
             AND item.data->>'contribution' IS NOT NULL
           GROUP BY item.data->>'feature'
           ORDER BY occurrences DESC, average_impact DESC
           LIMIT 5"""
    )
    validation_issues = await state.db.rfetch(
        """SELECT item.issue->>'field' AS field, item.issue->>'msg' AS message,
                  count(*)::int AS occurrences
           FROM scoring_results s
           CROSS JOIN LATERAL jsonb_array_elements(
               CASE WHEN jsonb_typeof(s.validation_errors) = 'array'
                    THEN s.validation_errors ELSE '[]'::jsonb END
           ) AS item(issue)
           WHERE s.status <> 'SCORED'
             AND s.scored_at >= now() - interval '24 hours'
             AND item.issue->>'field' IS NOT NULL
           GROUP BY item.issue->>'field', item.issue->>'msg'
           ORDER BY occurrences DESC, field
           LIMIT 5"""
    )
    unscored = await state.db.rfetchval(
        """SELECT count(*) FROM scoring_results
           WHERE status <> 'SCORED' AND scored_at >= now() - interval '24 hours'"""
    )
    dead_queue_names = (QUEUE_ML_JOBS, QUEUE_CASE_EVENTS, QUEUE_LLM_JOBS)
    if state.redis is None:
        raise HTTPException(status_code=503, detail="Redis is unavailable")
    dead_counts = await asyncio.gather(
        *(state.redis.llen(f"{queue}:dead") for queue in dead_queue_names)
    )
    return {
        "window_hours": 24,
        "top_features": [dict(row) for row in top_features],
        "validation_issues": [dict(row) for row in validation_issues],
        "unscored_last_24h": int(unscored or 0),
        "dead_letters": [
            {"queue": queue, "count": count}
            for queue, count in zip(dead_queue_names, dead_counts)
        ],
    }


def lineage_path() -> Path:
    return Path(get_settings().model_artifact_path).with_suffix(".json")


def load_baseline() -> dict[str, Any] | None:
    """Model lineage JSON with its drift baseline; reloaded when the file changes."""
    path = lineage_path()
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _baseline_cache["key"] != key:
        lineage = json.loads(path.read_text(encoding="utf-8"))
        _baseline_cache.update(key=key, value=lineage)
    lineage = _baseline_cache["value"]
    return lineage if lineage.get("drift_baseline") else None


async def recent_rows(window: int) -> list[dict[str, Any]]:
    rows = await state.db.rfetch(
        """SELECT s.status, s.features, s.calibrated_prob, s.risk_level, s.model_version,
                  s.validation_errors, s.scored_at, t.txn_time
           FROM scoring_results s LEFT JOIN transactions t ON t.txn_id = s.txn_id
           ORDER BY s.scored_at DESC LIMIT $1""", window)
    return [dict(row) for row in rows]


def data_quality(rows: list[dict[str, Any]]) -> dict[str, Any]:
    unscored = [row for row in rows if row["status"] != ScoringStatus.SCORED.value]
    fields: Counter = Counter()
    for row in unscored:
        for error in row.get("validation_errors") or []:
            fields[str(error.get("field") or "unknown")] += 1
    return {
        "rows": len(rows),
        "unscored": len(unscored),
        "unscored_rate": round(len(unscored) / len(rows), 5) if rows else None,
        "system_failures": fields.get("_system", 0),
        "by_field": [{"field": field, "count": count} for field, count in fields.most_common(8)],
    }


def build_report(lineage: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    baseline = lineage["drift_baseline"]
    version = lineage.get("model_version")
    scored = [row for row in rows if row["status"] == ScoringStatus.SCORED.value and row.get("features")]
    current = [row for row in scored if row.get("model_version") == version]
    report = evaluate_drift(
        baseline,
        [row["features"] for row in scored],
        [row["calibrated_prob"] for row in current],
        [row["risk_level"] for row in current],
        window_hours=coverage_hours(row.get("txn_time") for row in scored),
    )
    times = [row["scored_at"] for row in rows if row.get("scored_at") is not None]
    report.update({
        "model_version": version,
        "baseline": {"reference": baseline.get("reference"), "rows": baseline.get("rows"),
                     "created_at": baseline.get("created_at")},
        "window": {"requested_rows": None, "rows": len(rows), "scored_rows": len(scored),
                   "current_model_rows": len(current),
                   "from": min(times).isoformat() if times else None,
                   "to": max(times).isoformat() if times else None},
        "data_quality": data_quality(rows),
    })
    return report


def export_metrics(report: dict[str, Any]) -> None:
    for item in report["features"]:
        if item["psi"] is not None:
            FEATURE_PSI.labels(item["feature"]).set(item["psi"])
    if report.get("score") and report["score"]["psi"] is not None:
        SCORE_PSI.set(report["score"]["psi"])
    DRIFT_ALERT.set(1 if report["overall_status"] == "significant" else 0)
    rate = report["data_quality"]["unscored_rate"]
    if rate is not None:
        UNSCORED_RATE.set(rate)


async def compute_report(window: int) -> dict[str, Any]:
    lineage = load_baseline()
    if lineage is None:
        raise LookupError("The model artifact has no drift baseline; retrain or run python -m ml_pipeline.drift")
    report = build_report(lineage, await recent_rows(window))
    report["window"]["requested_rows"] = window
    export_metrics(report)
    return report


@router.get("/drift")
async def get_drift(
    _: User = Depends(drift_reader),
    window: int = Query(DEFAULT_WINDOW, ge=100, le=50000),
):
    try:
        return await compute_report(window)
    except LookupError as exc:
        raise HTTPException(503, str(exc)) from exc


async def labelled_rows(window: int) -> list[dict[str, Any]]:
    """The most recently scored transactions whose label has arrived.

    Labels arrive late and often oldest-first, so the newest scoring results
    usually have none; judging only those would show nothing.
    """
    rows = await state.db.rfetch(
        """SELECT s.status, s.risk_level, s.model_version, s.scored_at, g.is_fraud, g.observed_at
           FROM ground_truth_labels g JOIN scoring_results s ON s.txn_id = g.txn_id
           ORDER BY s.scored_at DESC LIMIT $1""", window)
    return [dict(row) for row in rows]


async def label_totals() -> tuple[int, int]:
    """(scored transactions, of which labelled) over the whole table."""
    row = await state.db.rfetchrow(
        """SELECT count(*) AS scored, count(g.txn_id) AS labelled
           FROM scoring_results s LEFT JOIN ground_truth_labels g ON g.txn_id = s.txn_id""")
    return int(row["scored"] or 0), int(row["labelled"] or 0)


def export_performance(report: dict[str, Any]) -> None:
    routing, labels = report["routing"], report["labels"]
    LABELLED_FRAUDS.set(routing["frauds"])
    if labels["coverage"] is not None:
        LABEL_COVERAGE.set(labels["coverage"])
    if routing["recall"] is not None:
        ONLINE_RECALL.set(routing["recall"])
    if routing["precision"] is not None:
        ONLINE_PRECISION.set(routing["precision"])


async def compute_performance(window: int) -> dict[str, Any]:
    rows = await labelled_rows(window)
    scored, labelled = await label_totals()
    report = evaluate_performance(rows, get_settings().online_recall_target,
                                  pending=max(0, scored - labelled), labelled_total=labelled)
    report["window"] = {"requested_rows": window}
    export_performance(report)
    return report


@router.get("/performance")
async def get_performance(
    _: User = Depends(monitor_reader),
    window: int = Query(PERFORMANCE_WINDOW, ge=100, le=200000),
):
    """Online Medium+High recall/precision on transactions whose label has arrived."""
    return await compute_performance(window)


async def drift_loop(stop: asyncio.Event, interval_s: float | None = None) -> None:
    """Refresh the Prometheus gauges so alerts fire without anyone opening the UI."""
    interval = interval_s or get_settings().drift_monitor_interval_s
    last_status = last_performance = None
    while not stop.is_set():
        try:
            report = await compute_report(DEFAULT_WINDOW)
            status = report["overall_status"]
            if status == "significant" and last_status != "significant":
                drifted = [f["feature"] for f in report["features"] if f["status"] == "significant"]
                log.warning("drift_detected", extra={"ctx": {
                    "features": drifted, "score": report.get("score"), "model_version": report["model_version"]}})
            last_status = status
        except LookupError:
            pass
        except Exception:
            log.exception("drift_monitor_failed")
        try:
            performance = await compute_performance(PERFORMANCE_WINDOW)
            if performance["status"] == "below_target" and last_performance != "below_target":
                log.warning("online_recall_below_target", extra={"ctx": performance["routing"]})
            last_performance = performance["status"]
        except Exception:
            log.exception("performance_monitor_failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
