"""The supplier's notice that goods are on the way, written through one function."""
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
ROLE = "docuflow_supplier"
FN = "notify_dispatch(uuid, text, date, date, text, text, jsonb, uuid)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE delivery_notices (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            order_id uuid NOT NULL,
            challan_number text NOT NULL,
            dispatched_on date NOT NULL,
            expected_on date,
            transporter text,
            notes text,
            supplier_user_id uuid REFERENCES supplier_users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("""
        CREATE TABLE delivery_notice_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            notice_id uuid NOT NULL,
            rfq_line_no integer NOT NULL,
            description text NOT NULL,
            unit_code text,
            quantity numeric(18,4) NOT NULL CHECK (quantity > 0),
            UNIQUE (notice_id, rfq_line_no),
            FOREIGN KEY (tenant_id, notice_id) REFERENCES delivery_notices (tenant_id, id) ON DELETE CASCADE)""")
    for table in ("delivery_notices", "delivery_notice_lines"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT ON {table} TO docuflow_app")
        op.execute(f"CREATE POLICY definer ON {table} TO docuflow_owner USING (true) WITH CHECK (true)")
    op.execute("CREATE POLICY definer ON purchase_order_lines FOR SELECT TO docuflow_owner USING (true)")
    op.execute(f"""GRANT SELECT (id, tenant_id, order_id, challan_number, dispatched_on, expected_on, transporter, notes, created_at)
                   ON delivery_notices TO {ROLE}""")
    op.execute(f"GRANT SELECT (id, tenant_id, notice_id, rfq_line_no, description, unit_code, quantity) ON delivery_notice_lines TO {ROLE}")
    # Nested policies are evaluated with the supplier's own row security, so these reach only its own orders.
    op.execute(f"""CREATE POLICY supplier_read ON delivery_notices FOR SELECT TO {ROLE}
                   USING (tenant_id = {TENANT} AND EXISTS (SELECT 1 FROM purchase_orders o
                       WHERE o.tenant_id = delivery_notices.tenant_id AND o.id = delivery_notices.order_id))""")
    op.execute(f"""CREATE POLICY supplier_read ON delivery_notice_lines FOR SELECT TO {ROLE}
                   USING (tenant_id = {TENANT} AND EXISTS (SELECT 1 FROM delivery_notices n
                       WHERE n.tenant_id = delivery_notice_lines.tenant_id AND n.id = delivery_notice_lines.notice_id))""")
    op.execute("""
        CREATE FUNCTION notify_dispatch(p_order uuid, p_challan text, p_dispatched date, p_expected date,
                                        p_transporter text, p_notes text, p_lines jsonb, p_user uuid)
        RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE o record; wanted record; line record; notice uuid;
        BEGIN
            SELECT id, tenant_id, status, sent_version INTO o FROM purchase_orders
             WHERE id = p_order
               AND tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
               AND supplier_id = NULLIF(current_setting('app.supplier_id', true), '')::uuid
               AND sent_version IS NOT NULL
               FOR UPDATE;
            IF NOT FOUND THEN RAISE EXCEPTION 'order_not_found'; END IF;
            IF o.status <> 'acknowledged' THEN RAISE EXCEPTION 'notice_not_accepted'; END IF;
            IF COALESCE(btrim(p_challan), '') = '' OR jsonb_array_length(p_lines) = 0 OR p_expected < p_dispatched THEN
                RAISE EXCEPTION 'notice_invalid';
            END IF;
            IF (SELECT count(*) FROM delivery_notices WHERE order_id = o.id) >= 100 THEN RAISE EXCEPTION 'notice_limit'; END IF;
            INSERT INTO delivery_notices (tenant_id, order_id, challan_number, dispatched_on, expected_on, transporter, notes, supplier_user_id)
            VALUES (o.tenant_id, o.id, btrim(p_challan), p_dispatched, p_expected, NULLIF(btrim(p_transporter), ''),
                    NULLIF(btrim(p_notes), ''), p_user)
            RETURNING id INTO notice;
            FOR wanted IN SELECT (e->>'line_no')::int AS line_no, (e->>'quantity')::numeric AS quantity
                          FROM jsonb_array_elements(p_lines) e LOOP
                SELECT l.rfq_line_no, l.description, l.unit_code, l.quantity INTO line
                  FROM purchase_order_lines l JOIN purchase_order_versions v ON v.id = l.version_id
                 WHERE v.order_id = o.id AND v.version_no = o.sent_version AND l.line_no = wanted.line_no;
                IF NOT FOUND OR wanted.quantity <= 0 OR wanted.quantity > line.quantity
                   OR EXISTS (SELECT 1 FROM delivery_notice_lines d WHERE d.notice_id = notice AND d.rfq_line_no = line.rfq_line_no) THEN
                    RAISE EXCEPTION 'notice_invalid_line';
                END IF;
                INSERT INTO delivery_notice_lines (tenant_id, notice_id, rfq_line_no, description, unit_code, quantity)
                VALUES (o.tenant_id, notice, line.rfq_line_no, line.description, line.unit_code, wanted.quantity);
            END LOOP;
            RETURN notice;
        END $$""")
    op.execute(f"REVOKE ALL ON FUNCTION {FN} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FN} TO {ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FN}")
    op.execute("DROP POLICY definer ON purchase_order_lines")
    op.execute("DROP TABLE delivery_notice_lines, delivery_notices")
