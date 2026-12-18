import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.auth import Email, Name

from app.schemas.deliveries import NoticeOut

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


class PortalOrderItem(BaseModel):
    id: uuid.UUID
    number: str
    status: str
    sent_version: int
    acknowledged_version: int | None
    total: Decimal
    expected_delivery: date
    sent_at: datetime
    buyer_name: str


class PortalOrderLine(BaseModel):
    line_no: int
    description: str
    specification: str | None
    quantity: Decimal
    unit_code: str | None
    unit_price: Decimal
    discount_pct: Decimal
    tax_rate: Decimal
    amount: Decimal


class PortalOrderVersion(BaseModel):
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
    sent_at: datetime
    lines: list[PortalOrderLine]


class PortalReceived(BaseModel):
    rfq_line_no: int
    description: str
    unit_code: str | None
    received: Decimal
    rejected: Decimal


class PortalInvoice(BaseModel):
    id: uuid.UUID
    filename: str
    submitted_at: datetime
    state: Literal["received", "under_review", "accepted", "rejected"]
    invoice_number: str | None
    total: Decimal | None
    reason: str | None


class PortalOrder(PortalOrderItem):
    receipts: list[PortalReceived]
    versions: list[PortalOrderVersion]
    notices: list[NoticeOut]
    invoices: list[PortalInvoice]
    can_invoice: bool


class OrderAnswer(BaseModel):
    version_no: int
    decision: Literal["accepted", "rejected", "change_requested"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
