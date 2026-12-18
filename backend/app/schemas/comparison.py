import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator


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
    scores: dict[str, Decimal | None]  # by criterion key, out of 100
    total: Decimal | None
    rank: int | None
    manual_notes: dict[str, str]


class Terms(BaseModel):
    delivery_terms: str | None
    payment_terms: str | None
    needed_by: date | None


class Criterion(BaseModel):
    key: str
    name: str
    kind: str
    weight: int


class ComparisonOut(BaseModel):
    lines: list[ComparisonLine]
    quotes: list[ComparisonQuote]
    criteria: list[Criterion]
    terms: Terms


class CriterionIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    kind: Literal["price", "delivery", "warranty", "manual"]
    weight: Annotated[int, Field(ge=1, le=100)]


class CriteriaIn(BaseModel):
    criteria: Annotated[list[CriterionIn], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def consistent(self):
        automatic = [c.kind for c in self.criteria if c.kind != "manual"]
        if len(automatic) != len(set(automatic)):
            raise ValueError("Price, delivery and warranty can each be used once.")
        if sum(c.weight for c in self.criteria) != 100:
            raise ValueError("The weights must add up to 100.")
        return self


class ScoreIn(BaseModel):
    supplier_id: uuid.UUID
    key: str
    score: Annotated[int, Field(ge=0, le=100)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class Citation(BaseModel):
    field: str
    value: str | None


class StatementOut(BaseModel):
    text: str
    cites: list[Citation]


class ExplanationOut(BaseModel):
    status: str
    error: str | None
    dropped: int
    created_at: datetime
    stale: bool
    statements: list[StatementOut]
