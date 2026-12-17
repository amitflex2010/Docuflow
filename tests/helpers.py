"""Shared builders for tests."""
from datetime import date, timedelta

SOON = (date.today() + timedelta(days=10)).isoformat()


def body(team, **extra):
    base = {
        "title": "Steel for line 2",
        "department_id": team["dept"]["id"],
        "cost_centre_id": team["cost"]["id"],
        "needed_by": SOON,
        "priority": "normal",
        "justification": "Stock is low",
        "lines": [
            {"description": "Steel rod 12mm", "quantity": "100", "unit_id": team["unit"]["id"], "estimated_unit_price": "55.50"},
            {"item_id": team["item"]["id"], "quantity": "2.5"},
        ],
    }
    return {**base, **extra}


def create(client, team, **extra):
    response = client.post("/api/v1/requisitions", json=body(team, **extra))
    assert response.status_code == 201, response.text
    return response.json()
