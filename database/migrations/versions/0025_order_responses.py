"""The supplier's answer to a sent order, given through one function so the portal role never writes an order."""
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
FN = "respond_to_purchase_order(uuid, integer, text, text, uuid)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE po_acknowledgements (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            order_id uuid NOT NULL,
            version_no integer NOT NULL,
            decision text NOT NULL CHECK (decision IN ('accepted', 'rejected', 'change_requested')),
            note text,
            supplier_user_id uuid REFERENCES supplier_users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (order_id, version_no),
            FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("ALTER TABLE po_acknowledgements ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE po_acknowledgements FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON po_acknowledgements TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT ON po_acknowledgements TO docuflow_app")
    op.execute("CREATE POLICY definer ON po_acknowledgements FOR INSERT TO docuflow_owner WITH CHECK (true)")
    op.execute("CREATE POLICY definer ON purchase_orders FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer_update ON purchase_orders FOR UPDATE TO docuflow_owner USING (true) "
               "WITH CHECK (status IN ('acknowledged', 'rejected_by_supplier', 'change_requested'))")
    op.execute("""
        CREATE FUNCTION respond_to_purchase_order(p_order uuid, p_version integer, p_decision text, p_note text, p_user uuid)
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE o record;
        BEGIN
            -- The lock the buyer's own changes take: whoever is second reads what the first left.
            SELECT id, tenant_id, status, sent_version INTO o FROM purchase_orders
             WHERE id = p_order
               AND tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
               AND supplier_id = NULLIF(current_setting('app.supplier_id', true), '')::uuid
               AND sent_version IS NOT NULL
               FOR UPDATE;
            IF NOT FOUND THEN RAISE EXCEPTION 'order_not_found'; END IF;
            IF o.status = 'cancelled' THEN RAISE EXCEPTION 'order_cancelled'; END IF;
            IF o.status = 'closed' THEN RAISE EXCEPTION 'order_closed'; END IF;
            IF o.status IN ('acknowledged', 'rejected_by_supplier', 'change_requested') THEN RAISE EXCEPTION 'order_answered'; END IF;
            IF o.status <> 'sent' THEN RAISE EXCEPTION 'order_being_revised'; END IF;
            IF p_version IS DISTINCT FROM o.sent_version THEN RAISE EXCEPTION 'order_superseded'; END IF;
            IF p_decision <> 'accepted' AND COALESCE(btrim(p_note), '') = '' THEN RAISE EXCEPTION 'order_note_required'; END IF;
            UPDATE purchase_orders SET
                status = CASE p_decision WHEN 'accepted' THEN 'acknowledged' WHEN 'rejected' THEN 'rejected_by_supplier' ELSE 'change_requested' END,
                acknowledged_version = CASE WHEN p_decision = 'accepted' THEN p_version ELSE acknowledged_version END
             WHERE id = o.id;
            INSERT INTO po_acknowledgements (tenant_id, order_id, version_no, decision, note, supplier_user_id)
            VALUES (o.tenant_id, o.id, p_version, p_decision, NULLIF(btrim(p_note), ''), p_user);
        END $$""")
    op.execute(f"REVOKE ALL ON FUNCTION {FN} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FN} TO docuflow_supplier")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FN}")
    op.execute("DROP POLICY definer ON purchase_orders")
    op.execute("DROP POLICY definer_update ON purchase_orders")
    op.execute("DROP TABLE po_acknowledgements")
