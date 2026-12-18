"""Questions from suppliers about an RFQ, and the buyer's answers (private or shared with every invited supplier)."""
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
ROLE = "docuflow_supplier"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE rfq_clarifications (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            supplier_id uuid NOT NULL,
            question text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 1000),
            asked_at timestamptz NOT NULL DEFAULT now(),
            answer text CHECK (answer IS NULL OR char_length(answer) BETWEEN 1 AND 4000),
            answered_by uuid REFERENCES users(id) ON DELETE SET NULL,
            answered_at timestamptz,
            share_with_all boolean NOT NULL DEFAULT false,
            UNIQUE (tenant_id, id),
            CHECK ((answer IS NULL) = (answered_at IS NULL)),
            CHECK (answer IS NOT NULL OR NOT share_with_all),
            FOREIGN KEY (tenant_id, rfq_id, supplier_id) REFERENCES rfq_supplier_invitations (tenant_id, rfq_id, supplier_id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON rfq_clarifications (tenant_id, rfq_id, asked_at)")
    op.execute("ALTER TABLE rfq_clarifications ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE rfq_clarifications FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON rfq_clarifications TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON rfq_clarifications TO docuflow_app")

    # Does the calling supplier hold an invitation to this RFQ? (the supplier role cannot read other rows of the table itself)
    op.execute(f"""
        CREATE FUNCTION clarification_invited(p_rfq uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (SELECT 1 FROM rfq_supplier_invitations i WHERE i.tenant_id = {TENANT} AND i.supplier_id = {SUPPLIER}
                           AND i.rfq_id = p_rfq AND i.status <> 'declined')
        $$""")
    op.execute("REVOKE ALL ON FUNCTION clarification_invited(uuid) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION clarification_invited(uuid) TO {ROLE}")

    # Own questions, plus answers the buyer shared with everyone invited. Who answered stays internal.
    op.execute(f"GRANT SELECT (id, tenant_id, rfq_id, supplier_id, question, asked_at, answer, answered_at, share_with_all) ON rfq_clarifications TO {ROLE}")
    op.execute(f"GRANT INSERT (id, tenant_id, rfq_id, supplier_id, question) ON rfq_clarifications TO {ROLE}")
    op.execute(
        f"CREATE POLICY supplier_read ON rfq_clarifications FOR SELECT TO {ROLE} USING (tenant_id = {TENANT} AND "
        f"(supplier_id = {SUPPLIER} OR (share_with_all AND answer IS NOT NULL AND clarification_invited(rfq_id))))"
    )
    op.execute(
        f"CREATE POLICY supplier_insert ON rfq_clarifications FOR INSERT TO {ROLE} WITH CHECK (tenant_id = {TENANT} "
        f"AND supplier_id = {SUPPLIER} AND quote_may_edit(rfq_id))"
    )


def downgrade() -> None:
    op.execute("DROP TABLE rfq_clarifications")
    op.execute("DROP FUNCTION clarification_invited(uuid)")
