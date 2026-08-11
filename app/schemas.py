from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class AccountCreate(BaseModel):
    initial_balance_cents: int = Field(default=0, ge=0)


class AccountOut(BaseModel):
    id: UUID
    balance_cents: int
    created_at: datetime


class TransferCreate(BaseModel):
    from_account_id: UUID
    to_account_id: UUID
    amount_cents: int = Field(gt=0)
    idempotency_key: str = Field(default_factory=lambda: str(uuid4()))


class TransferOut(BaseModel):
    id: UUID
    from_account_id: UUID
    to_account_id: UUID
    amount_cents: int
    status: str
    created_at: datetime


class TransactionOut(BaseModel):
    id: UUID
    counterparty_account_id: UUID
    direction: str
    amount_cents: int
    status: str
    created_at: datetime
