import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, StringConstraints

from app.schemas.auth import Email, Name


class LoginIn(BaseModel):
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class AcceptIn(BaseModel):
    token: Annotated[str, StringConstraints(min_length=10, max_length=200)]
    full_name: Name
    password: Annotated[str, StringConstraints(min_length=10, max_length=200)]


class MeOut(BaseModel):
    email: str
    full_name: str
    supplier_name: str
    buyer_name: str


class PortalRfqItem(BaseModel):
    id: uuid.UUID
    number: str | None
    title: str
    status: str
    deadline: datetime | None
    accepting: bool
    invitation_status: str
    outcome: str | None  # "selected" or "not_selected", once an award is approved
    buyer_name: str


class PortalLine(BaseModel):
    line_no: int
    description: str
    quantity: Decimal
    unit_code: str | None
    specification: str | None


class PortalAttachment(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int


class PortalRfq(PortalRfqItem):
    specification: str | None
    delivery_terms: str | None
    payment_terms: str | None
    supplier_name: str
    lines: list[PortalLine]
    attachments: list[PortalAttachment]
