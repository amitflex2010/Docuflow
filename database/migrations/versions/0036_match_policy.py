"""How strictly each organization matches invoices to orders, receipts and inspections."""
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE match_policies (
            tenant_id uuid PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
            version integer NOT NULL DEFAULT 1,
            mode text NOT NULL CHECK (mode IN ('order', 'receipt', 'inspection')),
            quantity_pct numeric(6,3) NOT NULL CHECK (quantity_pct BETWEEN 0 AND 100),
            price_pct numeric(6,3) NOT NULL CHECK (price_pct BETWEEN 0 AND 100),
            amount numeric(12,2) NOT NULL CHECK (amount >= 0),
            categories jsonb NOT NULL DEFAULT '[]')""")
    op.execute("ALTER TABLE match_policies ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE match_policies FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON match_policies TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON match_policies TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE match_policies")
