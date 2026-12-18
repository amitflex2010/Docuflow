"""Goods received against an order. A posted receipt never changes; it can only be reversed."""
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
REVERSAL = "'{status,reversed_by,reversed_at,reversal_reason}'::text[]"


def upgrade() -> None:
    op.execute("ALTER TABLE purchase_orders ADD COLUMN receipt_status text NOT NULL DEFAULT 'none' "
               "CHECK (receipt_status IN ('none', 'partial', 'full'))")
    op.execute("""
        CREATE TABLE goods_receipts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            order_id uuid NOT NULL,
            number text NOT NULL,
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'posted', 'reversed', 'discarded')),
            received_on date NOT NULL,
            challan_number text,
            notes text,
            override_reason text,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            posted_by uuid REFERENCES users(id) ON DELETE SET NULL,
            posted_at timestamptz,
            reversed_by uuid REFERENCES users(id) ON DELETE SET NULL,
            reversed_at timestamptz,
            reversal_reason text,
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, number),
            FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("""
        CREATE TABLE goods_receipt_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            receipt_id uuid NOT NULL,
            rfq_line_no integer NOT NULL,
            description text NOT NULL,
            unit_code text,
            quantity numeric(18,4) NOT NULL CHECK (quantity > 0),
            UNIQUE (receipt_id, rfq_line_no),
            FOREIGN KEY (tenant_id, receipt_id) REFERENCES goods_receipts (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON goods_receipts (tenant_id, order_id)")
    for table in ("goods_receipts", "goods_receipt_lines"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON goods_receipts TO docuflow_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON goods_receipt_lines TO docuflow_app")
    # The trigger functions read receipts as their owner.
    op.execute("CREATE POLICY definer ON goods_receipts FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer_lock ON goods_receipts FOR UPDATE TO docuflow_owner USING (true)")
    op.execute(f"""
        CREATE FUNCTION forbid_posted_receipt_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        BEGIN
            -- A cascade from a deleted organization or user is not an edit.
            IF OLD.status <> 'draft' AND pg_trigger_depth() = 1 THEN
                IF TG_OP = 'UPDATE' AND OLD.status = 'posted' AND NEW.status = 'reversed'
                   AND to_jsonb(NEW) - {REVERSAL} = to_jsonb(OLD) - {REVERSAL} THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'receipt_immutable';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")
    op.execute("""
        CREATE FUNCTION forbid_posted_receipt_line_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        DECLARE line goods_receipt_lines;
        BEGIN
            line := CASE WHEN TG_OP = 'INSERT' THEN NEW ELSE OLD END;
            PERFORM 1 FROM goods_receipts WHERE id = line.receipt_id FOR SHARE;
            IF pg_trigger_depth() = 1 AND EXISTS (SELECT 1 FROM goods_receipts WHERE id = line.receipt_id AND status <> 'draft') THEN
                RAISE EXCEPTION 'receipt_immutable';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")
    op.execute("CREATE TRIGGER frozen BEFORE UPDATE OR DELETE ON goods_receipts FOR EACH ROW EXECUTE FUNCTION forbid_posted_receipt_change()")
    op.execute("CREATE TRIGGER frozen BEFORE INSERT OR UPDATE OR DELETE ON goods_receipt_lines "
               "FOR EACH ROW EXECUTE FUNCTION forbid_posted_receipt_line_change()")


def downgrade() -> None:
    op.execute("DROP TABLE goods_receipt_lines, goods_receipts")
    op.execute("DROP FUNCTION forbid_posted_receipt_line_change()")
    op.execute("DROP FUNCTION forbid_posted_receipt_change()")
    op.execute("ALTER TABLE purchase_orders DROP COLUMN receipt_status")
