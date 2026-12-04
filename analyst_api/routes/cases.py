"""Luồng 3: Analyst / Risk Lead đọc hàng đợi, xem hồ sơ, ra quyết định."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, StrictBool

from fraud_common.config import get_settings
from fraud_common.schemas import AnalystAction, CaseOutcome, CaseStatus, RiskLeadDecision, RiskLevel, Role

from ..audit import write_audit
from ..auth import User, require_roles
from ..events import enqueue_brief
from ..state import state

ScoringStream = Literal["SCORED", "UNSCORED"]
ScoreBand = Literal["0-25", "25-50", "50-75", "75-100"]
SortOrder = Literal["newest", "oldest", "highest_score", "lowest_score"]
EvidenceStatus = Literal["NONE", "PENDING", "RUNNING", "READY", "FAILED", "FAILED_TIMEOUT"]
SCORE_BAND_BOUNDS: dict[str, tuple[float | None, float | None]] = {
    "0-25": (0.0, 0.25),
    "25-50": (0.25, 0.5),
    "50-75": (0.5, 0.75),
    "75-100": (0.75, None),
}

router = APIRouter(prefix="/cases", tags=["cases"])
any_reviewer = require_roles(Role.ANALYST, Role.RISK_LEAD)
risk_lead_only = require_roles(Role.RISK_LEAD)
admin_only = require_roles(Role.ADMIN)
analyst_only = require_roles(Role.ANALYST)
log = logging.getLogger(__name__)

ACTION_TO_STATUS = {
    AnalystAction.NOTE: CaseStatus.IN_REVIEW,
    AnalystAction.NEEDS_MORE_INFO: CaseStatus.NEEDS_MORE_INFO,
    AnalystAction.CONFIRM_SIMULATED: CaseStatus.CONFIRMED_SIMULATED,
    AnalystAction.ESCALATE: CaseStatus.ESCALATED,
}
OUTCOME_TO_STATUS = {
    CaseOutcome.CONFIRMED_FRAUD: CaseStatus.CONFIRMED_FRAUD,
    CaseOutcome.DISMISSED: CaseStatus.DISMISSED,
    CaseOutcome.INSUFFICIENT_EVIDENCE: CaseStatus.RETURNED,
}
OUTCOME_ACTIONS = tuple(f"OUTCOME_{outcome.value}" for outcome in CaseOutcome)


async def _case_summary() -> dict:
    row = await state.db.rfetchrow(
        # Counts read only the narrow cases table; the averages use the covering index
        # idx_scoring_summary. Every case has a scoring_results row and every scored
        # transaction gets a case, so this matches the former cases-scoring join without
        # reading the JSON columns of ~200k rows on each queue refresh.
        """SELECT c.open_count, c.high_count, c.medium_count,
                 coalesce(s.average_probability, 0) AS average_probability,
                 coalesce(s.scoring_latency_ms, 0) AS scoring_latency_ms
          FROM (
              SELECT count(*) FILTER (
                         WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                     ) AS open_count,
                     count(*) FILTER (
                         WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                           AND c.risk_level = 'HIGH'
                     ) AS high_count,
                     count(*) FILTER (
                         WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                           AND c.risk_level = 'MEDIUM'
                     ) AS medium_count
              FROM cases c
          ) c
          CROSS JOIN (
              SELECT avg(calibrated_prob) AS average_probability, avg(latency_ms) AS scoring_latency_ms
              FROM scoring_results
              WHERE status = 'SCORED'
          ) s"""
    )
    return dict(row)


async def _decision_summary() -> dict:
    row = await state.db.rfetchrow(
        """SELECT count(*) FILTER (WHERE latest.action = 'OUTCOME_CONFIRMED_FRAUD') AS confirmed_fraud,
                  count(*) FILTER (WHERE latest.action = 'OUTCOME_DISMISSED') AS dismissed,
                  count(*) FILTER (WHERE latest.action = 'OUTCOME_INSUFFICIENT_EVIDENCE') AS insufficient_evidence,
                  count(*) FILTER (WHERE latest.action = 'ESCALATE') AS escalated,
                  count(*) FILTER (WHERE latest.action = 'NEEDS_MORE_INFO') AS needs_more_info
           FROM (
               SELECT DISTINCT ON (ca.case_id) ca.case_id, ca.action
               FROM case_actions ca
               WHERE ca.action IN (
                   'OUTCOME_CONFIRMED_FRAUD', 'OUTCOME_DISMISSED',
                   'OUTCOME_INSUFFICIENT_EVIDENCE', 'ESCALATE', 'NEEDS_MORE_INFO'
               )
               ORDER BY ca.case_id, ca.created_at DESC, ca.id DESC
           ) latest"""
    )
    return dict(row)


async def _decision_breakdown() -> list[dict]:
    rows = await state.db.rfetch(
        """SELECT c.risk_level, latest.action, count(*) AS decision_count
           FROM cases c
           JOIN LATERAL (
               SELECT ca.action
               FROM case_actions ca
               WHERE ca.case_id = c.case_id
                 AND ca.action IN (
                     'OUTCOME_CONFIRMED_FRAUD', 'OUTCOME_DISMISSED',
                     'OUTCOME_INSUFFICIENT_EVIDENCE', 'ESCALATE', 'NEEDS_MORE_INFO'
                 )
               ORDER BY ca.created_at DESC, ca.id DESC
               LIMIT 1
           ) latest ON true
           WHERE c.risk_level IN ('HIGH', 'MEDIUM', 'LOW')
           GROUP BY c.risk_level, latest.action"""
    )
    return [dict(row) for row in rows]


def can_update_outcome(status: CaseStatus | str, has_previous_outcome: bool) -> bool:
    status_value = status.value if isinstance(status, CaseStatus) else status
    if status_value in {CaseStatus.CLOSED.value, CaseStatus.CONFIRMED_SIMULATED.value}:
        return False
    if status_value in {CaseStatus.CONFIRMED_FRAUD.value, CaseStatus.DISMISSED.value}:
        return has_previous_outcome
    return True


class ActionRequest(BaseModel):
    action: AnalystAction
    note: str | None = Field(default=None, max_length=2000)


class ResolveRequest(BaseModel):
    decision: RiskLeadDecision
    note: str | None = Field(default=None, max_length=2000)


class ManualCaseRequest(BaseModel):
    txn_id: str = Field(min_length=1)
    risk_level: RiskLevel = RiskLevel.MEDIUM
    reason: str = Field(min_length=1, max_length=2000)


class ManualAssessmentUpdateRequest(BaseModel):
    risk_level: RiskLevel
    reason: str = Field(min_length=1, max_length=2000)


class AssignmentRequest(BaseModel):
    assigned_to: str | None = Field(default=None, max_length=200)


class OutcomeRequest(BaseModel):
    outcome: CaseOutcome
    note: str | None = Field(default=None, max_length=2000)


class BriefFeedbackRequest(BaseModel):
    brief_version: str = Field(min_length=1, max_length=128)
    useful: StrictBool
    note: str | None = Field(default=None, max_length=1000)


_RATEABLE_BRIEF_VERSION = """
    CASE WHEN b.status = 'READY' AND jsonb_typeof(b.brief) = 'object'
         THEN COALESCE(b.generation_id, 'legacy:' || b.case_id::text)
    END
"""


_CASE_PAGE_JOINS = """
    JOIN scoring_results s ON s.txn_id = c.txn_id
    JOIN transactions t ON t.txn_id = c.txn_id
    LEFT JOIN case_briefs b ON b.case_id = c.case_id
"""

_CASE_PAGE_FILTERS = """
    AND ($2::text IS NULL OR c.status = $2)
    AND ($3::text IS NULL OR ($3 = 'SCORED' AND s.status = 'SCORED')
         OR ($3 = 'UNSCORED' AND s.status <> 'SCORED'))
    AND ($4::text IS NULL OR t.payload_masked->>'category' = $4)
    AND ($5::double precision IS NULL OR s.calibrated_prob >= $5)
    AND ($6::double precision IS NULL OR s.calibrated_prob < $6)
    AND ($7::timestamptz IS NULL OR c.created_at >= $7::timestamptz)
    AND ($8::timestamptz IS NULL OR c.created_at < $8::timestamptz)
    AND ($9::text IS NULL OR ($9 = 'NONE' AND b.case_id IS NULL) OR b.status = $9)
"""

# A fixed ORDER BY per sort (not CASE WHEN $n ...) lets newest/oldest pages walk
# idx_cases_created and stop after LIMIT rows instead of sorting every case.
_CASE_PAGE_ORDER: dict[str, str] = {
    "newest": "c.created_at DESC, c.case_id DESC",
    "oldest": "c.created_at ASC, c.case_id ASC",
    "highest_score": "s.calibrated_prob DESC NULLS LAST, c.created_at DESC, c.case_id DESC",
    "lowest_score": "s.calibrated_prob ASC NULLS LAST, c.created_at DESC, c.case_id DESC",
}

_UNREVIEWED_CASES_ONLY = """
    AND NOT EXISTS (
        SELECT 1
        FROM case_actions ca
        WHERE ca.case_id = c.case_id
          AND ca.action IN (
              'OUTCOME_CONFIRMED_FRAUD', 'OUTCOME_DISMISSED',
              'OUTCOME_INSUFFICIENT_EVIDENCE', 'ESCALATE',
              'NEEDS_MORE_INFO', 'CONFIRM_SIMULATED'
          )
    )
"""


async def _read_case_page(
    risk_level, status, stream, merchant_type, score_band,
    received_from, received_before, evidence_status, sort, limit, offset, *,
    unreviewed_only: bool = False,
    escalated_only: bool = False,
):
    # These SQL fragments are fixed here. Request values remain bound parameters.
    if escalated_only:
        # Risk Lead queue: cases a risk analyst escalated, at any risk level, still
        # waiting for the lead's decision.
        columns = "c.created_at, s.calibrated_prob, s.model_version"
        risk_filter = "($1::text IS NULL OR c.risk_level = $1)"
        decision_filter = "AND c.status = 'ESCALATED'"
    elif unreviewed_only:
        columns = "c.created_at, s.calibrated_prob, s.model_version"
        risk_filter = """(($1::text IS NULL AND c.risk_level IN ('HIGH', 'MEDIUM'))
                        OR ($1::text IS NOT NULL AND c.risk_level = $1))"""
        decision_filter = _UNREVIEWED_CASES_ONLY
    else:
        columns = "c.assigned_to, c.created_at, s.calibrated_prob"
        risk_filter = "($1::text IS NULL OR c.risk_level = $1)"
        decision_filter = ""

    score_min, score_max = SCORE_BAND_BOUNDS[score_band] if score_band else (None, None)
    args = (risk_level, status, stream, merchant_type, score_min, score_max,
            received_from, received_before, evidence_status)
    criteria = f"{_CASE_PAGE_JOINS} WHERE {risk_filter} {_CASE_PAGE_FILTERS} {decision_filter}"
    rows = await state.db.rfetch(
        f"""SELECT c.case_id, c.run_number, c.txn_id, c.risk_level, c.status,
                  {columns}, b.status AS brief_status
           FROM cases c
           {criteria}
           ORDER BY {_CASE_PAGE_ORDER[sort]}
           LIMIT $10 OFFSET $11""",
        *args, limit, offset,
    )
    if stream is None and merchant_type is None and score_band is None and evidence_status is None:
        # No filter needs scoring_results, transactions or case_briefs, and every case has
        # its transaction (FK) and scoring row, so count the cases table alone.
        total = await state.db.rfetchval(
            f"""SELECT count(*) FROM cases c
                WHERE {risk_filter}
                  AND ($2::text IS NULL OR c.status = $2)
                  AND ($3::timestamptz IS NULL OR c.created_at >= $3::timestamptz)
                  AND ($4::timestamptz IS NULL OR c.created_at < $4::timestamptz)
                  {decision_filter}""",
            risk_level, status, received_from, received_before,
        )
    else:
        total = await state.db.rfetchval(f"SELECT count(*) FROM cases c {criteria}", *args)
    return rows, total


@router.get("")
async def list_cases(
    user: User = Depends(any_reviewer),
    risk_level: RiskLevel | None = None,
    status: CaseStatus | None = None,
    stream: ScoringStream | None = None,
    merchant_type: str | None = None,
    score_band: ScoreBand | None = None,
    received_from: datetime | None = None,
    received_before: datetime | None = None,
    evidence_status: EvidenceStatus | None = None,
    sort: SortOrder = "newest",
    limit: int = Query(50, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    """List review cases with server-side filters and selectable ordering."""
    rows, total = await _read_case_page(
        risk_level, status, stream, merchant_type, score_band,
        received_from, received_before, evidence_status, sort, limit, offset,
    )
    summary = await _case_summary()
    decision_summary = await _decision_summary()
    return {
        "items": [dict(r) for r in rows],
        "limit": limit,
        "offset": offset,
        "total": total,
        "decision_summary": decision_summary,
        **summary,
    }


@router.get("/analytics/transactions")
async def list_analytics_transactions(
    user: User = Depends(any_reviewer),
    risk_level: RiskLevel | None = None,
    status: CaseStatus | None = None,
    stream: ScoringStream | None = None,
    merchant_type: str | None = None,
    score_band: ScoreBand | None = None,
    received_from: datetime | None = None,
    received_before: datetime | None = None,
    evidence_status: EvidenceStatus | None = None,
    sort: SortOrder = "newest",
    limit: int = Query(50, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    rows, total = await _read_case_page(
        risk_level, status, stream, merchant_type, score_band,
        received_from, received_before, evidence_status, sort, limit, offset,
        # Analysts work every High/Medium case nobody has decided yet; the Risk Lead
        # only sees what analysts escalated.
        unreviewed_only=user.role == Role.ANALYST,
        escalated_only=user.role == Role.RISK_LEAD,
    )
    summary = await _case_summary()
    decision_summary = await _decision_summary()
    decision_breakdown = await _decision_breakdown() if user.role == Role.RISK_LEAD else []
    return {
        "items": [dict(r) for r in rows],
        "limit": limit,
        "offset": offset,
        "total": total,
        "decision_summary": dict(decision_summary),
        "decision_breakdown": decision_breakdown,
        **summary,
    }


async def _operations_summary():
    """Headline counts shared by the Risk Overview and admin System Monitoring."""
    return await state.db.rfetchrow(
        """SELECT count(*) FILTER (WHERE s.status = 'SCORED') AS total_scored,
                  count(*) FILTER (
                      WHERE s.status = 'SCORED' AND s.scored_at >= now() - interval '60 minutes'
                  ) AS scored_last_hour,
                  count(*) FILTER (
                      WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                  ) AS open_count,
                  count(*) FILTER (
                      WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                        AND c.risk_level = 'HIGH'
                  ) AS high_open,
                  count(*) FILTER (
                      WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                        AND c.risk_level = 'HIGH' AND c.created_at >= now() - interval '60 minutes'
                  ) AS high_open_last_hour,
                  count(*) FILTER (
                      WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                        AND c.risk_level = 'MEDIUM'
                  ) AS medium_open,
                  count(*) FILTER (
                      WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
                        AND c.risk_level = 'MEDIUM' AND c.created_at >= now() - interval '60 minutes'
                  ) AS medium_open_last_hour,
                  coalesce(avg(s.calibrated_prob) FILTER (WHERE s.status = 'SCORED'), 0) AS average_probability
           FROM scoring_results s
           LEFT JOIN cases c ON c.txn_id = s.txn_id"""
    )


@router.get("/analytics/operations-summary")
async def get_operations_summary(user: User = Depends(admin_only)):
    """The four headline KPIs (processed, open High/Medium, review rate) for System
    Monitoring, without the case lists of the analyst dashboard."""
    return {"summary": dict(await _operations_summary())}


@router.get("/analytics/dashboard")
async def get_dashboard_analytics(
    user: User = Depends(any_reviewer),
):
    summary = await _operations_summary()
    decision_breakdown = await _decision_breakdown() if user.role == Role.RISK_LEAD else []
    recent_cases = await state.db.rfetch(
        """SELECT c.case_id, c.txn_id, c.risk_level, c.status, c.created_at,
                  s.calibrated_prob,
                  t.payload_masked->>'merchant' AS merchant,
                  t.payload_masked->>'amt' AS amount
           FROM cases c
           JOIN scoring_results s ON s.txn_id = c.txn_id
           JOIN transactions t ON t.txn_id = c.txn_id
           WHERE c.status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
           ORDER BY s.calibrated_prob DESC NULLS LAST, c.created_at DESC
           LIMIT 6"""
    )
    return {
        "summary": dict(summary),
        "decision_breakdown": decision_breakdown,
        "recent_cases": [dict(row) for row in recent_cases],
    }


async def _query_prometheus_range(
    client: httpx.AsyncClient,
    query: str,
    start: float,
    end: float,
    step: int,
) -> list[dict[str, float]]:
    try:
        response = await client.get(
            "/api/v1/query_range",
            params={"query": query, "start": start, "end": end, "step": step},
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.exception("prometheus_range_query_failed")
        raise HTTPException(status_code=503, detail="ML metrics are unavailable") from exc

    if not isinstance(payload, dict) or payload.get("status") != "success":
        error = payload.get("error", "unknown error") if isinstance(payload, dict) else "invalid response"
        log.error("prometheus_range_query_rejected: %s", error)
        raise HTTPException(status_code=503, detail="ML metrics are unavailable")

    data = payload.get("data")
    result = data.get("result") if isinstance(data, dict) else None
    if not isinstance(result, list):
        log.error("prometheus_range_query_invalid_response")
        raise HTTPException(status_code=503, detail="ML metrics are unavailable")

    points = []
    try:
        for series in result:
            for timestamp, value in series["values"]:
                point = {"timestamp": float(timestamp), "value": float(value)}
                if math.isfinite(point["timestamp"]) and math.isfinite(point["value"]):
                    points.append(point)
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        log.exception("prometheus_range_query_invalid_samples")
        raise HTTPException(status_code=503, detail="ML metrics are unavailable") from exc
    return sorted(points, key=lambda point: point["timestamp"])


@router.get("/analytics/ml-operations")
async def get_ml_operations(
    user: User = Depends(admin_only),
    window_minutes: int = Query(60, ge=15, le=1440),
    chart_minutes: int = Query(15, ge=5, le=1440),
):
    """P95 card over ``window_minutes``; live charts over the last ``chart_minutes``.

    The charts are polled every few seconds, so they use a short range, a step of
    about 5 s and a short rate window: a 5-minute rate window made the lines trail
    real traffic by minutes (and keep showing load long after it stopped).
    """
    end = time.time()
    start = end - chart_minutes * 60
    step = max(5, chart_minutes * 60 // 180)              # ~180 points per chart
    rate_window = f"{max(30, 3 * step)}s"                 # >= 6 scrapes at 5 s
    settings = get_settings()

    try:
        async with httpx.AsyncClient(base_url=settings.prometheus_url, timeout=5) as client:
            latency, throughput = await asyncio.gather(
                # Model inference runs inside scoring-worker (stage "inference"); the
                # optional model-service profile is not scraped by Prometheus.
                _query_prometheus_range(
                    client,
                    "histogram_quantile(0.95, sum by (le) "
                    f"(rate(fraud_stage_seconds_bucket{{stage=\"inference\"}}[{rate_window}]))) * 1000",
                    start,
                    end,
                    step,
                ),
                _query_prometheus_range(
                    client,
                    f"sum(rate(fraud_stage_seconds_count{{stage=\"inference\"}}[{rate_window}]))",
                    start,
                    end,
                    step,
                ),
            )
    except httpx.HTTPError as exc:
        log.exception("prometheus_unavailable")
        raise HTTPException(status_code=503, detail="ML metrics are unavailable") from exc

    # End-to-end scoring latency recorded per transaction (validate -> features -> model ->
    # case written), the figure checked against the 500 ms core-processing target.
    processing = await state.db.rfetchrow(
        """SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms,
                  count(*) AS scored
           FROM scoring_results
           WHERE status = 'SCORED' AND latency_ms IS NOT NULL
             AND scored_at >= now() - make_interval(mins => $1)""",
        window_minutes,
    )
    p95 = processing["p95_ms"] if processing else None
    return {
        "window_minutes": window_minutes,
        "chart_minutes": chart_minutes,
        "step_seconds": step,
        "latency_p95_ms": latency,
        "throughput_rps": throughput,
        "processing_p95_ms": float(p95) if p95 is not None else None,
        "processing_scored": int(processing["scored"]) if processing else 0,
    }


@router.get("/classifications")
async def list_classifications(
    user: User = Depends(any_reviewer),
    decision: str | None = Query(
        None,
        pattern="^(CONFIRMED_FRAUD|DISMISSED|INSUFFICIENT_EVIDENCE|ESCALATE|NEEDS_MORE_INFO|CONFIRM_SIMULATED)$",
    ),
    search: str | None = Query(None, max_length=200),
    status: CaseStatus | None = None,
    stream: ScoringStream | None = None,
    merchant_type: str | None = None,
    score_band: ScoreBand | None = None,
    sort: SortOrder = "newest",
    limit: int = Query(50, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    """List the latest human classification or handoff action for each case."""
    score_min, score_max = SCORE_BAND_BOUNDS[score_band] if score_band else (None, None)
    action_filter = f"OUTCOME_{decision}" if decision in {
        "CONFIRMED_FRAUD", "DISMISSED", "INSUFFICIENT_EVIDENCE"
    } else decision
    rows = await state.db.rfetch(
        """WITH latest_actions AS (
               SELECT DISTINCT ON (ca.case_id)
                      ca.case_id, ca.action, ca.actor, ca.role, ca.note, ca.created_at
               FROM case_actions ca
               WHERE ca.action IN (
                   'OUTCOME_CONFIRMED_FRAUD', 'OUTCOME_DISMISSED',
                   'OUTCOME_INSUFFICIENT_EVIDENCE', 'ESCALATE',
                   'NEEDS_MORE_INFO', 'CONFIRM_SIMULATED'
               )
               ORDER BY ca.case_id, ca.created_at DESC, ca.id DESC
           )
           SELECT c.case_id, c.run_number, c.txn_id, c.risk_level, c.status,
                  s.calibrated_prob, latest.action, latest.actor, latest.role,
                  latest.note, latest.created_at AS decided_at,
                  t.payload_masked->>'merchant' AS merchant,
                  t.payload_masked->>'category' AS category,
                  t.payload_masked->>'amt' AS amount,
                  t.payload_masked->>'city' AS city,
                  t.payload_masked->>'state' AS region
           FROM cases c
           JOIN latest_actions latest ON latest.case_id = c.case_id
           JOIN transactions t ON t.txn_id = c.txn_id
           JOIN scoring_results s ON s.txn_id = c.txn_id
           WHERE ($1::text IS NULL OR latest.action = $1)
             AND ($2::text IS NULL OR position(lower($2) in lower(concat_ws(
                 ' ', c.case_id::text, c.txn_id, latest.actor,
                 t.payload_masked->>'merchant', t.payload_masked->>'category'
             ))) > 0)
             AND ($3::text IS NULL OR c.status = $3)
             AND ($4::text IS NULL OR ($4 = 'SCORED' AND s.status = 'SCORED')
                  OR ($4 = 'UNSCORED' AND s.status <> 'SCORED'))
             AND ($5::text IS NULL OR t.payload_masked->>'category' = $5)
             AND ($6::double precision IS NULL OR s.calibrated_prob >= $6)
             AND ($7::double precision IS NULL OR s.calibrated_prob < $7)
           ORDER BY CASE WHEN $8 = 'newest' THEN latest.created_at END DESC,
                    CASE WHEN $8 = 'oldest' THEN latest.created_at END ASC,
                    CASE WHEN $8 = 'highest_score' THEN s.calibrated_prob END DESC NULLS LAST,
                    CASE WHEN $8 = 'lowest_score' THEN s.calibrated_prob END ASC NULLS LAST,
                    latest.created_at DESC, c.case_id DESC
           LIMIT $9 OFFSET $10""",
        action_filter, search.strip() if search and search.strip() else None,
        status, stream, merchant_type, score_min, score_max, sort, limit, offset)
    total = await state.db.rfetchval(
        """WITH latest_actions AS (
               SELECT DISTINCT ON (ca.case_id) ca.case_id, ca.action, ca.actor
               FROM case_actions ca
               WHERE ca.action IN (
                   'OUTCOME_CONFIRMED_FRAUD', 'OUTCOME_DISMISSED',
                   'OUTCOME_INSUFFICIENT_EVIDENCE', 'ESCALATE',
                   'NEEDS_MORE_INFO', 'CONFIRM_SIMULATED'
               )
               ORDER BY ca.case_id, ca.created_at DESC, ca.id DESC
           )
           SELECT count(*)
           FROM latest_actions latest
           JOIN cases c ON c.case_id = latest.case_id
           JOIN transactions t ON t.txn_id = c.txn_id
           JOIN scoring_results s ON s.txn_id = c.txn_id
           WHERE ($1::text IS NULL OR latest.action = $1)
             AND ($2::text IS NULL OR position(lower($2) in lower(concat_ws(
                 ' ', c.case_id::text, c.txn_id, latest.actor,
                 t.payload_masked->>'merchant', t.payload_masked->>'category'
             ))) > 0)
             AND ($3::text IS NULL OR c.status = $3)
             AND ($4::text IS NULL OR ($4 = 'SCORED' AND s.status = 'SCORED')
                  OR ($4 = 'UNSCORED' AND s.status <> 'SCORED'))
             AND ($5::text IS NULL OR t.payload_masked->>'category' = $5)
             AND ($6::double precision IS NULL OR s.calibrated_prob >= $6)
             AND ($7::double precision IS NULL OR s.calibrated_prob < $7)""",
        action_filter, search.strip() if search and search.strip() else None,
        status, stream, merchant_type, score_min, score_max)
    decision_summary = await _decision_summary()
    return {
        "items": [dict(row) for row in rows],
        "limit": limit,
        "offset": offset,
        "total": total,
        "decision_summary": decision_summary,
    }


@router.get("/manual-review/queue")
async def list_manual_review_queue(
    user: User = Depends(any_reviewer),
    limit: int = Query(50, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    rows = await state.db.rfetch(
        """SELECT uq.txn_id, uq.reasons AS validation_errors, uq.created_at,
                  s.trace_id, t.payload_masked AS transaction
           FROM unscored_queue uq
           JOIN scoring_results s ON s.txn_id = uq.txn_id
           JOIN transactions t ON t.txn_id = uq.txn_id
           WHERE uq.status = 'PENDING'
             AND NOT EXISTS (SELECT 1 FROM cases c WHERE c.txn_id = uq.txn_id)
           ORDER BY uq.created_at DESC, uq.txn_id DESC
           LIMIT $1 OFFSET $2""",
        limit, offset)
    total = await state.db.rfetchval(
        """SELECT count(*)
           FROM unscored_queue uq
           WHERE uq.status = 'PENDING'
             AND NOT EXISTS (SELECT 1 FROM cases c WHERE c.txn_id = uq.txn_id)""")
    return {"items": [dict(row) for row in rows], "limit": limit, "offset": offset, "total": total}


@router.get("/manual-review/history")
async def list_manual_review_history(
    user: User = Depends(any_reviewer),
    limit: int = Query(50, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    rows = await state.db.rfetch(
        """SELECT c.case_id, uq.txn_id, uq.reasons AS validation_errors, c.created_at,
                  t.trace_id, t.payload_masked AS transaction, c.risk_level, c.status,
                  c.updated_at, c.assigned_to, assessment.reason
           FROM unscored_queue uq
           JOIN cases c ON c.txn_id = uq.txn_id
           JOIN transactions t ON t.txn_id = uq.txn_id
           LEFT JOIN LATERAL (
               SELECT detail->>'reason' AS reason
               FROM audit_log
               WHERE entity = 'case' AND entity_id = c.case_id::text
                 AND event IN ('case.manual_created', 'case.manual_assessment_updated')
               ORDER BY id DESC
               LIMIT 1
           ) assessment ON true
           WHERE uq.status = 'CASE_CREATED'
           ORDER BY c.updated_at DESC, c.case_id DESC
           LIMIT $1 OFFSET $2""",
        limit, offset)
    total = await state.db.rfetchval(
        """SELECT count(*)
           FROM unscored_queue uq
           JOIN cases c ON c.txn_id = uq.txn_id
           WHERE uq.status = 'CASE_CREATED'""")
    return {"items": [dict(row) for row in rows], "limit": limit, "offset": offset, "total": total}


@router.put("/manual-review/history/{case_id}")
async def update_manual_review_assessment(
    case_id: int,
    body: ManualAssessmentUpdateRequest,
    request: Request,
    user: User = Depends(require_roles(Role.ANALYST, Role.RISK_LEAD)),
):
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(422, "Lý do đánh giá không được để trống")
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    async with state.db.write_tx() as conn:
        current = await conn.fetchrow(
            """SELECT c.txn_id, c.risk_level, t.trace_id
               FROM cases c
               JOIN unscored_queue uq ON uq.txn_id = c.txn_id
               JOIN transactions t ON t.txn_id = c.txn_id
               WHERE c.case_id = $1 AND uq.status = 'CASE_CREATED'
               FOR UPDATE OF c""",
            case_id)
        if current is None:
            raise HTTPException(404, "Không tìm thấy đánh giá thủ công")
        previous_risk_level = current["risk_level"]
        await conn.execute(
            "UPDATE cases SET risk_level=$2, updated_at=now() WHERE case_id=$1",
            case_id, body.risk_level.value)
        await write_audit(
            conn, actor=user.username, event="case.manual_assessment_updated",
            entity="case", entity_id=case_id,
            detail={
                "previous_risk_level": previous_risk_level,
                "risk_level": body.risk_level.value,
                "reason": reason,
            },
            trace_id=trace_id)

    if previous_risk_level != body.risk_level.value:
        if body.risk_level == RiskLevel.LOW:
            await state.db.wexec("DELETE FROM case_briefs WHERE case_id=$1", case_id)
        else:
            await enqueue_brief(
                case_id=case_id,
                txn_id=current["txn_id"],
                level=body.risk_level,
                trace_id=current["trace_id"] or trace_id,
                regenerate=True,
                requested_by=user.username,
            )
    return {
        "case_id": case_id,
        "txn_id": current["txn_id"],
        "risk_level": body.risk_level,
        "reason": reason,
    }


@router.get("/brief-reviews")
async def list_brief_reviews(
    user: User = Depends(any_reviewer),
    useful: bool = True,
    limit: int = Query(50, ge=1, le=50),
    offset: int = Query(0, ge=0),
):
    """List saved ratings for a group, including ratings of earlier brief versions."""
    row = await state.db.rfetchrow(
        f"""WITH page AS (
               SELECT case_id, generation, reviewer, note, updated_at
               FROM brief_feedback
               WHERE useful = $1
               ORDER BY updated_at DESC, case_id DESC, generation, reviewer
               LIMIT $2 OFFSET $3
           )
           SELECT count(*) FILTER (WHERE useful) AS useful_count,
                  count(*) FILTER (WHERE NOT useful) AS not_useful_count,
                  COALESCE((
                      SELECT jsonb_agg(review ORDER BY review.reviewed_at DESC,
                                       review.case_id DESC, review.brief_version, review.reviewer)
                      FROM (
                          SELECT c.case_id, c.run_number, c.txn_id, c.risk_level,
                                 page.generation AS brief_version, page.reviewer, page.note,
                                 page.updated_at AS reviewed_at,
                                 COALESCE(page.generation = ({_RATEABLE_BRIEF_VERSION}), false) AS current_version
                          FROM page
                          JOIN cases c ON c.case_id = page.case_id
                          LEFT JOIN case_briefs b ON b.case_id = page.case_id
                      ) review
                  ), '[]'::jsonb) AS items
           FROM brief_feedback""", useful, limit, offset)
    return dict(row)


@router.get("/{case_id}")
async def get_case(case_id: int, user: User = Depends(any_reviewer)):
    row = await state.db.rfetchrow(
        f"""SELECT c.case_id, c.run_number, c.txn_id, c.risk_level, c.status,
                  c.assigned_to, c.created_at, c.updated_at,
                  t.payload_masked AS transaction, t.data_version, t.trace_id,
                  s.status AS scoring_status, s.validation_errors,
                  s.raw_model_score, s.calibrated_prob, s.model_version, s.threshold_config_version,
                  s.features, s.explanations,
                  b.status AS brief_status, b.brief, b.citations, b.attempts AS brief_attempts, b.last_error,
                  b.model_name AS brief_model, b.prompt_version, b.playbook_version,
                  current_brief.version AS brief_feedback_version,
                  CASE WHEN f.reviewer IS NOT NULL
                       THEN jsonb_build_object('useful', f.useful, 'note', f.note) END AS brief_feedback
           FROM cases c
           JOIN transactions t ON t.txn_id = c.txn_id
           JOIN scoring_results s ON s.txn_id = c.txn_id
           LEFT JOIN case_briefs b ON b.case_id = c.case_id
           LEFT JOIN LATERAL (SELECT {_RATEABLE_BRIEF_VERSION} AS version) current_brief ON true
           LEFT JOIN brief_feedback f ON f.case_id = c.case_id
                AND f.generation = current_brief.version AND f.reviewer = $2
           WHERE c.case_id = $1""", case_id, user.username)
    if row is None:
        raise HTTPException(404, "Không tìm thấy case")
    actions = await state.db.rfetch(
        "SELECT actor, role, action, note, created_at FROM case_actions WHERE case_id=$1 ORDER BY id", case_id)
    return {**dict(row), "actions": [dict(a) for a in actions]}


@router.put("/{case_id}/brief/feedback")
async def save_brief_feedback(case_id: int, body: BriefFeedbackRequest, request: Request,
                              user: User = Depends(any_reviewer)):
    note = (body.note or "").strip() or None
    async with state.db.write_tx() as conn:
        # Serialize with regeneration so the vote applies to the brief that was viewed.
        version = await conn.fetchval(
            f"SELECT {_RATEABLE_BRIEF_VERSION} FROM case_briefs b WHERE b.case_id = $1 FOR UPDATE", case_id)
        if version is None:
            if not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM cases WHERE case_id = $1)", case_id):
                raise HTTPException(404, "Case not found.")
            raise HTTPException(409, "Feedback is available when the brief is ready.")
        if version != body.brief_version:
            raise HTTPException(409, "The brief has changed. Reopen the case to rate the latest brief.")
        await conn.execute(
            """INSERT INTO brief_feedback (case_id, generation, reviewer, useful, note)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (case_id, generation, reviewer) DO UPDATE
                   SET useful = EXCLUDED.useful, note = EXCLUDED.note, updated_at = now()""",
            case_id, version, user.username, body.useful, note)
        await write_audit(conn, actor=user.username, event="brief.feedback_saved", entity="case",
                          entity_id=case_id, detail={"brief_version": version, "useful": body.useful},
                          trace_id=request.headers.get("x-request-id") or uuid4().hex)
    return {"useful": body.useful, "note": note}


@router.post("/manual", status_code=201)
async def create_manual_case(body: ManualCaseRequest, request: Request,
                             user: User = Depends(require_roles(Role.ANALYST, Role.RISK_LEAD))):
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    async with state.db.write_tx() as conn:
        txn = await conn.fetchrow(
            "SELECT txn_id FROM transactions WHERE txn_id=$1", body.txn_id)
        if txn is None:
            raise HTTPException(404, "Không tìm thấy giao dịch")
        existing = await conn.fetchrow(
            "SELECT case_id FROM cases WHERE txn_id=$1", body.txn_id)
        if existing is not None:
            raise HTTPException(409, f"Giao dịch đã có case #{existing['case_id']}")
        case_id = await conn.fetchval(
            """INSERT INTO cases (txn_id, risk_level, assigned_to)
               VALUES ($1,$2,$3) RETURNING case_id""",
            body.txn_id, body.risk_level.value, user.username)
        await conn.execute(
            "UPDATE unscored_queue SET status='CASE_CREATED' WHERE txn_id=$1 AND status='PENDING'",
            body.txn_id)
        await write_audit(
            conn, actor=user.username, event="case.manual_created", entity="case",
            entity_id=case_id, detail={"txn_id": body.txn_id, "reason": body.reason},
            trace_id=trace_id)
    if body.risk_level != RiskLevel.LOW:
        await enqueue_brief(case_id=case_id, txn_id=body.txn_id, level=body.risk_level,
                            trace_id=trace_id, requested_by=user.username)
    return {"case_id": case_id, "txn_id": body.txn_id, "status": CaseStatus.OPEN}


@router.post("/{case_id}/notes", status_code=201)
async def add_case_note(case_id: int, body: ActionRequest, request: Request,
                        user: User = Depends(require_roles(Role.ANALYST, Role.RISK_LEAD))):
    if not body.note:
        raise HTTPException(422, "Note không được để trống")
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    async with state.db.write_tx() as conn:
        exists = await conn.fetchval("SELECT 1 FROM cases WHERE case_id=$1", case_id)
        if exists is None:
            raise HTTPException(404, "Không tìm thấy case")
        await conn.execute(
            """INSERT INTO case_actions (case_id, actor, role, action, note)
               VALUES ($1,$2,$3,'NOTE',$4)""",
            case_id, user.username, user.role.value, body.note)
        await write_audit(conn, actor=user.username, event="case.note_added",
                          entity="case", entity_id=case_id, detail={"note": body.note},
                          trace_id=trace_id)
    return {"case_id": case_id, "action": "NOTE", "note": body.note}


@router.put("/{case_id}/assign")
async def assign_case(case_id: int, body: AssignmentRequest, request: Request,
                      user: User = Depends(require_roles(Role.ANALYST, Role.RISK_LEAD))):
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    async with state.db.write_tx() as conn:
        row = await conn.fetchrow(
            "UPDATE cases SET assigned_to=$2, updated_at=now() WHERE case_id=$1 RETURNING case_id, assigned_to",
            case_id, body.assigned_to)
        if row is None:
            raise HTTPException(404, "Không tìm thấy case")
        await write_audit(conn, actor=user.username, event="case.assigned",
                          entity="case", entity_id=case_id,
                          detail={"assigned_to": body.assigned_to}, trace_id=trace_id)
    return dict(row)


@router.put("/{case_id}/outcome")
async def set_case_outcome(case_id: int, body: OutcomeRequest, request: Request,
                           user: User = Depends(require_roles(Role.ANALYST, Role.RISK_LEAD))):
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    new_status = OUTCOME_TO_STATUS[body.outcome]
    async with state.db.write_tx() as conn:
        current = await conn.fetchrow(
            "SELECT status FROM cases WHERE case_id=$1 FOR UPDATE", case_id)
        if current is None:
            raise HTTPException(404, "Không tìm thấy case")
        previous_outcome = await conn.fetchval(
            """SELECT action FROM case_actions
               WHERE case_id=$1 AND action = ANY($2::text[])
               ORDER BY id DESC LIMIT 1""",
            case_id, list(OUTCOME_ACTIONS))
        if not can_update_outcome(current["status"], previous_outcome is not None):
            raise HTTPException(409, "Case đã có kết quả cuối cùng")
        await conn.execute(
            """UPDATE cases SET status=$2, updated_at=now(), assigned_to=COALESCE(assigned_to,$3)
               WHERE case_id=$1""",
            case_id, new_status.value, user.username)
        await conn.execute(
            """INSERT INTO case_actions (case_id, actor, role, action, note)
               VALUES ($1,$2,$3,$4,$5)""",
            case_id, user.username, user.role.value, f"OUTCOME_{body.outcome.value}", body.note)
        await write_audit(conn, actor=user.username,
                          event="case.outcome_revised" if previous_outcome else "case.outcome_set",
                          entity="case", entity_id=case_id,
                          detail={"outcome": body.outcome.value, "previous_outcome": previous_outcome,
                                  "status": new_status.value},
                          trace_id=trace_id)
    return {"case_id": case_id, "outcome": body.outcome.value, "status": new_status}


@router.post("/{case_id}/actions")
async def act_on_case(case_id: int, body: ActionRequest, request: Request,
                      user: User = Depends(require_roles(Role.ANALYST))):
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    new_status = ACTION_TO_STATUS[body.action]
    async with state.db.write_tx() as conn:
        row = await conn.fetchrow(
            """UPDATE cases SET status=$2, updated_at=now(), assigned_to=COALESCE(assigned_to,$3)
               WHERE case_id=$1
                 AND status NOT IN ('CLOSED', 'DISMISSED', 'CONFIRMED_FRAUD', 'CONFIRMED_SIMULATED')
               RETURNING case_id""",
            case_id, new_status.value, user.username)
        if row is None:
            raise HTTPException(409, "Case không tồn tại hoặc đã đóng")
        await conn.execute(
            "INSERT INTO case_actions (case_id, actor, role, action, note) VALUES ($1,$2,$3,$4,$5)",
            case_id, user.username, user.role.value, body.action.value, body.note)
        await write_audit(conn, actor=user.username, event=f"case.{body.action.value.lower()}",
                          entity="case", entity_id=case_id, detail={"note": body.note, "new_status": new_status},
                          trace_id=trace_id)
    return {"case_id": case_id, "status": new_status}


@router.post("/{case_id}/resolve")
async def resolve_case(case_id: int, body: ResolveRequest, request: Request,
                       user: User = Depends(require_roles(Role.RISK_LEAD))):
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    new_status = CaseStatus.CLOSED if body.decision == RiskLeadDecision.CLOSE else CaseStatus.RETURNED
    async with state.db.write_tx() as conn:
        row = await conn.fetchrow(
            "UPDATE cases SET status=$2, updated_at=now() WHERE case_id=$1 AND status='ESCALATED' RETURNING case_id",
            case_id, new_status.value)
        if row is None:
            raise HTTPException(409, "Chỉ xử lý được case đang ở trạng thái ESCALATED")
        await conn.execute(
            "INSERT INTO case_actions (case_id, actor, role, action, note) VALUES ($1,$2,$3,$4,$5)",
            case_id, user.username, user.role.value, body.decision.value, body.note)
        await write_audit(conn, actor=user.username, event=f"case.{body.decision.value.lower()}",
                          entity="case", entity_id=case_id, detail={"note": body.note}, trace_id=trace_id)
    return {"case_id": case_id, "status": new_status}


@router.post("/{case_id}/brief:regenerate", status_code=202)
async def regenerate_brief(case_id: int, request: Request,
                           user: User = Depends(require_roles(Role.ANALYST, Role.RISK_LEAD))):
    """Analyst tạo lại brief. Giới hạn số lần/giờ để bảo vệ ngân sách token."""
    trace_id = request.headers.get("x-request-id") or uuid4().hex
    row = await state.db.wfetchrow("SELECT txn_id, risk_level FROM cases WHERE case_id=$1", case_id)
    if row is None:
        raise HTTPException(404, "Không tìm thấy case")
    level = RiskLevel(row["risk_level"])
    if level == RiskLevel.LOW:
        raise HTTPException(409, "Chỉ tạo brief cho case MEDIUM hoặc HIGH")

    key = f"regen:{case_id}"
    count = await state.redis.incr(key)
    if count == 1:
        await state.redis.expire(key, 3600)
    if count > state.settings.regen_limit_per_hour:
        raise HTTPException(429, "Đã vượt giới hạn tạo lại brief cho case này")

    env = await enqueue_brief(case_id=case_id, txn_id=row["txn_id"], level=level,
                              trace_id=trace_id, regenerate=True, requested_by=user.username)
    async with state.db.write_tx() as conn:
        await write_audit(conn, actor=user.username, event="brief.regenerate", entity="case",
                          entity_id=case_id, detail={"job_id": env.job_id}, trace_id=trace_id)
    return {"case_id": case_id, "job_id": env.job_id, "brief_status": "PENDING"}
