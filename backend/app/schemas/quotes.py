import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.masters import Text

Money = Decimal


class QuoteLineIn(BaseModel):
    rfq_line_no: int = Field(ge=1, le=100000)
    description: Text | None = None  # defaults to the RFQ line's
    spec_response: Text | None = None
    quantity: Decimal | None = Field(default=None, gt=0, lt=Decimal("1e9"))
    unit_code: Text | None = None
    unit_price: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e12"))
    discount_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    tax_rate: Decimal = Field(default=Decimal(0), ge=0, le=100)
    line_delivery_days: int | None = Field(default=None, ge=0, le=3650)
    no_bid: bool = False


class QuoteIn(BaseModel):
    valid_until: date | None = None
    delivery_days: int | None = Field(default=None, ge=0, le=3650)
    warranty_months: int | None = Field(default=None, ge=0, le=600)
    payment_terms: Text | None = None
    freight: Decimal = Field(default=Decimal(0), ge=0, lt=Decimal("1e12"))
    notes: Text | None = None
    lines: list[QuoteLineIn] = Field(default_factory=list, max_length=200)
    edit_version: int | None = None  # required once a draft exists

    @model_validator(mode="after")
    def one_line_per_rfq_line(self):
        numbers = [line.rfq_line_no for line in self.lines]
        if len(set(numbers)) != len(numbers):
            raise ValueError("Each RFQ line can be quoted once.")
        return self


class LineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    rfq_line_no: int
    description: str
    spec_response: str | None
    quantity: Decimal | None
    unit_code: str | None
    unit_price: Decimal | None
    discount_pct: Decimal
    tax_rate: Decimal
    line_delivery_days: int | None
    no_bid: bool


class QuoteAttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int


class PreviewOut(BaseModel):
    subtotal: Decimal
    tax_total: Decimal
    grand_total: Decimal


class VersionOut(BaseModel):
    id: uuid.UUID
    version_no: int
    status: str
    valid_until: date | None
    delivery_days: int | None
    warranty_months: int | None
    payment_terms: str | None
    freight: Decimal
    notes: str | None
    edit_version: int
    subtotal: Decimal | None
    tax_total: Decimal | None
    grand_total: Decimal | None
    submitted_at: datetime | None
    lines: list[LineOut]
    attachments: list[QuoteAttachmentOut]
    preview: PreviewOut | None  # only on a draft, from the same arithmetic the database applies on submit


class ExtractionOut(BaseModel):
    """What the AI read from one file. Never the raw model output."""

    id: uuid.UUID
    attachment_id: uuid.UUID
    filename: str
    status: str
    normalized: dict | None
    issues: list[dict]
    error: str | None


class ApplyIn(BaseModel):
    edit_version: int


class QuoteView(BaseModel):
    rfq_id: uuid.UUID
    can_edit: bool
    can_revise: bool
    declined: bool
    versions: list[VersionOut]


# ---- the buyer's side ----------------------------------------------------------------------------------------------
class ReviewAttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    url: str | None = None  # a short-lived link, only when one version is opened


class ReviewVersionOut(BaseModel):
    version_no: int
    valid_until: date | None
    delivery_days: int | None
    warranty_months: int | None
    payment_terms: str | None
    freight: Decimal
    notes: str | None
    subtotal: Decimal
    tax_total: Decimal
    grand_total: Decimal
    submitted_at: datetime
    lines: list[LineOut]
    attachments: list[ReviewAttachmentOut]


class HistoryOut(BaseModel):
    version_no: int
    submitted_at: datetime
    grand_total: Decimal


class ReviewQuoteOut(BaseModel):
    quote_id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    latest: ReviewVersionOut
    history: list[HistoryOut]  # every submitted version, oldest first; the latest is `latest`


class ReviewOut(BaseModel):
    sealed: bool
    submitted_count: int
    quotes: list[ReviewQuoteOut]
