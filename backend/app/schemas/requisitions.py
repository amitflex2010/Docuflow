import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import Name
from app.schemas.masters import Text

Priority = Literal["low", "normal", "high", "urgent"]
Quantity = Annotated[Decimal, Field(gt=0, lt=1_000_000_000, max_digits=18, decimal_places=4)]
Price = Annotated[Decimal, Field(ge=0, lt=1_000_000_000_000, max_digits=18, decimal_places=2)]


class LineIn(BaseModel):
    item_id: uuid.UUID | None = None
    description: Text | None = None
    quantity: Quantity
    unit_id: uuid.UUID | None = None
    estimated_unit_price: Price | None = None
    specification: Text | None = None


class RequisitionIn(BaseModel):
    title: Name
    department_id: uuid.UUID
    cost_centre_id: uuid.UUID | None = None
    needed_by: date | None = None
    priority: Priority = "normal"
    justification: Text | None = None
    lines: list[LineIn] = Field(default=[], max_length=200)


class RequisitionUpdate(RequisitionIn):
    version: int


class LineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    line_no: int
    item_id: uuid.UUID | None
    description: str
    quantity: Decimal
    unit_id: uuid.UUID
    estimated_unit_price: Decimal | None
    specification: str | None


class RequisitionOut(BaseModel):
    id: uuid.UUID
    number: str | None
    title: str
    requester_id: uuid.UUID
    department_id: uuid.UUID
    cost_centre_id: uuid.UUID | None
    needed_by: date | None
    priority: str
    justification: str | None
    status: str
    version: int
    lines: list[LineOut]
    total_estimate: str


class AttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int


class AttachmentUpload(BaseModel):
    attachments: list[AttachmentOut]
    rejected: list[dict]


class FileLink(BaseModel):
    url: str
