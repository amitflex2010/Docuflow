"""Telling a supplier about an order. Runs after the change has been committed; a failure is recorded, not raised."""
import logging
import uuid
from datetime import datetime, timezone

from app.core.config import settings
from app.core.db import SessionLocal, set_context
from app.models.tables import AuditLog, PurchaseOrder, Supplier, Tenant, User
from app.services import email, rfq_mail

log = logging.getLogger("docuflow.po_mail")
SENT, FAILED = "order.email_sent", "order.email_failed"


def order_text(buyer: str, number: str, link: str) -> tuple[str, str]:
    return (
        f"{buyer} sent you a purchase order: {number}",
        f"{buyer} has sent you purchase order {number}. Sign in to the portal to read it and answer.\n\n"
        f"{link}\n\nIf this link is for making an account it works once.",
    )


def cancel_text(buyer: str, number: str, link: str) -> tuple[str, str]:
    return (
        f"{buyer} cancelled purchase order {number}",
        f"{buyer} has cancelled purchase order {number}. Do not act on it.\n\n{link}",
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


ANSWERS = {"accepted": "accepted", "rejected": "rejected", "change_requested": "asked to change"}


def send_answer(tenant_id: uuid.UUID, order_id: uuid.UUID, decision: str) -> None:
    """Tell whoever raised the order what the supplier answered."""
    try:
        with SessionLocal() as db:
            set_context(db, tenant_id=tenant_id)
            order = db.get(PurchaseOrder, order_id)
            person = db.get(User, order.created_by) if order.created_by else None
            if person is None:
                return
            supplier = db.get(Supplier, order.supplier_id).name
            email.send(person.email, f"{supplier} {ANSWERS[decision]} {order.number}",
                       f"{supplier} {ANSWERS[decision]} purchase order {order.number}. Sign in to read the answer.\n\n{settings.app_url}")
    except Exception:
        log.exception("the buyer could not be told about a supplier's answer")
