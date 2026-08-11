from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from app.db import engine
from app.schemas import TransferCreate, TransferOut

router = APIRouter(prefix="/transfers", tags=["transfers"])


@router.post("", response_model=TransferOut, status_code=201)
def create_transfer(payload: TransferCreate):
    if payload.from_account_id == payload.to_account_id:
        raise HTTPException(status_code=422, detail="from_account_id and to_account_id must differ")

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

    return row
