"""Organization settings and gap-free document numbering."""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE tenants
            ADD COLUMN gstin text,
            ADD COLUMN address text,
            ADD COLUMN timezone text NOT NULL DEFAULT 'Asia/Kolkata',
            ADD COLUMN financial_year_start_month smallint NOT NULL DEFAULT 4
                CHECK (financial_year_start_month BETWEEN 1 AND 12)""")
    # One counter per organization, series and financial year.
    op.execute("""
        CREATE TABLE number_sequences (
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            series text NOT NULL,
            year_label text NOT NULL,
            last_value integer NOT NULL,
            PRIMARY KEY (tenant_id, series, year_label)
        )""")
    op.execute("ALTER TABLE number_sequences ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE number_sequences FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON number_sequences USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON number_sequences TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE number_sequences")
    op.execute("""
        ALTER TABLE tenants
            DROP COLUMN gstin, DROP COLUMN address, DROP COLUMN timezone, DROP COLUMN financial_year_start_month""")
