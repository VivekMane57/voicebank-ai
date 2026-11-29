from __future__ import annotations

from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, field_validator


class BalanceRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    account_type: Literal["savings", "current"] = "savings"


class RecentTransactionsRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    limit: int = Field(default=5, ge=1, le=20)


class SearchTransactionsRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    start_date: str | None = Field(default=None, description="YYYY-MM-DD")
    end_date: str | None = Field(default=None, description="YYYY-MM-DD")
    min_amount: float | None = Field(default=None, ge=0)
    max_amount: float | None = Field(default=None, ge=0)


class EmiCalculationRequest(BaseModel):
    principal: float = Field(..., gt=0, le=100_000_000)
    annual_interest_rate: float = Field(..., gt=0, le=50)
    tenure_months: int = Field(..., ge=1, le=480)


class ComplaintCreateRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    category: str = Field(..., min_length=2, max_length=60)
    description: str = Field(..., min_length=5, max_length=1000)


class ComplaintStatusRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    reference_no: str = Field(..., min_length=4, max_length=24)

    @field_validator("reference_no")
    @classmethod
    def normalize_ref(cls, v: str) -> str:
        return v.strip().upper()


class EscalationCreateRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    reason: str = Field(..., min_length=5, max_length=1000)
    priority: Literal["normal", "high", "urgent"] = "high"


class SimulateTransactionRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    txn_type: Literal["credit", "debit"]
    amount: Decimal = Field(..., gt=0, le=Decimal("500000.00"))
    description: str = Field(default="Demo Voice Simulator Transfer", max_length=150)
