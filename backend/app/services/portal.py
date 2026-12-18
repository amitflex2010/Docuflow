"""What a signed-in supplier may see. Every query runs as the supplier database role, so the database
refuses anything that is not addressed to this supplier; the explicit filters here are a second lock."""
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.masters import Missing
from app.services.storage import Storage

OPEN_TO_DETAIL = ("published", "closed")


@dataclass(frozen=True)
class PortalContext:
    db: Session
    supplier_user_id: uuid.UUID
    tenant_id: uuid.UUID
    supplier_id: uuid.UUID
    buyer_name: str
    supplier_name: str
    email: str
    full_name: str


HEADER = (
    "SELECT r.id, r.number, r.title, CASE WHEN r.status IN ('evaluation', 'awarded') THEN 'closed' ELSE r.status END AS status, r.deadline, r.specification, r.delivery_terms, r.payment_terms, "
    "(i.status <> 'declined' AND ((r.status = 'published' AND r.deadline > now()) "
    "OR (r.status IN ('published', 'closed') AND i.revision_until > now()))) AS accepting, i.status AS invitation_status, i.outcome "
    "FROM rfqs r JOIN rfq_supplier_invitations i ON i.tenant_id = r.tenant_id AND i.rfq_id = r.id "
    "WHERE r.tenant_id = :t AND i.supplier_id = :s"
)


def _item(context: PortalContext, row) -> dict:
    return {
        "id": row.id,
        "number": row.number,
        "title": row.title,
        "status": row.status,
        "deadline": row.deadline,
        "accepting": bool(row.accepting),
        "invitation_status": row.invitation_status,
        "outcome": row.outcome,
        "buyer_name": context.buyer_name,
    }


def list_rfqs(context: PortalContext) -> list[dict]:
    rows = context.db.execute(text(HEADER + " ORDER BY r.deadline NULLS LAST, r.id"), {"t": context.tenant_id, "s": context.supplier_id})
    return [_item(context, r) for r in rows]


def detail(context: PortalContext, rfq_id: uuid.UUID) -> dict:
    params = {"t": context.tenant_id, "s": context.supplier_id, "r": rfq_id}
    row = context.db.execute(text(HEADER + " AND r.id = :r"), params).first()
    if row is None:
        raise Missing
    lines, attachments = [], []
    if row.status in OPEN_TO_DETAIL:
        lines = [
            dict(l._mapping)
            for l in context.db.execute(
                text(
                    "SELECT line_no, description, quantity, unit_code, specification FROM rfq_lines "
                    "WHERE tenant_id = :t AND rfq_id = :r ORDER BY line_no"
                ),
                params,
            )
        ]
        attachments = [
            dict(a._mapping)
            for a in context.db.execute(
                text(
                    "SELECT id, filename, content_type, size_bytes FROM rfq_attachments "
                    "WHERE tenant_id = :t AND rfq_id = :r ORDER BY filename"
                ),
                params,
            )
        ]
    if row.status == "published" and row.invitation_status == "invited":
        context.db.execute(
            text(
                "UPDATE rfq_supplier_invitations SET status = 'viewed', viewed_at = now() "
                "WHERE tenant_id = :t AND supplier_id = :s AND rfq_id = :r AND status = 'invited'"
            ),
            params,
        )
        context.db.commit()
        row = context.db.execute(text(HEADER + " AND r.id = :r"), params).first()
    return {
        **_item(context, row),
        "specification": row.specification if row.status in OPEN_TO_DETAIL else None,
        "delivery_terms": row.delivery_terms if row.status in OPEN_TO_DETAIL else None,
        "payment_terms": row.payment_terms if row.status in OPEN_TO_DETAIL else None,
        "supplier_name": context.supplier_name,
        "lines": lines,
        "attachments": attachments,
    }


def attachment_url(context: PortalContext, storage: Storage, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> str:
    visible = detail(context, rfq_id)  # 404 unless this RFQ is addressed to the supplier
    if attachment_id not in {a["id"] for a in visible["attachments"]}:
        raise Missing
    key = context.db.execute(
        text("SELECT storage_key FROM rfq_attachments WHERE tenant_id = :t AND rfq_id = :r AND id = :a"),
        {"t": context.tenant_id, "r": rfq_id, "a": attachment_id},
    ).scalar()
    return storage.signed_url(context.tenant_id, key)
