"""A supplier's invoice, sent from its own order. It is read like any uploaded invoice and reviewed by the buyer;
the supplier learns only where it stands."""
import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import queue
from app.services import files, throttle
from app.services.masters import Missing
from app.services.portal import PortalContext
from app.services.storage import Storage

# Each reading is a paid model call. Past this many in a day, the file is kept for the buyer to read.
READS_PER_DAY = 20
REFUSALS = {
    "invoice_not_allowed": "An invoice can be sent only for an order you have accepted that was not cancelled.",
    "invoice_limit": "This order already has as many invoices as it can take.",
}


class Refused(Exception):
    def __init__(self, message: str):
        self.message = message


def can_invoice(context: PortalContext, order_id: uuid.UUID) -> bool:
    return bool(context.db.scalar(text("SELECT supplier_can_invoice(:o)"), {"o": order_id}))


def listed(context: PortalContext, order_id: uuid.UUID) -> list[dict]:
    return [dict(row._mapping) for row in context.db.execute(text("SELECT * FROM supplier_order_invoices(:o)"), {"o": order_id})]


def submit(context: PortalContext, storage: Storage, order_id: uuid.UUID, filename: str, data: bytes) -> None:
    """The caller has already checked that the order is this supplier's."""
    if not can_invoice(context, order_id):
        raise Refused(REFUSALS["invoice_not_allowed"])
    name = files.clean_filename(filename)
    extension, content_type = files.sniff(name, data)
    read = throttle.take("invoice-read", f"{context.tenant_id}:{context.supplier_id}", READS_PER_DAY, 24 * 60 * 60)
    document_id, job_id = uuid.uuid4(), uuid.uuid4()
    key = storage.put(context.tenant_id, document_id, data, content_type, extension, datetime.now(timezone.utc))
    try:
        kept = context.db.scalar(
            text("SELECT submit_invoice(:o, :d, :j, :name, :type, :ext, :size, :key, :sha, :read, :u)"),
            {"o": order_id, "d": document_id, "j": job_id, "name": name, "type": content_type, "ext": extension,
             "size": len(data), "key": key, "sha": hashlib.sha256(data).hexdigest(), "read": read,
             "u": context.supplier_user_id},
        )
        context.db.commit()
    except BaseException as error:
        context.db.rollback()
        files.discard(storage, context.tenant_id, [key])
        if isinstance(error, DBAPIError):
            said = str(error.orig)
            if "order_not_found" in said:
                raise Missing from error
            for code, message in REFUSALS.items():
                if code in said:
                    raise Refused(message) from error
        raise
    if kept != document_id:  # sent before
        files.discard(storage, context.tenant_id, [key])
    elif read:
        # Only after the commit, or the worker could look before the row exists.
        queue.enqueue(context.tenant_id, job_id)
