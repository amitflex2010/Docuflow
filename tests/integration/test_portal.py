import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import samples
from app.core.db import SessionLocal, set_context
from app.main import app
from helpers import draft, invite, ready, seed_rfq, supplier_login

PASSWORD = "correct horse battery"


@pytest.fixture
def portal(migrated):
    """Browsers for suppliers: each has its own cookies, apart from the buyer's `client`."""
    opened = []

    def make():
        browser = TestClient(app)
        browser.__enter__()
        opened.append(browser)
        return browser

    yield make
    for browser in opened:
        browser.__exit__(None, None, None)


@pytest.fixture(autouse=True)
def fresh_throttle():
    from app.services import throttle

    throttle.reset()


def sign_in(browser, email, password=PASSWORD):
    return browser.post("/api/v1/portal/login", json={"email": email, "password": password})


def token_for(mailbox, address):
    bodies = [body for to, _, body in mailbox if to == address]
    return re.search(r"token=([\w-]+)", bodies[0]).group(1)


def accept(browser, token, name="Ravi", password=PASSWORD):
    return browser.post("/api/v1/portal/accept", json={"token": token, "full_name": name, "password": password})


def test_suppliers_follow_their_invitation_and_see_only_their_rfqs(client, team, mailbox, portal):
    first, _, _ = ready(client, team, suppliers=2)  # invites s0 and s1
    second, _, [only_s1] = ready(client, team, suppliers=1)  # invites s0 again: replace with s1 only
    # Re-point the second RFQ at supplier 1 alone.
    suppliers = {s["name"]: s for s in client.get("/api/v1/suppliers").json()}
    s1 = suppliers["Supplier 1"]
    detail = client.get(f"/api/v1/suppliers/{s1['id']}").json()
    client.put(f"/api/v1/rfqs/{second['id']}/invitations", json={"suppliers": [{"supplier_id": s1["id"], "contact_id": detail["contacts"][0]["id"]}]})
    for rfq in (first, second):
        assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
    one, two = portal(), portal()
    assert accept(one, token_for(mailbox, "s0@x.example")).status_code == 201
    assert accept(two, token_for(mailbox, "s1@x.example")).status_code == 201
    assert [r["title"] for r in one.get("/api/v1/portal/rfqs").json()] == ["Steel rods"]
    assert len(two.get("/api/v1/portal/rfqs").json()) == 2
    assert one.get(f"/api/v1/portal/rfqs/{second['id']}").status_code == 404  # addressed to the other supplier only
    mine = one.get(f"/api/v1/portal/rfqs/{first['id']}").json()
    assert mine["number"] and mine["accepting"] is True and mine["buyer_name"] == "Asha Traders"
    assert [(l["description"], l["unit_code"]) for l in mine["lines"]][0] == ("Steel rod 12mm", "KG")
    # Opening it marks the invitation viewed, which the buyer can see.
    viewed = [i["status"] for i in client.get(f"/api/v1/rfqs/{first['id']}").json()["invitations"] if i["supplier_name"] == "Supplier 0"]
    assert viewed == ["viewed"]


def test_a_supplier_can_open_an_attachment_but_the_buyers_other_data_stays_out_of_reach(client, team, mailbox, portal):
    rfq, _, _ = ready(client, team)
    client.post(f"/api/v1/rfqs/{rfq['id']}/attachments", files=[("files", ("drawing.pdf", samples.pdf(), "application/pdf"))])
    client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    browser = portal()
    accept(browser, token_for(mailbox, "s0@x.example"))
    detail = browser.get(f"/api/v1/portal/rfqs/{rfq['id']}").json()
    [attachment] = detail["attachments"]
    assert browser.get(f"/api/v1/portal/rfqs/{rfq['id']}/attachments/{attachment['id']}/file").json()["url"].startswith("http")
    assert set(detail) >= {"title", "lines", "deadline"} and "requisition_id" not in detail and "created_by" not in detail
    assert "contact_email" not in str(detail)


@pytest.fixture
def world(two_tenants, owner_engine):
    """Suppliers in two organizations, each with an account, and an RFQ in each."""
    out = {}
    for name, (tenant, user) in two_tenants.items():
        supplier = uuid.uuid4()
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=tenant)
            db.execute(text("insert into suppliers (id, tenant_id, name) values (:i, :t, :n)"), {"i": supplier, "t": tenant, "n": f"Supplier {name}"})
        supplier_login(tenant, supplier, f"{name}@s.example")
        out[name] = {"tenant": tenant, "user": user, "supplier": supplier, "email": f"{name}@s.example"}
    return out


def test_another_suppliers_unpublished_or_foreign_rfqs_do_not_exist_for_you(world, portal):
    a, b = world["a"], world["b"]
    draft = seed_rfq(a["tenant"], a["user"], [a["supplier"]], status="draft")
    foreign = seed_rfq(b["tenant"], b["user"], [b["supplier"]])
    not_invited = seed_rfq(a["tenant"], a["user"], [])
    browser = portal()
    sign_in(browser, a["email"])
    assert browser.get("/api/v1/portal/rfqs").json() == []
    for rfq in (draft, foreign, not_invited, uuid.uuid4()):
        assert browser.get(f"/api/v1/portal/rfqs/{rfq}").status_code == 404, rfq


def test_a_cancelled_rfq_shows_its_status_and_nothing_more(world, portal):
    a = world["a"]
    rfq = seed_rfq(a["tenant"], a["user"], [a["supplier"]], status="cancelled")
    browser = portal()
    sign_in(browser, a["email"])
    seen = browser.get(f"/api/v1/portal/rfqs/{rfq}").json()
    assert seen["status"] == "cancelled" and seen["accepting"] is False
    assert seen["lines"] == [] and seen["attachments"] == []


def test_a_closed_rfq_is_visible_but_not_open(world, portal):
    a = world["a"]
    rfq = seed_rfq(a["tenant"], a["user"], [a["supplier"]], status="closed")
    browser = portal()
    sign_in(browser, a["email"])
    seen = browser.get(f"/api/v1/portal/rfqs/{rfq}").json()
    assert seen["status"] == "closed" and seen["accepting"] is False and len(seen["lines"]) == 1


def test_accepting_flips_when_the_deadline_passes_even_before_the_sweep_closes_it(world, portal):
    a = world["a"]
    rfq = seed_rfq(a["tenant"], a["user"], [a["supplier"]], hours=-1)  # published, but the deadline was an hour ago
    browser = portal()
    sign_in(browser, a["email"])
    seen = browser.get(f"/api/v1/portal/rfqs/{rfq}").json()
    assert seen["status"] == "published" and seen["accepting"] is False
    assert browser.get("/api/v1/portal/rfqs").json()[0]["accepting"] is False


def test_the_two_kinds_of_sign_in_do_not_cross(client, team, world, portal):
    a = world["a"]
    browser = portal()
    assert sign_in(browser, a["email"]).status_code == 204
    # A supplier's cookie opens nothing internal.
    assert browser.get("/api/v1/requisitions").status_code == 401
    assert browser.get("/api/v1/rfqs").status_code == 401
    assert browser.get("/api/v1/auth/me").status_code == 401
    # An internal person's cookie opens nothing in the portal.
    team["as"]("buyer")
    assert client.get("/api/v1/portal/rfqs").status_code == 401
    assert client.get("/api/v1/portal/me").status_code == 401


def test_who_am_i_and_signing_out(world, portal):
    a = world["a"]
    browser = portal()
    assert browser.get("/api/v1/portal/me").status_code == 401
    sign_in(browser, a["email"])
    me = browser.get("/api/v1/portal/me").json()
    assert me["supplier_name"] == "Supplier a" and me["buyer_name"] == "Tenant A" and me["email"] == a["email"]
    assert browser.post("/api/v1/portal/logout").status_code == 204
    assert browser.get("/api/v1/portal/me").status_code == 401


def test_wrong_password_and_unknown_address_look_the_same(world, portal):
    browser = portal()
    wrong = sign_in(browser, world["a"]["email"], "not the password")
    unknown = sign_in(browser, "nobody@s.example")
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json()) == (401, wrong.json())


def test_repeated_failures_lock_out_even_the_right_password_for_a_while(world, portal):
    browser = portal()
    for _ in range(10):
        assert sign_in(browser, world["a"]["email"], "bad password here").status_code == 401
    assert sign_in(browser, world["a"]["email"]).status_code == 401
    assert sign_in(portal(), world["b"]["email"]).status_code == 204  # others are unaffected


def test_an_invitation_link_cannot_be_reused_nor_forged_nor_used_late(client, team, mailbox, portal, owner_engine):
    rfq, _, _ = ready(client, team)
    client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    token = token_for(mailbox, "s0@x.example")
    assert accept(portal(), "not-a-real-token").status_code == 400
    assert accept(portal(), token, password="short").status_code == 422
    assert accept(portal(), token).status_code == 201
    assert accept(portal(), token).status_code == 400  # used up
    # The supplier now has an account: a second RFQ to the same supplier carries the portal link, not a token.
    s0 = client.get(f"/api/v1/suppliers/{client.get('/api/v1/suppliers').json()[0]['id']}").json()
    rfq2, _ = draft(client, team)
    invite(client, rfq2, s0)
    mailbox.clear()
    client.post(f"/api/v1/rfqs/{rfq2['id']}/publish")
    assert "token=" not in mailbox[0][2] and "/portal" in mailbox[0][2]


def test_an_expired_link_is_refused(client, team, mailbox, portal, owner_engine):
    rfq, _, _ = ready(client, team)
    client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    with owner_engine.begin() as c:
        c.execute(text("update email_tokens set expires_at = now() - interval '1 minute' where purpose = 'supplier_invitation'"))
    assert accept(portal(), token_for(mailbox, "s0@x.example")).status_code == 400


def test_the_same_address_cannot_make_a_second_account(world, client, team, mailbox, portal):
    rfq, _, _ = ready(client, team)
    with SessionLocal() as db:
        from datetime import timedelta
        from app.services import tokens
        token = tokens.issue(db, tokens.SUPPLIER_INVITATION, world["a"]["email"], timedelta(days=1), tenant_id=world["b"]["tenant"], supplier_id=world["b"]["supplier"])
        db.commit()
    assert accept(portal(), token).status_code == 409
