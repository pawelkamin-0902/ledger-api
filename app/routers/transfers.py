from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.schemas import TransferCreate, TransferOut

router = APIRouter(prefix="/transfers", tags=["transfers"])

_SELECT_BY_KEY = text(
    """
    SELECT id, from_account_id, to_account_id, amount_cents, status, created_at
    FROM transfers
    WHERE idempotency_key = :idempotency_key
    """
)


def _fetch_by_key(idempotency_key: str):
    with engine.connect() as conn:
        return conn.execute(_SELECT_BY_KEY, {"idempotency_key": idempotency_key}).mappings().one_or_none()


@router.post("", response_model=TransferOut, status_code=201)
def create_transfer(payload: TransferCreate, response: Response):
    if payload.from_account_id == payload.to_account_id:
        raise HTTPException(status_code=422, detail="from_account_id and to_account_id must differ")

    # Fast path: this exact transfer already happened (a retry). Return the
    # original result without touching any balances.
    existing = _fetch_by_key(payload.idempotency_key)
    if existing is not None:
        response.status_code = 200
        return existing

    try:
        with engine.begin() as conn:
            debited = conn.execute(
                text(
                    """
                    UPDATE accounts
                    SET balance_cents = balance_cents - :amount
                    WHERE id = :from_id AND balance_cents >= :amount
                    """
                ),
                {"amount": payload.amount_cents, "from_id": str(payload.from_account_id)},
            )
            if debited.rowcount == 0:
                raise HTTPException(
                    status_code=422,
                    detail="Insufficient funds or source account not found",
                )

            credited = conn.execute(
                text(
                    """
                    UPDATE accounts
                    SET balance_cents = balance_cents + :amount
                    WHERE id = :to_id
                    """
                ),
                {"amount": payload.amount_cents, "to_id": str(payload.to_account_id)},
            )
            if credited.rowcount == 0:
                raise HTTPException(status_code=422, detail="Destination account not found")

            row = conn.execute(
                text(
                    """
                    INSERT INTO transfers
                        (idempotency_key, from_account_id, to_account_id, amount_cents, status)
                    VALUES
                        (:idempotency_key, :from_id, :to_id, :amount, 'completed')
                    RETURNING id, from_account_id, to_account_id, amount_cents, status, created_at
                    """
                ),
                {
                    "idempotency_key": payload.idempotency_key,
                    "from_id": str(payload.from_account_id),
                    "to_id": str(payload.to_account_id),
                    "amount": payload.amount_cents,
                },
            ).mappings().one()
    except IntegrityError:
        # Lost a race against a concurrent request carrying the same
        # idempotency key (e.g. the same retry landing on two instances at
        # once). Our own debit/credit were rolled back automatically; the
        # winner's result is what we return.
        existing = _fetch_by_key(payload.idempotency_key)
        if existing is not None:
            response.status_code = 200
            return existing
        raise

    return row
