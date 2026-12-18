"""Quote files from a supplier (its own quotation, spec sheets). Stored privately under the buyer's organization;
opened only through a short-lived link after checking the file belongs to this supplier's own quote."""
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import DBAPIError

from app.core import queue
from app.models.tables import QuoteAttachment, QuoteExtraction, SupplierQuoteVersion
from app.services import files, quotes, throttle
from app.services.masters import Missing
from app.services.portal import PortalContext
from app.services.storage import Storage

log = logging.getLogger("docuflow.quote_attachments")
MAX_ATTACHMENTS = 10
# Each reading is a paid model call, and removing a file and sending it again would otherwise have no end.
READS_PER_DAY = 20


class TooMany(Exception):
    pass


def add(context: PortalContext, storage: Storage, rfq_id: uuid.UUID, incoming: Iterable[tuple[str, bytes]]):
    """Store each acceptable file on the open draft. A failed write removes whatever was stored for it."""
    quotes._require_open(context, rfq_id)
    draft = quotes.open_draft(context, rfq_id)
    if draft is None:
        raise quotes.NoDraft("Save your quote before attaching a file.")
    stored: list[str] = []
    try:
        return _add(context, storage, rfq_id, draft, list(incoming), stored)
    except BaseException:
        context.db.rollback()
        files.discard(storage, context.tenant_id, stored)
        raise


def _add(context, storage, rfq_id, draft, incoming, stored):
    existing = context.db.scalar(
        select(func.count()).select_from(QuoteAttachment).where(QuoteAttachment.tenant_id == context.tenant_id, QuoteAttachment.version_id == draft.id)
    )
    if existing + len(incoming) > MAX_ATTACHMENTS:
        raise TooMany
    accepted, rejected, readings = [], [], []
    for raw_name, data in incoming:
        name = files.clean_filename(raw_name)
        try:
            extension, content_type = files.sniff(name, data, files.ATTACHMENT_TYPES)
        except files.Rejected as error:
            rejected.append({"filename": name, "reason": error.reason})
            continue
        attachment_id = uuid.uuid4()
        key = storage.put(context.tenant_id, attachment_id, data, content_type, extension, datetime.now(timezone.utc))
        stored.append(key)
        attachment = QuoteAttachment(
            id=attachment_id, tenant_id=context.tenant_id, version_id=draft.id, filename=name,
            content_type=content_type, size_bytes=len(data), storage_key=key,
        )
        context.db.add(attachment)
        accepted.append(attachment)
        readings.append((attachment_id, extension))
    try:
        context.db.flush()
        # Each file is read by the AI for the supplier to check; Excel cannot be read yet.
        queued = []
        for attachment_id, extension in readings:
            reading_id = uuid.uuid4()
            read = extension != "xlsx" and throttle.take(
                "quote-read", f"{context.tenant_id}:{context.supplier_id}:{rfq_id}", READS_PER_DAY, 24 * 60 * 60
            )
            context.db.execute(
                insert(QuoteExtraction).values(
                    id=reading_id, tenant_id=context.tenant_id, version_id=draft.id, attachment_id=attachment_id,
                    supplier_id=context.supplier_id, status="queued" if read else "unsupported",
                )
            )
            if read:
                queued.append(reading_id)
        context.db.commit()
    except DBAPIError as error:  # the deadline passed while uploading
        raise quotes.NotAccepting(quotes.CLOSED) from error
    for reading_id in queued:
        queue.enqueue_quote_extraction(context.tenant_id, reading_id)
    return accepted, rejected


def _own(context: PortalContext, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> tuple[QuoteAttachment, SupplierQuoteVersion]:
    quotes._rfq(context, rfq_id)
    quote = quotes._quote(context, rfq_id)
    for version in quotes._versions(context, quote):
        for attachment in quotes.attachments_of(context, version.id):
            if attachment.id == attachment_id:
                return attachment, version
    raise Missing


def file_url(context: PortalContext, storage: Storage, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> str:
    attachment, _ = _own(context, rfq_id, attachment_id)
    return storage.signed_url(context.tenant_id, attachment.storage_key)


def remove(context: PortalContext, storage: Storage, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> None:
    attachment, version = _own(context, rfq_id, attachment_id)
    if version.status != "draft":
        raise quotes.NoDraft("A submitted quote cannot be changed.")
    quotes._require_open(context, rfq_id)
    key = attachment.storage_key
    try:
        context.db.execute(delete(QuoteAttachment).where(QuoteAttachment.tenant_id == context.tenant_id, QuoteAttachment.id == attachment_id))
        context.db.commit()
    except DBAPIError as error:
        context.db.rollback()
        raise quotes.NotAccepting(quotes.CLOSED) from error
    try:
        storage.delete(context.tenant_id, key)
    except Exception:
        log.warning("a stored quote file could not be removed")
