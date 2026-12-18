"""Purchase orders made from an approved award: one per winning supplier, copied and never re-derived."""
import threading
from datetime import timedelta
from decimal import Decimal

from helpers import PRICED, tenant_sql
from test_awards import decide, recommend, start_and_mark, tasks
from test_comparison import SECOND
from test_quote_review import as_auditor, close, submit

ADDRESS = "Plot 4, MIDC, Pune 411019"


def set_address(world, address=ADDRESS):
    world.team["as"]("owner")
    current = world.client.get("/api/v1/settings").json()
    assert world.client.put("/api/v1/settings", json={**current, "address": address}).status_code == 200


def awarded(world, split=True):
    """A quotes 55.50 less 10% on line 1, B quotes 70; both quote line 2 at 60. Split: A takes line 1, B line 2."""
    set_address(world)
    submit(world.a, world, lines=[PRICED, SECOND], delivery_days=5, freight="500")
    submit(world.b, world, lines=[{**PRICED, "unit_price": "70"}, SECOND], delivery_days=9, freight="200")
    close(world)
    a, b = start_and_mark(world)
    picks = (a, b) if split else (a, a)
    over = {"override_reason": "B delivers line 2 nearer the date."} if split else {}
    assert recommend(world, *picks, **over).status_code == 201
    [task] = tasks(world)
    assert decide(world, task["task_id"]).status_code == 200
    world.team["as"]("buyer")
    [award] = world.client.get(f"/api/v1/rfqs/{world.rfq}/awards").json()
    return a, b, award


def create(world, award, who="buyer"):
    world.team["as"](who)
    return world.client.post(f"/api/v1/purchase-orders/from-award/{award['id']}")


def order(world, order_id):
    return world.client.get(f"/api/v1/purchase-orders/{order_id}")


def current(view):
    return next(v for v in view["versions"] if v["version_no"] == view["current_version"])


def draft_of(view, **over):
    version = current(view)
    keys = ("delivery_address", "delivery_terms", "payment_terms", "expected_delivery", "notes", "freight")
    lines = [{k: line[k] for k in ("line_no", "quantity", "unit_price", "discount_pct", "tax_rate")} for line in version["lines"]]
    return {**{k: version[k] for k in keys}, "lines": lines, "edit_version": version["edit_version"], **over}


def test_a_split_award_becomes_one_order_per_supplier_that_adds_up(world):
    a, b, award = awarded(world)
    made = create(world, award)
    assert made.status_code == 201, made.text
    first, second = sorted(made.json(), key=lambda o: o["number"])
    assert first["number"].startswith("PO-") and first["number"].endswith("-0001") and second["number"].endswith("-0002")
    assert {first["supplier_id"], second["supplier_id"]} == {a, b}
    assert sum(Decimal(current(o)["total"]) for o in (first, second)) == Decimal(award["total"])
    by_supplier = {o["supplier_id"]: current(o) for o in (first, second)}
    assert by_supplier[a]["freight"] == "500.00" and by_supplier[b]["freight"] == "200.00"
    assert by_supplier[a]["total"] == "6394.10" and by_supplier[b]["total"] == "377.00"
    for line in award["lines"]:
        [copied] = by_supplier[line["supplier_id"]]["lines"]
        assert (copied["rfq_line_no"], copied["line_no"]) == (line["line_no"], 1)
        assert Decimal(copied["quantity"]) == Decimal(line["quantity"])
        assert Decimal(copied["unit_price"]) == Decimal(line["unit_price"])
        assert Decimal(copied["amount"]) == Decimal(line["amount"])
    version = by_supplier[a]
    assert version["status"] == "draft" and version["delivery_address"] == ADDRESS
    today = tenant_sql(world.tenant, "select (now() at time zone 'Asia/Kolkata')::date")[0][0]
    assert version["expected_delivery"] == str(today + timedelta(days=5))
    assert by_supplier[b]["expected_delivery"] == str(today + timedelta(days=9))


def test_only_an_approved_award_makes_orders(world):
    set_address(world)
    submit(world.a, world, lines=[PRICED, SECOND])
    close(world)
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation").status_code == 200
    a = world.client.get(f"/api/v1/rfqs/{world.rfq}/comparison").json()["quotes"][0]["supplier_id"]
    mark = {"supplier_id": a, "key": "manual_1", "score": 80}
    assert world.client.put(f"/api/v1/rfqs/{world.rfq}/evaluation/scores", json=mark).status_code == 204
    pending = recommend(world, a, a).json()
    assert create(world, pending).status_code == 409


def test_asking_twice_or_at_once_gives_the_same_orders(world):
    _, _, award = awarded(world)
    world.team["as"]("buyer")
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(world.client.post(f"/api/v1/purchase-orders/from-award/{award['id']}"))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    ids = [sorted(o["id"] for o in answer.json()) for answer in answers]
    assert ids[0] == ids[1] and len(ids[0]) == 2
    assert sorted(o["id"] for o in create(world, award).json()) == ids[0]
    assert tenant_sql(world.tenant, "select count(*) from purchase_orders")[0][0] == 2


def test_a_draft_can_be_changed_and_is_recalculated(world):
    _, _, award = awarded(world, split=False)
    [made] = create(world, award).json()
    body = draft_of(made, notes="Deliver to gate 2")
    body["lines"][0]["quantity"] = "90"
    changed = world.client.put(f"/api/v1/purchase-orders/{made['id']}/draft", json=body)
    assert changed.status_code == 200, changed.text
    version = current(changed.json())
    # 90 x 55.50 less 10% = 4495.50, tax 809.19; line 2 is 150.00 and 27.00; freight 500
    assert version["lines"][0]["amount"] == "5304.69"
    assert (version["net_total"], version["tax_total"], version["total"]) == ("4645.50", "836.19", "5981.69")
    assert version["notes"] == "Deliver to gate 2"
    assert world.client.put(f"/api/v1/purchase-orders/{made['id']}/draft", json=body).status_code == 409  # stale


def test_a_line_can_be_left_out_but_not_invented_or_zeroed(world):
    _, _, award = awarded(world, split=False)
    [made] = create(world, award).json()
    url = f"/api/v1/purchase-orders/{made['id']}/draft"
    body = draft_of(made)
    for bad in [[], [{**body["lines"][0], "line_no": 9}], [{**body["lines"][0], "quantity": "0"}], [{**body["lines"][0], "unit_price": "0"}]]:
        assert world.client.put(url, json={**body, "lines": bad}).status_code == 422, bad
    kept = world.client.put(url, json={**body, "lines": body["lines"][:1]})
    assert kept.status_code == 200 and len(current(kept.json())["lines"]) == 1


def test_who_sees_and_who_makes_orders(world, register, login, add_member):
    _, _, award = awarded(world)
    made = create(world, award).json()[0]
    world.team["as"]("req")
    assert order(world, made["id"]).status_code == 403
    as_auditor(world, register, login, add_member)
    assert order(world, made["id"]).status_code == 200
    listed = world.client.get("/api/v1/purchase-orders").json()
    assert {o["number"] for o in listed} >= {made["number"]} and len(listed) == 2
    assert world.client.get(f"/api/v1/purchase-orders?supplier_id={made['supplier_id']}&status=draft").json()[0]["id"] == made["id"]
    assert world.client.post(f"/api/v1/purchase-orders/from-award/{award['id']}").status_code == 403
    register("rival@x.com", "Rival Co")
    login("rival@x.com")
    assert order(world, made["id"]).status_code == 404
    assert world.client.get("/api/v1/purchase-orders").json() == []
    assert world.client.post(f"/api/v1/purchase-orders/from-award/{award['id']}").status_code == 404
