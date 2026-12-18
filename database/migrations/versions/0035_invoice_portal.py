"""A supplier sends an invoice against its own order and follows it, through functions: the portal role gains no table rights."""
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

ROLE = "docuflow_supplier"
TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
CAN = "supplier_can_invoice(uuid)"
SUBMIT = "submit_invoice(uuid, uuid, uuid, text, text, text, bigint, text, text, boolean, uuid)"
LIST = "supplier_order_invoices(uuid)"


def upgrade() -> None:
    op.execute("CREATE POLICY definer_read ON po_acknowledgements FOR SELECT TO docuflow_owner USING (true)")
    # Accepted at some version, and not cancelled. Sending a revision clears the order's acknowledged version,
    # so the supplier's own answers are what say it was accepted.
    op.execute(f"""
        CREATE FUNCTION supplier_can_invoice(p_order uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (SELECT 1 FROM purchase_orders o
                WHERE o.id = p_order AND o.tenant_id = {TENANT} AND o.supplier_id = {SUPPLIER}
                  AND o.sent_version IS NOT NULL AND o.status <> 'cancelled'
                  AND EXISTS (SELECT 1 FROM po_acknowledgements a WHERE a.order_id = o.id AND a.decision = 'accepted'))
        $$""")
    op.execute(f"""
        CREATE FUNCTION submit_invoice(p_order uuid, p_document uuid, p_job uuid, p_filename text, p_content_type text,
                                       p_extension text, p_size bigint, p_key text, p_sha text, p_read boolean, p_user uuid)
        RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE o record; earlier uuid;
        BEGIN
            -- The order's lock: a cancel or a second copy of this upload waits, then sees what was done.
            SELECT id, tenant_id, supplier_id INTO o FROM purchase_orders
             WHERE id = p_order AND tenant_id = {TENANT} AND supplier_id = {SUPPLIER} AND sent_version IS NOT NULL
               FOR UPDATE;
            IF NOT FOUND THEN RAISE EXCEPTION 'order_not_found'; END IF;
            IF NOT supplier_can_invoice(p_order) THEN RAISE EXCEPTION 'invoice_not_allowed'; END IF;
            SELECT id INTO earlier FROM documents WHERE tenant_id = o.tenant_id AND order_id = o.id AND sha256 = p_sha
               AND source = 'portal' AND review_status <> 'rejected';
            IF earlier IS NOT NULL THEN RETURN earlier; END IF;
            IF (SELECT count(*) FROM documents WHERE tenant_id = o.tenant_id AND order_id = o.id AND source = 'portal'
                AND review_status <> 'rejected') >= 50 THEN RAISE EXCEPTION 'invoice_limit'; END IF;
            INSERT INTO documents (id, tenant_id, filename, content_type, extension, size_bytes, storage_key, status, error,
                                   source, supplier_id, order_id, supplier_user_id, sha256)
            VALUES (p_document, o.tenant_id, p_filename, p_content_type, p_extension, p_size, p_key,
                    CASE WHEN p_read THEN 'queued' ELSE 'waiting' END,
                    CASE WHEN p_read THEN NULL ELSE 'Not read automatically: the daily limit was reached.' END,
                    'portal', o.supplier_id, o.id, p_user, p_sha);
            IF p_read THEN
                INSERT INTO processing_jobs (id, tenant_id, document_id, status) VALUES (p_job, o.tenant_id, p_document, 'queued');
            END IF;
            INSERT INTO audit_logs (tenant_id, action, detail) VALUES (o.tenant_id, 'document.uploaded',
                jsonb_build_object('document_id', p_document, 'sha256', p_sha, 'supplier_user_id', p_user));
            RETURN p_document;
        END $$""")
    # What the buyer has not confirmed is not shown back: no values, and nothing about how reading went.
    op.execute(f"""
        CREATE FUNCTION supplier_order_invoices(p_order uuid)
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
    for fn in (CAN, SUBMIT, LIST):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {ROLE}")


def downgrade() -> None:
    for fn in (LIST, SUBMIT, CAN):
        op.execute(f"DROP FUNCTION {fn}")
    op.execute("DROP POLICY definer_read ON po_acknowledgements")
