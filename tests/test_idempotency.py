import uuid
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import create_account, get_balance


def test_sequential_retry_does_not_double_move_money(client):
    a = create_account(client, 1000)
    b = create_account(client, 0)
    key = str(uuid.uuid4())
    body = {"from_account_id": a, "to_account_id": b, "amount_cents": 300, "idempotency_key": key}

    first = client.post("/transfers", json=body)
    assert first.status_code == 201

    retry = client.post("/transfers", json=body)
    assert retry.status_code == 200
    assert retry.json()["id"] == first.json()["id"]

    assert get_balance(client, a) == 700
    assert get_balance(client, b) == 300


def test_different_idempotency_key_is_a_new_transfer(client):
    a = create_account(client, 1000)
    b = create_account(client, 0)

    client.post(
        "/transfers",
        json={"from_account_id": a, "to_account_id": b, "amount_cents": 300, "idempotency_key": str(uuid.uuid4())},
    )
    client.post(
        "/transfers",
        json={"from_account_id": a, "to_account_id": b, "amount_cents": 300, "idempotency_key": str(uuid.uuid4())},
    )

    assert get_balance(client, a) == 400
    assert get_balance(client, b) == 600


def test_concurrent_requests_with_same_key_move_money_exactly_once(client):
    a = create_account(client, 1000)
    b = create_account(client, 0)
    key = str(uuid.uuid4())
    body = {"from_account_id": a, "to_account_id": b, "amount_cents": 300, "idempotency_key": key}

    with ThreadPoolExecutor(max_workers=20) as pool:
        responses = list(pool.map(lambda _: client.post("/transfers", json=body), range(20)))

    statuses = [r.status_code for r in responses]
    assert statuses.count(201) == 1
    assert statuses.count(200) == 19

    transfer_ids = {r.json()["id"] for r in responses}
    assert len(transfer_ids) == 1

    assert get_balance(client, a) == 700
    assert get_balance(client, b) == 300
