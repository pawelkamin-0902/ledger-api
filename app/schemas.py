from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class AccountCreate(BaseModel):
    initial_balance_cents: int = Field(default=0, ge=0)


class AccountOut(BaseModel):
    id: UUID
    balance_cents: int
    created_at: datetime
