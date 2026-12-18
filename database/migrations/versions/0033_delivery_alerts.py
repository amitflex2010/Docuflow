"""Finding overdue deliveries and goods waiting for quality, across organizations."""
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

REVERSAL = "'{status,reversed_by,reversed_at,reversal_reason}'::text[]"


def _receipt_guard(extra: str) -> None:
    op.execute(f"""
        CREATE OR REPLACE FUNCTION forbid_posted_receipt_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        BEGIN
            -- A cascade from a deleted organization or user is not an edit.
            IF OLD.status <> 'draft' AND pg_trigger_depth() = 1 THEN
                {extra}
                IF TG_OP = 'UPDATE' AND OLD.status = 'posted' AND NEW.status = 'reversed'
                   AND to_jsonb(NEW) - {REVERSAL} = to_jsonb(OLD) - {REVERSAL} THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'receipt_immutable';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")


def upgrade() -> None:
    op.execute("ALTER TABLE purchase_orders ADD COLUMN overdue_alerted_at timestamptz")
    op.execute("ALTER TABLE goods_receipts ADD COLUMN qc_alerted_at timestamptz")
    # Noting that a hold was reported changes nothing that was received.
    _receipt_guard("""IF TG_OP = 'UPDATE' AND to_jsonb(NEW) - 'qc_alerted_at' = to_jsonb(OLD) - 'qc_alerted_at' THEN
                    RETURN NEW;
                END IF;""")
    op.execute("CREATE POLICY definer ON po_delivery_schedules FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer ON tenants FOR SELECT TO docuflow_owner USING (true)")
    # Like po_due_reminders(): only ids leave these, and the caller must still set a tenant to read or change rows.
    op.execute("""
        CREATE FUNCTION po_overdue_deliveries(p_now timestamptz) RETURNS TABLE (tenant_id uuid, order_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT DISTINCT o.tenant_id, o.id
            FROM purchase_orders o
            JOIN tenants t ON t.id = o.tenant_id
            JOIN purchase_order_versions v ON v.tenant_id = o.tenant_id AND v.order_id = o.id AND v.version_no = o.sent_version
            JOIN purchase_order_lines l ON l.tenant_id = v.tenant_id AND l.version_id = v.id
            CROSS JOIN LATERAL (SELECT (p_now AT TIME ZONE t.timezone)::date AS today) d
            CROSS JOIN LATERAL (
                -- What should have arrived by yesterday: the scheduled part, or the whole line once its date has passed.
                SELECT CASE WHEN count(s.id) > 0 THEN COALESCE(sum(s.quantity) FILTER (WHERE s.due_date < d.today), 0)
                            WHEN v.expected_delivery < d.today THEN l.quantity ELSE 0 END AS due
                FROM po_delivery_schedules s WHERE s.order_id = o.id AND s.rfq_line_no = l.rfq_line_no
            ) expected
            WHERE o.status = 'acknowledged' AND o.receipt_status <> 'full' AND o.overdue_alerted_at IS NULL
              AND expected.due > COALESCE((
                    SELECT sum(rl.quantity) FROM goods_receipts r JOIN goods_receipt_lines rl ON rl.receipt_id = r.id
                    WHERE r.order_id = o.id AND r.status = 'posted' AND rl.rfq_line_no = l.rfq_line_no), 0)
        $$""")
    op.execute("""
        CREATE FUNCTION grn_qc_holds(p_now timestamptz, p_after interval) RETURNS TABLE (tenant_id uuid, receipt_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT DISTINCT r.tenant_id, r.id
            FROM goods_receipts r
            JOIN goods_receipt_lines l ON l.receipt_id = r.id
            WHERE r.status = 'posted' AND r.qc_alerted_at IS NULL AND r.posted_at <= p_now - p_after
              AND l.quantity > COALESCE((
                    SELECT sum(q.accepted + q.rejected) FROM qc_inspections i JOIN qc_lines q ON q.inspection_id = i.id
                    WHERE i.receipt_id = r.id AND i.status = 'posted' AND q.rfq_line_no = l.rfq_line_no), 0)
        $$""")
    for function in ("po_overdue_deliveries(timestamptz)", "grn_qc_holds(timestamptz, interval)"):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION po_overdue_deliveries(timestamptz)")
    op.execute("DROP FUNCTION grn_qc_holds(timestamptz, interval)")
    op.execute("DROP POLICY definer ON po_delivery_schedules")
    op.execute("DROP POLICY definer ON tenants")
    _receipt_guard("")
    op.execute("ALTER TABLE goods_receipts DROP COLUMN qc_alerted_at")
    op.execute("ALTER TABLE purchase_orders DROP COLUMN overdue_alerted_at")
