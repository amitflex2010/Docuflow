"""Purchase orders: a header per winning supplier, with numbered versions and their lines."""
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = ("purchase_orders", "purchase_order_versions", "purchase_order_lines")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE purchase_orders (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            number text NOT NULL,
            rfq_id uuid NOT NULL,
            award_id uuid NOT NULL,
            supplier_id uuid NOT NULL,
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approval_pending', 'approved', 'sent',
                'acknowledged', 'change_requested', 'rejected_by_supplier', 'revision_pending', 'cancelled', 'closed')),
            current_version integer NOT NULL DEFAULT 1,
            sent_version integer,
            acknowledged_version integer,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, number),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id),
            FOREIGN KEY (tenant_id, award_id) REFERENCES supplier_awards (tenant_id, id),
            FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id))""")
    op.execute("CREATE UNIQUE INDEX one_order_per_supplier ON purchase_orders (award_id, supplier_id) WHERE status <> 'cancelled'")
    op.execute("""
        CREATE TABLE purchase_order_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            order_id uuid NOT NULL,
            version_no integer NOT NULL,
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approval_pending', 'approved', 'sent', 'superseded')),
            delivery_address text NOT NULL DEFAULT '',
            delivery_terms text,
            payment_terms text,
            expected_delivery date NOT NULL,
            notes text,
            freight numeric(18,4) NOT NULL,
            net_total numeric(18,4) NOT NULL,
            tax_total numeric(18,4) NOT NULL,
            total numeric(18,4) NOT NULL,
            change_reason text,
            edit_version integer NOT NULL DEFAULT 1,
            pdf_storage_key text,
            sent_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (order_id, version_no),
            FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("""
        CREATE TABLE purchase_order_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            version_id uuid NOT NULL,
            line_no integer NOT NULL,
            rfq_line_no integer NOT NULL,
            description text NOT NULL,
            specification text,
            quantity numeric(18,4) NOT NULL CHECK (quantity > 0),
            unit_code text,
            unit_price numeric(18,4) NOT NULL,
            discount_pct numeric(18,4) NOT NULL,
            tax_rate numeric(18,4) NOT NULL,
            amount numeric(18,4) NOT NULL,
            UNIQUE (version_id, line_no),
            FOREIGN KEY (tenant_id, version_id) REFERENCES purchase_order_versions (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON purchase_orders (tenant_id, rfq_id)")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON purchase_orders, purchase_order_versions TO docuflow_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON purchase_order_lines TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE purchase_order_lines, purchase_order_versions, purchase_orders")
