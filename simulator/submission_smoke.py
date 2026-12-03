"""Send a synthetic purchase through scoring and verify a live Haiku brief."""
from datetime import datetime, timedelta, timezone
import time
from uuid import uuid4

import httpx

from fraud_common.config import get_settings


def wait_for_result(read, finished, description, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if finished(result):
            return result
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for {description}")


def verify(client):
    simulator = {"X-API-Key": get_settings().simulator_api_key}
    tag = uuid4().hex[:12]
    card = str(4_000_000_000_000_000 + int(tag, 16))
    purchase_time = datetime.now(timezone.utc).replace(hour=3, minute=0, second=0, microsecond=0)

    def read(path, headers):
        response = client.get(path, headers=headers)
        response.raise_for_status()
        return response.json()

    def submit(name, offset, amount, category, merchant_coordinates):
        txn_id = f"submission-{tag}-{name}"
        latitude, longitude = merchant_coordinates
        response = client.post("/api/v1/transactions", headers=simulator, json={
            "trans_num": txn_id, "trans_date_trans_time": (purchase_time - offset).isoformat(),
            "cc_num": card, "merchant": "Synthetic submission check", "category": category,
            "amt": amount, "lat": 40.0, "long": -75.0, "merch_lat": latitude,
            "merch_long": longitude, "city_pop": 1000,
        })
        response.raise_for_status()
        result = wait_for_result(
            lambda: read(f"/api/v1/transactions/{txn_id}/result", simulator),
            lambda result: result["status"] != "PENDING", f"scoring {txn_id}", timeout=30,
        )
        if result["status"] != "SCORED":
            raise RuntimeError(f"{txn_id} finished scoring as {result['status']}")
        return result

    login = client.post("/api/v1/auth/login", json={"username": "analyst1", "password": "analyst123"})
    login.raise_for_status()
    analyst = {"Authorization": f"Bearer {login.json()['access_token']}"}
    for index, (offset, amount) in enumerate((
        (timedelta(days=3), 42.50),
        (timedelta(minutes=50), 34.00),
        (timedelta(minutes=12), 51.00),
    )):
        submit(f"history-{index}", offset, amount, "grocery_pos", (40.02, -75.01))
    purchase = submit("review", timedelta(), 1499.25, "shopping_net", (41.0, -76.0))
    if purchase["risk_level"] not in ("HIGH", "MEDIUM") or not purchase["case_id"]:
        raise RuntimeError(f"The synthetic purchase routed to {purchase['risk_level']}; check the model and thresholds")

    case_id = purchase["case_id"]
    print(f"Case {case_id} scored {purchase['risk_level']}. Waiting for its brief.", flush=True)
    case = wait_for_result(
        lambda: read(f"/api/v1/cases/{case_id}", analyst),
        lambda case: case["brief_status"] in ("READY", "FAILED", "FAILED_TIMEOUT"),
        f"brief for case {case_id}",
    )
    if case["brief_status"] != "READY":
        raise RuntimeError(f"Case {case_id} brief ended as {case['brief_status']}: {case['last_error']}")
    if case["brief_model"] != "claude-haiku-5-5":
        raise RuntimeError(f"Case {case_id} used {case['brief_model']}; check the submission LLM settings")
    brief = case["brief"]
    if not (brief["checklist"] and brief["citations"] and brief["insights"]):
        raise RuntimeError(f"Case {case_id} is missing checklist items, citations, or analyst insights")
    print(f"Case {case_id} brief ready with {len(brief['insights'])} insights.")
    print(f"Review Queue search: {purchase['txn_id']}")


if __name__ == "__main__":
    with httpx.Client(base_url="http://nginx", timeout=10) as client:
        verify(client)
