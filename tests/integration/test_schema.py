import pytest
from alembic import command
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import ProgrammingError

from app.core.db import SessionLocal, set_context
from app.models.tables import AuditLog, TenantUser


def test_upgrade_from_clean_database(alembic_config, owner_engine, migrated):
    command.downgrade(alembic_config, "base")
    assert "tenants" not in inspect(owner_engine).get_table_names()
    command.upgrade(alembic_config, "head")
    assert {"tenants", "users", "tenant_users", "sessions", "audit_logs"} <= set(
        inspect(owner_engine).get_table_names()
    )


def test_rls_is_forced(migrated, owner_engine):
    with owner_engine.connect() as c:
        rows = c.execute(
            text(
                "select relname, relrowsecurity, relforcerowsecurity from pg_class "
                "where relname in ('tenant_users', 'audit_logs') order by relname"
            )
        ).all()
    assert [tuple(r) for r in rows] == [("audit_logs", True, True), ("tenant_users", True, True)]


def _tenants_visible(db, model):
    return set(db.scalars(select(model.tenant_id)))


def test_other_tenant_rows_invisible(two_tenants):
    tenant_a, _ = two_tenants["a"]
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_a)
        assert _tenants_visible(db, TenantUser) == {tenant_a}
        assert _tenants_visible(db, AuditLog) == {tenant_a}


def test_no_context_sees_nothing(two_tenants):
    with SessionLocal() as db, db.begin():
        assert db.scalar(select(func.count()).select_from(TenantUser)) == 0
        assert db.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_cannot_insert_into_other_tenant(two_tenants):
    tenant_a, user_a = two_tenants["a"]
    tenant_b, _ = two_tenants["b"]
    with pytest.raises(ProgrammingError, match="row-level security"):
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=tenant_a)
            db.add(TenantUser(tenant_id=tenant_b, user_id=user_a, roles=["owner"]))


def test_own_memberships_listable_by_user(two_tenants):
    tenant_a, user_a = two_tenants["a"]
    with SessionLocal() as db, db.begin():
        set_context(db, user_id=user_a)
        assert _tenants_visible(db, TenantUser) == {tenant_a}
        # Being a user grants nothing on tenant-only tables.
        assert _tenants_visible(db, AuditLog) == set()


def test_user_context_cannot_write_memberships(two_tenants):
    _, user_a = two_tenants["a"]
    with SessionLocal() as db, db.begin():
        set_context(db, user_id=user_a)
        result = db.execute(text("update tenant_users set roles = array['admin']"))
        assert result.rowcount == 0


@pytest.mark.parametrize("statement", ["update audit_logs set action = 'x'", "delete from audit_logs"])
def test_audit_log_is_append_only(two_tenants, statement):
    tenant_a, _ = two_tenants["a"]
    with pytest.raises(ProgrammingError, match="permission denied"):
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=tenant_a)
            db.execute(text(statement))
