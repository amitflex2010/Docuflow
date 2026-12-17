"""Purchase requisitions and their lines."""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE purchase_requisitions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            number text,
            title text NOT NULL,
            requester_id uuid NOT NULL REFERENCES users(id),
            department_id uuid NOT NULL,
            cost_centre_id uuid,
            needed_by date,
            priority text NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
            justification text,
            status text NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'submitted', 'approved', 'rejected', 'returned', 'cancelled')),
            submitted_at timestamptz,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, department_id) REFERENCES departments (tenant_id, id),
            FOREIGN KEY (tenant_id, cost_centre_id) REFERENCES cost_centres (tenant_id, id))""")
    op.execute("CREATE UNIQUE INDEX requisition_number ON purchase_requisitions (tenant_id, number) WHERE number IS NOT NULL")
    op.execute("CREATE INDEX ON purchase_requisitions (tenant_id, requester_id)")
    op.execute("CREATE INDEX ON purchase_requisitions (tenant_id, department_id)")
    op.execute("""
        CREATE TABLE purchase_requisition_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            requisition_id uuid NOT NULL,
            line_no integer NOT NULL,
            item_id uuid,
            description text NOT NULL,
            quantity numeric(18,4) NOT NULL CHECK (quantity > 0 AND quantity < 1000000000),
            unit_id uuid NOT NULL,
            estimated_unit_price numeric(18,2) CHECK (estimated_unit_price >= 0),
            specification text,
            UNIQUE (requisition_id, line_no),
            FOREIGN KEY (tenant_id, requisition_id) REFERENCES purchase_requisitions (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id),
            FOREIGN KEY (tenant_id, unit_id) REFERENCES units (tenant_id, id))""")
    for table in ("purchase_requisitions", "purchase_requisition_lines"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE purchase_requisition_lines, purchase_requisitions")
