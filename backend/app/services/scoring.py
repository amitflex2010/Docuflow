"""Weighted scores for comparable quotes. Pure arithmetic: the same inputs always give the same figures."""
from decimal import Decimal

from app.services.quote_math import HUNDRED, money

DEFAULTS = [
    {"key": "price", "name": "Price", "kind": "price", "weight": 60},
    {"key": "delivery", "name": "Delivery", "kind": "delivery", "weight": 20},
    {"key": "warranty", "name": "Warranty", "kind": "warranty", "weight": 10},
    {"key": "manual_1", "name": "Compliance and terms", "kind": "manual", "weight": 10},
]


def score(quotes: list[dict], criteria: list[dict], manual_scores: dict) -> dict:
    """supplier_id -> {"scores": {key: points out of 100}, "total", "rank"}.

    Only a quote that covers the request as asked and is still valid is scored, and only such quotes set the benchmarks.
    A total waits for every manual mark, and ranks wait until every scored quote has a total.
    """
    eligible = [q for q in quotes if q["full_coverage"] and not q["expired"]]
    cheapest = min((q["landed_total"] for q in eligible), default=None)
    fastest = min((q["delivery_days"] for q in eligible), default=None)
    longest = max((q["warranty_months"] or 0 for q in eligible), default=0)
    result = {}
    for q in quotes:
        counted = q in eligible
        marks = manual_scores.get(str(q["supplier_id"]), {})
        scores = {}
        for criterion in criteria:
            key, kind = criterion["key"], criterion["kind"]
            if kind == "manual":
                entered = marks.get(key)
                scores[key] = None if entered is None else money(Decimal(entered["score"]))
            elif not counted:
                scores[key] = None
            elif kind == "price":
                landed = q["landed_total"]
                scores[key] = money(HUNDRED if landed == cheapest else cheapest / landed * HUNDRED)
            elif kind == "delivery":
                scores[key] = money(Decimal(fastest + 1) / (q["delivery_days"] + 1) * HUNDRED)
            else:
                scores[key] = money(Decimal(q["warranty_months"] or 0) / longest * HUNDRED if longest else HUNDRED)
        complete = counted and all(value is not None for value in scores.values())
        total = money(sum(c["weight"] * scores[c["key"]] for c in criteria) / HUNDRED) if complete else None
        result[q["supplier_id"]] = {"scores": scores, "total": total, "rank": None}
    totals = [result[q["supplier_id"]]["total"] for q in eligible]
    if all(total is not None for total in totals):
        for q in eligible:
            row = result[q["supplier_id"]]
            row["rank"] = 1 + sum(1 for other in totals if other > row["total"])
    return result
