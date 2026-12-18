"""Weighted scores: worked by hand, only for quotes that can be compared, and fixed once an evaluation starts."""
from decimal import Decimal

from app.services import scoring
from helpers import PRICED, tenant_sql
from test_comparison import SECOND, by_name, compare
from test_quote_review import close, submit

CRITERIA = [
    {"key": "price", "name": "Price", "kind": "price", "weight": 60},
    {"key": "delivery", "name": "Delivery", "kind": "delivery", "weight": 20},
    {"key": "warranty", "name": "Warranty", "kind": "warranty", "weight": 10},
    {"key": "manual_1", "name": "Compliance and terms", "kind": "manual", "weight": 10},
]


def quote(supplier, landed, days, warranty, full=True, expired=False):
    return {"supplier_id": supplier, "landed_total": Decimal(landed), "delivery_days": days, "warranty_months": warranty,
            "full_coverage": full, "expired": expired}


def marks(**scores):
    return {supplier: {"manual_1": {"score": value}} for supplier, value in scores.items()}


def test_scores_worked_by_hand():
    quotes = [quote("a", "1000", 9, 12), quote("b", "1250", 4, 24), quote("c", "1000", 9, None)]
    result = scoring.score(quotes, CRITERIA, marks(a=80, b=100, c=50))
    # a: price 100, delivery (4+1)/(9+1) = 50, warranty 12/24 = 50, manual 80 -> 60 + 10 + 5 + 8
    assert result["a"]["scores"] == {"price": Decimal("100.00"), "delivery": Decimal("50.00"), "warranty": Decimal("50.00"), "manual_1": Decimal("80.00")}
    assert result["a"]["total"] == Decimal("83.00")
    assert result["b"]["total"] == Decimal("88.00")  # 48 + 20 + 10 + 10
    assert result["c"]["total"] == Decimal("75.00")  # 60 + 10 + 0 + 5
    assert [result[s]["rank"] for s in "abc"] == [2, 1, 3]


def test_equal_totals_share_a_rank_and_zeros_divide_nothing():
    quotes = [quote("a", "0", 0, None), quote("b", "0", 0, None)]
    result = scoring.score(quotes, CRITERIA[:3] + [{**CRITERIA[3], "weight": 10}], marks(a=0, b=0))
    assert result["a"]["total"] == result["b"]["total"] == Decimal("90.00")
    assert result["a"]["rank"] == result["b"]["rank"] == 1
    assert scoring.score([quote("a", "0", 3, 0), quote("b", "10", 3, 0)], CRITERIA, {})["b"]["scores"]["price"] == Decimal("0.00")


def test_partial_and_expired_quotes_are_not_scored_and_nobody_is_ranked_until_marks_are_in():
    quotes = [quote("a", "1000", 5, 12), quote("b", "1", 1, 12, full=False), quote("c", "1", 1, 12, expired=True), quote("d", "2000", 5, 12)]
    result = scoring.score(quotes, CRITERIA, marks(a=80))
    assert result["a"]["scores"]["price"] == Decimal("100.00")  # the partial and expired quotes set no benchmark
    for who in "bc":
        assert result[who]["total"] is None and result[who]["scores"]["price"] is None
    assert result["d"]["total"] is None and result["a"]["total"] == Decimal("98.00")
    assert result["a"]["rank"] is None  # d has not been marked, so "first" would mean nothing


def criteria_url():
    return "/api/v1/settings/evaluation-criteria"


def rows(*weights):
    kinds = ["price", "delivery", "warranty", "manual"]
    return [{"name": k.title(), "kind": k, "weight": w} for k, w in zip(kinds, weights)]


def test_criteria_defaults_validation_and_who_may_change_them(world):
    world.team["as"]("buyer")
    found = world.client.get(criteria_url()).json()
    assert [(c["kind"], c["weight"]) for c in found] == [("price", 60), ("delivery", 20), ("warranty", 10), ("manual", 10)]
    assert world.client.put(criteria_url(), json={"criteria": rows(100)}).status_code == 403
    world.team["as"]("owner")
    assert world.client.put(criteria_url(), json={"criteria": rows(60, 20)}).status_code == 422  # adds up to 80
    twice = [{"name": "A", "kind": "price", "weight": 50}, {"name": "B", "kind": "price", "weight": 50}]
    assert world.client.put(criteria_url(), json={"criteria": twice}).status_code == 422
    assert world.client.put(criteria_url(), json={"criteria": []}).status_code == 422
    saved = world.client.put(criteria_url(), json={"criteria": rows(70, 30)})
    assert saved.status_code == 200 and [c["key"] for c in saved.json()] == ["price", "delivery"]
    assert world.client.get(criteria_url()).json() == saved.json()


def scores_url(world):
    return f"/api/v1/rfqs/{world.rfq}/evaluation/scores"


def test_an_evaluation_keeps_its_criteria_and_takes_manual_scores(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    submit(world.b, world, lines=[{**PRICED, "unit_price": "70"}, SECOND])
    close(world)
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation").status_code == 200
    view = compare(world).json()
    a, b = by_name(view, "Supplier 0"), by_name(view, "Supplier 1")
    assert [c["key"] for c in view["criteria"]] == ["price", "delivery", "warranty", "manual_1"]
    assert a["total"] is None and a["scores"]["price"] == "100.00"
    assert Decimal(b["scores"]["price"]) == (Decimal(a["landed_total"]) / Decimal(b["landed_total"]) * 100).quantize(Decimal("0.01"))

    world.team["as"]("owner")
    assert world.client.put(criteria_url(), json={"criteria": rows(100)}).status_code == 200
    world.team["as"]("buyer")
    assert len(compare(world).json()["criteria"]) == 4  # unchanged for the evaluation already under way

    mark = {"supplier_id": a["supplier_id"], "key": "manual_1", "score": 90, "note": "Meets the grade"}
    assert world.client.put(scores_url(world), json=mark).status_code == 204
    for wrong in ({"key": "price"}, {"key": "nope"}, {"score": 101}, {"supplier_id": str(world.tenant)}):
        assert world.client.put(scores_url(world), json={**mark, **wrong}).status_code == 422, wrong
    assert world.client.put(scores_url(world), json={**mark, "supplier_id": b["supplier_id"], "score": 40}).status_code == 204
    after = compare(world).json()
    assert by_name(after, "Supplier 0")["rank"] == 1 and by_name(after, "Supplier 1")["rank"] == 2
    assert by_name(after, "Supplier 0")["manual_notes"] == {"manual_1": "Meets the grade"}
    assert tenant_sql(world.tenant, "select count(*) from audit_logs where action = 'rfq.scored'")[0][0] == 2


def test_scores_need_an_evaluation_and_the_manage_permission(world):
    submit(world.a, world, lines=[PRICED, SECOND])
    close(world)
    supplier = by_name(compare(world).json(), "Supplier 0")["supplier_id"]
    mark = {"supplier_id": supplier, "key": "manual_1", "score": 50}
    assert world.client.put(scores_url(world), json=mark).status_code == 409
    world.team["as"]("req")
    assert world.client.put(scores_url(world), json=mark).status_code == 403


def test_one_organizations_criteria_are_invisible_to_another(world, register, login):
    world.team["as"]("owner")
    assert world.client.put(criteria_url(), json={"criteria": rows(100)}).status_code == 200
    register("rival@x.com", "Rival Co")
    login("rival@x.com")
    assert len(world.client.get(criteria_url()).json()) == 4
    assert world.client.put(scores_url(world), json={"supplier_id": str(world.tenant), "key": "manual_1", "score": 1}).status_code == 404
