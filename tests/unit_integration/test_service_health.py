from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException
import httpx
import pytest

from analyst_api import main
from analyst_api.auth import User
from analyst_api.routes import monitoring
from analyst_api.state import state
from fraud_common.db import Database
from fraud_common.schemas import Role


class MockConnection:
    def __init__(self):
        self.queries = []

    async def fetchval(self, query):
        self.queries.append(query)
        return 1


class MockPool:
    def __init__(self, connection):
        self.connection = connection

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


@pytest.mark.asyncio
async def test_database_ping_checks_both_pools():
    write_conn = MockConnection()
    read_conn = MockConnection()
    db = Database("write", "read")
    db.write = MockPool(write_conn)
    db.read = MockPool(read_conn)

    await db.ping()

    assert write_conn.queries == ["SELECT 1"]
    assert read_conn.queries == ["SELECT 1"]


@pytest.mark.asyncio
async def test_dependency_health_reports_individual_failures(monkeypatch):
    redis = SimpleNamespace(ping=AsyncMock(return_value=True))
    db = SimpleNamespace(ping=AsyncMock(side_effect=TimeoutError))
    monkeypatch.setattr(state, "redis", redis)
    monkeypatch.setattr(state, "db", db)

    health = await monitoring.dependency_health()

    assert health == {
        "postgres": {"status": "unhealthy"},
        "redis": {"status": "healthy"},
    }


@pytest.mark.asyncio
async def test_readyz_returns_503_when_dependency_is_unhealthy(monkeypatch):
    monkeypatch.setattr(
        monitoring,
        "dependency_health",
        AsyncMock(return_value={
            "postgres": {"status": "unhealthy"},
            "redis": {"status": "healthy"},
        }),
    )

    with pytest.raises(HTTPException) as exc_info:
        await main.readyz()

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail["dependencies"]["postgres"]["status"] == "unhealthy"


@pytest.mark.asyncio
async def test_readyz_succeeds_when_dependencies_are_healthy(monkeypatch):
    dependencies = {
        "postgres": {"status": "healthy"},
        "redis": {"status": "healthy"},
    }
    monkeypatch.setattr(
        monitoring, "dependency_health", AsyncMock(return_value=dependencies)
    )

    assert await main.readyz() == {"status": "ready", "dependencies": dependencies}
    assert await main.livez() == {"status": "ok"}
    assert await main.healthz() == {"status": "ok"}


def test_target_health_distinguishes_partial_failure_and_missing_targets():
    partial = monitoring.target_health("scoring-worker", [True, False])
    missing = monitoring.target_health("llm-worker", [])

    assert partial["status"] == "degraded"
    assert (partial["instances_up"], partial["instances_total"]) == (1, 2)
    assert missing["status"] == "unknown"


@pytest.mark.asyncio
async def test_service_health_combines_dependencies_and_prometheus_targets(monkeypatch):
    monkeypatch.setattr(
        monitoring,
        "dependency_health",
        AsyncMock(return_value={
            "postgres": {"status": "healthy"},
            "redis": {"status": "healthy"},
        }),
    )
    monkeypatch.setattr(
        monitoring,
        "prometheus_service_health",
        AsyncMock(return_value=[
            monitoring.target_health("analyst-api", [True]),
            monitoring.target_health("scoring-worker", [True, False]),
            monitoring.target_health("llm-worker", [True]),
        ]),
    )

    report = await monitoring.get_service_health(User("admin", Role.ADMIN))

    assert report["status"] == "degraded"
    statuses = {service["name"]: service["status"] for service in report["services"]}
    assert statuses["postgres"] == "healthy"
    assert statuses["scoring-worker"] == "degraded"
    assert statuses["prometheus"] == "healthy"


@pytest.mark.asyncio
async def test_monitoring_permissions_are_admin_only():
    with pytest.raises(HTTPException) as exc_info:
        await monitoring.monitor_reader(User("analyst", Role.ANALYST))
    assert exc_info.value.status_code == 403
    assert await monitoring.monitor_reader(User("admin", Role.ADMIN)) == User("admin", Role.ADMIN)


@pytest.mark.asyncio
async def test_pipeline_overview_uses_admin_health_data(monkeypatch):
    database = SimpleNamespace(
        rfetch=AsyncMock(side_effect=[
            [{"feature": "amt", "occurrences": 2, "average_impact": 0.3}],
            [{"field": "amount", "message": "invalid", "occurrences": 1}],
        ]),
        rfetchval=AsyncMock(return_value=4),
    )
    redis = SimpleNamespace(llen=AsyncMock(side_effect=[1, 0, 2]))
    monkeypatch.setattr(state, "db", database)
    monkeypatch.setattr(state, "redis", redis)

    report = await monitoring.get_pipeline_overview(User("admin", Role.ADMIN))

    assert report["top_features"][0]["feature"] == "amt"
    assert report["unscored_last_24h"] == 4
    assert [item["count"] for item in report["dead_letters"]] == [1, 0, 2]


@pytest.mark.asyncio
async def test_prometheus_service_health_reports_replicas(monkeypatch):
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200,
        json={
            "status": "success",
            "data": {"result": [
                {"metric": {"job": "analyst-api"}, "value": [1, "1"]},
                {"metric": {"job": "scoring-worker", "instance": "worker-1"}, "value": [1, "1"]},
                {"metric": {"job": "scoring-worker", "instance": "worker-2"}, "value": [1, "0"]},
                {"metric": {"job": "llm-worker"}, "value": [1, "1"]},
            ]},
        },
    ))
    client_type = httpx.AsyncClient
    monkeypatch.setattr(
        monitoring.httpx,
        "AsyncClient",
        lambda timeout: client_type(timeout=timeout, transport=transport),
    )

    health = await monitoring.prometheus_service_health()

    scoring = next(service for service in health if service["name"] == "scoring-worker")
    assert scoring["status"] == "degraded"
    assert (scoring["instances_up"], scoring["instances_total"]) == (1, 2)


def test_expected_replicas_that_vanished_from_prometheus_count_as_down():
    # A stopped worker drops out of Docker DNS, so Prometheus only lists the live one.
    one_left = monitoring.target_health("scoring-worker", [True], expected=2)
    assert one_left["status"] == "degraded"
    assert (one_left["instances_up"], one_left["instances_total"]) == (1, 2)
    none_left = monitoring.target_health("scoring-worker", [], expected=2)
    assert none_left["status"] == "unhealthy"
    assert (none_left["instances_up"], none_left["instances_total"]) == (0, 2)
    assert monitoring.target_health("scoring-worker", [True, True], expected=2)["status"] == "healthy"


@pytest.mark.asyncio
async def test_prometheus_service_health_flags_a_missing_scoring_worker(monkeypatch):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={
        "status": "success",
        "data": {"result": [
            {"metric": {"job": "analyst-api"}, "value": [1, "1"]},
            {"metric": {"job": "scoring-worker", "instance": "worker-2"}, "value": [1, "1"]},
            {"metric": {"job": "llm-worker"}, "value": [1, "1"]},
        ]},
    }))
    client_type = httpx.AsyncClient
    monkeypatch.setattr(monitoring.httpx, "AsyncClient",
                        lambda timeout: client_type(timeout=timeout, transport=transport))

    health = await monitoring.prometheus_service_health()

    scoring = next(service for service in health if service["name"] == "scoring-worker")
    assert scoring["status"] == "degraded"
    assert (scoring["instances_up"], scoring["instances_total"]) == (1, 2)


@pytest.mark.asyncio
async def test_unreachable_prometheus_is_down_and_workers_unknown(monkeypatch):
    monkeypatch.setattr(monitoring, "dependency_health", AsyncMock(return_value={
        "postgres": {"status": "healthy"}, "redis": {"status": "healthy"}}))
    monkeypatch.setattr(monitoring, "prometheus_service_health",
                        AsyncMock(side_effect=httpx.ConnectError("connection refused")))

    report = await monitoring.get_service_health(User("admin", Role.ADMIN))

    statuses = {service["name"]: service["status"] for service in report["services"]}
    assert statuses["prometheus"] == "unhealthy"
    assert statuses["scoring-worker"] == "unknown"
    assert report["status"] == "degraded"
