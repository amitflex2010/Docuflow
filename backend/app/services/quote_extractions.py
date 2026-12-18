"""What the AI read from a supplier's quote files, and applying it to the draft when the supplier chooses to.
The supplier role sees only the outcome (never the raw model output) and changes nothing but "applied"."""
import uuid

from pydantic import ValidationError
from sqlalchemy import select, update

from app.models.tables import QuoteAttachment, QuoteExtraction
from app.processing.quote_pipeline import UNSUPPORTED
from app.schemas.quotes import QuoteIn
from app.services import quotes
from app.services.masters import Missing
from app.services.portal import PortalContext

READ_LIMIT = "Too many files were read today. Enter your quote by hand."
APPLIABLE = ("extracted", "needs_review")
HEADER_FIELDS = ("valid_until", "delivery_days", "warranty_months", "payment_terms", "freight")
COLUMNS = (
    QuoteExtraction.id, QuoteExtraction.version_id, QuoteExtraction.attachment_id, QuoteExtraction.status,
    QuoteExtraction.normalized, QuoteExtraction.issues, QuoteExtraction.error,
)


def _out(row, filename: str) -> dict:
    issues = list(row.issues or [])
    # "unsupported" is also how a file over the day's limit is recorded: the supplier role may write no other outcome.
    if row.status == "unsupported" and not issues:
        excel = filename.lower().endswith(".xlsx")
        issues = [{"code": "unsupported_file", "message": UNSUPPORTED} if excel else {"code": "read_limit", "message": READ_LIMIT}]
    return {
        "id": row.id, "attachment_id": row.attachment_id, "filename": filename, "status": row.status,
        "normalized": row.normalized, "issues": issues, "error": row.error,
    }


def list_for(context: PortalContext, rfq_id: uuid.UUID) -> list[dict]:
    quotes._rfq(context, rfq_id)
    versions = [v.id for v in quotes._versions(context, quotes._quote(context, rfq_id))]
    if not versions:
        return []
    rows = context.db.execute(
        select(*COLUMNS, QuoteAttachment.filename)
        .join(QuoteAttachment, (QuoteAttachment.tenant_id == QuoteExtraction.tenant_id) & (QuoteAttachment.id == QuoteExtraction.attachment_id))
        .where(QuoteExtraction.tenant_id == context.tenant_id, QuoteExtraction.version_id.in_(versions))
        .order_by(QuoteAttachment.created_at, QuoteAttachment.filename)
    )
    return [_out(row, row.filename) for row in rows]


def apply(context: PortalContext, rfq_id: uuid.UUID, extraction_id: uuid.UUID, edit_version: int) -> dict:
    """Replace the draft's lines, and the header values that were read, with what the AI read. Never submits."""
    quotes._require_open(context, rfq_id)
    draft = quotes.open_draft(context, rfq_id)
    row = context.db.execute(
        select(*COLUMNS).where(QuoteExtraction.tenant_id == context.tenant_id, QuoteExtraction.id == extraction_id)
    ).first()
    if row is None or draft is None and row is None:
        raise Missing
    if row.status not in APPLIABLE:
        raise quotes.NoDraft("This reading cannot be applied.")
    if draft is None or draft.id != row.version_id:
        raise quotes.NoDraft("This reading belongs to a version that is no longer open.")
    normalized = row.normalized or {}
    lines = [line for line in normalized.get("lines", []) if line.get("rfq_line_no") is not None]
    if not lines:
        raise quotes.Invalid("Nothing could be read from this file to fill in. Enter your quote by hand.")
    header = normalized.get("header", {})
    # What was read replaces what is there; what could not be read leaves the draft's value alone.
    values = {name: header[name] if header.get(name) is not None else getattr(draft, name) for name in HEADER_FIELDS}
    try:
        checked = QuoteIn(**values, lines=lines, edit_version=edit_version).model_dump()
    except ValidationError as error:
        raise quotes.Invalid("The values read from the file are not usable. Enter your quote by hand.") from error

    def mark_applied():
        done = context.db.execute(
            update(QuoteExtraction).where(QuoteExtraction.tenant_id == context.tenant_id, QuoteExtraction.id == extraction_id).values(status="applied")
        )
        if done.rowcount != 1:
            raise quotes.NoDraft("This reading cannot be applied.")

    return quotes.save_draft(context, rfq_id, checked, also=mark_applied)
