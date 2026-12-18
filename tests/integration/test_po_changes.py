"""Revising, cancelling and closing an order without losing what was sent before."""
from test_awards import set_roles
from test_po_approval import change, dearer, decide, order_tasks, submit_order
from test_po_response import answer, receivable, seen, sent
from test_po_send import approved, order_mail, send
from test_purchase_orders import create, current


def act(world, found, what, reason="Because.", who="buyer"):
    world.team["as"](who)
    url = f"/api/v1/purchase-orders/{found['id']}/{what}"
    return world.client.post(url, json={"reason": reason})


def discard(world, found, who="buyer"):
    world.team["as"](who)
    return world.client.delete(f"/api/v1/purchase-orders/{found['id']}/revisions")


def portal_view(world, found):
    return world.a.get(f"/api/v1/portal/orders/{found['id']}").json()


def test_a_revision_keeps_what_was_sent_until_the_new_one_goes_out(world):
    first, _ = sent(world)
    answer(world.a, first)
    revised = act(world, first, "revisions", "More rods needed")
    assert revised.status_code == 200, revised.text
    view = revised.json()
    assert (view["status"], view["current_version"], view["sent_version"]) == ("revision_pending", 2, 1)
    assert current(view)["status"] == "draft" and current(view)["change_reason"] == "More rods needed"
    assert not receivable(world, first)
    change(world, first, lambda b: b["lines"][0].update(quantity="120"))
    assert submit_order(world, first).json()["status"] == "approval_pending"
    seen_now = portal_view(world, first)
    assert seen_now["status"] == "revision_pending" and [v["version_no"] for v in seen_now["versions"]] == [1]
    refused = answer(world.a, first)
    assert refused.status_code == 409 and "revising" in refused.json()["detail"]
    [task] = order_tasks(world)
    assert decide(world, task["task_id"]).status_code == 200
    done = send(world, first)
    assert done.status_code == 200, done.text
    view = done.json()
    assert (view["status"], view["sent_version"], view["acknowledged_version"]) == ("sent", 2, None)
    by_number = {v["version_no"]: v for v in view["versions"]}
    assert by_number[1]["status"] == "superseded" and by_number[1]["total"] == "6394.10"
    assert [a["status"] for a in by_number[2]["approvals"]] == ["approved"]
    assert [v["status"] for v in portal_view(world, first)["versions"]] == ["sent", "superseded"]
    assert answer(world.a, first, version=1).status_code == 409
    assert answer(world.a, first, version=2).status_code == 200


def test_a_returned_approval_and_its_reason_stay_readable(world):
    first, _ = sent(world)
    act(world, first, "revisions")
    change(world, first, dearer)
    submit_order(world, first)
    [task] = order_tasks(world)
    decide(world, task["task_id"], "return", reason="Too dear.")
    view = seen(world, first)
    assert view["status"] == "revision_pending"
    [approval] = current(view)["approvals"]
    assert (approval["status"], approval["reason"]) == ("returned", "Too dear.")


def test_discarding_a_revision_restores_what_stood(world):
    first, second = sent(world)
    assert send(world, second).status_code == 200
    answer(world.a, first)
    for found, stood in ((first, "acknowledged"), (second, "sent")):
        act(world, found, "revisions")
        back = discard(world, found)
        assert back.status_code == 200, back.text
        assert (back.json()["status"], back.json()["current_version"]) == (stood, 1)
    assert discard(world, first).status_code == 409
    again = act(world, first, "revisions").json()
    assert again["current_version"] == 3  # a number is never reused
    assert [v["status"] for v in again["versions"]] == ["draft", "discarded", "sent"]


def test_only_a_sent_order_can_be_revised_and_reasons_are_required(world):
    first, _, _, _ = approved(world)
    assert act(world, first, "revisions").status_code == 409
    send(world, first)
    for what in ("revisions", "cancel", "close"):
        assert act(world, first, what, "   ").status_code == 422
    assert act(world, first, "close").status_code == 409  # not acknowledged


def test_cancelling_tells_the_supplier_and_ends_the_order(world):
    first, _ = sent(world)
    done = act(world, first, "cancel", "Plant shut down")
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["closed_reason"]) == ("cancelled", "Plant shut down")
    [(to, subject, body)] = order_mail(world)
    assert to == "s0@x.example" and "cancelled" in subject and "Plant" not in body
    assert portal_view(world, first)["status"] == "cancelled"
    assert answer(world.a, first).status_code == 409
    for what in ("revisions", "cancel", "close"):
        assert act(world, first, what).status_code == 409
    assert submit_order(world, first).status_code == 409 and send(world, first).status_code == 409


def test_cancelling_takes_it_out_of_the_approvers_inbox_and_allows_a_new_order(world):
    first, second, _, _ = approved(world)
    send(world, first)
    act(world, first, "revisions")
    change(world, first, dearer)
    submit_order(world, first)
    [task] = order_tasks(world)
    world.mailbox.clear()
    assert act(world, first, "cancel", who="buyer").status_code == 200
    assert order_tasks(world) == []
    assert decide(world, task["task_id"]).status_code == 409
    assert act(world, second, "cancel").status_code == 200  # approved but never sent: nobody to tell
    assert len(order_mail(world)) == 1
    again = create(world, {"id": first["award_id"]}).json()
    assert sorted(o["status"] for o in again) == ["draft", "draft"]
    assert {o["id"] for o in again}.isdisjoint({first["id"], second["id"]})


def test_a_sent_order_needs_an_approver_to_cancel_or_close(world):
    first, second, _, _ = approved(world)
    send(world, first)
    answer(world.a, first)
    set_roles(world, "other", "warehouse_executive")
    for what in ("revisions", "cancel", "close"):
        assert act(world, first, what, who="other").status_code == 403
    set_roles(world, "buyer", "warehouse_executive")
    assert act(world, second, "cancel").status_code == 403
    set_roles(world, "buyer", "purchase_manager")
    set_roles(world, "other", "finance_approver")
    closed = act(world, first, "close", "All received", who="other")
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert act(world, second, "cancel", who="other").status_code == 403  # never sent: needs manage
