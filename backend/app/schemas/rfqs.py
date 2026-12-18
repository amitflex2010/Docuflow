import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.auth import Name
from app.schemas.masters import Text


class RfqIn(BaseModel):
    title: Name
    specification: Text | None = None
    delivery_terms: Text | None = None
    payment_terms: Text | None = None
    deadline: AwareDatetime | None = None


class RfqCreate(RfqIn):
    # Which requisition lines to ask about; all of them when left out.
    line_nos: list[int] | None = Field(default=None, max_length=200)


class RfqUpdate(RfqIn):
    version: int


class InviteEntry(BaseModel):
    supplier_id: uuid.UUID
    contact_id: uuid.UUID


class Invitations(BaseModel):
    suppliers: list[InviteEntry] = Field(max_length=50)


class RfqLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    line_no: int
    source_line_no: int | None
    item_id: uuid.UUID | None
    description: str
    quantity: Decimal
    unit_id: uuid.UUID
    unit_code: str | None = None
    specification: str | None


class InvitationOut(BaseModel):
    id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    contact_id: uuid.UUID | None
    contact_email: str
    status: str
    invited_at: datetime | None
    viewed_at: datetime | None
    reminded_at: datetime | None
    revision_until: datetime | None


class RfqOut(BaseModel):
    id: uuid.UUID
    number: str | None
    requisition_id: uuid.UUID
    title: str
    specification: str | None
    delivery_terms: str | None
    payment_terms: str | None
    deadline: datetime | None
    status: str
    version: int
    published_at: datetime | None
    closed_at: datetime | None
    lines: list[RfqLineOut]
    invitations: list[InvitationOut]


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    invitation_id: uuid.UUID | None
    kind: str
    detail: dict
    created_at: datetime


class ReasonIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
