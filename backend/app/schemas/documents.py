import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class UploadedDocument(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    status: str


class RejectedFile(BaseModel):
    filename: str
    reason: str


class UploadResult(BaseModel):
    documents: list[UploadedDocument]
    rejected: list[RejectedFile]


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DocumentOut(Model):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    status: str
    page_count: int | None
    error: str | None
    created_at: datetime


class JobOut(Model):
    id: uuid.UUID
    status: str
    attempts: int
    error: str | None
    created_at: datetime
    updated_at: datetime


class ItemOut(Model):
    line_number: int
    description: str | None
    hsn_sac: str | None
    quantity: Decimal | None
    unit: str | None
    unit_price: Decimal | None
    discount: Decimal | None
    tax_rate: Decimal | None
    line_total: Decimal | None


class InvoiceOut(Model):
    supplier_name: str | None
    supplier_gstin: str | None
    supplier_address: str | None
    supplier_state: str | None
    buyer_name: str | None
    buyer_gstin: str | None
    buyer_address: str | None
    buyer_state: str | None
    invoice_number: str | None
    invoice_date: date | None
    due_date: date | None
    po_number: str | None
    currency: str | None
    taxable_amount: Decimal | None
    discount: Decimal | None
    round_off: Decimal | None
    cgst: Decimal | None
    sgst: Decimal | None
    igst: Decimal | None
    cess: Decimal | None
    total: Decimal | None
    items: list[ItemOut]


class DocumentDetail(Model):
    document: DocumentOut
    jobs: list[JobOut]
    invoice: InvoiceOut | None


class FileLink(BaseModel):
    url: str
