"""Where an invoice came from, how its review ended, and what people changed. The AI's reading itself can no longer be edited."""
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN source text NOT NULL DEFAULT 'internal' CHECK (source IN ('internal', 'portal')),
            ADD COLUMN supplier_id uuid,
            ADD COLUMN order_id uuid,
            ADD COLUMN supplier_user_id uuid REFERENCES supplier_users(id) ON DELETE SET NULL,
            ADD COLUMN sha256 text,
            ADD COLUMN review_status text NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'reviewed', 'rejected')),
            ADD COLUMN review_note text,
            ADD COLUMN reviewed_by uuid REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN reviewed_at timestamptz,
            ADD COLUMN edit_version integer NOT NULL DEFAULT 1,
            ADD FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id),
            ADD FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id)""")
    # One supplier sending the same file for the same order twice makes one invoice. A rejected one may be sent again.
    op.execute("CREATE UNIQUE INDEX one_portal_file ON documents (tenant_id, order_id, sha256) "
               "WHERE source = 'portal' AND review_status <> 'rejected'")
    op.execute("ALTER TABLE invoices ADD COLUMN document_type text")
    op.execute("""
        CREATE TABLE invoice_changes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            document_id uuid NOT NULL,
            field text NOT NULL,
            before jsonb,
            after jsonb,
            user_id uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON invoice_changes (tenant_id, document_id)")
    op.execute("ALTER TABLE invoice_changes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE invoice_changes FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON invoice_changes TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT ON invoice_changes TO docuflow_app")
    op.execute("REVOKE UPDATE ON extractions FROM docuflow_app")

    # Uploads made so far recorded their hash in the audit log. The owner sees no rows while row security is forced.
    for table in ("documents", "audit_logs"):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute("""UPDATE documents d SET sha256 = a.detail->>'sha256' FROM audit_logs a
                  WHERE a.action = 'document.uploaded' AND a.tenant_id = d.tenant_id AND a.detail->>'document_id' = d.id::text""")
    for table in ("documents", "audit_logs"):
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("GRANT UPDATE ON extractions TO docuflow_app")
    op.execute("DROP TABLE invoice_changes")
    op.execute("ALTER TABLE invoices DROP COLUMN document_type")
    op.execute("""ALTER TABLE documents DROP COLUMN source, DROP COLUMN supplier_id, DROP COLUMN order_id,
                  DROP COLUMN supplier_user_id, DROP COLUMN sha256, DROP COLUMN review_status, DROP COLUMN review_note,
                  DROP COLUMN reviewed_by, DROP COLUMN reviewed_at, DROP COLUMN edit_version""")
