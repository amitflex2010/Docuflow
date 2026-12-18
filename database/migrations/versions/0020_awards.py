"""Supplier awards: the recommendation, its lines, and what each supplier is told."""
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE supplier_awards (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            evaluation_id uuid NOT NULL,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'returned')),
            justification text NOT NULL,
            override_reason text,
            total numeric(18,4) NOT NULL,
            required_permission text NOT NULL,
            snapshot jsonb NOT NULL,
            recommended_by uuid REFERENCES users(id) ON DELETE SET NULL,
            decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
            decided_at timestamptz,
            decision_reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, evaluation_id) REFERENCES quote_evaluations (tenant_id, id))""")
    op.execute("CREATE UNIQUE INDEX one_live_award ON supplier_awards (rfq_id) WHERE status IN ('pending', 'approved')")
    op.execute("CREATE INDEX ON supplier_awards (tenant_id, rfq_id)")
    op.execute("""
        CREATE TABLE supplier_award_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            award_id uuid NOT NULL,
            rfq_line_no integer NOT NULL,
            supplier_id uuid NOT NULL,
            version_id uuid NOT NULL,
            quantity numeric(18,4) NOT NULL,
            unit_code text,
            unit_price numeric(18,4) NOT NULL,
            discount_pct numeric(18,4) NOT NULL,
            tax_rate numeric(18,4) NOT NULL,
            amount numeric(18,4) NOT NULL,
            UNIQUE (award_id, rfq_line_no),
            FOREIGN KEY (tenant_id, award_id) REFERENCES supplier_awards (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id),
            FOREIGN KEY (tenant_id, version_id) REFERENCES supplier_quote_versions (tenant_id, id))""")
    for table in ("supplier_awards", "supplier_award_lines"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON supplier_awards TO docuflow_app")
    op.execute("GRANT SELECT, INSERT ON supplier_award_lines TO docuflow_app")
    # An approved award is what purchase orders are built from: nothing changes it afterwards.
    op.execute("""
        CREATE FUNCTION forbid_approved_award_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status = 'approved' THEN RAISE EXCEPTION 'award_approved'; END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")
    op.execute("""CREATE TRIGGER approved_is_final BEFORE UPDATE OR DELETE ON supplier_awards FOR EACH ROW
                  EXECUTE FUNCTION forbid_approved_award_change()""")
    # The app may only add lines, so that is what has to be stopped once an award is approved.
    op.execute("""
        CREATE FUNCTION forbid_line_on_approved_award() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (SELECT status FROM supplier_awards WHERE id = NEW.award_id) = 'approved' THEN RAISE EXCEPTION 'award_approved'; END IF;
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER approved_is_final BEFORE INSERT ON supplier_award_lines FOR EACH ROW
                  EXECUTE FUNCTION forbid_line_on_approved_award()""")
    op.execute("""ALTER TABLE rfq_supplier_invitations ADD COLUMN outcome text
                  CHECK (outcome IN ('selected', 'not_selected'))""")
    op.execute("GRANT SELECT (outcome) ON rfq_supplier_invitations TO docuflow_supplier")


def downgrade() -> None:
    op.execute("ALTER TABLE rfq_supplier_invitations DROP COLUMN outcome")
    op.execute("DROP TABLE supplier_award_lines, supplier_awards")
    op.execute("DROP FUNCTION forbid_approved_award_change()")
    op.execute("DROP FUNCTION forbid_line_on_approved_award()")
    op.execute("DELETE FROM approval_instances WHERE object_type = 'award'")
    op.execute("DELETE FROM approval_policies WHERE object_type = 'award'")
