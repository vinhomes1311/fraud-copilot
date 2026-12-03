from datetime import date, datetime, timedelta, timezone

import pytest

from analyst_api.auth import User
from analyst_api.routes.auth_routes import (
    LoginRequest,
    active_day_streak,
    get_profile,
    profile_badges,
    register,
)
from fraud_common.schemas import Role


@pytest.mark.asyncio
async def test_public_registration_is_disabled():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        await register()
    assert exc_info.value.status_code == 403


def test_login_accepts_legacy_short_password():
    login = LoginRequest(username="lead1", password="lead123")
    assert login.password == "lead123"


def test_active_day_streak_accepts_today_or_yesterday_and_stops_at_gaps():
    today = date(2026, 11, 17)
    assert active_day_streak([today, today - timedelta(days=1)], today) == 2
    assert active_day_streak([today - timedelta(days=1), today - timedelta(days=2)], today) == 2
    assert active_day_streak([today - timedelta(days=3)], today) == 0


def test_profile_badges_show_milestone_progress_and_unlocks():
    badges = profile_badges(25)
    assert [(badge["name"], badge["earned"], badge["progress"]) for badge in badges] == [
        ("Expert", True, 25),
        ("Master", False, 25),
    ]


@pytest.mark.asyncio
async def test_profile_returns_activity_and_badges_for_authenticated_user():
    class FakeProfileDatabase:
        async def rfetchrow(self, sql, *args):
            assert "FROM case_actions" in sql
            assert args == ("analyst1",)
            today = datetime.now(timezone(timedelta(hours=7))).date()
            return {
                "display_name": "Analyst One",
                "role": "analyst",
                "cases_reviewed": 25,
                "active_days": 3,
                "activity_days": [today, today - timedelta(days=1), today - timedelta(days=3)],
            }

    from analyst_api.state import state

    previous_db = state.db
    state.db = FakeProfileDatabase()
    try:
        profile = await get_profile(User("analyst1", Role.ANALYST))
    finally:
        state.db = previous_db

    assert profile["display_name"] == "Analyst One"
    assert profile["cases_reviewed"] == 25
    assert profile["active_days"] == 3
    assert profile["active_day_streak"] == 2
    assert profile["badges"][0]["earned"] is True
    assert profile["badges"][1]["earned"] is False
