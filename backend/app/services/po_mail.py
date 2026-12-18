"""Telling a supplier about an order. Runs after the change has been committed; a failure is recorded, not raised."""
import logging
import uuid
from datetime import datetime, timezone

from app.core.db import SessionLocal, set_context
from app.models.tables import AuditLog, Tenant
from app.services import email, rfq_mail

log = logging.getLogger("docuflow.po_mail")
SENT, FAILED = "order.email_sent", "order.email_failed"


def order_text(buyer: str, number: str, link: str) -> tuple[str, str]:
    return (
        f"{buyer} sent you a purchase order: {number}",
        f"{buyer} has sent you purchase order {number}. Sign in to the portal to read it and answer.\n\n"
        f"{link}\n\nIf this link is for making an account it works once.",
    )


def _send_one(tenant_id: uuid.UUID, delivery: dict, compose) -> None:
    """Make the link, send, and record what happened. The link is committed before it is sent."""
    with SessionLocal() as db:
        set_context(db, tenant_id=tenant_id)
        link, reason = rfq_mail._link(db, tenant_id, delivery["supplier_id"], delivery["to"], datetime.now(timezone.utc))
        buyer = db.get(Tenant, tenant_id).name
        db.commit()
        ok = link is not None and email.send(delivery["to"], *compose(buyer, delivery["number"], link))
        detail = {"id": str(delivery["order_id"]), "number": delivery["number"]}
        if not ok:
            detail["reason"] = reason or "delivery_failed"
        db.add(AuditLog(tenant_id=tenant_id, action=SENT if ok else FAILED, detail=detail))
        db.commit()


def send(tenant_id: uuid.UUID, delivery: dict, compose=order_text) -> None:
    try:
        _send_one(tenant_id, delivery, compose)
    except Exception:
        log.exception("a purchase order notice could not be prepared")
