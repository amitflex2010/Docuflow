"""Tenants, users, memberships, sessions and the audit log."""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Transaction-local settings; an unset or emptied setting matches nothing.
TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
USER = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE tenants (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL CHECK (btrim(name) <> ''),
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email text NOT NULL UNIQUE CHECK (email = lower(btrim(email))),
            password_hash text NOT NULL,
            full_name text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE tenant_users (
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role text NOT NULL CHECK (role IN ('owner', 'admin', 'accountant', 'approver')),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, user_id)
        )""")
    op.execute("CREATE INDEX ON tenant_users (user_id)")
    op.execute("""
        CREATE TABLE sessions (
            token_hash text PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            active_tenant_id uuid REFERENCES tenants(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL
        )""")
    op.execute("""
        CREATE TABLE audit_logs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id uuid REFERENCES users(id) ON DELETE SET NULL,
            action text NOT NULL,
            detail jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX ON audit_logs (tenant_id, created_at)")

    for table in ("tenant_users", "audit_logs"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    # A user may list their own memberships (needed to pick an organization),
    # but every write requires the tenant context.
    op.execute(f"CREATE POLICY read ON tenant_users FOR SELECT USING (tenant_id = {TENANT} OR user_id = {USER})")
    op.execute(f"CREATE POLICY ins ON tenant_users FOR INSERT WITH CHECK (tenant_id = {TENANT})")
    op.execute(f"CREATE POLICY upd ON tenant_users FOR UPDATE USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute(f"CREATE POLICY del ON tenant_users FOR DELETE USING (tenant_id = {TENANT})")
    op.execute(f"CREATE POLICY tenant ON audit_logs USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")

    op.execute("GRANT SELECT, INSERT, UPDATE ON tenants, users TO docuflow_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_users, sessions TO docuflow_app")
    op.execute("GRANT SELECT, INSERT ON audit_logs TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE audit_logs, sessions, tenant_users, users, tenants")
