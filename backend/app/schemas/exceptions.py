import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ExceptionItem(BaseModel):
    id: uuid.UUID
    type: str
    line: int
    message: str
    team: str
    status: str
    acceptable: bool
    can_accept: bool
    fingerprint: str
    decided_note: str | None
    created_at: datetime
    order_number: str
    supplier_name: str
    invoice_number: str | None
    document_id: uuid.UUID | None
    filename: str | None


class NoteOut(BaseModel):
    id: uuid.UUID
    kind: str
    note: str
    filename: str | None
    by: str | None
    at: datetime


class ExceptionDetail(ExceptionItem):
    notes: list[NoteOut]


class AssignIn(BaseModel):
    team: Literal["accounts", "purchase", "warehouse", "qc"]


class AcceptIn(BaseModel):
    note: str = Field(max_length=2000)
    fingerprint: str = Field(max_length=2000)
