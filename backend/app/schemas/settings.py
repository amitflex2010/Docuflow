from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, StringConstraints, field_validator
from typing import Annotated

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
