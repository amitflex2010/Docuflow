import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Amount = Annotated[Decimal, Field(ge=0, lt=Decimal("1e12"), decimal_places=4)]
Positive = Annotated[Decimal, Field(gt=0, lt=Decimal("1e12"), decimal_places=4)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]


class DraftLine(BaseModel):
    line_no: int
    quantity: Positive
    unit_price: Positive
    discount_pct: Percent
    tax_rate: Percent


class DraftIn(BaseModel):
    delivery_address: Text
    delivery_terms: Text | None = None
    payment_terms: Text | None = None
    expected_delivery: date
    notes: Text | None = None
    freight: Amount
    lines: Annotated[list[DraftLine], Field(min_length=1, max_length=200)]
    edit_version: int

    @model_validator(mode="after")
    def each_line_once(self):
        if len({line.line_no for line in self.lines}) != len(self.lines):
            raise ValueError("Each line appears once.")
        return self


class LineOut(BaseModel):
    line_no: int
    rfq_line_no: int
    description: str
    specification: str | None
    quantity: Decimal
    unit_code: str | None
    unit_price: Decimal
    discount_pct: Decimal
    tax_rate: Decimal
    amount: Decimal


class VersionApproval(BaseModel):
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reason: str | None


class VersionOut(BaseModel):
    approvals: list[VersionApproval]
    version_no: int
    status: str
    delivery_address: str
    delivery_terms: str | None
    payment_terms: str | None
    expected_delivery: date
    notes: str | None
    freight: Decimal
    net_total: Decimal
    tax_total: Decimal
    total: Decimal
    change_reason: str | None
    edit_version: int
    sent_at: datetime | None
    lines: list[LineOut]


class Balance(BaseModel):
    rfq_line_no: int
    description: str
    specification: str | None
    unit_code: str | None
    ordered: Decimal
    received: Decimal
    balance: Decimal
    accepted: Decimal
    rejected: Decimal
    undecided: Decimal


class OrderItem(BaseModel):
    receipt_status: str
    id: uuid.UUID
    number: str
    status: str
    rfq_id: uuid.UUID
    award_id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    current_version: int
    sent_version: int | None
    acknowledged_version: int | None
    total: Decimal
    expected_delivery: date
    created_at: datetime


class ResponseOut(BaseModel):
    version_no: int
    decision: str
    note: str | None
    answered_by: str | None
    created_at: datetime


class OrderOut(OrderItem):
    balances: list[Balance]
    responses: list[ResponseOut]
    closed_reason: str | None
    differences: list[str]
    email_problem: bool
    versions: list[VersionOut]


class OrderPolicy(BaseModel):
    approve_every_order: bool


class ReasonIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
