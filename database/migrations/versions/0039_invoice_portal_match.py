"""A supplier sees "accepted" only once the invoice also matches what was ordered and received."""
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(f"""
        CREATE OR REPLACE FUNCTION supplier_order_invoices(p_order uuid)
        RETURNS TABLE (id uuid, filename text, submitted_at timestamptz, state text, invoice_number text, total numeric, reason text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT d.id, d.filename, d.created_at,
                   CASE WHEN d.review_status = 'rejected' THEN 'rejected'
                        WHEN d.review_status = 'reviewed' AND d.match_status = 'matched' THEN 'accepted'
                        WHEN d.status IN ('queued', 'processing') THEN 'received'
                        ELSE 'under_review' END,
                   CASE WHEN d.review_status = 'reviewed' AND d.match_status = 'matched' THEN i.invoice_number END,
                   CASE WHEN d.review_status = 'reviewed' AND d.match_status = 'matched' THEN i.total END,
                   CASE WHEN d.review_status = 'rejected' THEN d.review_note END
              FROM documents d
              JOIN purchase_orders o ON o.tenant_id = d.tenant_id AND o.id = d.order_id
              LEFT JOIN invoices i ON i.tenant_id = d.tenant_id AND i.document_id = d.id
             WHERE d.order_id = p_order AND d.source = 'portal' AND d.tenant_id = {TENANT}
               AND o.supplier_id = {SUPPLIER}
             ORDER BY d.created_at, d.filename
        $$""")


def downgrade() -> None:
    op.execute(f"""
        CREATE OR REPLACE FUNCTION supplier_order_invoices(p_order uuid)
        RETURNS TABLE (id uuid, filename text, submitted_at timestamptz, state text, invoice_number text, total numeric, reason text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT d.id, d.filename, d.created_at,
                   CASE WHEN d.review_status = 'rejected' THEN 'rejected'
                        WHEN d.review_status = 'reviewed' THEN 'accepted'
                        WHEN d.status IN ('queued', 'processing') THEN 'received'
                        ELSE 'under_review' END,
                   CASE WHEN d.review_status = 'reviewed' THEN i.invoice_number END,
                   CASE WHEN d.review_status = 'reviewed' THEN i.total END,
                   CASE WHEN d.review_status = 'rejected' THEN d.review_note END
              FROM documents d
              JOIN purchase_orders o ON o.tenant_id = d.tenant_id AND o.id = d.order_id
              LEFT JOIN invoices i ON i.tenant_id = d.tenant_id AND i.document_id = d.id
             WHERE d.order_id = p_order AND d.source = 'portal' AND d.tenant_id = {TENANT}
               AND o.supplier_id = {SUPPLIER}
             ORDER BY d.created_at, d.filename
        $$""")
