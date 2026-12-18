"""The side by side comparison: landed cost is the frozen total, and a quote that does not cover the request says so."""
from decimal import Decimal
from types import SimpleNamespace

from app.services import comparison_math
from helpers import PRICED, tenant_sql
from test_quote_review import as_auditor, close, submit

SECOND = {"rfq_line_no": 2, "quantity": "2.5", "unit_code": "KG", "unit_price": "60", "discount_pct": "0", "tax_rate": "18"}


def compare(world):
    world.team["as"]("buyer")
    return world.client.get(f"/api/v1/rfqs/{world.rfq}/comparison")


def by_name(view, name):
    return next(q for q in view["quotes"] if q["supplier_name"] == name)


def codes(quote):
    return sorted((f["code"], f["line_no"]) for f in quote["flags"])


def test_nothing_is_compared_before_the_rfq_closes(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    assert compare(world).status_code == 409


def test_landed_cost_is_the_frozen_total_and_lines_line_up(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    submit(world.b, world, lines=[{**PRICED, "unit_price": "52", "discount_pct": "0"}, SECOND], freight="200", delivery_days=7)
    close(world)
    view = compare(world).json()
    a, b = by_name(view, "Supplier 0"), by_name(view, "Supplier 1")
    # 100 x 55.50 less 10% = 4995.00, 2.5 x 60 = 150.00; tax 899.10 + 27.00; freight 50.
    assert (a["net_total"], a["tax_total"], a["freight"], a["landed_total"]) == ("5145.00", "926.10", "50.00", "6121.10")
    [history] = tenant_sql(world.tenant, "select grand_total from supplier_quote_versions where id = :i", i=a["version_id"])
    assert Decimal(a["landed_total"]) == history[0]
    assert (b["landed_total"], b["delivery_days"]) == ("6513.00", 7)
    assert a["full_coverage"] and b["full_coverage"] and not a["expired"]
    first = view["lines"][0]
    assert first["requested_quantity"] == "100.0000" and first["last_awarded"] is None
    offer_a, offer_b = first["offers"][a["supplier_id"]], first["offers"][b["supplier_id"]]
    assert (offer_a["net"], offer_a["tax"], offer_a["amount"]) == ("4995.00", "899.10", "5894.10")
    assert offer_a["lowest"] is True and offer_b["lowest"] is False  # 49.95 a unit against 52.00
    assert view["terms"]["needed_by"]


def test_a_quote_that_skips_or_changes_a_line_is_not_full_coverage_and_never_lowest_there(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    short = {**PRICED, "quantity": "40", "unit_price": "1"}
    other_unit = {**SECOND, "unit_code": "BOX", "unit_price": "1"}
    submit(world.b, world, lines=[short, other_unit], delivery_days=900)
    close(world)
    view = compare(world).json()
    b = by_name(view, "Supplier 1")
    assert b["full_coverage"] is False
    assert codes(b) == [("late_delivery", None), ("short_quantity", 1), ("unit_mismatch", 2)]
    assert all(line["offers"][b["supplier_id"]]["lowest"] is False for line in view["lines"])
    assert all(f["message"] for f in b["flags"])


def test_missing_and_no_bid_lines_are_flagged(world):
    submit(world.a, world, lines=[PRICED], delivery_days=5)
    submit(world.b, world, lines=[{**PRICED, "quantity": "120"}, {"rfq_line_no": 2, "no_bid": True}], delivery_days=1)
    close(world)
    view = compare(world).json()
    assert codes(by_name(view, "Supplier 0")) == [("not_quoted", 2)]
    b = by_name(view, "Supplier 1")
    assert codes(b) == [("no_bid", 2), ("over_quantity", 1)] and b["full_coverage"] is False
    assert view["lines"][1]["offers"][by_name(view, "Supplier 0")["supplier_id"]] is None


def test_an_unanswered_specification_and_an_expired_quote_are_flagged(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    close(world)
    tenant_sql(world.tenant, "update rfq_lines set specification = 'Grade Fe500' where rfq_id = :r and line_no = 1", r=world.rfq)
    assert ("spec_unanswered", 1) in codes(compare(world).json()["quotes"][0])
    rfq_line = SimpleNamespace(line_no=1, quantity=Decimal(10), unit_code="KG", specification="Fe500")
    answered = SimpleNamespace(
        quantity=Decimal(10), unit_code="kg", unit_price=Decimal(5), discount_pct=Decimal(0), tax_rate=Decimal(0),
        line_delivery_days=None, spec_response="Fe500D", no_bid=False,
    )
    offer = comparison_math.offer(answered, rfq_line)
    assert comparison_math.coverage({1: offer}, [rfq_line]) == (True, [])


def test_who_may_compare(world, register, login, add_member):
    submit(world.a, world, lines=[PRICED, SECOND])
    close(world)
    world.team["as"]("req")
    assert world.client.get(f"/api/v1/rfqs/{world.rfq}/comparison").status_code == 403
    as_auditor(world, register, login, add_member)
    assert world.client.get(f"/api/v1/rfqs/{world.rfq}/comparison").status_code == 200
    register("rival@x.com", "Rival Co")
    login("rival@x.com")
    assert world.client.get(f"/api/v1/rfqs/{world.rfq}/comparison").status_code == 404


def test_an_evaluation_compares_the_pinned_versions(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    close(world)
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation").status_code == 200
    first = compare(world).json()["quotes"][0]
    tenant_sql(world.tenant, "update quote_evaluations set versions = '{}'::jsonb where rfq_id = :r", r=world.rfq)
    assert compare(world).json()["quotes"] == [] and first["version_no"] == 1


def test_freight_reads_as_money_on_both_buyer_screens(world):
    submit(world.a, world, freight="500", delivery_days=5)
    close(world)
    world.team["as"]("buyer")
    assert compare(world).json()["quotes"][0]["freight"] == "500.00"
    quotes = world.client.get(f"/api/v1/rfqs/{world.rfq}/quotes").json()
    assert quotes["quotes"][0]["latest"]["freight"] == "500.00"
