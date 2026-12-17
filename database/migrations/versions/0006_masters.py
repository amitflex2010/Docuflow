"""Units, item categories, items, cost centres and departments."""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = ("units", "item_categories", "items", "cost_centres", "departments", "department_members")


def _base() -> str:
    return """
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (id),
            UNIQUE (tenant_id, id),"""


def upgrade() -> None:
    op.execute(f"CREATE TABLE units ({_base()} code text NOT NULL, name text NOT NULL, UNIQUE (tenant_id, code))")
    op.execute(f"CREATE TABLE item_categories ({_base()} name text NOT NULL, UNIQUE (tenant_id, name))")
    op.execute(f"""
        CREATE TABLE items ({_base()}
            code text NOT NULL, name text NOT NULL, description text,
            category_id uuid, unit_id uuid NOT NULL, active boolean NOT NULL DEFAULT true,
            UNIQUE (tenant_id, code),
            FOREIGN KEY (tenant_id, category_id) REFERENCES item_categories (tenant_id, id),
            FOREIGN KEY (tenant_id, unit_id) REFERENCES units (tenant_id, id))""")
    op.execute(f"""
        CREATE TABLE cost_centres ({_base()}
            code text NOT NULL, name text NOT NULL, active boolean NOT NULL DEFAULT true,
            UNIQUE (tenant_id, code))""")
    # The head must be a member of the organization; removing the member clears the headship.
    op.execute(f"""
        CREATE TABLE departments ({_base()}
            name text NOT NULL, head_user_id uuid, active boolean NOT NULL DEFAULT true,
            UNIQUE (tenant_id, name),
            FOREIGN KEY (tenant_id, head_user_id) REFERENCES tenant_users (tenant_id, user_id)
                ON DELETE SET NULL (head_user_id))""")
    op.execute("""
        CREATE TABLE department_members (
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            department_id uuid NOT NULL,
            user_id uuid NOT NULL,
            PRIMARY KEY (department_id, user_id),
            FOREIGN KEY (tenant_id, department_id) REFERENCES departments (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, user_id) REFERENCES tenant_users (tenant_id, user_id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON department_members (tenant_id, user_id)")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE department_members, departments, cost_centres, items, item_categories, units")
