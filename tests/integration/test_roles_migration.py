import uuid

import pytest
from alembic import command
from sqlalchemy import text


@pytest.mark.parametrize(
    "old,new",
    [("owner", ["owner"]), ("admin", ["admin"]), ("accountant", ["accounts_executive"]), ("approver", ["finance_approver"])],
)
def test_old_roles_map_forward(alembic_config, owner_engine, migrated, old, new):
    command.downgrade(alembic_config, "0002")
    tenant, user = uuid.uuid4(), uuid.uuid4()
    with owner_engine.begin() as c:
        c.execute(text("insert into tenants (id, name) values (:t, 'T')"), {"t": tenant})
        c.execute(text("insert into users (id, email, password_hash, full_name) values (:u, 'm@x.com', 'x', 'M')"), {"u": user})
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        c.execute(text("insert into tenant_users (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tenant, "u": user, "r": old})
    command.upgrade(alembic_config, "head")
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        assert c.scalar(text("select roles from tenant_users where user_id = :u"), {"u": user}) == new
        c.execute(text("truncate tenant_users, users, tenants cascade"))
