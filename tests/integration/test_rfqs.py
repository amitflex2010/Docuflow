from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import samples
from helpers import create

TOMORROW = lambda days=3: (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def approved(client, team):
    team["as"]("req")
    made = create(client, team)
    assert client.post(f"/api/v1/requisitions/{made['id']}/submit").status_code == 200
    team["as"]("head")
    [task] = client.get("/api/v1/approvals/inbox").json()
    assert client.post(f"/api/v1/approvals/tasks/{task['task_id']}/approve", json={"reason": None}).status_code == 200
    return made


def active_supplier(client, name="Shree Steel", email="sales@shree.example"):
    supplier = client.post("/api/v1/suppliers", json={"name": name}).json()
    client.put(f"/api/v1/suppliers/{supplier['id']}/contacts", json={"contacts": [{"name": "Sales", "email": email, "is_primary": True}]})
    assert client.post(f"/api/v1/suppliers/{supplier['id']}/status", json={"status": "active"}).status_code == 200
    return client.get(f"/api/v1/suppliers/{supplier['id']}").json()


def draft(client, team, **extra):
    """An approved requisition, then a draft RFQ from it, as the buyer."""
    requisition = approved(client, team)
    team["as"]("buyer")
    body = {"title": "Steel rods", "specification": "12mm TMT", "delivery_terms": "Ex works", "deadline": TOMORROW(), **extra}
    response = client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json=body)
    assert response.status_code == 201, response.text
    return response.json(), requisition


def invite(client, rfq, *suppliers):
    entries = [{"supplier_id": s["id"], "contact_id": s["contacts"][0]["id"]} for s in suppliers]
    return client.put(f"/api/v1/rfqs/{rfq['id']}/invitations", json={"suppliers": entries})


def ready(client, team, suppliers=1, **extra):
    rfq, requisition = draft(client, team, **extra)
    found = [active_supplier(client, f"Supplier {i}", f"s{i}@x.example") for i in range(suppliers)]
    assert invite(client, rfq, *found).status_code == 200
    return rfq, requisition, found


def test_buyer_creates_an_rfq_from_an_approved_requisition(client, team):
    rfq, requisition = draft(client, team)
    assert rfq["status"] == "draft" and rfq["number"] is None and rfq["requisition_id"] == requisition["id"]
    assert [l["description"] for l in rfq["lines"]] == [l["description"] for l in requisition["lines"]]
    assert [l["line_no"] for l in rfq["lines"]] == [1, 2]


def test_an_rfq_can_take_chosen_lines_only(client, team):
    requisition = approved(client, team)
    team["as"]("buyer")
    rfq = client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json={"title": "Just one", "line_nos": [2]}).json()
    assert [l["line_no"] for l in rfq["lines"]] == [1]
    assert rfq["lines"][0]["description"] == requisition["lines"][1]["description"]
    assert client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json={"title": "Bad", "line_nos": [9]}).status_code == 422
    assert client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json={"title": "Empty", "line_nos": []}).status_code == 422


@pytest.mark.parametrize("state", ["draft", "submitted", "rejected", "returned", "cancelled"])
def test_only_an_approved_requisition_can_become_an_rfq(client, team, state, owner_engine):
    team["as"]("req")
    made = create(client, team)
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        c.execute(text("update purchase_requisitions set status = :s"), {"s": state})
    team["as"]("buyer")
    assert client.post(f"/api/v1/requisitions/{made['id']}/rfqs", json={"title": "x"}).status_code == 422


def test_lines_are_copied_not_linked(client, team, owner_engine):
    rfq, requisition = draft(client, team)
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        c.execute(text("update purchase_requisition_lines set description = 'changed', quantity = 1"))
    assert client.get(f"/api/v1/rfqs/{rfq['id']}").json()["lines"][0]["description"] == "Steel rod 12mm"


@pytest.mark.parametrize("who,status", [("req", 403), ("head", 403), ("other", 403)])
def test_people_without_purchasing_rights_cannot_use_rfqs(client, team, who, status):
    requisition = approved(client, team)
    team["as"](who)
    assert client.get("/api/v1/rfqs").status_code == status
    assert client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json={"title": "x"}).status_code == status


def test_an_auditor_can_read_but_not_change(client, team, add_member, register, login):
    rfq, _ = draft(client, team)
    aud = register("aud@x.com", "Aud Co")
    add_member(team["tenant"], aud["user_id"], "auditor")
    login("aud@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": team["tenant"]})
    assert client.get(f"/api/v1/rfqs/{rfq['id']}").status_code == 200
    assert client.put(f"/api/v1/rfqs/{rfq['id']}", json={"title": "x", "version": 1}).status_code == 403
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/cancel").status_code == 403


def test_a_draft_can_be_edited_with_a_version_check(client, team):
    rfq, _ = draft(client, team)
    edit = {"title": "Steel rods, revised", "specification": "16mm", "deadline": TOMORROW(5), "version": rfq["version"]}
    changed = client.put(f"/api/v1/rfqs/{rfq['id']}", json=edit).json()
    assert changed["title"] == "Steel rods, revised" and changed["version"] == rfq["version"] + 1
    assert client.put(f"/api/v1/rfqs/{rfq['id']}", json=edit).status_code == 409  # stale


def test_publish_takes_a_number_and_records_events(client, team):
    rfq, _, _ = ready(client, team, suppliers=2)
    published = client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["status"] == "published" and body["number"].startswith("RFQ-") and body["number"].endswith("-0001")
    assert {i["status"] for i in body["invitations"]} == {"invited"} and all(i["invited_at"] for i in body["invitations"])
    kinds = [e["kind"] for e in client.get(f"/api/v1/rfqs/{rfq['id']}/events").json()]
    assert kinds.count("invited") == 2 and "published" in kinds


def test_a_second_publish_is_refused_and_takes_no_second_number(client, team):
    rfq, _, _ = ready(client, team)
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 409
    other, _, _ = ready(client, team)
    assert client.post(f"/api/v1/rfqs/{other['id']}/publish").json()["number"].endswith("-0002")


def test_publish_refusals(client, team, owner_engine):
    rfq, requisition = draft(client, team)
    publish = lambda r: client.post(f"/api/v1/rfqs/{r['id']}/publish")
    assert publish(rfq).status_code == 422  # no suppliers yet
    supplier = active_supplier(client)
    invite(client, rfq, supplier)
    past = {"title": "t", "deadline": TOMORROW(-1), "version": client.get(f"/api/v1/rfqs/{rfq['id']}").json()["version"]}
    client.put(f"/api/v1/rfqs/{rfq['id']}", json=past)
    assert publish(rfq).status_code == 422  # deadline in the past
    nodate = {"title": "t", "version": client.get(f"/api/v1/rfqs/{rfq['id']}").json()["version"]}
    client.put(f"/api/v1/rfqs/{rfq['id']}", json=nodate)
    assert publish(rfq).status_code == 422  # no deadline
    client.put(f"/api/v1/rfqs/{rfq['id']}", json={"title": "t", "deadline": TOMORROW(), "version": client.get(f"/api/v1/rfqs/{rfq['id']}").json()["version"]})
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        c.execute(text("update purchase_requisitions set status = 'cancelled'"))
    assert publish(rfq).status_code == 422  # the requisition is no longer approved
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        c.execute(text("update purchase_requisitions set status = 'approved'"))
    assert publish(rfq).status_code == 200


@pytest.mark.parametrize("new_status", ["on_hold", "blocked", "archived"])
def test_a_supplier_that_is_no_longer_active_blocks_publishing(client, team, new_status):
    rfq, _, [supplier] = ready(client, team)
    assert client.post(f"/api/v1/suppliers/{supplier['id']}/status", json={"status": new_status, "reason": "checking"}).status_code == 200
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 422


def test_only_active_suppliers_with_an_email_can_be_invited(client, team):
    rfq, _ = draft(client, team)
    pending = client.post("/api/v1/suppliers", json={"name": "Pending Co"}).json()
    client.put(f"/api/v1/suppliers/{pending['id']}/contacts", json={"contacts": [{"name": "A", "email": "a@p.example", "is_primary": True}]})
    pending = client.get(f"/api/v1/suppliers/{pending['id']}").json()
    assert invite(client, rfq, pending).status_code == 422
    no_email = client.post("/api/v1/suppliers", json={"name": "Phone Only"}).json()
    client.put(f"/api/v1/suppliers/{no_email['id']}/contacts", json={"contacts": [{"name": "A", "phone": "99", "is_primary": True}]})
    client.post(f"/api/v1/suppliers/{no_email['id']}/status", json={"status": "active"})
    no_email = client.get(f"/api/v1/suppliers/{no_email['id']}").json()
    assert invite(client, rfq, no_email).status_code == 422


def test_a_contact_must_belong_to_the_supplier(client, team):
    rfq, _ = draft(client, team)
    one, two = active_supplier(client, "One", "one@x.example"), active_supplier(client, "Two", "two@x.example")
    wrong = {"suppliers": [{"supplier_id": one["id"], "contact_id": two["contacts"][0]["id"]}]}
    assert client.put(f"/api/v1/rfqs/{rfq['id']}/invitations", json=wrong).status_code == 422


def test_invitations_are_replaced_as_a_set_and_only_while_draft(client, team):
    rfq, _, [a, b] = ready(client, team, suppliers=2)
    assert invite(client, rfq, a).json()["invitations"][0]["supplier_id"] == a["id"]
    assert len(client.get(f"/api/v1/rfqs/{rfq['id']}").json()["invitations"]) == 1
    invite(client, rfq, a, b)
    client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    assert invite(client, rfq, a).status_code == 409


TRANSITIONS = [
    ("draft", "publish", 422), ("draft", "close", 409), ("draft", "cancel", 200),
    ("published", "publish", 409), ("published", "close", 200), ("published", "cancel", 200),
    ("closed", "publish", 409), ("closed", "close", 409), ("closed", "cancel", 409),
    ("cancelled", "publish", 409), ("cancelled", "close", 409), ("cancelled", "cancel", 409),
]


@pytest.mark.parametrize("state,action,expected", TRANSITIONS)
def test_state_machine(client, team, state, action, expected):
    rfq, _ = draft(client, team)  # no suppliers: a draft publish is refused for that reason
    if state != "draft":
        supplier = active_supplier(client)
        invite(client, rfq, supplier)
        assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
        if state in ("closed", "cancelled"):
            assert client.post(f"/api/v1/rfqs/{rfq['id']}/{'close' if state == 'closed' else 'cancel'}").status_code == 200
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/{action}").status_code == expected


def test_nothing_but_a_draft_can_be_edited(client, team):
    rfq, _, _ = ready(client, team)
    client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    assert client.put(f"/api/v1/rfqs/{rfq['id']}", json={"title": "x", "version": 99}).status_code in (409,)


def test_another_organization_sees_nothing(client, team, register, login):
    rfq, requisition, [supplier] = ready(client, team)
    register("z@x.com", "Zed Traders")
    login("z@x.com")
    assert client.get("/api/v1/rfqs").json() == []
    assert client.get(f"/api/v1/rfqs/{rfq['id']}").status_code == 404
    assert client.put(f"/api/v1/rfqs/{rfq['id']}", json={"title": "x", "version": 1}).status_code == 404
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 404
    assert client.get(f"/api/v1/rfqs/{rfq['id']}/events").status_code == 404
    assert client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json={"title": "x"}).status_code == 404


def test_a_supplier_of_another_organization_cannot_be_invited(client, team, register, login):
    register("z@x.com", "Zed Traders")
    login("z@x.com")
    foreign = active_supplier(client, "Foreign", "f@x.example")
    rfq, _ = draft(client, team)
    assert invite(client, rfq, foreign).status_code == 422


def test_attachments_follow_the_same_rules_as_requisitions(client, team):
    rfq, _ = draft(client, team)
    url = f"/api/v1/rfqs/{rfq['id']}/attachments"
    ok = client.post(url, files=[("files", ("drawing.pdf", samples.pdf(), "application/pdf"))])
    assert ok.status_code == 201 and ok.json()["attachments"][0]["filename"] == "drawing.pdf"
    bad = client.post(url, files=[("files", ("evil.exe", b"MZ", "application/octet-stream"))])
    assert bad.status_code == 422 and bad.json()["rejected"]
    [one] = client.get(url).json()
    assert client.get(f"{url}/{one['id']}/file").json()["url"].startswith("http")
    assert client.delete(f"{url}/{one['id']}").status_code == 204
    assert client.get(url).json() == []


def test_attachments_are_limited_and_only_while_draft(client, team):
    rfq, _, _ = ready(client, team)
    url = f"/api/v1/rfqs/{rfq['id']}/attachments"
    many = [("files", (f"a{i}.pdf", samples.pdf(), "application/pdf")) for i in range(11)]
    assert client.post(url, files=many).status_code == 422
    client.post(f"/api/v1/rfqs/{rfq['id']}/publish")
    assert client.post(url, files=[("files", ("late.pdf", samples.pdf(), "application/pdf"))]).status_code == 409
