import random
import uuid
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import create_account, get_balance

NUM_ACCOUNTS = 5
STARTING_BALANCE = 1000
NUM_TRANSFERS = 100


def test_total_balance_is_conserved_under_concurrent_transfers(client):
    random.seed(1234)

    accounts = [create_account(client, STARTING_BALANCE) for _ in range(NUM_ACCOUNTS)]
    total_before = STARTING_BALANCE * NUM_ACCOUNTS

    def make_transfer(_):
        from_id, to_id = random.sample(accounts, 2)
        amount = random.randint(1, 200)
        body = {
            "from_account_id": from_id,
            "to_account_id": to_id,
            "amount_cents": amount,
            "idempotency_key": str(uuid.uuid4()),
        }
        # Insufficient-funds failures are expected here and are not errors;
        # only conservation and non-negativity are being asserted.
        client.post("/transfers", json=body)

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(make_transfer, range(NUM_TRANSFERS)))

    balances = [get_balance(client, acc) for acc in accounts]
    assert all(b >= 0 for b in balances)
    assert sum(balances) == total_before
