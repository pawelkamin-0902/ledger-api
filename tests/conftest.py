import os

import httpx
import pytest

BASE_URL = os.environ.get("LEDGER_API_URL", "http://localhost:8000")


@pytest.fixture
def client():
    with httpx.Client(base_url=BASE_URL, timeout=10) as c:
        yield c


def create_account(client, initial_balance_cents=0):
    resp = client.post("/accounts", json={"initial_balance_cents": initial_balance_cents})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def get_balance(client, account_id):
    resp = client.get(f"/accounts/{account_id}/balance")
    assert resp.status_code == 200, resp.text
    return resp.json()["balance_cents"]
