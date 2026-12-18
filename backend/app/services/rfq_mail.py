"""Emails to invited suppliers: the invitation, and one reminder before the deadline. Outcomes go in rfq_events."""
import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from app.core.config import settings
from app.core.db import SessionLocal, set_context
from app.models.tables import Rfq, RfqEvent, Supplier, Tenant
from app.services import email, tokens

log = logging.getLogger("docuflow.rfq_mail")
REMINDER_WINDOW = timedelta(hours=24)
MIN_LINK_LIFE = timedelta(days=7)


def _link(db, tenant_id: uuid.UUID, supplier_id: uuid.UUID, address: str, deadline: datetime) -> tuple[str | None, str | None]:
    """(link, None) to put in the email, or (None, reason) when no usable link can be made.

    Someone with an account here gets the portal address. A new person gets a single-use link to make one.
    An address already tied to another supplier's account cannot be used again: one login per address."""
    account = db.execute(text("select tenant_id, supplier_id from supplier_login_lookup(:e)"), {"e": address}).first()
    if account is not None:
        if (account.tenant_id, account.supplier_id) == (tenant_id, supplier_id):
            return f"{settings.app_url}/portal", None
        return None, "address_in_use_elsewhere"
    life = max(MIN_LINK_LIFE, deadline + timedelta(days=2) - datetime.now(timezone.utc))
    token = tokens.issue(db, tokens.SUPPLIER_INVITATION, address, life, tenant_id=tenant_id, supplier_id=supplier_id)
    return f"{settings.app_url}/portal/accept?token={token}", None


def _when(db, tenant_id: uuid.UUID, deadline: datetime) -> str:
    zone = ZoneInfo(db.get(Tenant, tenant_id).timezone)
    return deadline.astimezone(zone).strftime("%d %b %Y, %I:%M %p %Z")


def _record(db, tenant_id, rfq_id, invitation_id, kind: str, **detail) -> None:
    db.add(RfqEvent(tenant_id=tenant_id, rfq_id=rfq_id, invitation_id=invitation_id, kind=kind, detail=detail))


def invitation_text(buyer: str, number: str, title: str, deadline: str, link: str) -> tuple[str, str]:
    return (
        f"{buyer} invites you to quote: {number}",
        f"{buyer} has asked you for a quotation.\n\n{number}: {title}\nPlease respond by {deadline}.\n\n"
        f"{link}\n\nIf this link is for making an account it works once.",
    )


def reminder_text(buyer: str, number: str, title: str, deadline: str, link: str) -> tuple[str, str]:
    return (
        f"Reminder: {number} closes {deadline}",
        f"This is a reminder that {buyer}'s request for quotation {number} ({title}) closes on {deadline}.\n\n{link}",
    )


def revision_text(buyer: str, number: str, title: str, until: str, link: str) -> tuple[str, str]:
    return (
        f"You may revise your quote: {number}",
        f"{buyer} has allowed you to send or revise your quotation for {number} ({title}) until {until}.\n\n{link}",
    )


def answer_text(buyer: str, number: str, title: str, when: str, link: str) -> tuple[str, str]:
    return (
        f"{buyer} answered your question on {number}",
        f"{buyer} has answered your question about {number} ({title}). Sign in to the portal to read it.\n\n{link}",
    )


def _send_one(tenant_id: uuid.UUID, delivery: dict, compose, sent_kind: str, failed_kind: str) -> None:
    """Make the link, send, and record what happened. The link is committed before it is sent."""
    with SessionLocal() as db:
        set_context(db, tenant_id=tenant_id)
        link, reason = _link(db, tenant_id, delivery["supplier_id"], delivery["to"], delivery["deadline"])
        buyer = db.get(Tenant, tenant_id).name
        when = _when(db, tenant_id, delivery["deadline"])
        db.commit()
        if link is None:
            _record(db, tenant_id, delivery["rfq_id"], delivery["invitation_id"], failed_kind, reason=reason)
            db.commit()
            return
        subject, body = compose(buyer, delivery["rfq_number"], delivery["title"], when, link)
        ok = email.send(delivery["to"], subject, body)
        if ok:
            _record(db, tenant_id, delivery["rfq_id"], delivery["invitation_id"], sent_kind)
        else:
            _record(db, tenant_id, delivery["rfq_id"], delivery["invitation_id"], failed_kind, reason="delivery_failed")
        db.commit()


def send_invitations(tenant_id: uuid.UUID, deliveries: list[dict]) -> None:
    """Email every invited supplier. One failing does not stop the rest. Runs after publish has committed."""
    for delivery in deliveries:
        try:
            _send_one(tenant_id, delivery, invitation_text, "email_sent", "email_failed")
        except Exception:
            log.exception("an RFQ invitation could not be prepared")


def _notify(tenant_id: uuid.UUID, delivery: dict, compose, sent_kind: str, failed_kind: str) -> None:
    try:
        _send_one(tenant_id, delivery, compose, sent_kind, failed_kind)
    except Exception:
        log.exception("an RFQ notice could not be prepared")


def send_revision_notice(tenant_id: uuid.UUID, delivery: dict) -> None:
    _notify(tenant_id, delivery, revision_text, "revision_email_sent", "revision_email_failed")


def send_answer_notice(tenant_id: uuid.UUID, delivery: dict) -> None:
    _notify(tenant_id, delivery, answer_text, "answer_email_sent", "answer_email_failed")


def send_reminders(window: timedelta = REMINDER_WINDOW) -> int:
    """One reminder to each supplier that has not answered, inside the last day. Returns how many were attempted."""
    with SessionLocal() as db:
        due = db.execute(text("select tenant_id, invitation_id from rfq_due_reminders(:w)"), {"w": window}).all()
    attempted = 0
    for tenant_id, invitation_id in due:
        try:
            with SessionLocal() as db:
                set_context(db, tenant_id=tenant_id)
                # Claimed first, so two sweeps at once cannot send twice. A failed send is logged, not retried.
                claimed = db.execute(
                    text(
                        "UPDATE rfq_supplier_invitations i SET reminded_at = now() "
                        "WHERE i.id = :i AND i.reminded_at IS NULL AND i.status IN ('invited', 'viewed') "
                        "AND EXISTS (SELECT 1 FROM rfqs r WHERE r.id = i.rfq_id AND r.status = 'published') "
                        "RETURNING i.rfq_id, i.supplier_id, i.contact_email"
                    ),
                    {"i": invitation_id},
                ).first()
                if claimed is None:
                    continue
                rfq = db.scalar(select(Rfq).where(Rfq.tenant_id == tenant_id, Rfq.id == claimed.rfq_id))
                db.commit()
            delivery = {
                "invitation_id": invitation_id,
                "supplier_id": claimed.supplier_id,
                "to": claimed.contact_email,
                "rfq_id": rfq.id,
                "rfq_number": rfq.number,
                "title": rfq.title,
                "deadline": rfq.deadline,
            }
            attempted += 1
            _send_one(tenant_id, delivery, reminder_text, "reminder_sent", "reminder_failed")
        except Exception:
            log.exception("an RFQ reminder could not be prepared")
    return attempted


def selected_text(buyer: str, number: str, title: str, when: str, link: str) -> tuple[str, str]:
    return (
        f"{buyer} has selected your quotation: {number}",
        f"{buyer} has selected your quotation for {number} ({title}). They will be in touch about the order.\n\n{link}",
    )


def unsuccessful_text(buyer: str, number: str, title: str, when: str, link: str) -> tuple[str, str]:
    return (
        f"Your quotation was not selected: {number}",
        f"Thank you for quoting for {number} ({title}). {buyer} has not selected your quotation this time.\n\n{link}",
    )


def send_outcomes(tenant_id: uuid.UUID, deliveries: list[dict]) -> None:
    """Runs after an award's approval has committed. Neither message names another supplier or a price."""
    for delivery in deliveries:
        compose = selected_text if delivery["selected"] else unsuccessful_text
        _notify(tenant_id, delivery, compose, "outcome_email_sent", "outcome_email_failed")
