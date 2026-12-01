"""Light load smoke tests using stubbed in-process components."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from analyst_api.routes.ingest import ingest_transaction
from analyst_api.state import state
from starlette.requests import Request
import json
from types import SimpleNamespace


def request(transaction_id: str) -> Request:
    payload = json.dumps({"trans_num": transaction_id, "amt": 25.5}).encode()
    scope = {"type": "http", "method": "POST", "headers": []}

    async def receive():
        return {"type": "http.request", "body": payload}

    return Request(scope, receive)


@pytest.mark.asyncio
async def test_stub_ingest_handles_50_concurrent_requests():
    redis = SimpleNamespace(zcard=AsyncMock(return_value=10), set=AsyncMock(return_value=True),
                            delete=AsyncMock())
    queue = SimpleNamespace(publish=AsyncMock())
    queue.ready = "ml_jobs:ready"
    settings = SimpleNamespace(max_ml_queue_depth=5000)

    old = (state.redis, state.ml_queue, state.settings)
    state.redis, state.ml_queue, state.settings = redis, queue, settings
    try:
        responses = await asyncio.gather(
            *(ingest_transaction(request(f"load-{index}")) for index in range(50)),
        )
        assert len(responses) == 50
        assert all(response["status"] == "QUEUED" for response in responses)
        assert queue.publish.await_count == 50
    finally:
        state.redis, state.ml_queue, state.settings = old
