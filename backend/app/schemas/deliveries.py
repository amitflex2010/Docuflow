import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.purchase_orders import Positive, Text


class NoticeLineIn(BaseModel):
    line_no: int
    quantity: Positive


class NoticeIn(BaseModel):
    challan_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    dispatched_on: date
    expected_on: date | None = None
    transporter: Text | None = None
    notes: Text | None = None
    lines: Annotated[list[NoticeLineIn], Field(min_length=1, max_length=200)]


class NoticeLineOut(BaseModel):
    rfq_line_no: int
    description: str
    unit_code: str | None
    quantity: Decimal


class NoticeOut(BaseModel):
    id: uuid.UUID
    challan_number: str
    dispatched_on: date
    expected_on: date | None
    transporter: str | None
    notes: str | None
    created_at: datetime
    lines: list[NoticeLineOut]


class ScheduleRow(BaseModel):
    rfq_line_no: int
    due_date: date
    quantity: Positive


class ScheduleIn(BaseModel):
    rows: Annotated[list[ScheduleRow], Field(max_length=500)]


class ScheduleOut(BaseModel):
    rfq_line_no: int
    due_date: date
    quantity: Decimal
