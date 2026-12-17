"""Approval policies, instances and tasks, and comments."""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = ("approval_policies", "approval_instances", "approval_tasks", "comments")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE approval_policies (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            object_type text NOT NULL,
            version integer NOT NULL,
            steps jsonb NOT NULL,
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, object_type, version),
            UNIQUE (tenant_id, id))""")
    # An instance keeps the policy version it started under, so later changes do not rewrite history.
    op.execute("""
        CREATE TABLE approval_instances (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            object_type text NOT NULL,
            object_id uuid NOT NULL,
            policy_id uuid NOT NULL,
            policy_version integer NOT NULL,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'returned')),
            created_at timestamptz NOT NULL DEFAULT now(),
            decided_at timestamptz,
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, policy_id) REFERENCES approval_policies (tenant_id, id))""")
    op.execute("CREATE INDEX ON approval_instances (tenant_id, object_type, object_id)")
    op.execute("""
        CREATE TABLE approval_tasks (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            instance_id uuid NOT NULL,
            step_no integer NOT NULL,
            assignee_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
            assignee_permission text NOT NULL,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'returned')),
            decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
            decided_at timestamptz,
            reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, instance_id) REFERENCES approval_instances (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON approval_tasks (tenant_id, status)")
    op.execute("""
        CREATE TABLE comments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            object_type text NOT NULL,
            object_id uuid NOT NULL,
            user_id uuid REFERENCES users(id) ON DELETE SET NULL,
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX ON comments (tenant_id, object_type, object_id, created_at)")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE comments, approval_tasks, approval_instances, approval_policies")
