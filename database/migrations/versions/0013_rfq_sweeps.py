"""Finding RFQs that need a reminder or have passed their deadline, across organizations."""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Like stale_jobs(): only ids leave these functions, and the caller must still set a tenant to read or change rows.
    op.execute("CREATE POLICY sweep ON rfqs FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY sweep ON rfq_supplier_invitations FOR SELECT TO docuflow_owner USING (true)")
    op.execute("""
        CREATE FUNCTION rfq_due_reminders(p_window interval) RETURNS TABLE (tenant_id uuid, invitation_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT i.tenant_id, i.id
            FROM rfq_supplier_invitations i
            JOIN rfqs r ON r.tenant_id = i.tenant_id AND r.id = i.rfq_id
            WHERE r.status = 'published' AND r.deadline > now() AND r.deadline <= now() + p_window
              AND i.status IN ('invited', 'viewed') AND i.reminded_at IS NULL AND i.invited_at IS NOT NULL
        $$""")
    op.execute("""
        CREATE FUNCTION rfq_expired() RETURNS TABLE (tenant_id uuid, rfq_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT r.tenant_id, r.id FROM rfqs r WHERE r.status = 'published' AND r.deadline <= now()
        $$""")
    for fn in ("rfq_due_reminders(interval)", "rfq_expired()"):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION rfq_expired(), rfq_due_reminders(interval)")
    op.execute("DROP POLICY sweep ON rfq_supplier_invitations")
    op.execute("DROP POLICY sweep ON rfqs")
