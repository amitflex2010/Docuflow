import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel


class OfferOut(BaseModel):
    quantity: Decimal | None
    unit_code: str | None
    unit_price: Decimal | None
    discount_pct: Decimal
    tax_rate: Decimal
    net: Decimal | None
    tax: Decimal | None
    amount: Decimal | None
    delivery_days: int | None
    spec_response: str | None
    no_bid: bool
    lowest: bool


class LastAwarded(BaseModel):
    unit_price: Decimal
    awarded_at: datetime


class ComparisonLine(BaseModel):
    line_no: int
    description: str
    requested_quantity: Decimal
    unit_code: str | None
    specification: str | None
    last_awarded: LastAwarded | None
    offers: dict[str, OfferOut | None]  # by supplier id


class Flag(BaseModel):
    code: str
    line_no: int | None
    message: str


class ComparisonQuote(BaseModel):
    supplier_id: uuid.UUID
    supplier_name: str
    version_id: uuid.UUID
    version_no: int
    net_total: Decimal
    tax_total: Decimal
    freight: Decimal
    landed_total: Decimal  # the version's frozen grand total
    delivery_days: int
    warranty_months: int | None
    payment_terms: str | None
    valid_until: date
    notes: str | None
    full_coverage: bool
    expired: bool
    flags: list[Flag]


class Terms(BaseModel):
    delivery_terms: str | None
    payment_terms: str | None
    needed_by: date | None


class ComparisonOut(BaseModel):
    lines: list[ComparisonLine]
    quotes: list[ComparisonQuote]
    terms: Terms
