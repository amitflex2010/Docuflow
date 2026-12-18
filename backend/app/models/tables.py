import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, FetchedValue, ForeignKey, Numeric, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import DateTime


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB}


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str]
    gstin: Mapped[str | None]
    address: Mapped[str | None]
    timezone: Mapped[str] = mapped_column(server_default="Asia/Kolkata")
    financial_year_start_month: Mapped[int] = mapped_column(server_default="4")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    full_name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TenantUser(Base):
    __tablename__ = "tenant_users"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    roles: Mapped[list[str]] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuthSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    active_tenant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenants.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]
    detail: Mapped[dict]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


Money = Numeric(18, 2)
Quantity = Numeric(18, 4)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    uploaded_by: Mapped[uuid.UUID | None]
    filename: Mapped[str]
    content_type: Mapped[str]
    extension: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str]
    status: Mapped[str]
    page_count: Mapped[int | None]
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    source: Mapped[str] = mapped_column(server_default="internal")
    supplier_id: Mapped[uuid.UUID | None]
    order_id: Mapped[uuid.UUID | None]
    supplier_user_id: Mapped[uuid.UUID | None]
    sha256: Mapped[str | None]
    review_status: Mapped[str] = mapped_column(server_default="pending")
    review_note: Mapped[str | None]
    reviewed_by: Mapped[uuid.UUID | None]
    reviewed_at: Mapped[datetime | None]
    edit_version: Mapped[int] = mapped_column(server_default="1")
    match_status: Mapped[str | None]


class DocumentPage(Base):
    __tablename__ = "document_pages"
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    page_number: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str]
    text: Mapped[str]


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    status: Mapped[str]
    attempts: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]
    locked_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Extraction(Base):
    __tablename__ = "extractions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    job_id: Mapped[uuid.UUID]
    provider: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    duration_ms: Mapped[int]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    raw: Mapped[dict]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    supplier_name: Mapped[str | None]
    supplier_gstin: Mapped[str | None]
    supplier_address: Mapped[str | None]
    supplier_state: Mapped[str | None]
    buyer_name: Mapped[str | None]
    buyer_gstin: Mapped[str | None]
    buyer_address: Mapped[str | None]
    buyer_state: Mapped[str | None]
    invoice_number: Mapped[str | None]
    invoice_date: Mapped[date | None]
    due_date: Mapped[date | None]
    po_number: Mapped[str | None]
    currency: Mapped[str | None]
    taxable_amount: Mapped[Decimal | None] = mapped_column(Money)
    discount: Mapped[Decimal | None] = mapped_column(Money)
    round_off: Mapped[Decimal | None] = mapped_column(Money)
    cgst: Mapped[Decimal | None] = mapped_column(Money)
    sgst: Mapped[Decimal | None] = mapped_column(Money)
    igst: Mapped[Decimal | None] = mapped_column(Money)
    cess: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    document_type: Mapped[str | None]


class InvoiceChange(Base):
    """One value a person changed on an invoice. Added to, never edited."""

    __tablename__ = "invoice_changes"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    field: Mapped[str]
    before: Mapped[Any] = mapped_column(JSONB)
    after: Mapped[Any] = mapped_column(JSONB)
    user_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MatchPolicy(Base):
    __tablename__ = "match_policies"
    tenant_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(server_default="1")
    mode: Mapped[str]
    quantity_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    price_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    categories: Mapped[Any] = mapped_column(JSONB)


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    tenant_id: Mapped[uuid.UUID]
    invoice_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    line_number: Mapped[int] = mapped_column(primary_key=True)
    description: Mapped[str | None]
    hsn_sac: Mapped[str | None]
    unit: Mapped[str | None]
    quantity: Mapped[Decimal | None] = mapped_column(Quantity)
    unit_price: Mapped[Decimal | None] = mapped_column(Quantity)
    discount: Mapped[Decimal | None] = mapped_column(Money)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    line_total: Mapped[Decimal | None] = mapped_column(Money)
    order_line: Mapped[int | None]
    is_freight: Mapped[bool] = mapped_column(server_default="false")


class MatchResult(Base):
    """What one matching compared and concluded. Added to, never edited."""

    __tablename__ = "match_results"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID]
    status: Mapped[str]
    policy_version: Mapped[int]
    input_hash: Mapped[str]
    snapshot: Mapped[Any] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MatchException(Base):
    __tablename__ = "match_exceptions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    key: Mapped[str]
    type: Mapped[str]
    line: Mapped[int]
    message: Mapped[str]
    acceptable: Mapped[bool]
    team: Mapped[str]
    fingerprint: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="open")
    decided_by: Mapped[uuid.UUID | None]
    decided_note: Mapped[str | None]
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ExceptionNote(Base):
    """A note, an assignment or an acceptance on a difference, with any evidence. Added to, never edited."""

    __tablename__ = "exception_notes"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    exception_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID | None]
    kind: Mapped[str]
    note: Mapped[str]
    filename: Mapped[str | None]
    content_type: Mapped[str | None]
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    storage_key: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class MatchExplanation(Base):
    __tablename__ = "match_explanations"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    payload: Mapped[dict] = mapped_column(JSONB)
    payload_hash: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    statements: Mapped[list] = mapped_column(JSONB, server_default="[]")
    dropped: Mapped[int] = mapped_column(server_default="0")
    raw: Mapped[dict | None] = mapped_column(JSONB)
    model: Mapped[str | None]
    prompt_version: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    duration_ms: Mapped[int | None]
    error: Mapped[str | None]
    locked_until: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class EmailToken(Base):
    """A single-use emailed link (password reset, invitation). Reached only by token."""

    __tablename__ = "email_tokens"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    purpose: Mapped[str]
    email: Mapped[str]
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    roles: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    supplier_id: Mapped[uuid.UUID | None]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Unit(Base):
    __tablename__ = "units"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    code: Mapped[str]
    name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ItemCategory(Base):
    __tablename__ = "item_categories"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Item(Base):
    __tablename__ = "items"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    code: Mapped[str]
    name: Mapped[str]
    description: Mapped[str | None]
    category_id: Mapped[uuid.UUID | None]
    unit_id: Mapped[uuid.UUID]
    active: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CostCentre(Base):
    __tablename__ = "cost_centres"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    code: Mapped[str]
    name: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    name: Mapped[str]
    head_user_id: Mapped[uuid.UUID | None]
    active: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DepartmentMember(Base):
    __tablename__ = "department_members"
    tenant_id: Mapped[uuid.UUID]
    department_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    code: Mapped[str | None]
    name: Mapped[str]
    gstin: Mapped[str | None]
    pan: Mapped[str | None]
    address: Mapped[str | None]
    payment_terms: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="pending")
    status_reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierContact(Base):
    __tablename__ = "supplier_contacts"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    name: Mapped[str]
    email: Mapped[str | None]
    phone: Mapped[str | None]
    is_primary: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierCategory(Base):
    __tablename__ = "supplier_categories"
    tenant_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    category_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)


class Requisition(Base):
    __tablename__ = "purchase_requisitions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    number: Mapped[str | None]
    title: Mapped[str]
    requester_id: Mapped[uuid.UUID]
    department_id: Mapped[uuid.UUID]
    cost_centre_id: Mapped[uuid.UUID | None]
    needed_by: Mapped[date | None]
    priority: Mapped[str] = mapped_column(server_default="normal")
    justification: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="draft")
    submitted_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RequisitionLine(Base):
    __tablename__ = "purchase_requisition_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    requisition_id: Mapped[uuid.UUID]
    line_no: Mapped[int]
    item_id: Mapped[uuid.UUID | None]
    description: Mapped[str]
    quantity: Mapped[Decimal] = mapped_column(Quantity)
    unit_id: Mapped[uuid.UUID]
    estimated_unit_price: Mapped[Decimal | None] = mapped_column(Money)
    specification: Mapped[str | None]


class RequisitionAttachment(Base):
    __tablename__ = "requisition_attachments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    requisition_id: Mapped[uuid.UUID]
    filename: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str]
    uploaded_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ApprovalPolicy(Base):
    __tablename__ = "approval_policies"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    object_type: Mapped[str]
    version: Mapped[int]
    steps: Mapped[list] = mapped_column(JSONB)
    active: Mapped[bool] = mapped_column(server_default="true")


class ApprovalInstance(Base):
    __tablename__ = "approval_instances"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    object_type: Mapped[str]
    object_id: Mapped[uuid.UUID]
    policy_id: Mapped[uuid.UUID]
    policy_version: Mapped[int]
    status: Mapped[str] = mapped_column(server_default="pending")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    decided_at: Mapped[datetime | None]


class ApprovalTask(Base):
    __tablename__ = "approval_tasks"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    instance_id: Mapped[uuid.UUID]
    step_no: Mapped[int]
    assignee_user_id: Mapped[uuid.UUID | None]
    assignee_permission: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="pending")
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    object_type: Mapped[str]
    object_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID | None]
    body: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierUser(Base):
    """A person at a supplier who signs in to the portal. Not a member of the organization."""

    __tablename__ = "supplier_users"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    email: Mapped[str]
    full_name: Mapped[str]
    password_hash: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierSession(Base):
    __tablename__ = "supplier_sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    supplier_user_id: Mapped[uuid.UUID]
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Rfq(Base):
    __tablename__ = "rfqs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    number: Mapped[str | None]
    requisition_id: Mapped[uuid.UUID]
    title: Mapped[str]
    specification: Mapped[str | None]
    delivery_terms: Mapped[str | None]
    payment_terms: Mapped[str | None]
    deadline: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(server_default="draft")
    created_by: Mapped[uuid.UUID | None]
    published_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RfqLine(Base):
    __tablename__ = "rfq_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    line_no: Mapped[int]
    source_line_no: Mapped[int | None]
    item_id: Mapped[uuid.UUID | None]
    description: Mapped[str]
    quantity: Mapped[Decimal]
    unit_id: Mapped[uuid.UUID]
    unit_code: Mapped[str | None]
    specification: Mapped[str | None]


class RfqInvitation(Base):
    __tablename__ = "rfq_supplier_invitations"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    contact_id: Mapped[uuid.UUID | None]
    contact_email: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="invited")
    invited_at: Mapped[datetime | None]
    viewed_at: Mapped[datetime | None]
    reminded_at: Mapped[datetime | None]
    revision_until: Mapped[datetime | None]
    revision_reason: Mapped[str | None]
    outcome: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RfqEvent(Base):
    __tablename__ = "rfq_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    invitation_id: Mapped[uuid.UUID | None]
    kind: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class QuoteEvaluation(Base):
    __tablename__ = "quote_evaluations"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    versions: Mapped[dict] = mapped_column(JSONB)
    criteria: Mapped[list] = mapped_column(JSONB, server_default="[]")
    manual_scores: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    active: Mapped[bool] = mapped_column(server_default="true")
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class EvaluationCriterion(Base):
    __tablename__ = "evaluation_criteria"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    key: Mapped[str]
    name: Mapped[str]
    kind: Mapped[str]
    weight: Mapped[int]
    position: Mapped[int]


class SupplierAward(Base):
    __tablename__ = "supplier_awards"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    evaluation_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default="pending")
    justification: Mapped[str]
    override_reason: Mapped[str | None]
    total: Mapped[Decimal]
    required_permission: Mapped[str]
    snapshot: Mapped[dict] = mapped_column(JSONB)
    recommended_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierAwardLine(Base):
    __tablename__ = "supplier_award_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    award_id: Mapped[uuid.UUID]
    rfq_line_no: Mapped[int]
    supplier_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    quantity: Mapped[Decimal]
    unit_code: Mapped[str | None]
    unit_price: Mapped[Decimal]
    discount_pct: Mapped[Decimal]
    tax_rate: Mapped[Decimal]
    amount: Mapped[Decimal]


class EvaluationExplanation(Base):
    __tablename__ = "evaluation_explanations"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    evaluation_id: Mapped[uuid.UUID]
    payload: Mapped[dict] = mapped_column(JSONB)
    aliases: Mapped[dict] = mapped_column(JSONB)
    payload_hash: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    statements: Mapped[list] = mapped_column(JSONB, server_default="[]")
    dropped: Mapped[int] = mapped_column(server_default="0")
    raw: Mapped[dict | None] = mapped_column(JSONB)
    model: Mapped[str | None]
    prompt_version: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    duration_ms: Mapped[int | None]
    error: Mapped[str | None]
    locked_until: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RfqAttachment(Base):
    __tablename__ = "rfq_attachments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    filename: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str]
    uploaded_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierQuote(Base):
    __tablename__ = "supplier_quotes"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierQuoteVersion(Base):
    __tablename__ = "supplier_quote_versions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    quote_id: Mapped[uuid.UUID]
    version_no: Mapped[int] = mapped_column(server_default=FetchedValue())  # given by the database; never sent by us
    status: Mapped[str] = mapped_column(server_default="draft")
    currency: Mapped[str] = mapped_column(server_default="INR")
    valid_until: Mapped[date | None]
    delivery_days: Mapped[int | None]
    warranty_months: Mapped[int | None]
    payment_terms: Mapped[str | None]
    freight: Mapped[Decimal] = mapped_column(Numeric(18, 4), server_default="0")
    notes: Mapped[str | None]
    edit_version: Mapped[int] = mapped_column(server_default="1")
    # Written only by submit_quote_version(); FetchedValue keeps them out of our INSERTs.
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), server_default=FetchedValue())
    tax_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), server_default=FetchedValue())
    grand_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), server_default=FetchedValue())
    submitted_at: Mapped[datetime | None] = mapped_column(server_default=FetchedValue())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierQuoteLine(Base):
    __tablename__ = "supplier_quote_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    rfq_line_no: Mapped[int]
    description: Mapped[str]
    spec_response: Mapped[str | None]
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unit_code: Mapped[str | None]
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    discount_pct: Mapped[Decimal] = mapped_column(Numeric(7, 4), server_default="0")
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), server_default="0")
    line_delivery_days: Mapped[int | None]
    no_bid: Mapped[bool] = mapped_column(server_default="false")


class QuoteAttachment(Base):
    __tablename__ = "quote_attachments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    filename: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RfqClarification(Base):
    __tablename__ = "rfq_clarifications"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    rfq_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    question: Mapped[str]
    asked_at: Mapped[datetime] = mapped_column(server_default=func.now())
    answer: Mapped[str | None]
    answered_by: Mapped[uuid.UUID | None]
    answered_at: Mapped[datetime | None]
    share_with_all: Mapped[bool] = mapped_column(server_default="false")


class QuoteEvent(Base):
    __tablename__ = "quote_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    quote_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID | None]
    kind: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class QuoteExtraction(Base):
    __tablename__ = "quote_extractions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    attachment_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    locked_until: Mapped[datetime | None]
    raw: Mapped[dict | None] = mapped_column(JSONB)
    normalized: Mapped[dict | None] = mapped_column(JSONB)
    issues: Mapped[list] = mapped_column(JSONB, server_default="[]")
    model: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    number: Mapped[str]
    rfq_id: Mapped[uuid.UUID]
    award_id: Mapped[uuid.UUID]
    supplier_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default="draft")
    current_version: Mapped[int] = mapped_column(server_default="1")
    sent_version: Mapped[int | None]
    acknowledged_version: Mapped[int | None]
    reminded_at: Mapped[datetime | None]
    receipt_status: Mapped[str] = mapped_column(server_default="none")
    overdue_alerted_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PurchaseOrderVersion(Base):
    __tablename__ = "purchase_order_versions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID]
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(server_default="draft")
    delivery_address: Mapped[str]
    delivery_terms: Mapped[str | None]
    payment_terms: Mapped[str | None]
    expected_delivery: Mapped[date]
    notes: Mapped[str | None]
    freight: Mapped[Decimal]
    net_total: Mapped[Decimal]
    tax_total: Mapped[Decimal]
    total: Mapped[Decimal]
    change_reason: Mapped[str | None]
    edit_version: Mapped[int] = mapped_column(server_default="1")
    submitted_by: Mapped[uuid.UUID | None]
    submitted_at: Mapped[datetime | None]
    pdf_storage_key: Mapped[str | None]
    sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    line_no: Mapped[int]
    rfq_line_no: Mapped[int]
    description: Mapped[str]
    specification: Mapped[str | None]
    quantity: Mapped[Decimal]
    unit_code: Mapped[str | None]
    unit_price: Mapped[Decimal]
    discount_pct: Mapped[Decimal]
    tax_rate: Mapped[Decimal]
    amount: Mapped[Decimal]


class PoDeliverySchedule(Base):
    __tablename__ = "po_delivery_schedules"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID]
    rfq_line_no: Mapped[int]
    due_date: Mapped[date]
    quantity: Mapped[Decimal]


class DeliveryNotice(Base):
    __tablename__ = "delivery_notices"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID]
    challan_number: Mapped[str]
    dispatched_on: Mapped[date]
    expected_on: Mapped[date | None]
    transporter: Mapped[str | None]
    notes: Mapped[str | None]
    supplier_user_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DeliveryNoticeLine(Base):
    __tablename__ = "delivery_notice_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    notice_id: Mapped[uuid.UUID]
    rfq_line_no: Mapped[int]
    description: Mapped[str]
    unit_code: Mapped[str | None]
    quantity: Mapped[Decimal]


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID]
    number: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="draft")
    received_on: Mapped[date]
    challan_number: Mapped[str | None]
    notes: Mapped[str | None]
    override_reason: Mapped[str | None]
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    posted_by: Mapped[uuid.UUID | None]
    posted_at: Mapped[datetime | None]
    reversed_by: Mapped[uuid.UUID | None]
    reversed_at: Mapped[datetime | None]
    reversal_reason: Mapped[str | None]
    qc_alerted_at: Mapped[datetime | None]


class GoodsReceiptLine(Base):
    __tablename__ = "goods_receipt_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    receipt_id: Mapped[uuid.UUID]
    rfq_line_no: Mapped[int]
    description: Mapped[str]
    unit_code: Mapped[str | None]
    quantity: Mapped[Decimal]


class ReceiptAttachment(Base):
    __tablename__ = "receipt_attachments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    receipt_id: Mapped[uuid.UUID]
    inspection_id: Mapped[uuid.UUID | None]
    filename: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int]
    storage_key: Mapped[str]
    uploaded_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class QcInspection(Base):
    __tablename__ = "qc_inspections"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    receipt_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default="posted")
    notes: Mapped[str | None]
    inspected_by: Mapped[uuid.UUID | None]
    inspected_at: Mapped[datetime] = mapped_column(server_default=func.now())
    reversed_by: Mapped[uuid.UUID | None]
    reversed_at: Mapped[datetime | None]
    reversal_reason: Mapped[str | None]


class QcLine(Base):
    __tablename__ = "qc_lines"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    inspection_id: Mapped[uuid.UUID]
    rfq_line_no: Mapped[int]
    inspected: Mapped[Decimal]
    accepted: Mapped[Decimal]
    rejected: Mapped[Decimal]
    pending: Mapped[Decimal]
    rejection_reason: Mapped[str | None]


class PoAcknowledgement(Base):
    __tablename__ = "po_acknowledgements"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID]
    version_no: Mapped[int]
    decision: Mapped[str]
    note: Mapped[str | None]
    supplier_user_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
