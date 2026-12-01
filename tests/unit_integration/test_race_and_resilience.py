"""Race, transaction and outage tests for the three highest-risk failure modes."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from fraud_common.resilience import CircuitBreaker, CircuitOpenError
from llm_worker.fallback import rule_based_brief


ROOT = Path(__file__).resolve().parents[2]


class ScopedDatabase:
    def __init__(self, url: str, schema: str):
        self.url = url
        self.schema = schema
        self.write = None
        self.read = None

    async def connect(self):
        from fraud_common.db import _init_conn

        self.write = await asyncpg.create_pool(
            self.url, min_size=1, max_size=6, statement_cache_size=0,
            init=_init_conn, server_settings={"search_path": self.schema})
        self.read = self.write

    @asynccontextmanager
    async def write_tx(self):
        async with self.write.acquire() as conn:
            async with conn.transaction():
                yield conn

    async def wexec(self, sql, *args):
        return await self.write.execute(sql, *args)

    async def wfetchrow(self, sql, *args):
        return await self.write.fetchrow(sql, *args)


async def scoped_postgres():
    db_url = os.environ["FRAUD_TEST_DB_URL"]
    admin = await asyncpg.connect(db_url)
    schema = "race_" + uuid4().hex
    await admin.execute(f'CREATE SCHEMA "{schema}"')
    await admin.execute(f'SET search_path TO "{schema}"')
    await admin.execute((ROOT / "db/init.sql").read_text(encoding="utf-8"))
    db = ScopedDatabase(db_url, schema)
    await db.connect()
    return admin, db, schema


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("FRAUD_TEST_DB_URL"),
    reason="Set FRAUD_TEST_DB_URL to a disposable PostgreSQL database",
)
async def test_postgres_concurrent_attempt_fencing_allows_one_generation():
    admin, db, schema = await scoped_postgres()
    try:
        await db.wexec(
            "INSERT INTO transactions (txn_id, payload_masked) VALUES ('txn-race', $1)",
            {"amt": 100, "merchant": "test", "category": "test"},
        )
        await db.wexec(
            """INSERT INTO scoring_results
               (txn_id, status, calibrated_prob, risk_level, features, explanations)
               VALUES ('txn-race', 'SCORED', 0.8, 'HIGH', $1, $2)""",
            {}, [],
        )
        case = await db.wfetchrow(
            "INSERT INTO cases (txn_id, risk_level) VALUES ('txn-race', 'HIGH') RETURNING case_id"
        )
        await db.wexec(
            "INSERT INTO case_briefs (case_id, status, generation_id) VALUES ($1, 'PENDING', $2)",
            case["case_id"], "generation-a",
        )

        async def claim(generation):
            return await db.wexec(
                """UPDATE case_briefs SET status=$2, attempts=$3, generation_id=$4
                   WHERE case_id=$1 AND (generation_id=$4 OR generation_id IS NULL)
                     AND status IN ('PENDING','RUNNING') AND attempts <= $3""",
                case["case_id"], "RUNNING", 1, generation,
            )

        results = await asyncio.gather(claim("generation-a"), claim("generation-b"))
        assert sorted(results).count("UPDATE 1") == 1

        row = await db.wfetchrow(
            "SELECT status, generation_id, attempts FROM case_briefs WHERE case_id=$1",
            case["case_id"],
        )
        assert row["status"] == "RUNNING"
        assert row["generation_id"] in {"generation-a", "generation-b"}
        assert row["attempts"] == 1
    finally:
        await db.write.close()
        await admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await admin.close()


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("FRAUD_TEST_DB_URL"),
    reason="Set FRAUD_TEST_DB_URL to a disposable PostgreSQL database",
)
async def test_postgres_case_note_rolls_back_action_and_audit_together(monkeypatch):
    admin, db, schema = await scoped_postgres()
    from analyst_api.routes.cases import add_case_note, ActionRequest
    from analyst_api.auth import User
    from fraud_common.schemas import Role
    from starlette.requests import Request
    from analyst_api.state import state

    previous_db = state.db
    try:
        await db.wexec(
            "INSERT INTO transactions (txn_id, payload_masked) VALUES ('txn-rollback', $1)",
            {"amt": 10, "merchant": "test", "category": "test"},
        )
        case = await db.wfetchrow(
            "INSERT INTO cases (txn_id, risk_level) VALUES ('txn-rollback', 'MEDIUM') RETURNING case_id"
        )
        state.db = db

        async def fail_audit(*args, **kwargs):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr("analyst_api.routes.cases.write_audit", fail_audit)
        request = Request({"type": "http", "headers": []})
        with pytest.raises(RuntimeError, match="audit unavailable"):
            await add_case_note(
                case["case_id"],
                ActionRequest(action="NEEDS_MORE_INFO", note="must rollback"),
                request,
                User("analyst", Role.ANALYST),
            )

        action_count = await db.wfetchrow(
            "SELECT count(*) AS count FROM case_actions WHERE case_id=$1",
            case["case_id"],
        )
        audit_count = await db.wfetchrow(
            "SELECT count(*) AS count FROM audit_log WHERE entity='case'",
        )
        assert action_count["count"] == 0
        assert audit_count["count"] == 0
    finally:
        state.db = previous_db
        await db.write.close()
        await admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await admin.close()


@pytest.mark.asyncio
async def test_llm_outage_opens_breaker_and_dead_letter_uses_rule_fallback():
    breaker = CircuitBreaker(failure_threshold=2, reset_after_s=60)

    async def outage():
        raise TimeoutError("provider unavailable")

    for _ in range(2):
        with pytest.raises(TimeoutError):
            await breaker.call(outage)

    assert breaker.is_open
    with pytest.raises(CircuitOpenError):
        await breaker.call(outage)

    ctx = {
        "case_id": 1,
        "txn_id": "txn-outage",
        "risk_level": "HIGH",
        "transaction": {"amt": 999},
        "explanations": [{"feature": "amt", "contribution": 0.9, "reason": "large amount"}],
    }
    fallback = rule_based_brief(ctx)
    assert fallback.source == "rule_based"
    assert fallback.citations == []
    assert len(fallback.checklist) == 3
