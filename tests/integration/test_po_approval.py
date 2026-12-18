"""An order that only repeats its award goes through; anything else needs a second person."""
from datetime import date

import pytest

from helpers import tenant_sql
from test_awards import set_roles
from test_purchase_orders import awarded, create, current, draft_of, set_address


def made(world):
    _, _, award = awarded(world, split=False)
    [order] = create(world, award).json()
    return order


def change(world, order, edit, who="buyer"):
    world.team["as"](who)
    body = draft_of(world.client.get(f"/api/v1/purchase-orders/{order['id']}").json())
    edit(body)
    answer = world.client.put(f"/api/v1/purchase-orders/{order['id']}/draft", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def submit_order(world, order, who="buyer"):
    world.team["as"](who)
    return world.client.post(f"/api/v1/purchase-orders/{order['id']}/submit")


def order_tasks(world, who="owner"):
    world.team["as"](who)
    return [i for i in world.client.get("/api/v1/approvals/inbox").json() if i["object_type"] == "purchase_order"]


def decide(world, task_id, action="approve", who="owner", reason=None):
    world.team["as"](who)
    return world.client.post(f"/api/v1/approvals/tasks/{task_id}/{action}", json={"reason": reason})


def state(world, order, who="buyer"):
    world.team["as"](who)
    view = world.client.get(f"/api/v1/purchase-orders/{order['id']}").json()
    return view["status"], current(view)["status"]


def dearer(body):
    body["lines"][0]["unit_price"] = "56"


def test_an_order_that_matches_its_award_is_approved_on_submit(world):
    order = made(world)
    assert order["differences"] == []
    done = submit_order(world, order)
    assert done.status_code == 200, done.text
    assert (done.json()["status"], current(done.json())["status"]) == ("approved", "approved")
    assert order_tasks(world) == []
    assert tenant_sql(world.tenant, "select count(*) from audit_logs where action = 'order.approved'")[0][0] == 1
    assert submit_order(world, order).status_code == 409


@pytest.mark.parametrize("edit, words", [
    (lambda b: b["lines"][0].update(quantity="99"), "Line 1: quantity"),
    (dearer, "Line 1: unit price"),
    (lambda b: b["lines"][0].update(discount_pct="0"), "Line 1: discount"),
    (lambda b: b["lines"][0].update(tax_rate="5"), "Line 1: tax"),
    (lambda b: b.update(lines=b["lines"][:1]), "was left out"),
    (lambda b: b.update(freight="600"), "Freight"),
    (lambda b: b.update(payment_terms="Advance"), "Payment terms"),
    (lambda b: b.update(delivery_terms="Free on truck"), "Delivery terms"),
])
def test_any_change_needs_a_second_person(world, edit, words):
    order = made(world)
    changed = change(world, order, edit)
    assert any(words in line for line in changed["differences"]), changed["differences"]
    assert submit_order(world, order).json()["status"] == "approval_pending"
    [task] = order_tasks(world)
    assert task["order_id"] == order["id"] and task["number"] == order["number"]
    assert any(words in line for line in task["differences"])


def test_an_expired_quote_needs_a_second_person(world, monkeypatch):
    from app.services import comparison

    order = made(world)
    later = date(2100, 1, 1)  # the fixture quotes are valid to 2099
    monkeypatch.setattr(comparison, "today", lambda: later)
    assert submit_order(world, order).json()["status"] == "approval_pending"
    assert "valid until" in order_tasks(world)[0]["differences"][0]


def test_the_policy_can_ask_for_approval_of_every_order(world):
    order = made(world)
    world.team["as"]("owner")
    assert world.client.get("/api/v1/settings/order-policy").json() == {"approve_every_order": False}
    assert world.client.put("/api/v1/settings/order-policy", json={"approve_every_order": True}).status_code == 200
    world.team["as"]("buyer")
    assert world.client.put("/api/v1/settings/order-policy", json={"approve_every_order": False}).status_code == 403
    assert submit_order(world, order).json()["status"] == "approval_pending"


def test_the_submitter_cannot_approve_and_someone_else_must_be_able_to(world):
    order = made(world)
    change(world, order, dearer)
    set_roles(world, "owner", "requester")
    refused = submit_order(world, order)
    assert refused.status_code == 409 and "Nobody else can approve" in refused.json()["detail"]
    assert state(world, order) == ("draft", "draft")
    set_roles(world, "owner", "owner")
    assert submit_order(world, order).status_code == 200
    assert order_tasks(world, "buyer") == []
    [task] = order_tasks(world)
    assert decide(world, task["task_id"], who="buyer").status_code == 403


@pytest.mark.parametrize("action, expected", [("approve", ("approved", "approved")), ("return", ("draft", "draft")), ("reject", ("draft", "draft"))])
def test_the_decision_moves_the_version(world, action, expected):
    order = made(world)
    change(world, order, dearer)
    submit_order(world, order)
    [task] = order_tasks(world)
    if action != "approve":
        assert decide(world, task["task_id"], action).status_code == 422  # a reason is needed
    assert decide(world, task["task_id"], action, reason="Because.").status_code == 200
    assert state(world, order) == expected
    assert decide(world, task["task_id"], action, reason="Again.").status_code == 409


def test_an_order_without_a_delivery_address_cannot_be_submitted(world):
    order = made(world)
    change(world, order, lambda b: b.update(delivery_address=""))
    refused = submit_order(world, order)
    assert refused.status_code == 422 and "Settings" in refused.json()["detail"]


def test_an_order_from_a_higher_level_award_keeps_that_level(world):
    def threshold(value):
        world.team["as"]("owner")
        rule = {"high_value_threshold": value, "high_value_category_ids": [], "notify_unsuccessful": True}
        assert world.client.put("/api/v1/settings/award-policy", json=rule).status_code == 200

    threshold("0")  # the award needs the higher level
    order = made(world)
    threshold("500000")  # later the order is under the limit, as with a listed item category
    change(world, order, dearer)
    set_roles(world, "head", "purchase_manager")
    assert submit_order(world, order).status_code == 200
    assert order_tasks(world, "head") == []
    assert len(order_tasks(world, "owner")) == 1
