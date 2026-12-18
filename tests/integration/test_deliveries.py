"""What is expected and when: the buyer's schedule and the supplier's dispatch notices."""
from test_po_response import answer, sent
from test_po_send import approved
from test_purchase_orders import order

SCHEDULE = "/api/v1/purchase-orders/{}/schedule"


def accepted(world):
    """A's order (100 of line 1) accepted, B's order sent and not yet answered."""
    first, second = sent(world)
    assert answer(world.a, first).status_code == 200
    world.team["as"]("buyer")
    return order(world, first["id"]).json(), second


def line_of(view):
    version = next(v for v in view["versions"] if v["version_no"] == view["sent_version"])
    return version["lines"][0]


def test_a_schedule_splits_a_line_over_dates(world):
    view, _ = accepted(world)
    line = line_of(view)
    total = float(line["quantity"])
    rows = [{"rfq_line_no": line["rfq_line_no"], "due_date": "2027-01-10", "quantity": str(total - 40)},
            {"rfq_line_no": line["rfq_line_no"], "due_date": "2027-01-20", "quantity": "40"}]
    saved = world.client.put(SCHEDULE.format(view["id"]), json={"rows": rows})
    assert saved.status_code == 200, saved.text
    read = world.client.get(SCHEDULE.format(view["id"])).json()
    assert [(r["due_date"], float(r["quantity"])) for r in read] == [("2027-01-10", total - 40), ("2027-01-20", 40.0)]


def test_a_schedule_cannot_exceed_the_ordered_quantity(world):
    view, _ = accepted(world)
    line = line_of(view)
    row = {"rfq_line_no": line["rfq_line_no"], "due_date": "2027-01-10", "quantity": str(line["quantity"])}
    over = [row, {**row, "due_date": "2027-01-11", "quantity": "1"}]
    assert world.client.put(SCHEDULE.format(view["id"]), json={"rows": over}).status_code == 422
    assert world.client.put(SCHEDULE.format(view["id"]), json={"rows": [{**row, "rfq_line_no": 99}]}).status_code == 422
    assert world.client.put(SCHEDULE.format(view["id"]), json={"rows": [row, row]}).status_code == 422


def test_a_schedule_is_only_for_a_sent_order(world):
    first, _, _, _ = approved(world)
    world.team["as"]("buyer")
    row = {"rfq_line_no": 1, "due_date": "2027-01-10", "quantity": "1"}
    assert world.client.put(SCHEDULE.format(first["id"]), json={"rows": [row]}).status_code == 409


def test_schedules_stay_inside_their_organization(world, register, login):
    view, _ = accepted(world)
    register("other@elsewhere.com", organization="Elsewhere")
    login("other@elsewhere.com")
    assert world.client.get(SCHEDULE.format(view["id"])).status_code == 404
    assert world.client.put(SCHEDULE.format(view["id"]), json={"rows": []}).status_code == 404


def test_warehouse_no_longer_reads_priced_orders(world):
    from test_awards import set_roles

    view, _ = accepted(world)
    set_roles(world, "other", "warehouse_executive")
    world.team["as"]("other")
    assert world.client.get("/api/v1/purchase-orders").status_code == 403
    assert world.client.get(f"/api/v1/purchase-orders/{view['id']}").status_code == 403
