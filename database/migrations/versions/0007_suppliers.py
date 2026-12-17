"""Suppliers, their contacts and the categories they supply."""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = ("suppliers", "supplier_contacts", "supplier_categories")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE suppliers (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            code text, name text NOT NULL, gstin text, pan text, address text, payment_terms text,
            status text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'active', 'on_hold', 'blocked', 'archived')),
            status_reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id))""")
    op.execute("CREATE UNIQUE INDEX suppliers_code ON suppliers (tenant_id, code) WHERE code IS NOT NULL")
    op.execute("CREATE UNIQUE INDEX suppliers_gstin ON suppliers (tenant_id, gstin) WHERE gstin IS NOT NULL")
    op.execute("""
        CREATE TABLE supplier_contacts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            supplier_id uuid NOT NULL,
            name text NOT NULL, email text, phone text, is_primary boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE UNIQUE INDEX supplier_one_primary ON supplier_contacts (supplier_id) WHERE is_primary")
    op.execute("""
        CREATE TABLE supplier_categories (
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            supplier_id uuid NOT NULL,
            category_id uuid NOT NULL,
            PRIMARY KEY (supplier_id, category_id),
            FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, category_id) REFERENCES item_categories (tenant_id, id) ON DELETE CASCADE)""")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE supplier_categories, supplier_contacts, suppliers")
