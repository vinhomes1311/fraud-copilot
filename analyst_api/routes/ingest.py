"""Luồng 1 (Hot Path), phía tiếp nhận: Simulator -> Nginx -> API -> Redis ml_jobs."""
from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from fraud_common.data_version import normalize_data_version
from fraud_common.metrics import LABEL_LEAK_DROPPED, LABELS_RECEIVED
from fraud_common.schemas import JOB_SCORE_TRANSACTION, JobEnvelope, Role, ScoreTransactionPayload

from ..audit import write_audit
from ..auth import require_roles, require_simulator, simulator_or_admin, simulator_or_reviewer
from ..state import state

router = APIRouter(tags=["ingest"])


async def _enqueue_transaction(body: dict, trace_id: str | None = None,
                               data_version: str | None = None):
    txn_id = str(body.get("trans_num") or uuid4().hex)
    trace_id = trace_id or uuid4().hex

    depth = await state.redis.zcard(state.ml_queue.ready)
    if depth >= state.settings.max_ml_queue_depth:
        return JSONResponse({"detail": "ML queue đầy, thử lại sau"}, status_code=429,
                            headers={"Retry-After": "1"})

    if not await state.redis.set(f"idem:txn:{txn_id}", "1", nx=True, ex=3600):
        return JSONResponse({"txn_id": txn_id, "status": "DUPLICATE"}, status_code=200)
    env = JobEnvelope(
        job_type=JOB_SCORE_TRANSACTION, priority=0, trace_id=trace_id,
        payload=ScoreTransactionPayload(txn_id=txn_id, raw=body,
                                        data_version=data_version).model_dump(mode="json"))
    try:
        await state.ml_queue.publish(env)
    except Exception:
        await state.redis.delete(f"idem:txn:{txn_id}")
        raise HTTPException(503, "Không đẩy được job vào hàng đợi")
    return {"txn_id": txn_id, "job_id": env.job_id, "trace_id": trace_id, "status": "QUEUED"}


@router.post("/transactions", status_code=202, dependencies=[Depends(require_simulator)])
async def ingest_transaction(request: Request):
    """Nhận giao dịch thô, KHÔNG validate nghiệp vụ ở đây (Scoring Module làm việc đó - FR-01).
    API chỉ: chặn lộ nhãn, chống trùng, backpressure, gắn trace_id rồi đẩy vào Redis."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Body không phải JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "Body phải là JSON object")

    # Chống lộ nhãn: nhãn thật không được đi vào luồng suy luận
    if "is_fraud" in body:
        body.pop("is_fraud")
        LABEL_LEAK_DROPPED.inc()

    data_version = normalize_data_version(request.headers.get("x-data-version"))
    return await _enqueue_transaction(
        body,
        request.headers.get("x-request-id"),
        data_version=data_version,
    )


@router.get("/fault-lab/config")
async def fault_lab_config():
    return {"enabled": state.settings.enable_fault_lab}

@router.post("/fault-lab/transactions", status_code=202, dependencies=[Depends(require_roles(Role.ADMIN))])
async def ingest_fault_lab_transaction(request: Request):
    if not state.settings.enable_fault_lab:
        raise HTTPException(404, "Fault Lab is disabled.")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Request body must be valid JSON.")
    if not isinstance(body, dict):
        raise HTTPException(400, "Request body must be a JSON object.")
    # Label leakage test: the API must strip the ground-truth label before the job
    # reaches scoring. The response says so, letting the demo show the label never
    # reached the model.
    label_leak = "is_fraud" in body
    leaked_label = body.pop("is_fraud", None)
    if label_leak:
        LABEL_LEAK_DROPPED.inc()

    txn_id = f"fault-lab-{uuid4().hex}"
    body["trans_num"] = txn_id
    queued = await _enqueue_transaction(body, request.headers.get("x-request-id"))
    if label_leak and isinstance(queued, dict):
        queued = {**queued, "label_leak_dropped": True, "leaked_label": leaked_label}
    return queued


@router.get("/transactions/{txn_id}/result", dependencies=[Depends(simulator_or_reviewer)])
async def get_result(txn_id: str):
    """Hỏi kết quả chấm điểm (bất đồng bộ). 202 nếu chưa xong."""
    row = await state.db.rfetchrow(
        """SELECT s.txn_id, s.status, s.risk_level, s.calibrated_prob, s.model_version,
                  s.threshold_config_version, s.latency_ms, s.validation_errors, s.trace_id, c.case_id
           FROM scoring_results s LEFT JOIN cases c ON c.txn_id = s.txn_id WHERE s.txn_id = $1""", txn_id)
    if row is None:
        return JSONResponse({"txn_id": txn_id, "status": "PENDING"}, status_code=202)
    return dict(row)


# ------------------------------------------------------- delayed ground truth
MAX_LABEL_BATCH = 5000

LABEL_UPSERT = """INSERT INTO ground_truth_labels (txn_id, is_fraud, label_source) VALUES ($1,$2,$3)
    ON CONFLICT (txn_id) DO UPDATE SET is_fraud=EXCLUDED.is_fraud, label_source=EXCLUDED.label_source"""


class GroundTruthLabel(BaseModel):
    txn_id: str = Field(min_length=1, max_length=128)
    is_fraud: bool


class LabelBatch(BaseModel):
    labels: list[GroundTruthLabel] = Field(min_length=1, max_length=MAX_LABEL_BATCH)
    source: str = Field("simulator", min_length=1, max_length=64)


@router.post("/labels", status_code=202)
async def ingest_labels(body: LabelBatch, actor: str = Depends(simulator_or_admin)):
    """Nhãn thật về trễ (ASM-03). Chỉ dùng cho đánh giá online: lưu vào bảng riêng
    mà scoring và LLM không đọc, nên không ảnh hưởng tới kết quả đã chấm."""
    async with state.db.write_tx() as conn:
        frauds = await store_labels(conn, [(item.txn_id, item.is_fraud) for item in body.labels],
                                    actor=actor, source=body.source)
    return {"received": len(body.labels), "frauds": frauds}


async def store_labels(conn, labels: list[tuple[str, bool]], *, actor: str, source: str) -> int:
    """Upsert ``(txn_id, is_fraud)`` pairs and audit the batch; returns the fraud count."""
    frauds = sum(label for _, label in labels)
    await conn.executemany(LABEL_UPSERT, [(txn_id, label, source) for txn_id, label in labels])
    await write_audit(conn, actor=actor, event="labels.received", entity="ground_truth_labels",
                      entity_id=source, detail={"count": len(labels), "frauds": frauds})
    LABELS_RECEIVED.labels("fraud").inc(frauds)
    LABELS_RECEIVED.labels("legit").inc(len(labels) - frauds)
    return frauds
