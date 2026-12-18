from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from app.schemas.purchase_orders import Positive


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
