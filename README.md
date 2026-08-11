# Transaction Ledger API

An HTTP API for a money-movement ledger: create accounts, transfer funds between them, read balances, and list transaction history.

## Setup

Requires Docker and Docker Compose.

```
docker compose up --build
```

This starts Postgres (with the schema in `db/schema.sql` applied automatically on first boot) and the API on `http://localhost:8000`.

```
curl http://localhost:8000/health
```

### Running the tests

The tests hit the live service over real HTTP (not an in-process test client), so the stack needs to be running first:

```
docker compose up -d
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -v
```

## API

- `POST /accounts` — create an account. Body: `{"initial_balance_cents": 0}` (optional, defaults to 0, must be `>= 0`).
- `GET /accounts/{id}/balance` — current balance.
- `GET /accounts/{id}/transactions` — that account's transfers, most recent first, from its own point of view (`direction`: `debit`/`credit`, `counterparty_account_id`).
- `POST /transfers` — move money. Body: `{"from_account_id", "to_account_id", "amount_cents", "idempotency_key"}`. `idempotency_key` is optional (a random one is generated if omitted, which only makes the single call itself safe to retry-if-you-kept-the-response — a real client should always generate and store its own key before sending, so it can retry with the same key after a lost response).

All money is represented as integer cents (`*_cents` fields) — never floats — to avoid rounding error.

## Design decisions

**Stack: FastAPI + Postgres, SQLAlchemy Core (not the ORM).** The three hard requirements are fundamentally database problems — a unique constraint, a row lock, an atomic conditional update — not application-code problems. Using SQLAlchemy Core (raw SQL via `text()`) instead of the ORM keeps the exact statement and the exact moment a lock is taken visible in the code, rather than hidden behind a unit-of-work abstraction.

**Schema bootstrap via `docker-entrypoint-initdb.d`, not a migration framework.** `db/schema.sql` is mounted into the Postgres container and runs once against a fresh volume. For a schema that isn't going to evolve after submission, this is simpler than pulling in Alembic. A real service would want versioned migrations instead.

**One `transfers` row per transfer, not full double-entry ledger rows.** `list transactions` reconstructs each account's view (debit/credit, counterparty) from the single row at query time. A proper accounting system would want an immutable, append-only double-entry journal; that's more rigor than this scope calls for.

**Money as integer cents with a `CHECK (balance_cents >= 0)` constraint at the database level**, in addition to the application-level check in the transfer logic. Belt-and-suspenders: even a bug in the application code can't push a balance negative.

## How the hard requirements are satisfied

### 1. Idempotency

Each transfer carries an `idempotency_key` with a `UNIQUE` constraint on it in the `transfers` table (`app/routers/transfers.py`). On each request:

1. If a transfer with that key already exists, return it as-is (HTTP `200`) — no balance changes attempted.
2. Otherwise, attempt the debit/credit/insert in one DB transaction (HTTP `201` on success).
3. If a concurrent request with the *same* key raced past the check in step 1 and got there first, the `INSERT` hits the unique constraint and raises `IntegrityError`. We catch that, re-fetch the now-existing row, and return it (`200`) instead of erroring.

This is correctness enforced by the database, not the process — which matters because the spec assumes multiple stateless instances behind a load balancer with no shared memory. An in-memory idempotency cache would silently break the moment a retry landed on a different instance than the original request. The unique constraint doesn't have that failure mode: whichever instance the retry hits, it talks to the same Postgres, and either "no row exists yet" or "a row exists with this exact result" is always true regardless of process boundaries.

Verified in `tests/test_idempotency.py`, including firing 20 truly concurrent requests carrying the identical key and asserting exactly one `201` + nineteen `200`s, with money moved exactly once.

Deliberately *not* covered: retrying a transfer that failed due to insufficient funds. That failure has no side effect to protect against — replaying it just re-evaluates the current balance and (usually) gets the same answer. Persisting failed attempts under the idempotency key would add complexity (e.g. handling a foreign-key violation for a nonexistent source account) without protecting an invariant that's actually at risk.

### 2. Conservation of money

Balances only ever change via one atomic, conditional statement per side:

```sql
UPDATE accounts SET balance_cents = balance_cents - :amount
WHERE id = :id AND balance_cents >= :amount;
```

If this affects 0 rows, funds were insufficient (or the account doesn't exist) and the whole transfer transaction is rolled back — nothing is credited on the other side. The credit is a plain `UPDATE ... + :amount`; if the destination account doesn't exist, it also affects 0 rows, and the debit is rolled back too (verified in the "destination not found" test path — a transfer to a nonexistent account leaves the source balance untouched). The `CHECK (balance_cents >= 0)` constraint on `accounts` is a second, independent line of defense against the balance ever going negative.

Both the debit and the credit happen inside a single database transaction with the transfer's ledger row, so a transfer is atomic: fully applied or not applied at all.

Verified in `tests/test_conservation.py`, which fires 100 randomized concurrent transfers between 5 accounts and asserts the total across all accounts is unchanged and no account went negative.

### 3. Correctness under concurrency (including across instances)

Two distinct race conditions had to be handled, both resolved at the database layer so they hold regardless of which stateless instance handles which request:

- **Same account, concurrent transfers (possibly different transfers).** The conditional `UPDATE ... WHERE balance_cents >= :amount` relies on Postgres's row-level locking: concurrent `UPDATE`s against the same row serialize automatically, so a balance check and its corresponding deduction happen atomically with respect to other transfers touching that row — there's no window between "read balance" and "write balance" for a second request to sneak into, because there's no separate read step at all. Verified in `tests/test_concurrency.py`: 20 concurrent transfers of 100 against an account with a balance of 1000 (enough for exactly 10) resulted in exactly 10 successes, 10 clean `422`s, and a final balance of exactly 0 — never negative, never short a successful transfer.

- **Two accounts, opposite-direction concurrent transfers (A→B and B→A at once).** This one wasn't caught by design — it was caught by the test suite. `tests/test_conservation.py`'s randomized concurrent transfers surfaced a real Postgres deadlock: a transfer locks its "from" account first, then its "to" account; two transfers going in opposite directions between the same pair of accounts can each grab one lock and then block waiting on the other, forever. The fix (`app/routers/transfers.py`) is to always touch the lower account id first, regardless of whether that account is the debit or credit side of this particular transfer. Every concurrent transfer between the same two accounts now acquires locks in the same global order, so Postgres serializes them instead of deadlocking. Re-ran the full suite 5x after the fix with no recurrence.

None of these guarantees depend on in-process state (locks, caches, singletons), which is what makes them hold under the "any request can land on any instance" assumption — the shared Postgres instance is the only thing coordinating concurrent requests, which is exactly what's actually shared in the stated deployment model.

## What I chose not to build

- **Authentication / authorization** — no caller identity model at all. In production this sits behind a gateway/auth layer in front of the service.
- **Pagination** on `GET /accounts/{id}/transactions` — returns the full history. Fine at take-home scale; would need cursor-based pagination for a real account with a long history.
- **Rate limiting.**
- **Multi-currency / currency conversion** — every account is implicitly in one currency; amounts are just integer cents.
- **Audit logging** beyond the `transfers` table itself.
- **Account closure / soft-delete.**
- **Distinguishing "source account not found" from "insufficient funds"** — both currently return the same `422`. Telling them apart cleanly would mean checking account existence before attempting the debit, which is an extra round trip for a distinction that doesn't affect either of the three hard invariants.
- **Persisting failed transfer attempts** under their idempotency key (see idempotency section above) — no side effect to protect against, so not persisting keeps the write path simpler.

## What I'd add next with more time

- Alembic migrations instead of a single init script, once the schema needs to evolve.
- A proper double-entry ledger (immutable journal entries) instead of one mutable-looking `transfers` row per transfer, if this needed to support reversals, corrections, or an external audit trail.
- Structured logging / request tracing, and metrics on transfer success/failure rates — useful in production, not needed to demonstrate the core invariants here.
- Load-testing the deadlock fix under higher concurrency and more accounts to build more confidence beyond the current test suite's scale.
