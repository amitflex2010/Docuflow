import logging

import pytest

import samples
from helpers import draft_of, save, tenant_sql, url


def quotes_url(world, tail=""):
    return f"/api/v1/rfqs/{world.rfq}/quotes{tail}"


def submit(browser, world, **over):
    assert save(browser, world, **over).status_code == 200
    done = browser.post(url(world, "/submit"))
    assert done.status_code == 200, done.text
    return done.json()


def close(world):
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/close").status_code == 200


def passed_deadline(world):
    tenant_sql(world.tenant, "update rfqs set deadline = now() - interval '1 minute' where id = :r", r=world.rfq)


def as_auditor(world, register, login, add_member):
    person = register("auditor@x.com", "Audit Co")
    add_member(world.tenant, person["user_id"], "auditor")
    login("auditor@x.com")
    world.client.put("/api/v1/session/tenant", json={"tenant_id": world.tenant})


def test_quotes_are_sealed_until_the_rfq_closes(world):
    submit(world.a, world, notes="MARKER-PRICE", freight="123")
    save(world.b, world)  # a draft: never counted, never shown
    world.team["as"]("buyer")
    sealed = world.client.get(quotes_url(world))
    assert sealed.status_code == 200
    assert sealed.json() == {"sealed": True, "submitted_count": 1, "quotes": []}
    assert "MARKER" not in sealed.text and "total" not in sealed.text
    assert world.client.get(quotes_url(world, "/00000000-0000-0000-0000-000000000000/versions/1")).status_code in (404, 409)


def test_after_close_the_buyer_sees_each_suppliers_latest_submitted_version(world):
    submit(world.a, world)
    world.b.put(url(world), json={})  # a draft only, must stay hidden
    save(world.b, world)
    close(world)
    view = world.client.get(quotes_url(world)).json()
    assert view["sealed"] is False and view["submitted_count"] == 1
    [quote] = view["quotes"]
    assert quote["supplier_name"] == "Supplier 0"
    assert quote["latest"]["version_no"] == 1 and quote["latest"]["grand_total"] == "5944.10"
    assert quote["latest"]["lines"][0]["unit_price"] == "55.5000"
    assert [(h["version_no"], h["grand_total"]) for h in quote["history"]] == [(1, "5944.10")]
    assert "Supplier 1" not in str(view)


def test_the_auditor_can_read_after_close_and_requesters_cannot(world, register, login, add_member):
    submit(world.a, world)
    close(world)
    for who in ("req", "head"):
        world.team["as"](who)
        assert world.client.get(quotes_url(world)).status_code == 403
    as_auditor(world, register, login, add_member)
    assert world.client.get(quotes_url(world)).status_code == 200
    # Reading is not changing.
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/invitations/{world.client.get(f'/api/v1/rfqs/{world.rfq}').json()['invitations'][0]['id']}/allow-revision", json={"days": 2, "reason": "x"}).status_code == 403


def test_one_version_can_be_opened_with_signed_links_to_its_files(world):
    save(world.a, world)
    world.a.post(url(world, "/attachments"), files=[("files", ("q.pdf", samples.pdf(), "application/pdf"))])
    assert world.a.post(url(world, "/submit")).status_code == 200
    world.team["as"]("buyer")
    assert world.client.get(quotes_url(world)).json()["sealed"] is True
    close(world)
    quote = world.client.get(quotes_url(world)).json()["quotes"][0]
    detail = world.client.get(quotes_url(world, f"/{quote['quote_id']}/versions/1"))
    assert detail.status_code == 200, detail.text
    [file] = detail.json()["attachments"]
    assert file["filename"] == "q.pdf" and file["url"].startswith("http")
    assert world.client.get(quotes_url(world, f"/{quote['quote_id']}/versions/9")).status_code == 404


def test_a_version_cannot_be_opened_before_close(world):
    submit(world.a, world)
    world.team["as"]("buyer")
    invitation_quote = tenant_sql(world.tenant, "select id from supplier_quotes")[0][0]
    assert world.client.get(quotes_url(world, f"/{invitation_quote}/versions/1")).status_code == 409


def invitations(world):
    world.team["as"]("buyer")
    found = world.client.get(f"/api/v1/rfqs/{world.rfq}").json()["invitations"]
    return {i["supplier_name"]: i for i in found}


def grant(world, name="Supplier 0", **over):
    inv = invitations(world)[name]
    body = {"days": 2, "reason": "Corrected specification", **over}
    return world.client.post(f"/api/v1/rfqs/{world.rfq}/invitations/{inv['id']}/allow-revision", json=body)


@pytest.mark.parametrize("bad", [{"days": 0}, {"days": 8}, {"reason": ""}, {"reason": "   "}, {"reason": None}])
def test_a_revision_grant_needs_one_to_seven_days_and_a_reason(world, bad):
    assert grant(world, **bad).status_code == 422


def test_a_grant_needs_a_published_or_closed_rfq(world):
    world.team["as"]("buyer")
    world.client.post(f"/api/v1/rfqs/{world.rfq}/cancel")
    assert grant(world).status_code == 409


def test_a_grant_on_a_draft_rfq_is_refused(world):
    from helpers import seed_rfq

    supplier = tenant_sql(world.tenant, "select supplier_id from rfq_supplier_invitations limit 1")[0][0]
    draft = seed_rfq(world.tenant, world.team["people"]["owner"]["user_id"], [supplier], status="draft")
    world.team["as"]("buyer")
    [inv] = tenant_sql(world.tenant, "select id from rfq_supplier_invitations where rfq_id = :r", r=draft)
    assert world.client.post(f"/api/v1/rfqs/{draft}/invitations/{inv[0]}/allow-revision", json={"days": 1, "reason": "x"}).status_code == 409


def test_a_grant_for_an_unknown_invitation_is_not_found(world):
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/invitations/00000000-0000-0000-0000-000000000000/allow-revision", json={"days": 1, "reason": "x"}).status_code == 404


def test_a_supplier_that_declined_cannot_be_given_a_revision(world):
    world.a.post(f"/api/v1/portal/rfqs/{world.rfq}/decline")
    assert grant(world).status_code == 409


def test_a_grant_after_the_deadline_lets_that_supplier_back_in_and_emails_them(world, mailbox, caplog):
    submit(world.a, world)
    passed_deadline(world)
    close(world)
    before = len(mailbox)
    caplog.set_level(logging.DEBUG)
    granted = grant(world)
    assert granted.status_code == 200, granted.text
    assert granted.json()["invitations"][0]["revision_until"] or granted.json()["invitations"][1]["revision_until"]
    assert world.a.get(url(world)).json()["can_edit"] is True
    assert world.a.get("/api/v1/portal/rfqs").json()[0]["accepting"] is True
    assert world.b.get(url(world)).json()["can_edit"] is False  # nobody else is let in
    assert world.b.get("/api/v1/portal/rfqs").json()[0]["accepting"] is False
    [(to, subject, text)] = mailbox[before:]
    assert to == "s0@x.example" and "Reminder" not in subject and "revis" in text.lower()
    assert "s0@x.example" not in caplog.text
    events = world.client.get(f"/api/v1/rfqs/{world.rfq}/events").json()
    assert [e["kind"] for e in events if e["kind"].startswith("revision")] == ["revision_allowed", "revision_email_sent"]
    assert "s0@x.example" not in str(events) and "Corrected" not in str(events)
    assert world.client.get(f"/api/v1/rfqs/{world.rfq}").json()["status"] == "closed"  # the RFQ itself did not reopen


def test_an_expired_grant_behaves_as_none(world):
    submit(world.a, world)
    passed_deadline(world)
    grant(world)
    tenant_sql(world.tenant, "update rfq_supplier_invitations set revision_until = now() - interval '1 second' where status = 'responded'")
    assert world.a.get(url(world)).json()["can_edit"] is False
    assert world.a.post(url(world, "/revise")).status_code == 409


def test_a_cancelled_rfq_refuses_a_live_grant(world):
    submit(world.a, world)
    passed_deadline(world)
    grant(world)
    world.team["as"]("buyer")
    tenant_sql(world.tenant, "update rfqs set status = 'cancelled' where id = :r", r=world.rfq)
    assert world.a.get(url(world)).json()["can_edit"] is False
    assert world.a.post(url(world, "/revise")).status_code == 409


def test_the_first_version_stays_exactly_as_submitted_when_a_second_is_made(world):
    submit(world.a, world)
    first = world.a.get(url(world)).json()["versions"][0]
    passed_deadline(world)
    close(world)
    grant(world)
    revised = world.a.post(url(world, "/revise"))
    assert revised.status_code == 200
    assert save(world.a, world, edit_version=draft_of(revised.json())["edit_version"], delivery_days=5).status_code == 200
    assert world.a.post(url(world, "/submit")).status_code == 200
    versions = world.a.get(url(world)).json()["versions"]
    assert versions[0] == first and versions[1]["version_no"] == 2
    world.team["as"]("buyer")
    quote = world.client.get(quotes_url(world)).json()["quotes"][0]
    assert quote["latest"]["version_no"] == 2 and quote["latest"]["delivery_days"] == 5
    assert [h["version_no"] for h in quote["history"]] == [2, 1] or [h["version_no"] for h in quote["history"]] == [1, 2]
    old = world.client.get(quotes_url(world, f"/{quote['quote_id']}/versions/1")).json()
    assert old["delivery_days"] == 14


def test_a_second_grant_replaces_the_first(world):
    submit(world.a, world)
    grant(world, days=1)
    again = grant(world, days=5)
    assert again.status_code == 200
    rows = tenant_sql(world.tenant, "select extract(epoch from revision_until - now()) from rfq_supplier_invitations where revision_until is not null")
    assert len(rows) == 1 and rows[0][0] > 4 * 86400


def test_quote_isolation_across_organizations(world, two_tenants):
    submit(world.a, world)
    close(world)
    other = two_tenants["b"][0]
    assert tenant_sql(other, "select count(*) from supplier_quotes")[0][0] == 0
