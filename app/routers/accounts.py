from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from app.db import engine
from app.schemas import AccountCreate, AccountOut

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
