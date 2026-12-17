from pathlib import Path

import yaml
from sqlalchemy import select, text

from app.api.deps import tenant_context
from app.core.config import settings
from app.core.db import SessionLocal
from app.models.tables import AuthSession, TenantUser
from app.services.storage import Storage


def test_running_api_has_no_owner_credentials():
    services = yaml.safe_load(Path("/srv/docker-compose.yml").read_text())["services"]
    assert not [name for name in services["api"]["environment"] if "OWNER" in name]


def test_tenant_context_hides_own_memberships_elsewhere(two_tenants, owner_engine):
    tenant_a, user_a = two_tenants["a"]
    tenant_b, _ = two_tenants["b"]
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_b)})
        c.execute(
            text("insert into tenant_users (tenant_id, user_id, roles) values (:t, :u, array['admin'])"),
            {"t": tenant_b, "u": user_a},
        )
    with SessionLocal() as db:
        context = tenant_context(AuthSession(user_id=user_a, active_tenant_id=tenant_a), db)
        # Deliberately unfiltered: row-level security alone must scope it.
        assert set(context.db.scalars(select(TenantUser.tenant_id))) == {tenant_a}


def test_missing_bucket_is_created_by_the_readiness_check(monkeypatch):
    monkeypatch.setattr(settings, "s3_bucket", "docuflow-selfheal")
    storage = Storage()
    try:
        storage._internal.delete_bucket(Bucket=storage.bucket)
    except storage._internal.exceptions.ClientError:
        pass
    assert storage.healthy() is True
    storage._internal.head_bucket(Bucket=storage.bucket)
    storage._internal.delete_bucket(Bucket=storage.bucket)


# --- Sprint 2, Task 1: deferred access items ---------------------------------


def test_context_survives_a_commit_in_the_same_session(register):
    from sqlalchemy import text as sql

    from app.core.db import SessionLocal, set_context

    owner = register("ctx@x.com", "Ctx Co")
    with SessionLocal() as db:
        set_context(db, tenant_id=owner["tenant_id"])
        assert db.scalar(sql("select count(*) from tenant_users")) == 1
        db.commit()
        # A new transaction must still be scoped to the same organization.
        assert db.scalar(sql("select count(*) from tenant_users")) == 1


def test_failed_email_log_does_not_name_the_recipient(client, register, monkeypatch, caplog):
    from app.services import email

    register("secret-person@x.com", "Asha Traders")

    def boom(*_):
        raise OSError("mail server down")

    monkeypatch.setattr(email, "deliver", boom)
    client.post("/api/v1/auth/password-reset", json={"email": "secret-person@x.com"})
    assert "secret-person@x.com" not in caplog.text
    assert "could not be sent" in caplog.text


def test_existing_person_accepting_an_invitation_lands_in_that_organization(client, register, login, mailbox):
    import re

    a = register("a@x.com", "Asha Traders")
    register("b@x.com", "Bala Mills")
    login("a@x.com")
    client.post("/api/v1/invitations", json={"email": "b@x.com", "roles": ["auditor"]})
    token = re.search(r"token=([\w-]+)", mailbox[0][2]).group(1)
    login("b@x.com")
    assert client.get("/api/v1/auth/me").json()["organizations"][0]["name"] == "Bala Mills"
    assert client.post("/api/v1/invitations/accept", json={"token": token}).status_code == 204
    assert client.get("/api/v1/auth/me").json()["active_tenant_id"] == a["tenant_id"]


def test_reset_emails_are_limited_per_address_per_hour(client, register, mailbox):
    register("a@x.com", "Asha Traders")
    answers = [client.post("/api/v1/auth/password-reset", json={"email": "a@x.com"}) for _ in range(5)]
    assert len(mailbox) == 3
    assert {(r.status_code, r.text) for r in answers} == {(202, answers[0].text)}


def test_invitations_to_one_address_are_limited_per_day(client, register, login, mailbox):
    register("a@x.com", "Asha Traders")
    login("a@x.com")
    codes = [client.post("/api/v1/invitations", json={"email": "new@x.com", "roles": ["auditor"]}).status_code for _ in range(12)]
    assert codes == [201] * 10 + [429] * 2


def test_owner_rows_are_locked_before_the_member_row(client, register, add_member, login, monkeypatch):
    from app.repositories import members

    a = register("a@x.com", "Asha Traders")
    b = register("b@x.com", "Bala Mills")
    add_member(a["tenant_id"], b["user_id"], "owner")
    order = []
    real_owners, real_member = members.lock_owner_count, members.lock_membership
    monkeypatch.setattr(members, "lock_owner_count", lambda *args: (order.append("owners"), real_owners(*args))[1])
    monkeypatch.setattr(members, "lock_membership", lambda *args: (order.append("member"), real_member(*args))[1])
    login("a@x.com")
    assert client.put(f"/api/v1/members/{b['user_id']}/roles", json={"roles": ["admin"]}).status_code == 200
    assert order[:2] == ["owners", "member"]


def test_one_organizations_invitations_do_not_block_anothers(client, register, login, mailbox):
    register("a@x.com", "Asha Traders")
    register("b@x.com", "Bala Mills")
    login("a@x.com")
    sent = [client.post("/api/v1/invitations", json={"email": "new@x.com", "roles": ["auditor"]}).status_code for _ in range(10)]
    assert sent == [201] * 10
    login("b@x.com")
    # Another organization can still invite that person, and is not told others have been.
    assert client.post("/api/v1/invitations", json={"email": "new@x.com", "roles": ["auditor"]}).status_code == 201
