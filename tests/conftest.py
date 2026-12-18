import os
import uuid

# Point the application at the test database before anything imports settings.
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["OWNER_DATABASE_URL"] = os.environ["TEST_OWNER_DATABASE_URL"]
os.environ["SUPPLIER_DATABASE_URL"] = os.environ["TEST_SUPPLIER_DATABASE_URL"]
os.environ["COOKIE_SECURE"] = "false"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:5190"
# Never share a queue with the development worker.
os.environ["REDIS_URL"] = "redis://redis:6379/1"
# Signed URLs must be reachable from inside the test container.
os.environ["S3_PUBLIC_ENDPOINT"] = os.environ["S3_ENDPOINT"]
os.environ["S3_BUCKET"] = "docuflow-test"

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.core import security
from app.core.config import settings

# Password hashing is deliberately slow; tests register and sign in dozens of people.
from argon2 import PasswordHasher  # noqa: E402

security._hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)

TABLES = "match_explanations, exception_notes, match_exceptions, match_results, match_policies, invoice_changes, qc_lines, qc_inspections, receipt_attachments, goods_receipt_lines, goods_receipts, delivery_notice_lines, delivery_notices, po_delivery_schedules, po_acknowledgements, purchase_order_lines, purchase_order_versions, purchase_orders, evaluation_explanations, supplier_award_lines, supplier_awards, evaluation_criteria, quote_evaluations, quote_extractions, rfq_clarifications, quote_events, quote_attachments, supplier_quote_lines, supplier_quote_versions, supplier_quotes, rfq_attachments, rfq_events, rfq_supplier_invitations, rfq_lines, rfqs, supplier_sessions, supplier_users, comments, approval_tasks, approval_instances, approval_policies, requisition_attachments, purchase_requisition_lines, purchase_requisitions, supplier_categories, supplier_contacts, suppliers, department_members, items, item_categories, units, cost_centres, departments, number_sequences, email_tokens, invoice_items, invoices, extractions, document_pages, processing_jobs, documents, audit_logs, sessions, tenant_users, users, tenants"


@pytest.fixture(scope="session")
def alembic_config():
    return Config("/srv/alembic.ini")


@pytest.fixture(scope="session")
def owner_engine():
    engine = create_engine(settings.owner_database_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def migrated(alembic_config):
    command.upgrade(alembic_config, "head")


@pytest.fixture(autouse=True)
def clean_database(request, owner_engine):
    if "migrated" not in request.fixturenames:
        yield
        return
    request.getfixturevalue("migrated")
    with owner_engine.begin() as c:
        c.execute(text(f"TRUNCATE {TABLES}"))
    yield


@pytest.fixture
def two_tenants(migrated, clean_database):
    """Tenants A and B, each with one owner and one audit row."""
    from app.core.db import SessionLocal, set_context
    from app.models.tables import AuditLog, Tenant, TenantUser, User

    ids = {}
    for name in ("a", "b"):
        tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
        with SessionLocal() as db, db.begin():
            db.add(Tenant(id=tenant_id, name=f"Tenant {name.upper()}"))
            db.add(User(id=user_id, email=f"{name}@example.com", password_hash="x", full_name=name))
            db.flush()
            set_context(db, tenant_id=tenant_id)
            db.add(TenantUser(tenant_id=tenant_id, user_id=user_id, roles=["owner"]))
            db.add(AuditLog(tenant_id=tenant_id, user_id=user_id, action="seed", detail={}))
        ids[name] = (tenant_id, user_id)
    return ids


@pytest.fixture
def client(migrated, clean_database):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def register(client):
    """Register an organization, then sign out so tests choose who is signed in."""

    def _register(email="a@x.com", organization="Asha Traders", password="correct horse battery"):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password, "full_name": email, "organization_name": organization},
        )
        assert response.status_code == 201, response.text
        client.cookies.clear()
        return response.json()

    return _register


@pytest.fixture
def login(client):
    def _login(email="a@x.com", password="correct horse battery"):
        client.cookies.clear()
        response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert response.status_code == 204, response.text
        return client.cookies["docuflow_session"]

    return _login


@pytest.fixture(autouse=True)
def enqueued(monkeypatch):
    """Record jobs instead of sending them to a broker."""
    from app.core import queue

    jobs = []
    monkeypatch.setattr(queue, "enqueue", lambda tenant_id, job_id, countdown=0: jobs.append((tenant_id, job_id)))
    return jobs


@pytest.fixture(autouse=True)
def match_jobs(monkeypatch):
    """Record re-matching jobs instead of sending them to a broker."""
    from app.core import queue

    jobs = []
    monkeypatch.setattr(queue, "enqueue_match", lambda tenant_id, order_id: jobs.append((tenant_id, order_id)))
    return jobs


@pytest.fixture(autouse=True)
def quote_jobs(monkeypatch):
    """Record quote-reading jobs instead of sending them to a broker."""
    from app.core import queue

    jobs = []
    monkeypatch.setattr(queue, "enqueue_quote_extraction", lambda tenant_id, extraction_id, countdown=0: jobs.append((tenant_id, extraction_id)))
    return jobs


@pytest.fixture
def signed_in(register, login):
    ids = register()
    login()
    return ids


@pytest.fixture
def add_member(owner_engine):
    """Give an existing user roles in a tenant, bypassing the API."""
    from sqlalchemy import text as sql

    def _add(tenant_id, user_id, roles):
        roles = [roles] if isinstance(roles, str) else list(roles)
        with owner_engine.begin() as c:
            c.execute(sql("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            c.execute(
                sql("insert into tenant_users (tenant_id, user_id, roles) values (:t, :u, :r)"),
                {"t": tenant_id, "u": user_id, "r": roles},
            )

    return _add


@pytest.fixture(autouse=True)
def mailbox(monkeypatch):
    """Collect outgoing email as (to, subject, body) instead of sending it."""
    from app.services import email

    sent = []
    monkeypatch.setattr(email, "deliver", lambda to, subject, body: sent.append((to, subject, body)))
    return sent


@pytest.fixture
def team(client, register, login, add_member):
    """Asha owns the organization; the others hold a role in it and sign in on demand."""
    owner = register("a@x.com", "Asha Traders")
    tenant = owner["tenant_id"]
    people = {"owner": owner}
    for name, role in [("req", "requester"), ("head", "department_head"), ("buyer", "purchase_manager"), ("other", "requester")]:
        person = register(f"{name}@x.com", f"{name} Co")
        add_member(tenant, person["user_id"], role)
        people[name] = person

    def as_user(name):
        login("a@x.com" if name == "owner" else f"{name}@x.com")
        client.put("/api/v1/session/tenant", json={"tenant_id": tenant})

    as_user("owner")
    unit = client.post("/api/v1/units", json={"code": "KG", "name": "Kilogram"}).json()
    item = client.post("/api/v1/items", json={"code": "RM-1", "name": "Steel rod", "unit_id": unit["id"]}).json()
    cost = client.post("/api/v1/cost-centres", json={"code": "CC1", "name": "Plant 1"}).json()
    dept = client.post("/api/v1/departments", json={"name": "Stores", "head_user_id": people["head"]["user_id"]}).json()
    other_dept = client.post("/api/v1/departments", json={"name": "Finance"}).json()
    client.put(f"/api/v1/departments/{dept['id']}/members", json={"user_ids": [people["req"]["user_id"], people["head"]["user_id"]]})
    client.put(f"/api/v1/departments/{other_dept['id']}/members", json={"user_ids": [people["other"]["user_id"]]})
    return {"as": as_user, "people": people, "unit": unit, "item": item, "cost": cost, "dept": dept, "other_dept": other_dept, "tenant": tenant}


@pytest.fixture
def storage_spy(monkeypatch):
    """Record every object stored and deleted, while still really doing both."""
    from app.services.storage import Storage

    seen = {"put": [], "delete": []}
    put, delete = Storage.put, Storage.delete

    def spy_put(self, tenant_id, object_id, *args, **kwargs):
        key = put(self, tenant_id, object_id, *args, **kwargs)
        seen["put"].append(key)
        return key

    def spy_delete(self, tenant_id, key):
        seen["delete"].append(key)
        return delete(self, tenant_id, key)

    monkeypatch.setattr(Storage, "put", spy_put)
    monkeypatch.setattr(Storage, "delete", spy_delete)
    return seen


@pytest.fixture
def failing_commit(monkeypatch):
    """Make the next database commit fail, as a lost connection or a constraint would."""
    from sqlalchemy.orm import Session

    original = Session.commit
    armed = {"on": False}

    def commit(self):
        if armed["on"]:
            armed["on"] = False
            raise RuntimeError("database went away")
        return original(self)

    monkeypatch.setattr(Session, "commit", commit)
    return lambda: armed.update(on=True)


@pytest.fixture(scope="session")
def supplier_engine():
    engine = create_engine(settings.supplier_database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def supplier(two_tenants, owner_engine):
    """One supplier in each organization; returns {'a': (tenant, supplier), 'b': ...}."""
    made = {}
    for name, (tenant_id, _user) in two_tenants.items():
        supplier_id = uuid.uuid4()
        with owner_engine.begin() as c:
            c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            c.execute(text("insert into suppliers (id, tenant_id, name) values (:i, :t, :n)"), {"i": supplier_id, "t": tenant_id, "n": f"Supplier {name}"})
        made[name] = (tenant_id, supplier_id)
    return made


@pytest.fixture
def portal(migrated):
    """Browsers for suppliers: each has its own cookies, apart from the buyer's `client`."""
    from fastapi.testclient import TestClient

    from app.main import app

    opened = []

    def make():
        browser = TestClient(app)
        browser.__enter__()
        opened.append(browser)
        return browser

    yield make
    for browser in opened:
        browser.__exit__(None, None, None)


@pytest.fixture
def world(client, team, mailbox, portal):
    """A published RFQ with two invited suppliers, each signed in to its own portal."""
    from types import SimpleNamespace

    from helpers import accept, ready, token_for

    rfq, requisition, _ = ready(client, team, suppliers=2)
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
    a, b = portal(), portal()
    assert accept(a, token_for(mailbox, "s0@x.example")).status_code == 201
    assert accept(b, token_for(mailbox, "s1@x.example")).status_code == 201
    return SimpleNamespace(client=client, team=team, rfq=rfq["id"], tenant=team["tenant"], a=a, b=b, mailbox=mailbox)
