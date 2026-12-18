import uuid
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, StringConstraints, field_validator

GSTIN = Annotated[str, StringConstraints(pattern=r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")]


class SettingsOut(BaseModel):
    name: str
    gstin: str | None
    address: str | None
    timezone: str
    financial_year_start_month: int


class SettingsIn(BaseModel):
    gstin: GSTIN | None = None
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    timezone: str
    financial_year_start_month: int = Field(ge=1, le=12)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown time zone")
        return value


Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=3)]
MatchMode = Literal["order", "receipt", "inspection"]


class MatchCategory(BaseModel):
    category_id: uuid.UUID
    mode: MatchMode
    quantity_pct: Percent
    price_pct: Percent


class MatchPolicyIn(BaseModel):
    mode: MatchMode
    quantity_pct: Percent
    price_pct: Percent
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    categories: list[MatchCategory] = Field(max_length=100)


class MatchPolicyOut(MatchPolicyIn):
    version: int

