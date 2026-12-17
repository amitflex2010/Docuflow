"""Organization settings and document numbers."""
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import TenantContext
from app.core.db import set_context
from app.models.tables import AuditLog, Tenant

PREFIXES = {"requisition": "PR", "rfq": "RFQ", "purchase_order": "PO", "goods_receipt": "GRN"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


FIELDS = ("gstin", "address", "timezone", "financial_year_start_month")


def read(context: TenantContext) -> dict:
    tenant = context.db.get(Tenant, context.tenant_id)
    return {"name": tenant.name, **{field: getattr(tenant, field) for field in FIELDS}}


def update(context: TenantContext, values: dict) -> dict:
    tenant = context.db.get(Tenant, context.tenant_id)
    before = {field: getattr(tenant, field) for field in FIELDS}
    for field in FIELDS:
        setattr(tenant, field, values[field])
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action="settings.changed",
            detail={"before": before, "after": {field: values[field] for field in FIELDS}},
        )
    )
    context.db.commit()
    return read_after_commit(context)


def read_after_commit(context: TenantContext) -> dict:
    """The commit ended the transaction, so the tenant setting has to be made again."""
    set_context(context.db, tenant_id=context.tenant_id)
    return read(context)


def financial_year_label(start_month: int, today: date) -> str:
    """2026-27 for a year starting in April; 2026 for a calendar year."""
    if start_month == 1:
        return str(today.year)
    start = today.year if today.month >= start_month else today.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def next_number(db: Session, tenant_id: uuid.UUID, series: str, today: date | None = None) -> str:
    """The next number in a series, such as PR-2026-27-0001.

    The counter is part of the caller's transaction: a rollback gives the number back,
    and two callers at once are made to take turns.
    """
    if series not in PREFIXES:
        raise ValueError(f"Unknown number series: {series}")
    tenant = db.get(Tenant, tenant_id)
    # "Today" is the organization's own date: the server runs on UTC, which is behind India.
    today = today or _now().astimezone(ZoneInfo(tenant.timezone)).date()
    label = financial_year_label(tenant.financial_year_start_month, today)
    value = db.scalar(
        text(
            """
            INSERT INTO number_sequences (tenant_id, series, year_label, last_value)
            VALUES (:tenant, :series, :label, 1)
            ON CONFLICT (tenant_id, series, year_label)
            DO UPDATE SET last_value = number_sequences.last_value + 1
            RETURNING last_value"""
        ),
        {"tenant": tenant_id, "series": series, "label": label},
    )
    return f"{PREFIXES[series]}-{label}-{value:04d}"
