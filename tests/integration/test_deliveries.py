"""What is expected and when: the buyer's schedule and the supplier's dispatch notices."""
from datetime import datetime, timedelta, timezone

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


def notify(browser, found, lines=None, **over):
    body = {"challan_number": "DC-77", "dispatched_on": "2027-01-05", "expected_on": "2027-01-08", "transporter": "VRL",
            "notes": None, "lines": lines or [{"line_no": 1, "quantity": "40"}], **over}
    return browser.post(f"/api/v1/portal/orders/{found['id']}/notices", json=body)


def test_a_supplier_sends_a_dispatch_notice_and_the_buyer_sees_it(world):
    view, _ = accepted(world)
    done = notify(world.a, view)
    assert done.status_code == 201, done.text
    [mine] = world.a.get(f"/api/v1/portal/orders/{view['id']}").json()["notices"]
    assert (mine["challan_number"], float(mine["lines"][0]["quantity"])) == ("DC-77", 40.0)
    world.team["as"]("buyer")
    [seen] = world.client.get(f"/api/v1/purchase-orders/{view['id']}/notices").json()
    assert (seen["challan_number"], seen["transporter"], seen["lines"][0]["description"]) == ("DC-77", "VRL", line_of(view)["description"])


def test_a_notice_needs_an_accepted_order(world):
    _, unanswered = accepted(world)
    from test_po_send import send
    assert send(world, unanswered).status_code == 200
    assert notify(world.b, unanswered).status_code == 409


def test_a_notice_cannot_name_another_line_or_exceed_the_order(world):
    view, _ = accepted(world)
    assert notify(world.a, view, [{"line_no": 9, "quantity": "1"}]).status_code == 422
    assert notify(world.a, view, [{"line_no": 1, "quantity": "100000"}]).status_code == 422
    assert notify(world.a, view, [{"line_no": 1, "quantity": "1"}, {"line_no": 1, "quantity": "1"}]).status_code == 422


def test_a_notice_needs_a_challan_and_a_positive_quantity(world):
    view, _ = accepted(world)
    assert notify(world.a, view, challan_number="  ").status_code == 422
    assert notify(world.a, view, [{"line_no": 1, "quantity": "0"}]).status_code == 422
    assert notify(world.a, view, expected_on="2027-01-01").status_code == 422


def test_another_supplier_cannot_notify_or_read(world):
    view, _ = accepted(world)
    assert notify(world.a, view).status_code == 201
    assert notify(world.b, view).status_code == 404
    assert world.b.get(f"/api/v1/portal/orders/{view['id']}").status_code == 404


def alerts(world, later=timedelta(0), hold_after=timedelta(days=2)):
    from app.services import po_mail

    world.mailbox.clear()
    count = po_mail.send_delivery_alerts(datetime.now(timezone.utc) + later, hold_after)
    assert count == len(world.mailbox)
    return [(to, subject, body) for to, subject, body in world.mailbox]


def due(world, view, day, quantity="5"):
    world.team["as"]("buyer")
    rows = [{"rfq_line_no": line_of(view)["rfq_line_no"], "due_date": day, "quantity": quantity}]
    assert world.client.put(SCHEDULE.format(view["id"]), json={"rows": rows}).status_code == 200


def test_an_overdue_order_is_reported_once(world):
    view, _ = accepted(world)
    due(world, view, "2020-01-01")
    [(to, subject, body)] = alerts(world)
    assert to == "buyer@x.com" and view["number"] in subject and "overdue" in subject.lower()
    assert "INR" not in body
    assert alerts(world) == []


def test_without_a_schedule_the_expected_date_counts(world):
    view, _ = accepted(world)
    assert alerts(world) == []
    assert len(alerts(world, later=timedelta(days=60))) == 1


def test_a_received_or_future_delivery_is_not_reported(world):
    from test_awards import set_roles
    from test_receipts import received

    view, _ = accepted(world)
    due(world, view, "2099-01-01")
    assert alerts(world) == []
    due(world, view, "2020-01-01", "5")
    set_roles(world, "other", "warehouse_executive")
    received(world, view, 5)
    assert alerts(world) == []


def test_goods_waiting_for_quality_are_reported_once(world):
    from test_awards import set_roles
    from test_inspections import inspect
    from test_receipts import received

    view, _ = accepted(world)
    set_roles(world, "other", "warehouse_executive")
    set_roles(world, "head", "qc_executive")
    first = received(world, view, 10)
    second = received(world, view, 10)
    inspect(world, first, 10, 10)
    assert alerts(world) == []  # posted just now
    [(to, subject, _)] = alerts(world, hold_after=timedelta(0))
    assert to == "buyer@x.com" and second["number"] in subject
    assert alerts(world, hold_after=timedelta(0)) == []
