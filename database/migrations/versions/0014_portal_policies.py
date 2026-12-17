"""What the supplier portal role may read: only RFQs addressed to the supplier, and only the columns a supplier should see."""
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
ROLE = "docuflow_supplier"


def upgrade() -> None:
    # The unit's code is copied onto each line so the portal never needs to read the units table.
    op.execute("ALTER TABLE rfq_lines ADD COLUMN unit_code text")

    # Column grants: no requisition ids, no creator, no internal versions, no other contacts' addresses.
    op.execute(f"""GRANT SELECT (id, tenant_id, number, title, specification, delivery_terms, payment_terms,
                   deadline, status, published_at, closed_at) ON rfqs TO {ROLE}""")
    op.execute(f"GRANT SELECT (id, tenant_id, rfq_id, line_no, description, quantity, unit_code, specification) ON rfq_lines TO {ROLE}")
    op.execute(f"GRANT SELECT (id, tenant_id, rfq_id, supplier_id, status, invited_at, viewed_at) ON rfq_supplier_invitations TO {ROLE}")
    op.execute(f"GRANT UPDATE (status, viewed_at) ON rfq_supplier_invitations TO {ROLE}")
    op.execute(f"GRANT SELECT (id, tenant_id, rfq_id, filename, content_type, size_bytes, storage_key) ON rfq_attachments TO {ROLE}")

    # A supplier sees its own invitations. Everything else is reached only through them.
    own = f"tenant_id = {TENANT} AND supplier_id = {SUPPLIER}"
    op.execute(f"CREATE POLICY supplier_read ON rfq_supplier_invitations FOR SELECT TO {ROLE} USING ({own})")
    # It may mark an invitation viewed or declined, never "responded" (that happens when a quote is submitted).
    op.execute(
        f"CREATE POLICY supplier_update ON rfq_supplier_invitations FOR UPDATE TO {ROLE} USING ({own}) "
        f"WITH CHECK ({own} AND status IN ('invited', 'viewed', 'declined'))"
    )
    # Nested policies are evaluated with the supplier's own row security, so these subselects see only its invitations.
    op.execute(f"""
        CREATE POLICY supplier_read ON rfqs FOR SELECT TO {ROLE}
        USING (tenant_id = {TENANT} AND status IN ('published', 'closed', 'cancelled')
               AND EXISTS (SELECT 1 FROM rfq_supplier_invitations i WHERE i.tenant_id = rfqs.tenant_id AND i.rfq_id = rfqs.id))""")
    for table in ("rfq_lines", "rfq_attachments"):
        # The detail of a cancelled RFQ is withdrawn: only its header stays visible.
        op.execute(f"""
            CREATE POLICY supplier_read ON {table} FOR SELECT TO {ROLE}
            USING (tenant_id = {TENANT} AND EXISTS (
                SELECT 1 FROM rfqs r WHERE r.tenant_id = {table}.tenant_id AND r.id = {table}.rfq_id
                AND r.status IN ('published', 'closed')))""")


    # The portal also shows who is signed in, so the session function returns the person's name and address.
    op.execute("DROP FUNCTION supplier_session_lookup(text)")
    op.execute("""
        CREATE FUNCTION supplier_session_lookup(p_hash text)
        RETURNS TABLE (supplier_user_id uuid, tenant_id uuid, supplier_id uuid, buyer_name text, supplier_name text,
                       email text, full_name text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE sess record;
        BEGIN
            SELECT ss.tenant_id AS t, u.id AS uid, u.supplier_id AS sid, u.email AS em, u.full_name AS fn INTO sess
            FROM supplier_sessions ss
            JOIN supplier_users u ON u.tenant_id = ss.tenant_id AND u.id = ss.supplier_user_id
            WHERE ss.token_hash = p_hash AND ss.expires_at > now() AND u.active;
            IF NOT FOUND THEN RETURN; END IF;
            PERFORM set_config('app.tenant_id', sess.t::text, true);
            RETURN QUERY
                SELECT sess.uid, sess.t, sess.sid, o.name, s.name, sess.em, sess.fn
                FROM tenants o JOIN suppliers s ON s.tenant_id = o.id
                WHERE o.id = sess.t AND s.id = sess.sid;
        END $$""")
    op.execute("REVOKE ALL ON FUNCTION supplier_session_lookup(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION supplier_session_lookup(text) TO {ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION supplier_session_lookup(text)")
    op.execute("""
        CREATE FUNCTION supplier_session_lookup(p_hash text)
        RETURNS TABLE (supplier_user_id uuid, tenant_id uuid, supplier_id uuid, buyer_name text, supplier_name text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE sess record;
        BEGIN
            SELECT ss.tenant_id AS t, u.id AS uid, u.supplier_id AS sid INTO sess
            FROM supplier_sessions ss
            JOIN supplier_users u ON u.tenant_id = ss.tenant_id AND u.id = ss.supplier_user_id
            WHERE ss.token_hash = p_hash AND ss.expires_at > now() AND u.active;
            IF NOT FOUND THEN RETURN; END IF;
            PERFORM set_config('app.tenant_id', sess.t::text, true);
            RETURN QUERY
                SELECT sess.uid, sess.t, sess.sid, o.name, s.name
                FROM tenants o JOIN suppliers s ON s.tenant_id = o.id
                WHERE o.id = sess.t AND s.id = sess.sid;
        END $$""")
    op.execute("REVOKE ALL ON FUNCTION supplier_session_lookup(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION supplier_session_lookup(text) TO {ROLE}")
    for table in ("rfq_attachments", "rfq_lines", "rfqs"):
        op.execute(f"DROP POLICY supplier_read ON {table}")
    op.execute("DROP POLICY supplier_update ON rfq_supplier_invitations")
    op.execute("DROP POLICY supplier_read ON rfq_supplier_invitations")
    for table in ("rfq_attachments", "rfq_supplier_invitations", "rfq_lines", "rfqs"):
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
    op.execute("ALTER TABLE rfq_lines DROP COLUMN unit_code")
