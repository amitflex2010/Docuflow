"""Shared builders for tests."""
from datetime import date, datetime, timedelta, timezone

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


TOMORROW = lambda days=3: (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def approved(client, team):
    team["as"]("req")
    made = create(client, team)
    assert client.post(f"/api/v1/requisitions/{made['id']}/submit").status_code == 200
    team["as"]("head")
    [task] = client.get("/api/v1/approvals/inbox").json()
    assert client.post(f"/api/v1/approvals/tasks/{task['task_id']}/approve", json={"reason": None}).status_code == 200
    return made


def active_supplier(client, name="Shree Steel", email="sales@shree.example"):
    supplier = client.post("/api/v1/suppliers", json={"name": name}).json()
    client.put(f"/api/v1/suppliers/{supplier['id']}/contacts", json={"contacts": [{"name": "Sales", "email": email, "is_primary": True}]})
    assert client.post(f"/api/v1/suppliers/{supplier['id']}/status", json={"status": "active"}).status_code == 200
    return client.get(f"/api/v1/suppliers/{supplier['id']}").json()


def draft(client, team, **extra):
    """An approved requisition, then a draft RFQ from it, as the buyer."""
    requisition = approved(client, team)
    team["as"]("buyer")
    body = {"title": "Steel rods", "specification": "12mm TMT", "delivery_terms": "Ex works", "deadline": TOMORROW(), **extra}
    response = client.post(f"/api/v1/requisitions/{requisition['id']}/rfqs", json=body)
    assert response.status_code == 201, response.text
    return response.json(), requisition


def invite(client, rfq, *suppliers):
    entries = [{"supplier_id": s["id"], "contact_id": s["contacts"][0]["id"]} for s in suppliers]
    return client.put(f"/api/v1/rfqs/{rfq['id']}/invitations", json={"suppliers": entries})


def ready(client, team, suppliers=1, **extra):
    rfq, requisition = draft(client, team, **extra)
    found = [active_supplier(client, f"Supplier {i}", f"s{i}@x.example") for i in range(suppliers)]
    assert invite(client, rfq, *found).status_code == 200
    return rfq, requisition, found
