"""Read one supplier quote file, safe to deliver more than once. Like pipeline.process_job: the reading is claimed in one
short transaction, the slow work runs with no transaction open, and the result is written in one transaction that first
checks this attempt still owns the row. Nothing here touches the quote itself: the supplier applies a reading by choice."""
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import and_, func, or_, select, update

from app.core.db import SessionLocal, set_context
from app.models.tables import QuoteAttachment, QuoteExtraction, Rfq, RfqLine, SupplierQuote, SupplierQuoteVersion
from app.processing.errors import NotConfigured, PermanentError, TransientError
from app.processing.pipeline import LOCK, MAX_ATTEMPTS, _clean
from app.processing.quote_normalize import RfqLineInfo, normalize
from app.processing.quote_schema import INSTRUCTIONS, PROMPT_VERSION, QuoteData
from app.processing.text import clean_text, read_pages

logger = logging.getLogger("docuflow.quote_pipeline")

UNREADABLE_DOCUMENT = "The AI could not read this document as a quotation."
NOT_SET_UP = "Automatic reading is not available right now. Enter your quote by hand."
UNEXPECTED = "Reading the file failed unexpectedly. Enter your quote by hand."
ABANDONED = "Reading the file failed repeatedly. Enter your quote by hand."
UNSUPPORTED = "Excel files cannot be read automatically yet. Enter your prices by hand."


def run(tenant_id: uuid.UUID, extraction_id: uuid.UUID, *, storage, extractor, enqueue, read=read_pages) -> str:
    """Return the extraction's new status, or "skipped" if it was not this caller's to run."""
    claim = _claim(tenant_id, extraction_id)
    if claim is None:
        return "skipped"
    attempt, key, extension, rfq_number, rfq_lines = claim
    if attempt > MAX_ATTEMPTS:
        return _finish(tenant_id, extraction_id, attempt, status="failed", error=ABANDONED)
    if extension not in ("pdf", "png", "jpg"):
        return _finish(tenant_id, extraction_id, attempt, status="unsupported", issues=[{"code": "unsupported_file", "message": UNSUPPORTED}])
    try:
        try:
            data = storage.get(tenant_id, key)
        except (BotoCoreError, ClientError) as error:
            raise TransientError("The stored file could not be read.") from error
        try:
            pages = read(data, extension)
        except PermanentError as error:
            return _finish(tenant_id, extraction_id, attempt, status="needs_review", issues=[{"code": "unreadable", "message": str(error)}])
        started = time.perf_counter()
        result = extractor.extract("\n\n".join(clean_text(p.text) for p in pages), QuoteData, INSTRUCTIONS, UNREADABLE_DOCUMENT)
        duration = round((time.perf_counter() - started) * 1000)
        normalized = normalize(result.data, rfq_lines, rfq_number)
        return _finish(
            tenant_id, extraction_id, attempt, status=normalized.status,
            raw=_clean(result.raw | {"fields": result.data.model_dump(), "prompt_version": PROMPT_VERSION, "duration_ms": duration}),
            normalized=normalized.stored(), issues=normalized.issues, model=result.model,
            input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        )
    except TransientError as error:
        if attempt < MAX_ATTEMPTS:
            status = _finish(tenant_id, extraction_id, attempt, status="queued", error=str(error))
            if status == "queued":
                enqueue(tenant_id, extraction_id, countdown=30 * 2**attempt)
            return status
        return _finish(tenant_id, extraction_id, attempt, status="failed", error=str(error))
    except PermanentError as error:
        return _finish(tenant_id, extraction_id, attempt, status="failed", error=str(error))
    except NotConfigured:
        # The reason (a missing key, no credit) is for whoever runs the system, not for a supplier.
        logger.warning("quote reading is not set up", extra={"fields": {"extraction_id": str(extraction_id)}})
        return _finish(tenant_id, extraction_id, attempt, status="failed", error=NOT_SET_UP)
    except Exception:
        logger.exception("quote reading failed", extra={"fields": {"extraction_id": str(extraction_id)}})
        return _finish(tenant_id, extraction_id, attempt, status="failed", error=UNEXPECTED)


def _claim(tenant_id, extraction_id):
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        claimed = db.execute(
            update(QuoteExtraction)
            .where(
                QuoteExtraction.tenant_id == tenant_id,
                QuoteExtraction.id == extraction_id,
                or_(QuoteExtraction.status == "queued", and_(QuoteExtraction.status == "processing", QuoteExtraction.locked_until < func.now())),
            )
            .values(
                status="processing", attempts=QuoteExtraction.attempts + 1, error=None,
                locked_until=datetime.now(timezone.utc) + LOCK, updated_at=func.now(),
            )
            .returning(QuoteExtraction.attempts, QuoteExtraction.attachment_id, QuoteExtraction.version_id)
        ).first()
        if claimed is None:
            return None
        attachment = db.scalar(select(QuoteAttachment).where(QuoteAttachment.id == claimed.attachment_id))
        rfq = db.execute(
            select(Rfq)
            .join(SupplierQuote, (SupplierQuote.tenant_id == Rfq.tenant_id) & (SupplierQuote.rfq_id == Rfq.id))
            .join(SupplierQuoteVersion, (SupplierQuoteVersion.tenant_id == SupplierQuote.tenant_id) & (SupplierQuoteVersion.quote_id == SupplierQuote.id))
            .where(SupplierQuoteVersion.id == claimed.version_id)
        ).scalar_one()
        lines = [
            RfqLineInfo(l.line_no, l.description, l.quantity, l.unit_code)
            for l in db.scalars(select(RfqLine).where(RfqLine.tenant_id == tenant_id, RfqLine.rfq_id == rfq.id).order_by(RfqLine.line_no))
        ]
        extension = attachment.storage_key.rsplit(".", 1)[-1].lower()
        return claimed.attempts, attachment.storage_key, extension, rfq.number or "", lines


def _finish(tenant_id, extraction_id, attempt, *, status, **values) -> str:
    """Write the outcome, if this attempt still owns the row."""
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        row = db.scalar(select(QuoteExtraction).where(QuoteExtraction.id == extraction_id).with_for_update())
        if row is None or row.status != "processing" or row.attempts != attempt:
            return "skipped"
        row.status, row.locked_until, row.updated_at = status, None, func.now()
        row.error = values.get("error")
        row.issues = values.get("issues", [])
        for name in ("raw", "normalized", "model", "input_tokens", "output_tokens"):
            if name in values:
                setattr(row, name, values[name])
    return status
