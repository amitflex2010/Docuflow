"""The supplier accepts, rejects or asks for a change, once, and only for the version that stands."""
import threading
import time
import uuid

from sqlalchemy import text

from helpers import tenant_sql
from test_po_send import approved, send
from test_purchase_orders import order


def sent(world):
    first, second, _, _ = approved(world)
    assert send(world, first).status_code == 200
    world.mailbox.clear()
    return first, second


def answer(browser, found, decision="accepted", note=None, version=1):
    return browser.post(f"/api/v1/portal/orders/{found['id']}/acknowledge", json={"version_no": version, "decision": decision, "note": note})


def seen(world, found):
    world.team["as"]("buyer")
    return order(world, found["id"]).json()


def receivable(world, found):
    from app.core.db import SessionLocal, set_context
    from app.models.tables import PurchaseOrder
    from app.services import purchase_orders

    with SessionLocal() as db:
        set_context(db, tenant_id=world.tenant)
        return purchase_orders.receivable(db.get(PurchaseOrder, uuid.UUID(found["id"])))


def test_accepting_acknowledges_the_order_and_tells_the_buyer(world):
    first, _ = sent(world)
    assert not receivable(world, first)
    done = answer(world.a, first)
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["acknowledged_version"]) == ("acknowledged", 1)
    view = seen(world, first)
    assert (view["status"], view["acknowledged_version"]) == ("acknowledged", 1)
    [response] = view["responses"]
    assert (response["decision"], response["version_no"], response["answered_by"]) == ("accepted", 1, "Ravi")
    assert receivable(world, first)
    [(to, subject, _)] = world.mailbox
    assert to == "buyer@x.com" and first["number"] in subject and "accepted" in subject


def test_rejecting_or_asking_for_a_change_needs_a_note(world):
    first, second = sent(world)
    assert send(world, second).status_code == 200
    for decision in ("rejected", "change_requested"):
        refused = answer(world.a, first, decision, "  ")
        assert refused.status_code == 422 and "why" in refused.json()["detail"].lower()
    assert answer(world.a, first, "rejected", "We cannot make this size.").json()["status"] == "rejected_by_supplier"
    assert answer(world.b, second, "change_requested", "Two weeks later, please.").json()["status"] == "change_requested"
    assert seen(world, second)["responses"][0]["note"] == "Two weeks later, please."
    assert not receivable(world, first)


def test_an_order_is_answered_once_and_only_in_the_version_that_stands(world):
    first, second = sent(world)
    assert answer(world.a, first, version=2).status_code == 409  # not a version that was sent
    assert answer(world.a, first).status_code == 200
    again = answer(world.a, first, "rejected", "Changed our mind.")
    assert again.status_code == 409 and "already" in again.json()["detail"]
    assert answer(world.a, second).status_code == 404  # not sent, and not theirs
    assert answer(world.b, first).status_code == 404
    assert tenant_sql(world.tenant, "select count(*) from po_acknowledgements")[0][0] == 1


def test_an_accept_that_meets_a_cancel_is_refused(world):
    from app.core.db import SessionLocal, set_context

    first, _ = sent(world)
    answered = []
    with SessionLocal() as db:
        set_context(db, tenant_id=world.tenant)
        db.execute(text("select 1 from purchase_orders where id = :i for update"), {"i": first["id"]})
        db.execute(text("update purchase_orders set status = 'cancelled' where id = :i"), {"i": first["id"]})
        thread = threading.Thread(target=lambda: answered.append(answer(world.a, first)))
        thread.start()
        time.sleep(1)
        assert answered == []  # it waits for the buyer's change
        db.commit()
    thread.join(15)
    assert answered[0].status_code == 409 and "cancelled" in answered[0].json()["detail"]
    assert seen(world, first)["status"] == "cancelled" and seen(world, first)["responses"] == []


def test_answers_stay_inside_their_organization(world, register, login):
    first, _ = sent(world)
    answer(world.a, first)
    rival = register("rival@x.com", "Rival Co")
    assert tenant_sql(rival["tenant_id"], "select count(*) from po_acknowledgements")[0][0] == 0
