"""Challans and photographs on a receipt. Once the receipt is posted they can be added to, never removed."""
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE receipt_attachments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            receipt_id uuid NOT NULL,
            inspection_id uuid,
            filename text NOT NULL,
            content_type text NOT NULL,
            size_bytes bigint NOT NULL,
            storage_key text NOT NULL,
            uploaded_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, receipt_id) REFERENCES goods_receipts (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON receipt_attachments (tenant_id, receipt_id)")
    op.execute("ALTER TABLE receipt_attachments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE receipt_attachments FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON receipt_attachments TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, DELETE ON receipt_attachments TO docuflow_app")
    op.execute("""
        CREATE FUNCTION forbid_evidence_removal() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        BEGIN
            PERFORM 1 FROM goods_receipts WHERE id = OLD.receipt_id FOR SHARE;
            IF pg_trigger_depth() = 1 AND (OLD.inspection_id IS NOT NULL OR EXISTS (
                SELECT 1 FROM goods_receipts WHERE id = OLD.receipt_id AND status <> 'draft')) THEN
                RAISE EXCEPTION 'receipt_immutable';
            END IF;
            RETURN OLD;
        END $$""")
    op.execute("CREATE TRIGGER frozen BEFORE DELETE ON receipt_attachments FOR EACH ROW EXECUTE FUNCTION forbid_evidence_removal()")


def downgrade() -> None:
    op.execute("DROP TABLE receipt_attachments")
    op.execute("DROP FUNCTION forbid_evidence_removal()")
