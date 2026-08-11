from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from app.db import engine
from app.schemas import AccountCreate, AccountOut, TransactionOut

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post("", response_model=AccountOut, status_code=201)
def create_account(payload: AccountCreate):
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO accounts (balance_cents)
                VALUES (:balance_cents)
                RETURNING id, balance_cents, created_at
                """
            ),
            {"balance_cents": payload.initial_balance_cents},
        ).mappings().one()
    return row


@router.get("/{account_id}/balance", response_model=AccountOut)
def get_balance(account_id: UUID):
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT id, balance_cents, created_at FROM accounts WHERE id = :id"),
            {"id": str(account_id)},
        ).mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return row


@router.get("/{account_id}/transactions", response_model=list[TransactionOut])
def list_transactions(account_id: UUID):
    account_id_str = str(account_id)
    with engine.connect() as conn:
        if conn.execute(
            text("SELECT 1 FROM accounts WHERE id = :id"), {"id": account_id_str}
        ).first() is None:
            raise HTTPException(status_code=404, detail="Account not found")

        rows = conn.execute(
            text(
                """
                SELECT id, from_account_id, to_account_id, amount_cents, status, created_at
                FROM transfers
                WHERE from_account_id = :id OR to_account_id = :id
                ORDER BY created_at DESC
                """
            ),
            {"id": account_id_str},
        ).mappings().all()

    return [
        {
            "id": row["id"],
            "counterparty_account_id": (
                row["to_account_id"]
                if str(row["from_account_id"]) == account_id_str
                else row["from_account_id"]
            ),
            "direction": "debit" if str(row["from_account_id"]) == account_id_str else "credit",
            "amount_cents": row["amount_cents"],
            "status": row["status"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
