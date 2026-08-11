import uuid
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import create_account, get_balance


def test_concurrent_transfers_never_overdraw_account(client):
    a = create_account(client, 1000)
    b = create_account(client, 0)

    def make_transfer(_):
        body = {
            "from_account_id": a,
            "to_account_id": b,
            "amount_cents": 100,
            "idempotency_key": str(uuid.uuid4()),
        }
        return client.post("/transfers", json=body)

    with ThreadPoolExecutor(max_workers=20) as pool:
        responses = list(pool.map(make_transfer, range(20)))

    statuses = [r.status_code for r in responses]
    # Balance only covers 10 of the 20 attempted transfers; exactly that many
    # must succeed, no more, and none may push the balance negative.
    assert statuses.count(201) == 10
    assert statuses.count(422) == 10

    assert get_balance(client, a) == 0
    assert get_balance(client, b) == 1000
