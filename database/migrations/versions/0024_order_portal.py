"""A sent order version never changes, and the portal role may read its own supplier's sent orders."""
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
ROLE = "docuflow_supplier"
FROZEN = "('sent', 'superseded')"


def upgrade() -> None:
    op.execute(f"""
        CREATE FUNCTION forbid_sent_order_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        BEGIN
            -- A cascade from a deleted organization is not a change to an order.
            IF OLD.status IN {FROZEN} AND pg_trigger_depth() = 1 THEN
                -- The one thing that happens to a sent version: a newer one replaces it.
                IF TG_OP = 'UPDATE' AND OLD.status = 'sent' AND NEW.status = 'superseded'
                   AND to_jsonb(NEW) - 'status' = to_jsonb(OLD) - 'status' THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'order_immutable';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")
    op.execute(f"""
        CREATE FUNCTION forbid_sent_order_line_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        DECLARE line purchase_order_lines;
        BEGIN
            line := CASE WHEN TG_OP = 'INSERT' THEN NEW ELSE OLD END;
            -- Wait behind a send of this version, then read what it left.
            PERFORM 1 FROM purchase_order_versions WHERE id = line.version_id FOR SHARE;
            IF pg_trigger_depth() = 1 AND EXISTS (
                SELECT 1 FROM purchase_order_versions WHERE id = line.version_id AND status IN {FROZEN}) THEN
                RAISE EXCEPTION 'order_immutable';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")
    op.execute("CREATE TRIGGER frozen BEFORE UPDATE OR DELETE ON purchase_order_versions FOR EACH ROW EXECUTE FUNCTION forbid_sent_order_change()")
    op.execute("CREATE TRIGGER frozen BEFORE INSERT OR UPDATE OR DELETE ON purchase_order_lines FOR EACH ROW EXECUTE FUNCTION forbid_sent_order_line_change()")
    # The trigger functions read the versions as their owner.
    op.execute("CREATE POLICY definer ON purchase_order_versions FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer_lock ON purchase_order_versions FOR UPDATE TO docuflow_owner USING (true)")

    op.execute(f"GRANT SELECT (id, tenant_id, number, supplier_id, status, sent_version, acknowledged_version, created_at) ON purchase_orders TO {ROLE}")
    op.execute(f"""GRANT SELECT (id, tenant_id, order_id, version_no, status, delivery_address, delivery_terms, payment_terms,
                   expected_delivery, notes, freight, net_total, tax_total, total, change_reason, pdf_storage_key, sent_at)
                   ON purchase_order_versions TO {ROLE}""")
    op.execute(f"""GRANT SELECT (id, tenant_id, version_id, line_no, description, specification, quantity, unit_code, unit_price,
                   discount_pct, tax_rate, amount) ON purchase_order_lines TO {ROLE}""")
    op.execute(f"""CREATE POLICY supplier_read ON purchase_orders FOR SELECT TO {ROLE}
                   USING (tenant_id = {TENANT} AND supplier_id = {SUPPLIER} AND sent_version IS NOT NULL)""")
    # Nested policies are evaluated with the supplier's own row security.
    op.execute(f"""CREATE POLICY supplier_read ON purchase_order_versions FOR SELECT TO {ROLE}
                   USING (tenant_id = {TENANT} AND status IN {FROZEN} AND EXISTS (
                       SELECT 1 FROM purchase_orders o WHERE o.tenant_id = purchase_order_versions.tenant_id
                       AND o.id = purchase_order_versions.order_id))""")
    op.execute(f"""CREATE POLICY supplier_read ON purchase_order_lines FOR SELECT TO {ROLE}
                   USING (tenant_id = {TENANT} AND EXISTS (
                       SELECT 1 FROM purchase_order_versions v WHERE v.tenant_id = purchase_order_lines.tenant_id
                       AND v.id = purchase_order_lines.version_id))""")


def downgrade() -> None:
    for table in ("purchase_order_lines", "purchase_order_versions", "purchase_orders"):
        op.execute(f"DROP POLICY IF EXISTS supplier_read ON {table}")
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
    op.execute("DROP POLICY definer ON purchase_order_versions")
    op.execute("DROP POLICY definer_lock ON purchase_order_versions")
    op.execute("DROP TRIGGER frozen ON purchase_order_lines")
    op.execute("DROP TRIGGER frozen ON purchase_order_versions")
    op.execute("DROP FUNCTION forbid_sent_order_line_change()")
    op.execute("DROP FUNCTION forbid_sent_order_change()")
