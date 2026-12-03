"""Quản trị: cấu hình ngưỡng phân luồng (có version) và theo dõi hàng đợi."""
from __future__ import annotations

import re

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from fraud_common.config import get_settings
from fraud_common.faults import (
    MAX_LATENCY_MS,
    clear_config,
    clear_llm_config,
    read_config,
    read_llm_config,
    write_config,
    write_llm_config,
)
from fraud_common.schemas import Role

from ..audit import write_audit
from ..auth import User, hash_password, require_roles, simulator_or_admin
from ..state import state

router = APIRouter(prefix="/admin", tags=["admin"])
admin_only = require_roles(Role.ADMIN)
audit_reader = require_roles(Role.RISK_LEAD, Role.ADMIN)


class ThresholdUpdate(BaseModel):
    low_max: float
    high_min: float

    @model_validator(mode="after")
    def _check(self):
        if not (0 < self.low_max <= self.high_min < 1):
            raise ValueError("Yêu cầu 0 < low_max <= high_min < 1")
        return self


@router.get("/threshold-config")
async def get_threshold(_: User = Depends(admin_only)):
    row = await state.db.rfetchrow(
        "SELECT version, low_max, high_min, created_by, created_at FROM threshold_configs WHERE active")
    return dict(row) if row else {}


@router.put("/threshold-config")
async def put_threshold(body: ThresholdUpdate, user: User = Depends(admin_only)):
    """Tạo version mới và kích hoạt. Scoring Worker nhận version mới sau tối đa THRESHOLD_CACHE_TTL_S giây."""
    async with state.db.write_tx() as conn:
        await conn.execute("UPDATE threshold_configs SET active=false WHERE active")
        row = await conn.fetchrow(
            """INSERT INTO threshold_configs (low_max, high_min, active, created_by)
               VALUES ($1,$2,true,$3) RETURNING version""", body.low_max, body.high_min, user.username)
        await write_audit(conn, actor=user.username, event="threshold.update", entity="threshold_config",
                          entity_id=row["version"], detail=body.model_dump())
    return {"version": row["version"], **body.model_dump()}


@router.get("/queues")
async def queue_stats(_: User = Depends(admin_only)):
    if state.ml_queue is None:
        raise HTTPException(503, "Chưa sẵn sàng")
    return {
        "ml_jobs": (await state.ml_queue.depth())["ready"],
        "llm_jobs": (await state.llm_queue.depth())["ready"],
        "case_events": (await state.events_queue.depth())["ready"],
    }


class AccountCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    display_name: str = Field(min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=254)
    role: Role
    password: str = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def valid_username(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,49}", normalized):
            raise ValueError("Username may contain lowercase letters, numbers, ., _, and -")
        return normalized

    @field_validator("display_name")
    @classmethod
    def non_empty_display_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Display name cannot be empty")
        return value

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Invalid email address")
        return normalized


class AccountStatusUpdate(BaseModel):
    active: bool


@router.get("/users")
async def list_users(
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(admin_only),
):
    search = search.strip() if search else None
    rows = await state.db.rfetch(
        """SELECT user_id, username, email, display_name, role, active, created_at
           FROM users
           WHERE $1::text IS NULL
              OR username ILIKE '%' || $1 || '%'
              OR display_name ILIKE '%' || $1 || '%'
              OR email ILIKE '%' || $1 || '%'
           ORDER BY created_at DESC, user_id DESC LIMIT $2 OFFSET $3""",
        search, limit, offset,
    )
    total = await state.db.rfetchval(
        """SELECT count(*) FROM users
           WHERE $1::text IS NULL
              OR username ILIKE '%' || $1 || '%'
              OR display_name ILIKE '%' || $1 || '%'
              OR email ILIKE '%' || $1 || '%'""",
        search,
    )
    return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


@router.post("/users", status_code=201)
async def create_user(body: AccountCreate, user: User = Depends(admin_only)):
    email = str(body.email).strip().lower() if body.email else None
    async with state.db.write_tx() as conn:
        try:
            row = await conn.fetchrow(
                """INSERT INTO users (username, email, display_name, password_hash, role, active, email_verified)
                   VALUES ($1,$2,$3,$4,$5,true,true)
                   RETURNING user_id, username, email, display_name, role, active, created_at""",
                body.username, email, body.display_name, hash_password(body.password), body.role.value,
            )
        except asyncpg.UniqueViolationError as exc:
            raise HTTPException(409, "Username or email already exists") from exc
        await write_audit(
            conn, actor=user.username, event="account.created", entity="user",
            entity_id=row["user_id"], detail={"username": body.username, "role": body.role.value},
        )
    return dict(row)


@router.patch("/users/{user_id}/status")
async def update_user_status(
    user_id: int,
    body: AccountStatusUpdate,
    user: User = Depends(admin_only),
):
    async with state.db.write_tx() as conn:
        active_admins = await conn.fetch(
            "SELECT user_id FROM users WHERE role='admin' AND active=true ORDER BY user_id FOR UPDATE"
        )
        target = await conn.fetchrow(
            "SELECT user_id, username, role, active FROM users WHERE user_id=$1 FOR UPDATE",
            user_id,
        )
        if target is None:
            raise HTTPException(404, "Account not found")
        if target["active"] == body.active:
            return {"user_id": user_id, "active": body.active}
        if not body.active:
            if target["username"] == user.username:
                raise HTTPException(409, "You cannot lock your own account")
            if target["role"] == Role.ADMIN.value and len(active_admins) <= 1:
                raise HTTPException(409, "Cannot lock the last active administrator")
        await conn.execute("UPDATE users SET active=$2 WHERE user_id=$1", user_id, body.active)
        await write_audit(
            conn, actor=user.username,
            event="account.unlocked" if body.active else "account.locked",
            entity="user", entity_id=user_id,
            detail={"username": target["username"]},
        )
    return {"user_id": user_id, "active": body.active}


@router.get("/login-history")
async def login_history(
    username: str | None = Query(default=None, max_length=50),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(admin_only),
):
    username = username.strip().lower() if username else None
    rows = await state.db.rfetch(
        """SELECT id, username, role, success, occurred_at
           FROM login_history
           WHERE $1::text IS NULL OR username ILIKE '%' || $1 || '%'
           ORDER BY occurred_at DESC, id DESC LIMIT $2 OFFSET $3""",
        username, limit, offset,
    )
    total = await state.db.rfetchval(
        """SELECT count(*) FROM login_history
           WHERE $1::text IS NULL OR username ILIKE '%' || $1 || '%'""",
        username,
    )
    return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/audit-log")
async def audit_log(
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(audit_reader),
):
    search = search.strip() if search else None
    rows = await state.db.rfetch(
        """SELECT id, ts, actor, event, entity, entity_id, detail, trace_id
           FROM audit_log
           WHERE $1::text IS NULL
              OR actor ILIKE '%' || $1 || '%'
              OR event ILIKE '%' || $1 || '%'
              OR entity ILIKE '%' || $1 || '%'
              OR entity_id ILIKE '%' || $1 || '%'
           ORDER BY ts DESC, id DESC LIMIT $2 OFFSET $3""",
        search, limit, offset,
    )
    total = await state.db.rfetchval(
        """SELECT count(*) FROM audit_log
           WHERE $1::text IS NULL
              OR actor ILIKE '%' || $1 || '%'
              OR event ILIKE '%' || $1 || '%'
              OR entity ILIKE '%' || $1 || '%'
              OR entity_id ILIKE '%' || $1 || '%'""",
        search,
    )
    return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


class FaultInjectionUpdate(BaseModel):
    ml_failure_rate: float | None = Field(None, ge=0, le=1)
    ml_latency_ms: float | None = Field(None, ge=0, le=MAX_LATENCY_MS)
    llm_failure_rate: float | None = Field(None, ge=0, le=1)
    llm_latency_ms: float | None = Field(None, ge=0, le=MAX_LATENCY_MS)


def _fault_response(config, llm_config) -> dict:
    s = get_settings()
    return {**config.as_dict(), "enabled": s.fault_injection_enabled,
            "ml_job_timeout_ms": s.ml_job_timeout_s * 1000, "ml_max_attempts": s.ml_max_attempts,
            "llm": llm_config.as_dict(), "llm_job_timeout_ms": s.llm_job_timeout_s * 1000,
            "llm_max_attempts": s.llm_max_attempts}


@router.get("/fault-injection")
async def get_fault_injection(_: User | str = Depends(simulator_or_admin)):
    return _fault_response(await read_config(state.redis), await read_llm_config(state.redis))


@router.put("/fault-injection")
async def put_fault_injection(body: FaultInjectionUpdate, actor: User | str = Depends(simulator_or_admin)):
    """Make the scoring worker slow or fail on purpose (requirement 2.2, FR-07 tests).

    Failed attempts are retried; after ML_MAX_ATTEMPTS the transaction becomes
    MANUAL_FALLBACK_UNSCORED. Latency above ML_JOB_TIMEOUT_S causes timeouts.
    """
    if not get_settings().fault_injection_enabled:
        raise HTTPException(403, "Fault injection is disabled (FAULT_INJECTION_ENABLED=false).")
    actor_name = actor if isinstance(actor, str) else actor.username
    config = await read_config(state.redis)
    if body.ml_failure_rate is not None or body.ml_latency_ms is not None:
        config = await write_config(
            state.redis,
            config.failure_rate if body.ml_failure_rate is None else body.ml_failure_rate,
            config.latency_ms if body.ml_latency_ms is None else body.ml_latency_ms,
            actor_name,
        )
    llm_config = await read_llm_config(state.redis)
    if body.llm_failure_rate is not None or body.llm_latency_ms is not None:
        llm_config = await write_llm_config(
            state.redis,
            llm_config.failure_rate if body.llm_failure_rate is None else body.llm_failure_rate,
            llm_config.latency_ms if body.llm_latency_ms is None else body.llm_latency_ms,
            actor_name,
        )
    async with state.db.write_tx() as conn:
        await write_audit(conn, actor=actor_name, event="fault_injection.update", entity="fault_injection",
                          entity_id="ml", detail=body.model_dump())
    return _fault_response(config, llm_config)


@router.delete("/fault-injection")
async def delete_fault_injection(actor: User | str = Depends(simulator_or_admin)):
    config = await clear_config(state.redis)
    llm_config = await clear_llm_config(state.redis)
    actor_name = actor if isinstance(actor, str) else actor.username
    async with state.db.write_tx() as conn:
        await write_audit(conn, actor=actor_name, event="fault_injection.clear", entity="fault_injection",
                          entity_id="ml", detail={})
    return _fault_response(config, llm_config)
