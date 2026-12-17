import uuid
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core import security
from app.core.config import settings
from app.core.db import SessionLocal, set_context
from app.services import supplier_accounts as accounts, tokens

INTERNAL_TABLES = [
    "purchase_requisitions", "suppliers", "supplier_contacts", "users", "sessions", "tenants", "tenant_users",
    "supplier_users", "supplier_sessions", "email_tokens", "documents", "audit_logs", "approval_tasks", "items",
]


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


def invite(owner_side, email, tenant_id, supplier_id):
    with SessionLocal() as db:
        token = tokens.issue(db, tokens.SUPPLIER_INVITATION, email, timedelta(days=7), tenant_id=tenant_id, supplier_id=supplier_id)
        db.commit()
    return token


def join(token, name="Ravi", password="correct horse battery"):
    with SessionLocal() as db:
        return accounts.create_from_invitation(db, token, name, password)


def test_supplier_role_cannot_read_any_internal_table(supplier_engine, migrated):
    for table in INTERNAL_TABLES:
        with supplier_engine.connect() as c:
            with pytest.raises(DBAPIError) as raised:
                c.execute(text(f"select count(*) from {table}"))
        assert "permission denied" in str(raised.value), table


def test_supplier_role_has_exactly_the_expected_privileges(owner_engine, migrated):
    with owner_engine.connect() as c:
        tables = {tuple(r) for r in c.execute(text(
            "select table_name, privilege_type from information_schema.role_table_grants where grantee = 'docuflow_supplier'"))}
        columns = {tuple(r) for r in c.execute(text(
            "select table_name, column_name, privilege_type from information_schema.role_column_grants "
            "where grantee = 'docuflow_supplier' and table_schema = 'public'"))}
    assert tables == set()
    assert columns == set()


def test_role_is_not_privileged(supplier_engine, migrated):
    with supplier_engine.connect() as c:
        row = c.execute(text("select current_user, rolsuper, rolbypassrls from pg_roles where rolname = current_user")).one()
    assert tuple(row) == ("docuflow_supplier", False, False)


def test_who_may_call_the_definer_functions(owner_engine, migrated):
    sql = "select has_function_privilege(:role, :fn, 'execute')"
    with owner_engine.connect() as c:
        allowed = lambda role, fn: c.scalar(text(sql), {"role": role, "fn": fn})
        assert allowed("docuflow_app", "supplier_login_lookup(text)") is True
        assert allowed("docuflow_supplier", "supplier_login_lookup(text)") is False
        assert allowed("docuflow_supplier", "supplier_session_lookup(text)") is True
        assert allowed("docuflow_app", "supplier_session_lookup(text)") is False
        assert allowed("docuflow_supplier", "supplier_session_end(text)") is True
        assert allowed("docuflow_app", "supplier_session_end(text)") is False


def test_an_invitation_creates_one_account_tied_to_its_supplier(supplier):
    tenant_id, supplier_id = supplier["a"]
    user = join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    assert (user.tenant_id, user.supplier_id, user.email) == (tenant_id, supplier_id, "ravi@s.com")


def test_an_invitation_link_works_once(supplier):
    tenant_id, supplier_id = supplier["a"]
    token = invite(None, "ravi@s.com", tenant_id, supplier_id)
    join(token)
    with pytest.raises(accounts.InvalidLink):
        join(token)


def test_a_made_up_or_wrong_purpose_token_is_refused(supplier):
    tenant_id, _ = supplier["a"]
    with pytest.raises(accounts.InvalidLink):
        join("not-a-token")
    with SessionLocal() as db:
        other = tokens.issue(db, tokens.INVITATION, "x@s.com", timedelta(days=1), tenant_id=tenant_id, roles=["auditor"])
        db.commit()
    with pytest.raises(accounts.InvalidLink):
        join(other)


def test_the_same_address_cannot_have_two_supplier_accounts(supplier):
    (ta, sa), (tb, sb) = supplier["a"], supplier["b"]
    join(invite(None, "ravi@s.com", ta, sa))
    with pytest.raises(accounts.AlreadyExists):
        join(invite(None, "ravi@s.com", tb, sb))


def test_an_account_cannot_point_at_another_organizations_supplier(supplier, owner_engine):
    (ta, _), (_, sb) = supplier["a"], supplier["b"]
    with SessionLocal() as db:
        set_context(db, tenant_id=ta)
        with pytest.raises(IntegrityError):
            db.execute(text("insert into supplier_users (tenant_id, supplier_id, email, full_name, password_hash) values (:t, :s, 'x@s.com', 'x', 'x')"), {"t": ta, "s": sb})


def test_accounts_are_invisible_across_organizations(supplier):
    (ta, sa), (tb, _) = supplier["a"], supplier["b"]
    join(invite(None, "ravi@s.com", ta, sa))
    with SessionLocal() as db:
        set_context(db, tenant_id=tb)
        assert db.scalar(text("select count(*) from supplier_users")) == 0
    with SessionLocal() as db:
        assert db.scalar(text("select count(*) from supplier_users")) == 0


def test_signing_in(supplier):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db:
        found = accounts.authenticate(db, "ravi@s.com", "correct horse battery")
        assert (found.tenant_id, found.supplier_id) == (tenant_id, supplier_id)
        assert accounts.authenticate(db, "ravi@s.com", "wrong password here") is None


def test_an_unknown_address_costs_the_same_as_a_wrong_password(supplier, monkeypatch):
    calls = []
    real = security.verify_password
    monkeypatch.setattr(security, "verify_password", lambda h, p: calls.append(1) or real(h, p))
    with SessionLocal() as db:
        assert accounts.authenticate(db, "nobody@s.com", "whatever password") is None
    assert calls == [1]


def test_a_deactivated_account_cannot_sign_in(supplier, owner_engine):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        db.execute(text("update supplier_users set active = false"))
    with SessionLocal() as db:
        assert accounts.authenticate(db, "ravi@s.com", "correct horse battery") is None


def test_a_session_resolves_through_the_supplier_role_only(supplier, supplier_engine, owner_engine):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db:
        identity = accounts.authenticate(db, "ravi@s.com", "correct horse battery")
        token = accounts.start_session(db, identity)
    from sqlalchemy.orm import Session
    with Session(supplier_engine) as db:
        who = accounts.lookup_session(db, token)
        assert (who.tenant_id, who.supplier_id) == (tenant_id, supplier_id)
        assert (who.buyer_name, who.supplier_name) == ("Tenant A", "Supplier a")
        assert accounts.lookup_session(db, "forged") is None
        accounts.end_session(db, token)
        db.commit()
    with Session(supplier_engine) as db:
        assert accounts.lookup_session(db, token) is None


def test_an_expired_session_does_not_resolve(supplier, supplier_engine, owner_engine):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db:
        token = accounts.start_session(db, accounts.authenticate(db, "ravi@s.com", "correct horse battery"))
    with owner_engine.begin() as c:
        c.execute(text("update supplier_sessions set expires_at = now() - interval '1 minute'"))
    from sqlalchemy.orm import Session
    with Session(supplier_engine) as db:
        assert accounts.lookup_session(db, token) is None
