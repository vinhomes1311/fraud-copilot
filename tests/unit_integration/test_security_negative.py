"""Negative security checks: RBAC, PII masking and secret-safe responses."""
from __future__ import annotations

from fastapi import HTTPException
import pytest

from analyst_api.auth import User, require_roles
from fraud_common.schemas import Role
from scoring_worker.pipeline.pii import mask_pii


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "allowed"),
    [(Role.ANALYST, False), (Role.RISK_LEAD, False), (Role.ADMIN, True)],
)
async def test_admin_routes_reject_non_admin_roles(role, allowed):
    admin_only = require_roles(Role.ADMIN)
    if allowed:
        assert await admin_only(user=User("admin", role)) is not None
    else:
        with pytest.raises(HTTPException) as exc:
            await admin_only(user=User("non-admin", role))
        assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_risk_lead_action_rejects_analyst_only_action():
    analyst_only = require_roles(Role.ANALYST)
    with pytest.raises(HTTPException) as exc:
        await analyst_only(user=User("lead", Role.RISK_LEAD))
    assert exc.value.status_code == 403


def test_pii_masking_removes_identifier_fields_and_fraud_labels():
    source = {
        "cc_num": "4111111111111111",
        "first": "Alice",
        "last": "Nguyen",
        "email": "alice@example.test",
        "password": "secret",
        "merchant": "Example Merchant",
        "is_fraud": 1,
        "amt": 25.5,
    }
    masked = mask_pii(source)
    assert "cc_num" not in masked
    assert "first" not in masked
    assert "last" not in masked
    assert "email" not in masked
    assert "password" not in masked
    assert "is_fraud" not in masked
    assert masked["masked_cc_num"] == "************1111"
    assert len(masked["account_hash_id"]) == 32
    assert "secret" not in str(masked)

