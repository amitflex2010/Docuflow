"""Shared builders for tests."""
import re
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


def seed_rfq(tenant_id, user_id, supplier_ids, status="published", hours=48, title="Seeded RFQ", invited_status="invited", lines=1):
    """An RFQ and its invitations inserted directly (as the application role), for isolation tests."""
    import uuid
    from sqlalchemy import text
    from app.core.db import SessionLocal, set_context

    tag = uuid.uuid4().hex[:8]
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        p = {"t": tenant_id, "u": user_id, "tag": tag, "title": title, "s": status, "h": hours, "inv": invited_status}
        dept = db.scalar(text("insert into departments (tenant_id, name) values (:t, 'D' || :tag) returning id"), p)
        unit = db.scalar(text("insert into units (tenant_id, code, name) values (:t, 'U' || :tag, 'Unit') returning id"), p)
        req = db.scalar(text("insert into purchase_requisitions (tenant_id, title, requester_id, department_id, status) values (:t, 'R', :u, :d, 'approved') returning id"), {**p, "d": dept})
        rfq = db.scalar(
            text(
                "insert into rfqs (tenant_id, requisition_id, title, specification, delivery_terms, deadline, status, number, published_at) "
                "values (:t, :r, :title, 'spec', 'terms', now() + make_interval(hours => :h), :s, "
                "CASE WHEN :s = 'draft' THEN NULL ELSE 'RFQ-' || :tag END, now()) returning id"
            ),
            {**p, "r": req},
        )
        for number in range(1, lines + 1):
            db.execute(
                text("insert into rfq_lines (tenant_id, rfq_id, line_no, description, quantity, unit_id, unit_code) values (:t, :r, :n, 'Steel rod', 5, :un, 'KG')"),
                {**p, "r": rfq, "un": unit, "n": number},
            )
        for supplier_id in supplier_ids:
            db.execute(
                text("insert into rfq_supplier_invitations (tenant_id, rfq_id, supplier_id, contact_email, invited_at, status) values (:t, :r, :sp, 'x@x.example', now(), :inv)"),
                {**p, "r": rfq, "sp": supplier_id},
            )
    return rfq


def supplier_login(tenant_id, supplier_id, email, password="correct horse battery"):
    """Give a supplier an account, as an accepted invitation would."""
    import uuid
    from datetime import timedelta
    from app.core.db import SessionLocal
    from app.services import supplier_accounts, tokens

    with SessionLocal() as db:
        token = tokens.issue(db, tokens.SUPPLIER_INVITATION, email, timedelta(days=7), tenant_id=uuid.UUID(str(tenant_id)), supplier_id=uuid.UUID(str(supplier_id)))
        db.commit()
    with SessionLocal() as db:
        return supplier_accounts.create_from_invitation(db, token, "Ravi", password)


def as_supplier(supplier_engine, tenant_id=None, supplier_id=None):
    """A session on the supplier database role, scoped like a portal request."""
    from sqlalchemy.orm import Session
    from app.core.db import set_supplier_context

    db = Session(supplier_engine)
    if tenant_id is not None:
        set_supplier_context(db, tenant_id, supplier_id)
    return db


PASSWORD = "correct horse battery"


def sign_in(browser, email, password=PASSWORD):
    return browser.post("/api/v1/portal/login", json={"email": email, "password": password})


def token_for(mailbox, address):
    bodies = [body for to, _, body in mailbox if to == address]
    return re.search(r"token=([\w-]+)", bodies[0]).group(1)


def accept(browser, token, name="Ravi", password=PASSWORD):
    return browser.post("/api/v1/portal/accept", json={"token": token, "full_name": name, "password": password})


def tenant_sql(tenant_id, statement, **params):
    """Run SQL as the application role scoped to an organization."""
    from sqlalchemy import text
    from app.core.db import SessionLocal, set_context

    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        result = db.execute(text(statement), params)
        return result.all() if result.returns_rows else []


# (freight, [(qty, price, discount %, tax %, no_bid)], subtotal, tax_total, grand_total): worked by hand, rounding half up per line.
QUOTE_CASES = [
    ("50", [("10", "100", "10", "18", False)], "900.00", "162.00", "1112.00"),
    ("0.5", [("3", "33.3333", "0", "5", False)], "100.00", "5.00", "105.50"),
    ("0", [("2.5", "19.99", "2.5", "12", False), ("7", "0.125", "0", "0", False), (None, None, "0", "0", True)], "49.61", "5.85", "55.46"),
]


PRICED = {"rfq_line_no": 1, "quantity": "100", "unit_code": "KG", "unit_price": "55.50", "discount_pct": "10", "tax_rate": "18"}


def quote_body(**over):
    base = {
        "valid_until": "2099-01-01", "delivery_days": 14, "warranty_months": 12, "payment_terms": "Net 30",
        "freight": "50", "notes": "Prices hold for the validity period.", "lines": [PRICED],
    }
    return {**base, **over}


def url(world, tail=""):
    return f"/api/v1/portal/rfqs/{world.rfq}/quote{tail}"


def save(browser, world, **over):
    return browser.put(url(world), json=quote_body(**over))


def draft_of(view):
    return next(v for v in view["versions"] if v["status"] == "draft")
