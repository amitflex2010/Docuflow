"""A supplier's quote, from the portal. Every query runs as the supplier database role, which also enforces the rules
(own rows only, drafts only, only while the RFQ accepts quotes); the checks here give readable answers first."""
import uuid

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.models.tables import QuoteAttachment, SupplierQuote, SupplierQuoteLine, SupplierQuoteVersion
from app.services import quote_math
from app.services.masters import Missing
from app.services.portal import PortalContext

HEADER = ("valid_until", "delivery_days", "warranty_months", "payment_terms", "freight", "notes")
LINE_FIELDS = ("spec_response", "quantity", "unit_code", "unit_price", "discount_pct", "tax_rate", "line_delivery_days", "no_bid")


class Refused(Exception):
    def __init__(self, message: str):
        self.message = message


class NotAccepting(Refused):
    """409: the request is closed to this supplier."""


class NoDraft(Refused):
    """409: there is no open draft to act on, or the version is already frozen."""


class Stale(Refused):
    """409: someone (another tab) changed the draft first."""


class Invalid(Refused):
    """422: the quote is not complete or not valid."""


CLOSED = "This request is no longer accepting quotes."
# What the submit function says in code, in words a supplier can act on.
SUBMIT_REFUSALS = {
    "quote_closed": NotAccepting(CLOSED),
    "quote_already_submitted": NoDraft("There is nothing to submit: this version was already submitted."),
    "quote_not_found": NoDraft("There is nothing to submit."),
    "quote_incomplete_header": Invalid("Enter the delivery days and the date until which your prices are valid."),
    "quote_validity_past": Invalid("The date until which your prices are valid has already passed."),
    "quote_incomplete_line": Invalid("Every line needs a quantity and a price, or mark it as no bid."),
    "quote_no_priced_line": Invalid("Enter a price for at least one line."),
    "quote_unknown_line": Invalid("A line does not match any line of this request."),
}


def _rfq(context: PortalContext, rfq_id: uuid.UUID):
    """The RFQ and this supplier's invitation, or Missing: unpublished, other suppliers' and other organizations' look the same."""
    row = context.db.execute(
        text(
            "SELECT r.status, i.status AS invitation FROM rfqs r JOIN rfq_supplier_invitations i "
            "ON i.tenant_id = r.tenant_id AND i.rfq_id = r.id "
            "WHERE r.tenant_id = :t AND r.id = :r AND i.supplier_id = :s"
        ),
        {"t": context.tenant_id, "r": rfq_id, "s": context.supplier_id},
    ).first()
    if row is None:
        raise Missing
    return row


def can_edit(context: PortalContext, rfq_id: uuid.UUID) -> bool:
    return bool(context.db.scalar(text("SELECT quote_may_edit(:r)"), {"r": rfq_id}))


def _quote(context: PortalContext, rfq_id: uuid.UUID) -> SupplierQuote | None:
    return context.db.scalar(
        select(SupplierQuote).where(
            SupplierQuote.tenant_id == context.tenant_id, SupplierQuote.rfq_id == rfq_id, SupplierQuote.supplier_id == context.supplier_id
        )
    )


def _versions(context: PortalContext, quote: SupplierQuote | None) -> list[SupplierQuoteVersion]:
    if quote is None:
        return []
    return list(
        context.db.scalars(
            select(SupplierQuoteVersion)
            .where(SupplierQuoteVersion.tenant_id == context.tenant_id, SupplierQuoteVersion.quote_id == quote.id)
            .order_by(SupplierQuoteVersion.version_no)
        )
    )


def _lines(context: PortalContext, version_id: uuid.UUID) -> list[SupplierQuoteLine]:
    return list(
        context.db.scalars(
            select(SupplierQuoteLine)
            .where(SupplierQuoteLine.tenant_id == context.tenant_id, SupplierQuoteLine.version_id == version_id)
            .order_by(SupplierQuoteLine.rfq_line_no)
        )
    )


def attachments_of(context: PortalContext, version_id: uuid.UUID) -> list[QuoteAttachment]:
    return list(
        context.db.scalars(
            select(QuoteAttachment)
            .where(QuoteAttachment.tenant_id == context.tenant_id, QuoteAttachment.version_id == version_id)
            .order_by(QuoteAttachment.created_at, QuoteAttachment.filename)
        )
    )


def open_draft(context: PortalContext, rfq_id: uuid.UUID) -> SupplierQuoteVersion | None:
    return next((v for v in _versions(context, _quote(context, rfq_id)) if v.status == "draft"), None)


def _version_out(context: PortalContext, version: SupplierQuoteVersion) -> dict:
    lines = _lines(context, version.id)
    preview = None
    if version.status == "draft":
        t = quote_math.totals(lines, version.freight)
        preview = {"subtotal": t.subtotal, "tax_total": t.tax_total, "grand_total": t.grand_total}
    return {
        **{c: getattr(version, c) for c in ("id", "version_no", "status", "edit_version", "subtotal", "tax_total", "grand_total", "submitted_at", *HEADER)},
        "lines": lines,
        "attachments": attachments_of(context, version.id),
        "preview": preview,
    }


def view(context: PortalContext, rfq_id: uuid.UUID) -> dict:
    rfq = _rfq(context, rfq_id)
    versions = _versions(context, _quote(context, rfq_id))
    editing = can_edit(context, rfq_id)
    return {
        "rfq_id": rfq_id,
        "can_edit": editing,
        "can_revise": editing and not any(v.status == "draft" for v in versions) and any(v.status == "submitted" for v in versions),
        "declined": rfq.invitation == "declined",
        "versions": [_version_out(context, v) for v in versions],
    }


def _require_open(context: PortalContext, rfq_id: uuid.UUID) -> None:
    _rfq(context, rfq_id)
    if not can_edit(context, rfq_id):
        raise NotAccepting(CLOSED)


def _rfq_lines(context: PortalContext, rfq_id: uuid.UUID) -> dict[int, tuple[str, str | None]]:
    rows = context.db.execute(
        text("SELECT line_no, description, unit_code FROM rfq_lines WHERE tenant_id = :t AND rfq_id = :r"),
        {"t": context.tenant_id, "r": rfq_id},
    )
    return {r.line_no: (r.description, r.unit_code) for r in rows}


def _failed_write(context: PortalContext, error: DBAPIError):
    """A write refused by the database after our own check passed: the deadline passed in between, or two tabs raced."""
    context.db.rollback()
    if isinstance(error, IntegrityError):
        raise Stale("Your quote was changed in another window a moment ago. Reload and try again.") from error
    raise NotAccepting(CLOSED) from error


def save_draft(context: PortalContext, rfq_id: uuid.UUID, values: dict, also=None) -> dict:
    """Save the draft. `also`, when given, runs in the same transaction just before it commits."""
    _require_open(context, rfq_id)
    known = _rfq_lines(context, rfq_id)
    if any(line["rfq_line_no"] not in known for line in values["lines"]):
        raise Invalid("A line does not match any line of this request.")
    try:
        quote = _quote(context, rfq_id)
        if quote is None:
            quote = SupplierQuote(tenant_id=context.tenant_id, rfq_id=rfq_id, supplier_id=context.supplier_id)
            context.db.add(quote)
            context.db.flush()
        versions = _versions(context, quote)
        draft = next((v for v in versions if v.status == "draft"), None)
        header = {k: values.get(k) for k in HEADER}
        header["freight"] = values.get("freight") or 0
        if draft is None:
            if versions:
                raise NoDraft("This quote was already submitted. Start a revision to change it.")
            draft = SupplierQuoteVersion(tenant_id=context.tenant_id, quote_id=quote.id, **header)
            context.db.add(draft)
            context.db.flush()
        else:
            if values.get("edit_version") != draft.edit_version:
                raise Stale("Your quote was changed in another window. Reload and try again.")
            changed = context.db.execute(
                update(SupplierQuoteVersion)
                .where(SupplierQuoteVersion.id == draft.id, SupplierQuoteVersion.edit_version == draft.edit_version)
                .values(**header, edit_version=draft.edit_version + 1)
            )
            if changed.rowcount != 1:
                raise Stale("Your quote was changed in another window. Reload and try again.")
        context.db.execute(delete(SupplierQuoteLine).where(SupplierQuoteLine.tenant_id == context.tenant_id, SupplierQuoteLine.version_id == draft.id))
        for line in values["lines"]:
            description, unit_code = known[line["rfq_line_no"]]
            fields = {k: line.get(k) for k in LINE_FIELDS}
            fields["unit_code"] = fields["unit_code"] or unit_code
            context.db.add(
                SupplierQuoteLine(
                    tenant_id=context.tenant_id,
                    version_id=draft.id,
                    rfq_line_no=line["rfq_line_no"],
                    description=line.get("description") or description,
                    **fields,
                )
            )
        if also is not None:
            also()
        context.db.commit()
    except DBAPIError as error:
        _failed_write(context, error)
    except Refused:
        context.db.rollback()
        raise
    return view(context, rfq_id)


def revise(context: PortalContext, rfq_id: uuid.UUID) -> dict:
    _require_open(context, rfq_id)
    versions = _versions(context, _quote(context, rfq_id))
    if any(v.status == "draft" for v in versions):
        raise NoDraft("You already have a revision open.")
    submitted = [v for v in versions if v.status == "submitted"]
    if not submitted:
        raise NoDraft("There is no submitted quote to revise.")
    latest = submitted[-1]
    try:
        fresh = SupplierQuoteVersion(tenant_id=context.tenant_id, quote_id=latest.quote_id, **{k: getattr(latest, k) for k in HEADER})
        context.db.add(fresh)
        context.db.flush()
        for line in _lines(context, latest.id):
            context.db.add(
                SupplierQuoteLine(
                    tenant_id=context.tenant_id, version_id=fresh.id, rfq_line_no=line.rfq_line_no, description=line.description,
                    **{k: getattr(line, k) for k in LINE_FIELDS},
                )
            )
        context.db.commit()
    except DBAPIError as error:
        _failed_write(context, error)
    return view(context, rfq_id)


def submit(context: PortalContext, rfq_id: uuid.UUID) -> dict:
    _rfq(context, rfq_id)
    draft = open_draft(context, rfq_id)
    if draft is None:
        raise NoDraft("There is nothing to submit: save your quote first.")
    try:
        context.db.execute(text("SELECT submit_quote_version(:v)"), {"v": draft.id})
        context.db.commit()
        context.db.expire_all()  # the database changed the row behind the ORM's back
    except DBAPIError as error:
        context.db.rollback()
        code = next((c for c in SUBMIT_REFUSALS if c in str(error)), None)
        if code is None:
            raise
        raise SUBMIT_REFUSALS[code] from error
    return view(context, rfq_id)


def decline(context: PortalContext, rfq_id: uuid.UUID) -> None:
    _require_open(context, rfq_id)
    changed = context.db.execute(
        text(
            "UPDATE rfq_supplier_invitations SET status = 'declined' "
            "WHERE tenant_id = :t AND rfq_id = :r AND supplier_id = :s AND status IN ('invited', 'viewed')"
        ),
        {"t": context.tenant_id, "r": rfq_id, "s": context.supplier_id},
    )
    context.db.commit()
    if changed.rowcount != 1:
        raise NoDraft("You have already responded to this request.")
