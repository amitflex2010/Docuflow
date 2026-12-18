import uuid
from datetime import date, datetime
from decimal import Decimal

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field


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
    source: str = "internal"
    review_status: str = "pending"
    supplier_name: str | None = None
    order_number: str | None = None
    possible_duplicate: bool = False
    match_status: str | None = None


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
    order_line: int | None = None
    is_freight: bool = False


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
    document_type: str | None
    items: list[ItemOut]


class ReviewOut(Model):
    status: str
    note: str | None
    edit_version: int
    order_id: uuid.UUID | None
    order_number: str | None
    supplier_name: str | None
    source: str


class CheckOut(Model):
    code: str
    message: str
    blocking: bool


class ChangeOut(Model):
    field: str
    before: Any
    after: Any
    by: str | None
    at: datetime


class ReadingOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    model: str
    prompt_version: str
    duration_ms: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: str | None


class OrderChoice(Model):
    id: uuid.UUID
    number: str
    supplier_name: str


class OrderLineOut(Model):
    line_no: int
    description: str
    unit: str | None
    quantity: Decimal
    price: Decimal


class PairOut(Model):
    order_line: int | None
    freight: bool


class ExceptionOut(Model):
    id: uuid.UUID
    type: str
    line: int
    message: str
    acceptable: bool
    team: str
    status: str
    decided_note: str | None


class StatementOut(Model):
    text: str
    cites: list[str]


class ExplanationOut(Model):
    status: str
    statements: list[StatementOut]
    error: str | None


class MatchOut(Model):
    explanation: ExplanationOut | None
    status: str | None
    matched_at: datetime | None
    order_lines: list[OrderLineOut]
    pairs: list[PairOut]
    exceptions: list[ExceptionOut]


class DocumentDetail(Model):
    document: DocumentOut
    jobs: list[JobOut]
    invoice: InvoiceOut | None
    review: ReviewOut
    checks: list[CheckOut]
    original: dict | None
    changes: list[ChangeOut]
    reading: ReadingOut | None
    match: MatchOut | None


class FileLink(BaseModel):
    url: str


Money = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]
Number = Annotated[Decimal, Field(max_digits=18, decimal_places=4)]
Short = Annotated[str, Field(max_length=200)]
Long = Annotated[str, Field(max_length=2000)]


class ItemIn(BaseModel):
    description: Long | None = None
    hsn_sac: Short | None = None
    quantity: Number | None = None
    unit: Short | None = None
    unit_price: Number | None = None
    discount: Money | None = None
    tax_rate: Annotated[Decimal, Field(max_digits=7, decimal_places=4)] | None = None
    line_total: Money | None = None
    order_line: int | None = None
    is_freight: bool = False


class InvoiceIn(BaseModel):
    """Everything on the review screen. What is left out is cleared."""

    edit_version: int
    order_id: uuid.UUID | None = None
    document_type: Annotated[str, Field(pattern="^(invoice|credit_note|other)$")] | None = None
    supplier_name: Short | None = None
    supplier_gstin: Short | None = None
    supplier_address: Long | None = None
    supplier_state: Short | None = None
    buyer_name: Short | None = None
    buyer_gstin: Short | None = None
    buyer_address: Long | None = None
    buyer_state: Short | None = None
    invoice_number: Short | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: Short | None = None
    currency: Short | None = None
    taxable_amount: Money | None = None
    discount: Money | None = None
    round_off: Money | None = None
    cgst: Money | None = None
    sgst: Money | None = None
    igst: Money | None = None
    cess: Money | None = None
    total: Money | None = None
    items: Annotated[list[ItemIn], Field(max_length=500)]


class ConfirmIn(BaseModel):
    edit_version: int
    note: Long | None = None


class RejectIn(BaseModel):
    edit_version: int
    reason: Long
