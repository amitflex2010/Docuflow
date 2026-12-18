"""Finding sent orders the supplier has not answered, across organizations."""
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE purchase_orders ADD COLUMN reminded_at timestamptz")
    # Like rfq_due_reminders(): only ids leave the function, and the caller must still set a tenant to read or change rows.
    op.execute("""
        CREATE FUNCTION po_due_reminders(p_after interval) RETURNS TABLE (tenant_id uuid, order_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT o.tenant_id, o.id
            FROM purchase_orders o
            JOIN purchase_order_versions v ON v.tenant_id = o.tenant_id AND v.order_id = o.id AND v.version_no = o.sent_version
            WHERE o.status = 'sent' AND o.reminded_at IS NULL AND v.sent_at <= now() - p_after
        $$""")
    op.execute("REVOKE ALL ON FUNCTION po_due_reminders(interval) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION po_due_reminders(interval) TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION po_due_reminders(interval)")
    op.execute("ALTER TABLE purchase_orders DROP COLUMN reminded_at")
