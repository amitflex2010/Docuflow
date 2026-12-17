import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.auth import Email, Name
from app.schemas.masters import Code, Text
from app.schemas.settings import GSTIN

PAN = Annotated[str, StringConstraints(pattern=r"^[A-Z]{5}\d{4}[A-Z]$")]
Status = Literal["pending", "active", "on_hold", "blocked", "archived"]


class SupplierIn(BaseModel):
    name: Name
    code: Code | None = None
    gstin: GSTIN | None = None
    pan: PAN | None = None
    address: Text | None = None
    payment_terms: Text | None = None


class ContactIn(BaseModel):
    name: Name
    email: Email | None = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    is_primary: bool = False


class ContactOut(ContactIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class Contacts(BaseModel):
    contacts: list[ContactIn]


class Categories(BaseModel):
    category_ids: list[uuid.UUID]


class StatusChange(BaseModel):
    status: Status
    reason: str | None = None


class SupplierOut(BaseModel):
    id: uuid.UUID
    code: str | None
    name: str
    gstin: str | None
    pan: str | None
    address: str | None
    payment_terms: str | None
    status: str
    status_reason: str | None
    contacts: list[ContactOut] = []
    category_ids: list[uuid.UUID] = []
