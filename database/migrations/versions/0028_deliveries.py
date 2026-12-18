"""When each line of a sent order is expected."""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE po_delivery_schedules (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            order_id uuid NOT NULL,
            rfq_line_no integer NOT NULL,
            due_date date NOT NULL,
            quantity numeric(18,4) NOT NULL CHECK (quantity > 0),
            UNIQUE (order_id, rfq_line_no, due_date),
            FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("ALTER TABLE po_delivery_schedules ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE po_delivery_schedules FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON po_delivery_schedules TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, DELETE ON po_delivery_schedules TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE po_delivery_schedules")
