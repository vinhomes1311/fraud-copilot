from __future__ import annotations

from contextlib import asynccontextmanager

import pytest
from fastapi import HTTPException

from analyst_api.auth import User, verify_password
from analyst_api.routes import admin, cases, demo, monitoring
from analyst_api.state import state
from fraud_common.schemas import Role


class FakeConnection:
    def __init__(self):
        self.fetchrow_result = None
        self.fetchrow_error = None
        self.fetch_result = []
        self.fetchval_result = None
        self.calls = []

    async def fetchrow(self, sql, *args):
        self.calls.append(("fetchrow", sql, args))
        if self.fetchrow_error:
            raise self.fetchrow_error
        return self.fetchrow_result

    async def fetch(self, sql, *args):
        self.calls.append(("fetch", sql, args))
        return self.fetch_result

    async def fetchval(self, sql, *args):
        self.calls.append(("fetchval", sql, args))
        return self.fetchval_result

    async def execute(self, sql, *args):
        self.calls.append(("execute", sql, args))


class FakeDatabase:
    def __init__(self, connection):
        self.connection = connection

    @asynccontextmanager
    async def write_tx(self):
        yield self.connection


@pytest.mark.asyncio
async def test_admin_creates_normalized_account_without_returning_password():
    connection = FakeConnection()
    connection.fetchrow_result = {
        "user_id": 41,
        "username": "new.analyst",
        "email": "new@example.com",
        "display_name": "New Analyst",
        "role": "analyst",
        "active": True,
        "created_at": "2026-01-01T00:00:00Z",
    }
    previous_db = state.db
    state.db = FakeDatabase(connection)
    body = admin.AccountCreate(
        username="New.Analyst",
        display_name=" New Analyst ",
        email="NEW@example.com",
        role=Role.ANALYST,
        password="secure-initial-pass",
    )
    try:
        result = await admin.create_user(body, User("admin", Role.ADMIN))
    finally:
        state.db = previous_db

    insert = connection.calls[0]
    assert insert[0] == "fetchrow"
    assert insert[2][0] == "new.analyst"
    assert insert[2][1:3] == ("new@example.com", "New Analyst")
    assert verify_password("secure-initial-pass", insert[2][3])
    assert "secure-initial-pass" not in repr(connection.calls)
    assert "password_hash" not in result
    assert "password" not in result
    assert result["role"] == "analyst"
    audit = connection.calls[-1]
    assert audit[0] == "execute"
    assert "account.created" in audit[2]
    assert "password" not in repr(audit[2])


@pytest.mark.asyncio
async def test_admin_cannot_lock_self_or_last_active_admin():
    connection = FakeConnection()
    previous_db = state.db
    state.db = FakeDatabase(connection)
    actor = User("admin", Role.ADMIN)
    try:
        connection.fetchrow_result = {
            "user_id": 1, "username": "admin", "role": "admin", "active": True,
        }
        with pytest.raises(HTTPException) as self_lock:
            await admin.update_user_status(1, admin.AccountStatusUpdate(active=False), actor)
        assert self_lock.value.status_code == 409

        connection.fetchrow_result = {
            "user_id": 2, "username": "backup-admin", "role": "admin", "active": True,
        }
        connection.fetch_result = [{"user_id": 2}]
        with pytest.raises(HTTPException) as last_admin:
            await admin.update_user_status(2, admin.AccountStatusUpdate(active=False), actor)
        assert last_admin.value.status_code == 409
        assert "last active administrator" in last_admin.value.detail
        assert not any(
            call[0] == "execute" and "UPDATE users SET active" in call[1]
            for call in connection.calls
        )
    finally:
        state.db = previous_db


@pytest.mark.asyncio
async def test_admin_locking_account_updates_active_status():
    connection = FakeConnection()
    connection.fetchrow_result = {
        "user_id": 12, "username": "analyst2", "role": "analyst", "active": True,
    }
    previous_db = state.db
    state.db = FakeDatabase(connection)
    try:
        result = await admin.update_user_status(
            12,
            admin.AccountStatusUpdate(active=False),
            User("admin", Role.ADMIN),
        )
    finally:
        state.db = previous_db

    assert result == {"user_id": 12, "active": False}
    assert any(
        call[0] == "execute" and "UPDATE users SET active=$2" in call[1] and call[2] == (12, False)
        for call in connection.calls
    )
    assert any(call[0] == "execute" and "account.locked" in call[2] for call in connection.calls)


@pytest.mark.asyncio
async def test_role_dependencies_keep_account_admin_and_audit_access_separate():
    with pytest.raises(HTTPException) as denied:
        await admin.admin_only(User("analyst", Role.ANALYST))
    assert denied.value.status_code == 403

    lead = User("lead", Role.RISK_LEAD)
    with pytest.raises(HTTPException):
        await admin.audit_reader(lead)            # audit log is admin-only
    with pytest.raises(HTTPException) as lead_cannot_manage_accounts:
        await admin.admin_only(lead)
    assert lead_cannot_manage_accounts.value.status_code == 403

    with pytest.raises(HTTPException):
        await cases.risk_lead_only(User("analyst", Role.ANALYST))
    with pytest.raises(HTTPException):
        await cases.analyst_only(lead)
    with pytest.raises(HTTPException):
        await monitoring.monitor_reader(lead)
    with pytest.raises(HTTPException):
        await demo.demo_user(lead)
    assert await cases.risk_lead_only(lead) == lead
    assert await monitoring.drift_reader(lead) == lead   # drift panel on the lead overview
    with pytest.raises(HTTPException):
        await monitoring.drift_reader(User("analyst", Role.ANALYST))


@pytest.mark.asyncio
async def test_admin_can_read_fault_lab_results_but_not_reviewer_screens():
    from unittest.mock import patch
    from analyst_api.auth import simulator_or_reviewer

    admin_user = User("admin", Role.ADMIN)
    # Fault Lab polls the scoring result after injecting a transaction.
    with patch("analyst_api.auth.current_user", return_value=admin_user):
        assert await simulator_or_reviewer(x_api_key=None, creds=object()) == admin_user
    # The analyst / Risk Lead screens stay closed to admin.
    with pytest.raises(HTTPException):
        await cases.any_reviewer(admin_user)
