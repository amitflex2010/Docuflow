import logging
from decimal import Decimal
from types import SimpleNamespace

import pytest

import samples
from app.core.db import SessionLocal
from app.services import quote_math
from helpers import QUOTE_CASES, accept, ready, seed_rfq, supplier_login, tenant_sql, token_for

PRICED = {"rfq_line_no": 1, "quantity": "100", "unit_code": "KG", "unit_price": "55.50", "discount_pct": "10", "tax_rate": "18"}


def body(**over):
    base = {
        "valid_until": "2099-01-01", "delivery_days": 14, "warranty_months": 12, "payment_terms": "Net 30",
        "freight": "50", "notes": "Prices hold for the validity period.", "lines": [PRICED],
    }
    return {**base, **over}


@pytest.fixture
def world(client, team, mailbox, portal):
    rfq, requisition, _ = ready(client, team, suppliers=2)
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
    a, b = portal(), portal()
    assert accept(a, token_for(mailbox, "s0@x.example")).status_code == 201
    assert accept(b, token_for(mailbox, "s1@x.example")).status_code == 201
    return SimpleNamespace(client=client, team=team, rfq=rfq["id"], tenant=team["tenant"], a=a, b=b, mailbox=mailbox)


def url(world, tail=""):
    return f"/api/v1/portal/rfqs/{world.rfq}/quote{tail}"


def save(browser, world, **over):
    return browser.put(url(world), json=body(**over))


def draft_of(view):
    return next(v for v in view["versions"] if v["status"] == "draft")


def test_a_supplier_saves_a_draft_and_reads_it_back(world):
    response = save(world.a, world)
    assert response.status_code == 200, response.text
    view = world.a.get(url(world)).json()
    draft = draft_of(view)
    assert (draft["version_no"], draft["delivery_days"], draft["freight"]) == (1, 14, "50.0000")
    assert [l["rfq_line_no"] for l in draft["lines"]] == [1]
    assert view["can_edit"] is True and view["can_revise"] is False
    # Totals shown on a draft are previews from the same arithmetic the database applies on submit.
    assert (draft["preview"]["subtotal"], draft["preview"]["tax_total"], draft["preview"]["grand_total"]) == ("4995.00", "899.10", "5944.10")
    assert draft["submitted_at"] is None and draft["subtotal"] is None


def test_lines_default_to_what_the_rfq_asked(world):
    save(world.a, world, lines=[{"rfq_line_no": 1, "quantity": "5", "unit_price": "10"}])
    line = draft_of(world.a.get(url(world)).json())["lines"][0]
    assert line["description"] == "Steel rod 12mm" and line["unit_code"] == "KG"


def test_saving_again_needs_the_current_edit_version(world):
    first = save(world.a, world).json()
    current = draft_of(first)["edit_version"]
    ok = save(world.a, world, edit_version=current, delivery_days=21)
    assert ok.status_code == 200 and draft_of(ok.json())["edit_version"] == current + 1
    assert save(world.a, world, edit_version=current, delivery_days=30).status_code == 409  # the other tab
    assert save(world.a, world).status_code == 409  # no version at all, though a draft exists
    assert draft_of(world.a.get(url(world)).json())["delivery_days"] == 21


@pytest.mark.parametrize(
    "bad",
    [
        {"lines": [{**PRICED, "rfq_line_no": 77}]},
        {"lines": [PRICED, PRICED]},
        {"lines": [{**PRICED, "unit_price": "-1"}]},
        {"lines": [{**PRICED, "quantity": "0"}]},
        {"lines": [{**PRICED, "discount_pct": "101"}]},
        {"lines": [{**PRICED, "tax_rate": "-5"}]},
        {"freight": "-1"},
        {"delivery_days": -3},
    ],
)
def test_invalid_entries_are_refused_before_they_are_stored(world, bad):
    assert save(world.a, world, **bad).status_code == 422
    assert world.a.get(url(world)).json()["versions"] == []


def test_submitting_freezes_the_version_and_stamps_it(world):
    save(world.a, world)
    done = world.a.post(url(world, "/submit"))
    assert done.status_code == 200, done.text
    [version] = done.json()["versions"]
    assert version["status"] == "submitted" and version["submitted_at"] and version["grand_total"] == "5944.10"
    view = world.a.get(url(world)).json()
    assert view["can_revise"] is True
    again = save(world.a, world, delivery_days=3)  # silently editing a submitted quote is not possible
    assert again.status_code == 409
    assert world.a.get(url(world)).json()["versions"][0]["delivery_days"] == 14
    # The buyer's invitation shows the supplier responded.
    world.team["as"]("buyer")
    invitations = {i["supplier_name"]: i["status"] for i in world.client.get(f"/api/v1/rfqs/{world.rfq}").json()["invitations"]}
    assert invitations["Supplier 0"] == "responded" and invitations["Supplier 1"] in ("invited", "viewed")


def test_submitting_twice_gives_one_version_and_a_clear_answer(world):
    save(world.a, world)
    assert world.a.post(url(world, "/submit")).status_code == 200
    second = world.a.post(url(world, "/submit"))
    assert second.status_code == 409 and "nothing to submit" in second.json()["detail"].lower()
    assert len(world.a.get(url(world)).json()["versions"]) == 1


@pytest.mark.parametrize(
    "over,message",
    [
        ({"delivery_days": None}, "delivery"),
        ({"valid_until": "2020-01-01"}, "valid"),
        ({"valid_until": None}, "valid"),
        ({"lines": []}, "price"),
        ({"lines": [{"rfq_line_no": 1, "quantity": "5"}]}, "price"),
        ({"lines": [{"rfq_line_no": 1, "no_bid": True}]}, "price"),
    ],
)
def test_an_unfinished_quote_is_refused_with_words(world, over, message):
    save(world.a, world, **over)
    refused = world.a.post(url(world, "/submit"))
    assert refused.status_code == 422 and message in refused.json()["detail"].lower()
    assert "quote_" not in refused.json()["detail"]  # never the database's code
    assert world.a.get(url(world)).json()["versions"][0]["status"] == "draft"


def test_submitting_with_nothing_saved_says_so(world):
    assert world.a.post(url(world, "/submit")).status_code == 409


def passed_deadline(world):
    tenant_sql(world.tenant, "update rfqs set deadline = now() - interval '1 minute' where id = :r", r=world.rfq)


def test_after_the_deadline_nothing_can_be_saved_or_submitted_or_attached(world):
    save(world.a, world)
    passed_deadline(world)
    assert world.a.get(url(world)).json()["can_edit"] is False
    assert save(world.a, world).status_code == 409
    assert world.a.post(url(world, "/submit")).status_code == 409
    up = world.a.post(url(world, "/attachments"), files=[("files", ("q.pdf", samples.pdf(), "application/pdf"))])
    assert up.status_code == 409


def test_a_buyers_revision_grant_lets_only_that_supplier_back_in(world):
    save(world.a, world)
    world.a.post(url(world, "/submit"))
    passed_deadline(world)
    tenant_sql(world.tenant, "update rfq_supplier_invitations set revision_until = now() + interval '2 hours' where status = 'responded'")
    view = world.a.get(url(world)).json()
    assert view["can_edit"] is True and view["can_revise"] is True
    assert world.a.get("/api/v1/portal/rfqs").json()[0]["accepting"] is True
    assert world.b.get(url(world)).json()["can_edit"] is False
    assert save(world.b, world).status_code == 409


def test_a_revision_is_a_new_version_and_the_first_stays_as_submitted(world):
    save(world.a, world, lines=[PRICED, {**PRICED, "rfq_line_no": 2, "unit_price": "10"}])
    world.a.post(url(world, "/submit"))
    first = world.a.get(url(world)).json()["versions"][0]
    revised = world.a.post(url(world, "/revise"))
    assert revised.status_code == 200, revised.text
    versions = revised.json()["versions"]
    assert [(v["version_no"], v["status"]) for v in versions] == [(1, "submitted"), (2, "draft")]
    assert [l["rfq_line_no"] for l in versions[1]["lines"]] == [1, 2]
    assert versions[0] == first  # byte for byte
    assert world.a.post(url(world, "/revise")).status_code == 409  # one open draft at a time
    changed = save(world.a, world, edit_version=versions[1]["edit_version"], delivery_days=7, lines=[PRICED])
    assert changed.status_code == 200
    assert world.a.post(url(world, "/submit")).status_code == 200
    final = world.a.get(url(world)).json()["versions"]
    assert [(v["version_no"], v["status"], v["delivery_days"]) for v in final] == [(1, "submitted", 14), (2, "submitted", 7)]
    assert final[0]["submitted_at"] < final[1]["submitted_at"]


def test_revising_needs_a_submitted_version_and_an_open_rfq(world):
    assert world.a.post(url(world, "/revise")).status_code == 409  # nothing submitted yet
    save(world.a, world)
    world.a.post(url(world, "/submit"))
    passed_deadline(world)
    assert world.a.post(url(world, "/revise")).status_code == 409  # no grant


def test_declining_ends_quoting_for_that_supplier_only(world):
    assert world.a.post(f"/api/v1/portal/rfqs/{world.rfq}/decline").status_code == 204
    assert save(world.a, world).status_code == 409
    assert world.a.get(url(world)).json()["can_edit"] is False
    assert save(world.b, world).status_code == 200
    world.team["as"]("buyer")
    statuses = {i["supplier_name"]: i["status"] for i in world.client.get(f"/api/v1/rfqs/{world.rfq}").json()["invitations"]}
    assert statuses["Supplier 0"] == "declined"


def test_a_supplier_that_responded_cannot_decline(world):
    save(world.a, world)
    world.a.post(url(world, "/submit"))
    assert world.a.post(f"/api/v1/portal/rfqs/{world.rfq}/decline").status_code == 409


def test_one_supplier_never_sees_anothers_quote(world):
    save(world.a, world, notes="Our secret price")
    world.a.post(url(world, "/submit"))
    theirs = world.b.get(url(world)).json()
    assert theirs["versions"] == [] and "secret" not in str(theirs)
    assert save(world.b, world, notes="B's own").status_code == 200
    assert "secret" not in str(world.b.get(url(world)).json())
    assert "B's own" not in str(world.a.get(url(world)).json())


def test_an_rfq_in_another_organization_or_not_addressed_to_you_does_not_exist(world, two_tenants):
    (ta, ua) = two_tenants["a"]
    foreign = seed_rfq(ta, ua, [])
    assert world.a.get(f"/api/v1/portal/rfqs/{foreign}/quote").status_code == 404
    assert world.a.put(f"/api/v1/portal/rfqs/{foreign}/quote", json=body()).status_code == 404
    assert world.a.post(f"/api/v1/portal/rfqs/{foreign}/quote/submit").status_code == 404
    assert world.a.get("/api/v1/portal/rfqs/00000000-0000-0000-0000-000000000000/quote").status_code == 404


def test_the_two_kinds_of_sign_in_do_not_reach_each_others_quote_routes(world):
    assert world.client.get(url(world)).status_code == 401  # buyer's cookie on the portal
    assert world.a.get("/api/v1/rfqs").status_code == 401  # supplier's cookie on the buyer side


def attach(browser, world, *files):
    return browser.post(url(world, "/attachments"), files=[("files", (n, d, "application/octet-stream")) for n, d in files])


def test_attachments_need_a_saved_draft_and_are_kept_privately(world, storage_spy):
    assert attach(world.a, world, ("q.pdf", samples.pdf())).status_code == 409  # nothing saved yet
    save(world.a, world)
    ok = attach(world.a, world, ("q.pdf", samples.pdf()), ("bad.exe", b"MZ nope"))
    assert ok.status_code == 201 and [a["filename"] for a in ok.json()["attachments"]] == ["q.pdf"] and ok.json()["rejected"]
    [one] = draft_of(world.a.get(url(world)).json())["attachments"]
    link = world.a.get(url(world, f"/attachments/{one['id']}/file"))
    assert link.status_code == 200 and link.json()["url"].startswith("http")
    # The other supplier cannot open it, even knowing its id.
    assert world.b.get(url(world, f"/attachments/{one['id']}/file")).status_code == 404
    assert world.b.delete(url(world, f"/attachments/{one['id']}")).status_code == 404
    assert world.client.get(url(world, f"/attachments/{one['id']}/file")).status_code == 401


def test_a_large_quote_file_is_accepted_but_ten_is_the_limit(world):
    save(world.a, world)
    big = samples.pdf() + b"0" * (3 * 1024 * 1024)
    assert attach(world.a, world, ("big.pdf", big)).status_code == 201
    for n in range(9):
        assert attach(world.a, world, (f"f{n}.pdf", samples.pdf())).status_code == 201
    assert attach(world.a, world, ("extra.pdf", samples.pdf())).status_code == 422


def test_removing_an_attachment_deletes_the_stored_file(world, storage_spy):
    save(world.a, world)
    attach(world.a, world, ("q.pdf", samples.pdf()))
    [one] = draft_of(world.a.get(url(world)).json())["attachments"]
    assert world.a.delete(url(world, f"/attachments/{one['id']}")).status_code == 204
    assert storage_spy["delete"] == storage_spy["put"] and len(storage_spy["put"]) == 1
    assert draft_of(world.a.get(url(world)).json())["attachments"] == []


def test_a_submitted_version_takes_no_more_files_and_keeps_the_ones_it_has(world, storage_spy):
    save(world.a, world)
    attach(world.a, world, ("q.pdf", samples.pdf()))
    world.a.post(url(world, "/submit"))
    assert attach(world.a, world, ("late.pdf", samples.pdf())).status_code == 409
    [one] = world.a.get(url(world)).json()["versions"][0]["attachments"]
    assert world.a.delete(url(world, f"/attachments/{one['id']}")).status_code == 409
    assert storage_spy["delete"] == []


def test_a_failed_database_write_leaves_no_stored_quote_file(world, storage_spy, failing_commit):
    save(world.a, world)
    failing_commit()
    with pytest.raises(RuntimeError):
        attach(world.a, world, ("q.pdf", samples.pdf()))
    assert storage_spy["delete"] == storage_spy["put"] and len(storage_spy["put"]) == 1


def test_quote_values_never_reach_the_logs(world, caplog):
    caplog.set_level(logging.DEBUG)
    save(world.a, world, notes="MARKER-9137", payment_terms="MARKER-4412")
    world.a.post(url(world, "/submit"))
    assert "MARKER" not in caplog.text and "55.50" not in caplog.text


@pytest.mark.parametrize("freight,lines,subtotal,tax_total,grand_total", QUOTE_CASES)
def test_the_python_arithmetic_agrees_with_the_databases(freight, lines, subtotal, tax_total, grand_total):
    rows = [
        SimpleNamespace(quantity=Decimal(q) if q else None, unit_price=Decimal(p) if p else None, discount_pct=Decimal(d), tax_rate=Decimal(t), no_bid=nb)
        for q, p, d, t, nb in lines
    ]
    result = quote_math.totals(rows, Decimal(freight))
    assert (result.subtotal, result.tax_total, result.grand_total) == (Decimal(subtotal), Decimal(tax_total), Decimal(grand_total))


@pytest.mark.parametrize("freight,lines,subtotal,tax_total,grand_total", QUOTE_CASES[:2])
def test_the_totals_the_api_freezes_equal_the_python_ones(world, freight, lines, subtotal, tax_total, grand_total):
    payload = [
        {"rfq_line_no": n, "quantity": q, "unit_price": p, "discount_pct": d, "tax_rate": t, "no_bid": nb}
        for n, (q, p, d, t, nb) in enumerate(lines, start=1)
    ]
    save(world.a, world, freight=freight, lines=payload)
    preview = draft_of(world.a.get(url(world)).json())["preview"]
    done = world.a.post(url(world, "/submit")).json()["versions"][0]
    assert (preview["subtotal"], preview["tax_total"], preview["grand_total"]) == (subtotal, tax_total, grand_total)
    assert (done["subtotal"], done["tax_total"], done["grand_total"]) == (subtotal, tax_total, grand_total)
