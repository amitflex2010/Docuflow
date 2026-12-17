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
