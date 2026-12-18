"""The buyer's view of supplier quotes, and letting one supplier back in to revise. Quotes are sealed until the RFQ closes;
drafts are never shown; only submitted versions are."""
import uuid
from datetime import timedelta

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.models.tables import QuoteAttachment, RfqInvitation, Supplier, SupplierQuote, SupplierQuoteLine, SupplierQuoteVersion
from app.services import evaluations, rfqs
from app.services.quote_math import money
from app.services.masters import Missing
from app.services.storage import Storage


class Sealed(Exception):
    """Quotes stay unopened until the RFQ closes."""


def _quotes(context: TenantContext, rfq_id: uuid.UUID) -> list[tuple[SupplierQuote, str]]:
    return list(
        context.db.execute(
            select(SupplierQuote, Supplier.name)
            .join(Supplier, (Supplier.tenant_id == SupplierQuote.tenant_id) & (Supplier.id == SupplierQuote.supplier_id))
            .where(SupplierQuote.tenant_id == context.tenant_id, SupplierQuote.rfq_id == rfq_id)
            .order_by(Supplier.name)
        ).all()
    )


def _submitted(context: TenantContext, quote_id: uuid.UUID) -> list[SupplierQuoteVersion]:
    return list(
        context.db.scalars(
            select(SupplierQuoteVersion)
            .where(
                SupplierQuoteVersion.tenant_id == context.tenant_id,
                SupplierQuoteVersion.quote_id == quote_id,
                SupplierQuoteVersion.status == "submitted",
            )
            .order_by(SupplierQuoteVersion.version_no)
        )
    )


def _version_out(context: TenantContext, version: SupplierQuoteVersion, storage: Storage | None = None) -> dict:
    lines = context.db.scalars(
        select(SupplierQuoteLine)
        .where(SupplierQuoteLine.tenant_id == context.tenant_id, SupplierQuoteLine.version_id == version.id)
        .order_by(SupplierQuoteLine.rfq_line_no)
    )
    files = context.db.scalars(
        select(QuoteAttachment)
        .where(QuoteAttachment.tenant_id == context.tenant_id, QuoteAttachment.version_id == version.id)
        .order_by(QuoteAttachment.created_at, QuoteAttachment.filename)
    )
    attachments = [
        {
            "id": f.id, "filename": f.filename, "content_type": f.content_type, "size_bytes": f.size_bytes,
            "url": storage.signed_url(context.tenant_id, f.storage_key) if storage else None,
        }
        for f in files
    ]
    columns = ("version_no", "valid_until", "delivery_days", "warranty_months", "payment_terms", "freight", "notes", "subtotal", "tax_total", "grand_total", "submitted_at")
    return {**{c: getattr(version, c) for c in columns}, "freight": money(version.freight), "lines": list(lines), "attachments": attachments}


def view(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    rfq = rfqs.find(context, rfq_id)
    found = [(quote, name, _submitted(context, quote.id)) for quote, name in _quotes(context, rfq_id)]
    found = [entry for entry in found if entry[2]]
    if rfq.status not in evaluations.OPENED:
        return {"sealed": True, "submitted_count": len(found), "quotes": []}  # a count, never a price
    return {
        "sealed": False,
        "submitted_count": len(found),
        "quotes": [
            {
                "quote_id": quote.id,
                "supplier_id": quote.supplier_id,
                "supplier_name": name,
                "latest": _version_out(context, versions[-1]),
                "history": [{"version_no": v.version_no, "submitted_at": v.submitted_at, "grand_total": v.grand_total} for v in versions],
            }
            for quote, name, versions in found
        ],
    }


def version(context: TenantContext, storage: Storage, rfq_id: uuid.UUID, quote_id: uuid.UUID, number: int) -> dict:
    rfq = rfqs.find(context, rfq_id)
    quote = context.db.scalar(
        select(SupplierQuote).where(SupplierQuote.tenant_id == context.tenant_id, SupplierQuote.rfq_id == rfq_id, SupplierQuote.id == quote_id)
    )
    if quote is None:
        raise Missing
    if rfq.status not in evaluations.OPENED:
        raise Sealed
    found = next((v for v in _submitted(context, quote.id) if v.version_no == number), None)
    if found is None:
        raise Missing
    return _version_out(context, found, storage)


def allow_revision(context: TenantContext, rfq_id: uuid.UUID, invitation_id: uuid.UUID, days: int, reason: str) -> tuple[dict, dict]:
    """Let one supplier quote or revise until now + days. The RFQ itself stays as it is; nobody else is let in.
    Returns the RFQ view and the delivery for the notice email, sent after the commit."""
    rfq = rfqs.find(context, rfq_id, lock=True)
    if rfq.status not in ("published", "closed"):
        raise rfqs.WrongState
    invitation = context.db.scalar(
        select(RfqInvitation)
        .where(RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == rfq_id, RfqInvitation.id == invitation_id)
        .with_for_update()
    )
    if invitation is None:
        raise Missing
    if invitation.status == "declined":
        raise rfqs.WrongState
    until = context.db.scalar(select(func.now())) + timedelta(days=days)
    invitation.revision_until, invitation.revision_reason = until, reason
    rfqs._event(context, rfq_id, "revision_allowed", invitation_id=invitation.id, days=days)
    rfqs._audit(context, "rfq.revision_allowed", rfq, invitation_id=str(invitation.id), days=days)
    context.db.commit()
    delivery = {
        "invitation_id": invitation.id,
        "supplier_id": invitation.supplier_id,
        "to": invitation.contact_email,
        "rfq_id": rfq.id,
        "rfq_number": rfq.number,
        "title": rfq.title,
        "deadline": until,
    }
    return rfqs.view(context, rfq), delivery
