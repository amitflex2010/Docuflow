"""Files attached to a requisition."""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE requisition_attachments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            requisition_id uuid NOT NULL,
            filename text NOT NULL,
            content_type text NOT NULL,
            size_bytes bigint NOT NULL,
            storage_key text NOT NULL,
            uploaded_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, requisition_id) REFERENCES purchase_requisitions (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON requisition_attachments (tenant_id, requisition_id)")
    op.execute("ALTER TABLE requisition_attachments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE requisition_attachments FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON requisition_attachments USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON requisition_attachments TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE requisition_attachments")
