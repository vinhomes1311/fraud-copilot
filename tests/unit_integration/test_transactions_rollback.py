"""Unit checks for transaction rollback behavior at route boundaries."""
from __future__ import annotations

from contextlib import asynccontextmanager

import pytest
from fastapi import HTTPException

from analyst_api.routes.admin import ThresholdUpdate, put_threshold
from analyst_api.auth import User
from analyst_api.state import state
from fraud_common.schemas import Role


class RollbackConnection:
    def __init__(self, fail_fetchrow=False):
        self.fail_fetchrow = fail_fetchrow

    async def execute(self, *args):
        return None

    async def fetchrow(self, *args):
        if self.fail_fetchrow:
            raise RuntimeError("database write failed")
        return {"version": 9}


class RollbackDatabase:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def write_tx(self):
        yield self.conn


@pytest.mark.asyncio
async def test_threshold_update_does_not_report_success_when_insert_rolls_back(monkeypatch):
    db = RollbackDatabase(RollbackConnection(fail_fetchrow=True))
    old = state.db
    state.db = db
    monkeypatch.setattr(
        "analyst_api.routes.admin.write_audit",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("audit must not run")),
    )
    try:
        with pytest.raises(RuntimeError, match="database write failed"):
            await put_threshold(
                ThresholdUpdate(low_max=0.0072, high_min=0.30),
                User("admin", Role.ADMIN),
            )
    finally:
        state.db = old
