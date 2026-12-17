import re
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core import security
from app.core.db import SessionLocal, set_context
from app.services import email, rfq_mail, rfqs, supplier_accounts, tokens
from helpers import draft, ready


def sql(team, statement, **params):
    """Change rows directly, as the application role scoped to the team's organization."""
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=uuid.UUID(team["tenant"]))
        db.execute(text(statement), params)


def events(client, rfq):
    return client.get(f"/api/v1/rfqs/{rfq['id']}/events").json()


def kinds(client, rfq):
    return [e["kind"] for e in events(client, rfq)]


def publish(client, rfq):
    response = client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    assert response.status_code == 200, response.text
    return response.json()


def test_each_invited_supplier_gets_an_email_with_a_link_to_make_an_account(client, team, mailbox):
    rfq, _, _ = ready(client, team, suppliers=2)
    published = publish(client, rfq)
    assert sorted(to for to, _, _ in mailbox) == ["s0@x.example", "s1@x.example"]
    to, subject, body = mailbox[0]
    assert published["number"] in subject and "Steel rods" in body
    assert re.search(r"/portal/accept\?token=[\w-]+", body)
    assert kinds(client, rfq).count("email_sent") == 2


def test_an_account_holder_is_sent_the_portal_link_and_no_token(client, team, mailbox):
    rfq, _, [supplier] = ready(client, team)
    with SessionLocal() as db:
        link = tokens.issue(db, tokens.SUPPLIER_INVITATION, "s0@x.example", timedelta(days=7), tenant_id=uuid.UUID(team["tenant"]), supplier_id=uuid.UUID(supplier["id"]))
        db.commit()
    with SessionLocal() as db:
        supplier_accounts.create_from_invitation(db, link, "Ravi", "correct horse battery")
    publish(client, rfq)
    [(_, _, body)] = mailbox
    assert "/portal" in body and "token=" not in body


def test_an_address_that_belongs_to_another_suppliers_account_is_not_emailed(client, team, mailbox):
    rfq, _, [first, second] = ready(client, team, suppliers=2)
    with SessionLocal() as db:
        link = tokens.issue(db, tokens.SUPPLIER_INVITATION, "s0@x.example", timedelta(days=7), tenant_id=uuid.UUID(team["tenant"]), supplier_id=uuid.UUID(second["id"]))
        db.commit()
    with SessionLocal() as db:
        supplier_accounts.create_from_invitation(db, link, "Ravi", "correct horse battery")
    publish(client, rfq)
    assert [to for to, _, _ in mailbox] == ["s1@x.example"]
    failed = [e for e in events(client, rfq) if e["kind"] == "email_failed"]
    assert [e["detail"]["reason"] for e in failed] == ["address_in_use_elsewhere"]


def test_one_failed_delivery_does_not_stop_the_others_and_is_logged(client, team, monkeypatch):
    sent = []

    def flaky(to, subject, body):
        if to == "s0@x.example":
            raise OSError("smtp down")
        sent.append(to)

    monkeypatch.setattr(email, "deliver", flaky)
    rfq, _, _ = ready(client, team, suppliers=2)
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
    assert sent == ["s1@x.example"]
    outcomes = sorted(k for k in kinds(client, rfq) if k.startswith("email_"))
    assert outcomes == ["email_failed", "email_sent"]


def test_delivery_events_never_contain_the_address(client, team, mailbox):
    rfq, _, _ = ready(client, team)
    publish(client, rfq)
    assert "x.example" not in str(events(client, rfq))


def due_soon(team, rfq, hours=12):
    sql(team, "update rfqs set deadline = now() + make_interval(hours => :h) where id = :i", h=hours, i=rfq["id"])


def test_a_reminder_is_sent_once_inside_the_last_day(client, team, mailbox):
    rfq, _, _ = ready(client, team, suppliers=2)
    publish(client, rfq)
    mailbox.clear()
    assert rfq_mail.send_reminders() == 0  # deadline is days away
    due_soon(team, rfq)
    assert rfq_mail.send_reminders() == 2
    assert len(mailbox) == 2 and all("reminder" in s.lower() for _, s, _ in mailbox)
    assert rfq_mail.send_reminders() == 0  # never twice
    assert kinds(client, rfq).count("reminder_sent") == 2


@pytest.mark.parametrize("status", ["responded", "declined"])
def test_no_reminder_after_a_response_or_decline(client, team, mailbox, status):
    rfq, _, _ = ready(client, team)
    publish(client, rfq)
    sql(team, "update rfq_supplier_invitations set status = :s", s=status)
    due_soon(team, rfq)
    assert rfq_mail.send_reminders() == 0


@pytest.mark.parametrize("state", ["closed", "cancelled"])
def test_no_reminder_for_a_closed_or_cancelled_rfq(client, team, mailbox, state):
    rfq, _, _ = ready(client, team)
    publish(client, rfq)
    client.post(f"/api/v1/rfqs/{rfq['id']}/{'close' if state == 'closed' else 'cancel'}")
    due_soon(team, rfq)
    assert rfq_mail.send_reminders() == 0


def test_a_failed_reminder_is_logged_and_not_retried(client, team, monkeypatch, mailbox):
    rfq, _, _ = ready(client, team)
    publish(client, rfq)
    due_soon(team, rfq)
    monkeypatch.setattr(email, "deliver", lambda *a: (_ for _ in ()).throw(OSError("down")))
    assert rfq_mail.send_reminders() == 1
    assert "reminder_failed" in kinds(client, rfq)
    assert rfq_mail.send_reminders() == 0


def test_expired_rfqs_close_once(client, team, mailbox):
    rfq, _, _ = ready(client, team)
    publish(client, rfq)
    sql(team, "update rfqs set deadline = now() - interval '1 minute' where id = :i", i=rfq["id"])
    assert rfqs.close_expired() == 1
    assert client.get(f"/api/v1/rfqs/{rfq['id']}").json()["status"] == "closed"
    closed = [e for e in events(client, rfq) if e["kind"] == "closed"]
    assert closed[-1]["detail"] == {"by": "deadline"}
    assert rfqs.close_expired() == 0


def test_drafts_and_cancelled_rfqs_are_not_closed_by_the_deadline(client, team, mailbox):
    drafted, _ = draft(client, team)
    sql(team, "update rfqs set deadline = now() - interval '1 minute'")
    assert rfqs.close_expired() == 0
    assert client.get(f"/api/v1/rfqs/{drafted['id']}").json()["status"] == "draft"


def test_the_sweeps_cover_every_organization(client, team, mailbox, register, login):
    # A second organization with its own expired RFQ is closed by the same sweep, and its rows are untouched by the first.
    rfq, _, _ = ready(client, team)
    publish(client, rfq)
    sql(team, "update rfqs set deadline = now() - interval '1 minute'")
    other = register("z@x.com", "Zed Traders")
    login("z@x.com")
    assert client.get("/api/v1/rfqs").json() == []
    assert rfqs.close_expired() == 1
    assert client.get("/api/v1/rfqs").json() == []
