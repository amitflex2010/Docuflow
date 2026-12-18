import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.deliveries import NoticeOut, ScheduleOut
from app.schemas.purchase_orders import Balance, Positive, Text


class ReceiptLineIn(BaseModel):
    rfq_line_no: int
    quantity: Positive


class ReceiptIn(BaseModel):
    received_on: date
    challan_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    notes: Text | None = None
    lines: Annotated[list[ReceiptLineIn], Field(min_length=1, max_length=200)]


class ReceiptCreate(ReceiptIn):
    order_id: uuid.UUID


class PostIn(BaseModel):
    override_reason: Text | None = None


class ReceiptLineOut(BaseModel):
    rfq_line_no: int
    description: str
    unit_code: str | None
    quantity: Decimal
    accepted: Decimal
    rejected: Decimal
    undecided: Decimal


class ReceiptOut(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    order_number: str
    supplier_name: str
    number: str
    status: str
    received_on: date
    challan_number: str | None
    notes: str | None
    override_reason: str | None
    created_by: uuid.UUID | None
    posted_by: uuid.UUID | None
    posted_at: datetime | None
    reversed_at: datetime | None
    reversal_reason: str | None
    inspection_status: str
    lines: list[ReceiptLineOut]


class ReceivableOrder(BaseModel):
    id: uuid.UUID
    number: str
    supplier_name: str
    receipt_status: str
    expected_delivery: date
    lines: list[Balance]
    schedule: list[ScheduleOut]
    notices: list[NoticeOut]


Quantity = Annotated[Decimal, Field(ge=0, lt=Decimal("1e12"), decimal_places=4)]


class InspectionLine(BaseModel):
    rfq_line_no: int
    inspected: Positive
    accepted: Quantity
    rejected: Quantity
    pending: Quantity
    rejection_reason: Text | None = None


class InspectionIn(BaseModel):
    receipt_id: uuid.UUID
    notes: Text | None = None
    lines: Annotated[list[InspectionLine], Field(min_length=1, max_length=200)]


class InspectionLineOut(BaseModel):
    rfq_line_no: int
    inspected: Decimal
    accepted: Decimal
    rejected: Decimal
    pending: Decimal
    rejection_reason: str | None


class InspectionOut(BaseModel):
    id: uuid.UUID
    receipt_id: uuid.UUID
    status: str
    notes: str | None
    inspected_by: uuid.UUID | None
    inspected_at: datetime
    reversed_at: datetime | None
    reversal_reason: str | None
    lines: list[InspectionLineOut]
