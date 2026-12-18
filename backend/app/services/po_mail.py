"""Telling a supplier about an order. Runs after the change has been committed; a failure is recorded, not raised."""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from app.core.config import settings
from app.core.db import SessionLocal, set_context
from app.models.tables import AuditLog, PurchaseOrder, RfqInvitation, Supplier, Tenant, TenantUser, User
from app.services import email, rfq_mail

log = logging.getLogger("docuflow.po_mail")
SENT, FAILED = "order.email_sent", "order.email_failed"
REMINDER_AFTER = timedelta(days=2)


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


def reminder_text(buyer: str, number: str, link: str) -> tuple[str, str]:
    return (
        f"Reminder: {buyer} is waiting for your answer on {number}",
        f"{buyer} sent you purchase order {number} and has not had your answer. Sign in to the portal to answer.\n\n{link}",
    )


def send_reminders(after: timedelta = REMINDER_AFTER) -> int:
    """One reminder for each sent version the supplier has not answered. Returns how many were attempted."""
    with SessionLocal() as db:
        due = db.execute(text("select tenant_id, order_id from po_due_reminders(:a)"), {"a": after}).all()
    attempted = 0
    for tenant_id, order_id in due:
        try:
            with SessionLocal() as db:
                set_context(db, tenant_id=tenant_id)
                # Claimed first, so two sweeps at once cannot send twice. A failed send is logged, not retried.
                claimed = db.execute(
                    text("UPDATE purchase_orders SET reminded_at = now() WHERE id = :i AND reminded_at IS NULL AND status = 'sent' "
                         "RETURNING number, rfq_id, supplier_id"),
                    {"i": order_id},
                ).first()
                if claimed is None:
                    continue
                to = db.scalar(select(RfqInvitation.contact_email).where(
                    RfqInvitation.tenant_id == tenant_id, RfqInvitation.rfq_id == claimed.rfq_id,
                    RfqInvitation.supplier_id == claimed.supplier_id))
                db.commit()
            attempted += 1
            send(tenant_id, {"order_id": order_id, "number": claimed.number, "supplier_id": claimed.supplier_id, "to": to}, reminder_text)
        except Exception:
            log.exception("a purchase order reminder could not be prepared")
    return attempted


QC_HOLD_AFTER = timedelta(days=2)
# (sweep, claim, subject, body): the claim marks first, so two sweeps at once cannot send twice.
ALERTS = (
    ("select tenant_id, order_id from po_overdue_deliveries(:now)",
     "UPDATE purchase_orders o SET overdue_alerted_at = now() WHERE o.id = :i AND o.overdue_alerted_at IS NULL "
     "AND o.status = 'acknowledged' RETURNING o.created_by, o.number AS number",
     "Delivery overdue on {number}",
     "Goods on purchase order {number} were expected and have not all arrived."),
    ("select tenant_id, receipt_id from grn_qc_holds(:now, :after)",
     "UPDATE goods_receipts r SET qc_alerted_at = now() FROM purchase_orders o WHERE r.id = :i AND r.qc_alerted_at IS NULL "
     "AND r.status = 'posted' AND o.id = r.order_id RETURNING o.created_by, r.number AS number",
     "{number} is waiting for quality inspection",
     "Goods on receipt {number} have been waiting for a quality decision."),
)


def send_delivery_alerts(now: datetime | None = None, hold_after: timedelta = QC_HOLD_AFTER) -> int:
    """Tell whoever raised an order, once, that goods are late or waiting for quality. Returns how many were attempted."""
    now = now or datetime.now(timezone.utc)
    attempted = 0
    for sweep, claim, subject, body in ALERTS:
        with SessionLocal() as db:
            due = db.execute(text(sweep), {"now": now, "after": hold_after}).all()
        for tenant_id, found_id in due:
            try:
                with SessionLocal() as db:
                    set_context(db, tenant_id=tenant_id)
                    claimed = db.execute(text(claim), {"i": found_id}).first()
                    if claimed is None:
                        continue
                    person = db.scalar(select(User).join(TenantUser, TenantUser.user_id == User.id).where(
                        TenantUser.tenant_id == tenant_id, User.id == claimed.created_by))
                    to = person.email if person else None
                    db.commit()
                if to is None:
                    continue
                attempted += 1
                email.send(to, subject.format(number=claimed.number),
                           f"{body.format(number=claimed.number)} Sign in to see it.\n\n{settings.app_url}")
            except Exception:
                log.exception("a delivery alert could not be sent")
    return attempted
