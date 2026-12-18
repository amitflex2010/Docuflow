"""Quality inspections. The app role may add them and mark one reversed; it can change nothing else."""
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
FN = "supplier_order_receipts(uuid)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE qc_inspections (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            receipt_id uuid NOT NULL,
            status text NOT NULL DEFAULT 'posted' CHECK (status IN ('posted', 'reversed')),
            notes text,
            inspected_by uuid REFERENCES users(id) ON DELETE SET NULL,
            inspected_at timestamptz NOT NULL DEFAULT now(),
            reversed_by uuid REFERENCES users(id) ON DELETE SET NULL,
            reversed_at timestamptz,
            reversal_reason text,
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, receipt_id) REFERENCES goods_receipts (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("""
        CREATE TABLE qc_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            inspection_id uuid NOT NULL,
            rfq_line_no integer NOT NULL,
            inspected numeric(18,4) NOT NULL CHECK (inspected > 0),
            accepted numeric(18,4) NOT NULL CHECK (accepted >= 0),
            rejected numeric(18,4) NOT NULL CHECK (rejected >= 0),
            pending numeric(18,4) NOT NULL CHECK (pending >= 0),
            rejection_reason text,
            CHECK (accepted + rejected + pending = inspected),
            UNIQUE (inspection_id, rfq_line_no),
            FOREIGN KEY (tenant_id, inspection_id) REFERENCES qc_inspections (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON qc_inspections (tenant_id, receipt_id)")
    op.execute("ALTER TABLE receipt_attachments ADD FOREIGN KEY (tenant_id, inspection_id) "
               "REFERENCES qc_inspections (tenant_id, id) ON DELETE CASCADE")
    for table in ("qc_inspections", "qc_lines"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_read ON {table} FOR SELECT TO docuflow_app USING (tenant_id = {TENANT})")
        op.execute(f"CREATE POLICY tenant_add ON {table} FOR INSERT TO docuflow_app WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO docuflow_app")
        op.execute(f"CREATE POLICY definer ON {table} FOR SELECT TO docuflow_owner USING (true)")
    # The one change there is: a posted inspection becomes a reversed one.
    op.execute(f"""CREATE POLICY tenant_reverse ON qc_inspections FOR UPDATE TO docuflow_app
                   USING (tenant_id = {TENANT} AND status = 'posted') WITH CHECK (tenant_id = {TENANT} AND status = 'reversed')""")
    op.execute("GRANT UPDATE (status, reversed_by, reversed_at, reversal_reason) ON qc_inspections TO docuflow_app")
    op.execute("CREATE POLICY definer ON goods_receipt_lines FOR SELECT TO docuflow_owner USING (true)")
    op.execute(f"""
        CREATE FUNCTION supplier_order_receipts(p_order uuid)
        RETURNS TABLE (rfq_line_no integer, description text, unit_code text, received numeric, rejected numeric)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            WITH mine AS (
                SELECT id, tenant_id FROM purchase_orders
                WHERE id = p_order AND tenant_id = {TENANT} AND supplier_id = {SUPPLIER} AND sent_version IS NOT NULL
            ), arrived AS (
                SELECT l.rfq_line_no, max(l.description) AS description, max(l.unit_code) AS unit_code, sum(l.quantity) AS received
                FROM mine
                JOIN goods_receipts r ON r.tenant_id = mine.tenant_id AND r.order_id = mine.id AND r.status = 'posted'
                JOIN goods_receipt_lines l ON l.receipt_id = r.id
                GROUP BY l.rfq_line_no
            ), refused AS (
                SELECT q.rfq_line_no, sum(q.rejected) AS rejected
                FROM mine
                JOIN goods_receipts r ON r.tenant_id = mine.tenant_id AND r.order_id = mine.id AND r.status = 'posted'
                JOIN qc_inspections i ON i.receipt_id = r.id AND i.status = 'posted'
                JOIN qc_lines q ON q.inspection_id = i.id
                GROUP BY q.rfq_line_no
            )
            SELECT a.rfq_line_no, a.description, a.unit_code, a.received, COALESCE(f.rejected, 0)
            FROM arrived a LEFT JOIN refused f USING (rfq_line_no) ORDER BY a.rfq_line_no
        $$""")
    op.execute(f"REVOKE ALL ON FUNCTION {FN} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FN} TO docuflow_supplier")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FN}")
    op.execute("DROP POLICY definer ON goods_receipt_lines")
    op.execute("ALTER TABLE receipt_attachments DROP CONSTRAINT receipt_attachments_tenant_id_inspection_id_fkey")
    op.execute("DROP TABLE qc_lines, qc_inspections")
