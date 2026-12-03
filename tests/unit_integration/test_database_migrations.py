"""Database migration chain checks against disposable PostgreSQL."""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest


ROOT = Path(__file__).resolve().parents[2]


pytestmark = pytest.mark.skipif(
    not os.getenv("FRAUD_TEST_DB_URL"),
    reason="Set FRAUD_TEST_DB_URL to a disposable PostgreSQL database",
)


@pytest.mark.asyncio
async def test_migration_chain_is_ordered_and_idempotent():
    db_url = os.environ["FRAUD_TEST_DB_URL"]
    admin = await asyncpg.connect(db_url)
    schema = "migration_" + uuid4().hex
    try:
        await admin.execute(f'CREATE SCHEMA "{schema}"')
        await admin.execute(f'SET search_path TO "{schema}"')
        await admin.execute(
            (ROOT / "db/init.sql").read_text(encoding="utf-8").replace(
                "CREATE TABLE ", "CREATE TABLE "
            )
        )

        # Simulate an existing database before migration 001 and 004.
        await admin.execute("ALTER TABLE case_briefs DROP COLUMN IF EXISTS generation_id")
        await admin.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS data_version")
        await admin.execute("ALTER TABLE case_briefs DROP COLUMN IF EXISTS playbook_version")
        await admin.execute("DROP INDEX IF EXISTS idx_scoring_scored_at")
        await admin.execute("DROP TABLE IF EXISTS brief_feedback")

        migrations = sorted((ROOT / "db/migrations").glob("*.sql"))
        assert [p.name[:3] for p in migrations] == ["001", "002", "003", "004", "005", "006", "007", "008", "009"]
        for path in migrations:
            await admin.execute(path.read_text(encoding="utf-8"))
        for path in migrations:
            await admin.execute(path.read_text(encoding="utf-8"))

        columns = {
            row["table_name"] + "." + row["column_name"]
            for row in await admin.fetch(
                """SELECT table_name, column_name
                   FROM information_schema.columns
                   WHERE table_schema=$1""",
                schema,
            )
        }
        assert "case_briefs.generation_id" in columns
        assert "transactions.data_version" in columns
        assert "case_briefs.playbook_version" in columns
        assert "brief_feedback.generation" in columns
        assert "brief_feedback.note" in columns
        assert "login_history.username" in columns
        assert "login_history.success" in columns
        assert "cases.run_number" in columns

        threshold = await admin.fetchrow(
            "SELECT low_max, high_min FROM threshold_configs WHERE active"
        )
        assert float(threshold["low_max"]) == pytest.approx(0.0040)
        assert float(threshold["high_min"]) == pytest.approx(0.5000)
    finally:
        await admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await admin.close()
