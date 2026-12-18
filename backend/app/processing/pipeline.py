"""One job, safe to deliver more than once.

The job is claimed in one short transaction, the slow work runs with no
transaction open, and the results are written in one transaction that first
checks this attempt still owns the job.
"""
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import and_, delete, func, or_, select, update

from app.core import queue
from app.core.db import SessionLocal, set_context
from app.models.tables import Document, DocumentPage, Extraction, Invoice, InvoiceItem, ProcessingJob
from app.processing.errors import NotConfigured, PermanentError, TransientError
from app.processing.extractor import PROMPT_VERSION
from app.processing.schema import to_currency, to_decimal, to_document_type, to_gstin, to_invoice_date, to_unit
from app.processing.text import clean_text, read_pages

logger = logging.getLogger("docuflow.pipeline")

MAX_ATTEMPTS = 3
LOCK = timedelta(seconds=queue.TASK_TIME_LIMIT + 60)
MAX_ITEMS = 500
UNEXPECTED = "Processing failed unexpectedly."
ABANDONED = "Processing failed repeatedly."

_DOCUMENT_STATUS = {"retrying": "queued", "failed": "failed", "waiting": "waiting"}
_TEXT_FIELDS = (
    "supplier_name", "supplier_gstin", "supplier_address", "supplier_state", "buyer_name", "buyer_gstin",
    "buyer_address", "buyer_state", "invoice_number", "po_number", "currency",
)
_MONEY_FIELDS = ("taxable_amount", "discount", "round_off", "cgst", "sgst", "igst", "cess", "total")
_MONEY_LIMIT = Decimal("1e16")


def process_job(tenant_id: uuid.UUID, job_id: uuid.UUID, *, storage, extractor, enqueue, read=read_pages) -> str:
    """Return the job's new status, or "skipped" if it was not this caller's to run."""
    claim = _claim(tenant_id, job_id)
    if claim is None:
        return "skipped"
    document_id, attempt, key, extension = claim
    if attempt > MAX_ATTEMPTS:
        return _stop(tenant_id, job_id, document_id, attempt, "failed", ABANDONED)

    pages = []
    try:
        try:
            data = storage.get(tenant_id, key)
        except (BotoCoreError, ClientError) as error:
            raise TransientError("The stored file could not be read.") from error
        pages = read(data, extension)
        started = time.perf_counter()
        result = extractor.extract("\n\n".join(clean_text(p.text) for p in pages))
        duration = round((time.perf_counter() - started) * 1000)
        return _succeed(tenant_id, job_id, document_id, attempt, pages, result, extractor.provider, duration)
    except TransientError as error:
        status = "retrying" if attempt < MAX_ATTEMPTS else "failed"
        status = _stop(tenant_id, job_id, document_id, attempt, status, str(error), pages)
        if status == "retrying":
            enqueue(tenant_id, job_id, countdown=30 * 2**attempt)
        return status
    except PermanentError as error:
        return _stop(tenant_id, job_id, document_id, attempt, "failed", str(error), pages)
    except NotConfigured as error:
        return _stop(tenant_id, job_id, document_id, attempt, "waiting", str(error), pages)
    except Exception:
        logger.exception("processing failed", extra={"fields": {"job_id": str(job_id)}})
        return _stop(tenant_id, job_id, document_id, attempt, "failed", UNEXPECTED, pages)


def _claim(tenant_id, job_id):
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        claimed = db.execute(
            update(ProcessingJob)
            .where(
                ProcessingJob.tenant_id == tenant_id,
                ProcessingJob.id == job_id,
                or_(
                    ProcessingJob.status.in_(("queued", "retrying")),
                    and_(ProcessingJob.status == "running", ProcessingJob.locked_until < func.now()),
                ),
            )
            .values(
                status="running",
                attempts=ProcessingJob.attempts + 1,
                locked_until=datetime.now(timezone.utc) + LOCK,
                updated_at=func.now(),
            )
            .returning(ProcessingJob.document_id, ProcessingJob.attempts)
        ).first()
        if claimed is None:
            return None
        document = db.get(Document, claimed.document_id)
        document.status, document.error = "processing", None
        return claimed.document_id, claimed.attempts, document.storage_key, document.extension


def _owned(db, tenant_id, job_id, attempt) -> ProcessingJob | None:
    """Lock the job and confirm no later attempt has taken it over."""
    set_context(db, tenant_id=tenant_id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job_id).with_for_update())
    if job is None or job.status != "running" or job.attempts != attempt:
        return None
    return job


def _save_pages(db, tenant_id, document_id, pages) -> None:
    db.execute(delete(DocumentPage).where(DocumentPage.document_id == document_id))
    for page in pages:
        db.add(DocumentPage(tenant_id=tenant_id, document_id=document_id, page_number=page.number,
                            source=page.source, text=clean_text(page.text)))


def _stop(tenant_id, job_id, document_id, attempt, status, message, pages=()) -> str:
    with SessionLocal() as db, db.begin():
        job = _owned(db, tenant_id, job_id, attempt)
        if job is None:
            return "skipped"
        job.status, job.error, job.locked_until = status, message, None
        document = db.get(Document, document_id)
        document.status, document.error = _DOCUMENT_STATUS[status], message
        if pages:
            document.page_count = len(pages)
            _save_pages(db, tenant_id, document_id, pages)
    return status


def _text(value: str | None) -> str | None:
    return (clean_text(value) or None) if value is not None else None


def _clean(value):
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _succeed(tenant_id, job_id, document_id, attempt, pages, result, provider, duration) -> str:
    data = result.data
    with SessionLocal() as db, db.begin():
        job = _owned(db, tenant_id, job_id, attempt)
        if job is None:
            return "skipped"
        _save_pages(db, tenant_id, document_id, pages)
        document = db.get(Document, document_id)
        job.status, job.error, job.locked_until = "succeeded", None, None
        document.status, document.error, document.page_count = "completed", None, len(pages)
        # Someone typed the invoice in while this job was waiting to run again: theirs stands.
        if db.scalar(select(Invoice.id).where(Invoice.tenant_id == tenant_id, Invoice.document_id == document_id)):
            return "succeeded"
        db.add(Extraction(tenant_id=tenant_id, document_id=document_id, job_id=job_id, provider=provider,
                          model=result.model, prompt_version=PROMPT_VERSION, duration_ms=duration,
                          input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                          raw=_clean(result.raw | {"fields": data.model_dump()})))
        invoice_id = uuid.uuid4()
        values = {name: _text(getattr(data, name)) for name in _TEXT_FIELDS}
        values |= {"currency": to_currency(values["currency"]), "supplier_gstin": to_gstin(values["supplier_gstin"]),
                   "buyer_gstin": to_gstin(values["buyer_gstin"])}
        db.add(Invoice(
            id=invoice_id, tenant_id=tenant_id, document_id=document_id,
            invoice_date=to_invoice_date(data.invoice_date), due_date=to_invoice_date(data.due_date),
            document_type=to_document_type(data.document_type),
            **values,
            **{name: to_decimal(getattr(data, name), _MONEY_LIMIT) for name in _MONEY_FIELDS},
        ))
        db.flush()
        for number, item in enumerate(data.items[:MAX_ITEMS], start=1):
            db.add(InvoiceItem(
                tenant_id=tenant_id, invoice_id=invoice_id, line_number=number,
                description=_text(item.description), hsn_sac=_text(item.hsn_sac), unit=to_unit(_text(item.unit)),
                quantity=to_decimal(item.quantity), unit_price=to_decimal(item.unit_price),
                discount=to_decimal(item.discount, _MONEY_LIMIT),
                tax_rate=to_decimal(item.tax_rate, Decimal(1000)),
                line_total=to_decimal(item.line_total, _MONEY_LIMIT),
            ))
    return "succeeded"
