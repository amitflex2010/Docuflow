import pytest
from sqlalchemy import text

from app.core.db import SessionLocal, set_context


@pytest.fixture
def two_orgs(register):
    a = register("a@x.com", "Asha Traders")
    b = register("b@x.com", "Bala Mills")
    return a, b


@pytest.fixture
def add_member(owner_engine):
    def _add(tenant_id, user_id, role):
        with owner_engine.begin() as c:
            c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
            c.execute(
                text("insert into tenant_users (tenant_id, user_id, role) values (:t, :u, :r)"),
                {"t": tenant_id, "u": user_id, "r": role},
            )

    return _add


def emails(response):
    return {m["email"] for m in response.json()}


def test_member_of_other_tenant_is_404(client, two_orgs, login):
    a, b = two_orgs
    login("a@x.com")
    assert client.get(f"/api/v1/members/{a['user_id']}").status_code == 200
    assert client.get(f"/api/v1/members/{b['user_id']}").status_code == 404


def test_listing_never_includes_other_tenant(client, two_orgs, login):
    login("a@x.com")
    assert emails(client.get("/api/v1/members")) == {"a@x.com"}
    entries = client.get("/api/v1/audit-logs").json()
    assert [e["detail"]["name"] for e in entries] == ["Asha Traders"]


def test_cannot_switch_to_foreign_tenant(client, two_orgs, login):
    a, b = two_orgs
    login("a@x.com")
    assert client.put("/api/v1/session/tenant", json={"tenant_id": b["tenant_id"]}).status_code == 404
    assert client.get("/api/v1/auth/me").json()["active_tenant_id"] == a["tenant_id"]


def test_tenant_header_and_query_are_ignored(client, two_orgs, login):
    _, b = two_orgs
    login("a@x.com")
    response = client.get(
        f"/api/v1/members?tenant_id={b['tenant_id']}", headers={"X-Tenant-ID": b["tenant_id"]}
    )
    assert emails(response) == {"a@x.com"}


def test_accountant_cannot_read_audit_log(client, two_orgs, login, add_member):
    a, b = two_orgs
    add_member(a["tenant_id"], b["user_id"], "accountant")
    login("b@x.com")
    assert client.put("/api/v1/session/tenant", json={"tenant_id": a["tenant_id"]}).status_code == 204
    assert client.get("/api/v1/members").status_code == 200
    assert client.get("/api/v1/audit-logs").status_code == 403


def test_removed_member_loses_access_on_next_request(client, two_orgs, login, add_member, owner_engine):
    a, b = two_orgs
    add_member(a["tenant_id"], b["user_id"], "admin")
    login("b@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": a["tenant_id"]})
    assert client.get("/api/v1/members").status_code == 200
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": a["tenant_id"]})
        c.execute(text("delete from tenant_users where user_id = :u"), {"u": b["user_id"]})
    assert client.get("/api/v1/members").status_code == 403
    assert client.get("/api/v1/auth/me").json()["active_tenant_id"] is None


def test_switching_organization_changes_scope(client, register, login):
    register("a@x.com", "Asha Traders")
    login("a@x.com")
    created = client.post("/api/v1/organizations", json={"name": "Asha Exports"})
    assert created.status_code == 201
    second = created.json()["id"]
    assert client.put("/api/v1/session/tenant", json={"tenant_id": second}).status_code == 204
    assert [e["detail"]["name"] for e in client.get("/api/v1/audit-logs").json()] == ["Asha Exports"]


def test_tenant_endpoints_need_a_session(client):
    assert client.get("/api/v1/members").status_code == 401
    assert client.post("/api/v1/organizations", json={"name": "X"}).status_code == 401


def test_context_does_not_survive_the_transaction(two_tenants):
    tenant_a, _ = two_tenants["a"]
    with SessionLocal.kw["bind"].connect() as connection:
        with SessionLocal(bind=connection) as db:
            with db.begin():
                set_context(db, tenant_id=tenant_a)
            with db.begin():
                assert not db.scalar(text("select current_setting('app.tenant_id', true)"))
