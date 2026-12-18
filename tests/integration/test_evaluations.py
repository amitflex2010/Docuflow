"""Judging the quotes of a closed RFQ: the versions judged are pinned, and suppliers can no longer change anything."""
import threading
import time

from sqlalchemy import text

import samples
from helpers import save, tenant_sql, url
from test_quote_review import as_auditor, close, submit


def evaluation(world, tail=""):
    return f"/api/v1/rfqs/{world.rfq}/evaluation{tail}"


def start(world):
    world.team["as"]("buyer")
    return world.client.post(evaluation(world))


def invitation(world, name="Supplier 0"):
    world.team["as"]("buyer")
    rfq = world.client.get(f"/api/v1/rfqs/{world.rfq}").json()
    return next(i for i in rfq["invitations"] if i["supplier_name"] == name)


def grant(world, name="Supplier 0"):
    return world.client.post(f"/api/v1/rfqs/{world.rfq}/invitations/{invitation(world, name)['id']}/allow-revision", json={"days": 2, "reason": "x"})


def pinned(world):
    [row] = tenant_sql(world.tenant, "select versions from quote_evaluations where rfq_id = :r and active", r=world.rfq)
    return row[0]


def test_evaluation_needs_a_closed_rfq_with_a_submitted_quote(world):
    assert start(world).status_code == 409  # still open
    close(world)
    refused = start(world)
    assert refused.status_code == 422 and "submitted" in refused.json()["detail"]


def test_starting_pins_the_latest_submitted_versions_and_ends_grants(world):
    submit(world.a, world)
    save(world.b, world)  # a draft only
    close(world)
    assert grant(world).status_code == 200
    started = start(world)
    assert started.status_code == 200 and started.json()["status"] == "evaluation"
    assert all(i["revision_until"] is None for i in started.json()["invitations"])
    [version] = tenant_sql(world.tenant, "select v.id from supplier_quote_versions v where v.status = 'submitted'")
    assert list(pinned(world).values()) == [str(version[0])]
    kinds = [e["kind"] for e in world.client.get(f"/api/v1/rfqs/{world.rfq}/events").json()]
    assert "evaluation_started" in kinds
    assert start(world).status_code == 409


def test_suppliers_cannot_write_once_evaluation_has_started(world):
    submit(world.a, world)
    close(world)
    grant(world)
    start(world)
    assert world.a.post(url(world, "/revise")).status_code == 409
    assert save(world.a, world).status_code == 409
    assert world.a.post(url(world, "/attachments"), files=[("files", ("q.pdf", samples.pdf(), "application/pdf"))]).status_code == 409
    seen = world.a.get(f"/api/v1/portal/rfqs/{world.rfq}")
    assert seen.status_code == 200 and seen.json()["status"] == "closed" and seen.json()["accepting"] is False
    assert len(world.a.get(url(world)).json()["versions"]) == 1  # its own quote stays readable
    world.team["as"]("buyer")
    assert grant(world).status_code == 409


def test_a_submit_that_races_the_start_of_evaluation_is_refused(world):
    from app.core.db import SessionLocal, set_context

    submit(world.a, world)
    close(world)
    assert grant(world).status_code == 200
    assert world.a.post(url(world, "/revise")).status_code == 200
    answered = []
    with SessionLocal() as db:
        set_context(db, tenant_id=world.tenant)
        db.execute(text("select 1 from rfqs where id = :r for update"), {"r": world.rfq})
        db.execute(text("update rfqs set status = 'evaluation' where id = :r"), {"r": world.rfq})
        thread = threading.Thread(target=lambda: answered.append(world.a.post(url(world, "/submit")).status_code))
        thread.start()
        time.sleep(1)  # the submit is now past its own check and waiting
        db.commit()
    thread.join(15)
    assert answered == [409]
    statuses = [r[0] for r in tenant_sql(world.tenant, "select status from supplier_quote_versions order by version_no")]
    assert statuses == ["submitted", "draft"]


def test_reopening_returns_the_rfq_to_closed_with_a_reason(world):
    submit(world.a, world)
    close(world)
    start(world)
    assert world.client.post(evaluation(world, "/reopen"), json={"reason": " "}).status_code == 422
    back = world.client.post(evaluation(world, "/reopen"), json={"reason": "Ask for a revision"})
    assert back.status_code == 200 and back.json()["status"] == "closed"
    assert tenant_sql(world.tenant, "select count(*) from quote_evaluations where active")[0][0] == 0
    assert world.client.post(evaluation(world, "/reopen"), json={"reason": "again"}).status_code == 409
    assert start(world).status_code == 200  # a fresh evaluation


def test_the_buyer_still_sees_the_quotes_and_an_auditor_cannot_start(world, register, login, add_member):
    submit(world.a, world)
    close(world)
    as_auditor(world, register, login, add_member)
    assert world.client.post(evaluation(world)).status_code == 403
    start(world)
    for status in ("evaluation", "awarded"):
        tenant_sql(world.tenant, "update rfqs set status = :s where id = :r", s=status, r=world.rfq)
        view = world.client.get(f"/api/v1/rfqs/{world.rfq}/quotes").json()
        assert view["sealed"] is False and len(view["quotes"]) == 1
        assert world.client.get(f"/api/v1/rfqs/{world.rfq}/quotes/{view['quotes'][0]['quote_id']}/versions/1").status_code == 200
        assert world.a.get(f"/api/v1/portal/rfqs/{world.rfq}").json()["status"] == "closed"


def test_another_organization_cannot_evaluate_it(world, register, login):
    submit(world.a, world)
    close(world)
    register("rival@x.com", "Rival Co")
    login("rival@x.com")
    assert world.client.post(evaluation(world)).status_code == 404
