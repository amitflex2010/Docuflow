"""Evaluation of a closed RFQ: two new RFQ states, and the record of which quote versions were judged."""
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
ROLE = "docuflow_supplier"


def _supplier_policies(header: str, detail: str) -> None:
    """Which RFQ states a supplier can still see. Its write rules list only published and closed, so they need no change."""
    op.execute("DROP POLICY supplier_read ON rfqs")
    op.execute(f"""
        CREATE POLICY supplier_read ON rfqs FOR SELECT TO {ROLE}
        USING (tenant_id = {TENANT} AND status IN ({header})
               AND EXISTS (SELECT 1 FROM rfq_supplier_invitations i WHERE i.tenant_id = rfqs.tenant_id AND i.rfq_id = rfqs.id))""")
    for table in ("rfq_lines", "rfq_attachments"):
        op.execute(f"DROP POLICY supplier_read ON {table}")
        op.execute(f"""
            CREATE POLICY supplier_read ON {table} FOR SELECT TO {ROLE}
            USING (tenant_id = {TENANT} AND EXISTS (
                SELECT 1 FROM rfqs r WHERE r.tenant_id = {table}.tenant_id AND r.id = {table}.rfq_id
                AND r.status IN ({detail})))""")


def upgrade() -> None:
    op.execute("ALTER TABLE rfqs DROP CONSTRAINT rfqs_status_check")
    op.execute("""ALTER TABLE rfqs ADD CONSTRAINT rfqs_status_check
                  CHECK (status IN ('draft', 'published', 'closed', 'evaluation', 'awarded', 'cancelled'))""")
    _supplier_policies("'published', 'closed', 'evaluation', 'awarded', 'cancelled'", "'published', 'closed', 'evaluation', 'awarded'")

    op.execute("""
        CREATE TABLE quote_evaluations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            versions jsonb NOT NULL,
            criteria jsonb NOT NULL DEFAULT '[]'::jsonb,
            manual_scores jsonb NOT NULL DEFAULT '{}'::jsonb,
            active boolean NOT NULL DEFAULT true,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE UNIQUE INDEX one_active_evaluation ON quote_evaluations (rfq_id) WHERE active")
    op.execute("CREATE INDEX ON quote_evaluations (tenant_id, rfq_id)")
    op.execute("ALTER TABLE quote_evaluations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE quote_evaluations FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON quote_evaluations TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON quote_evaluations TO docuflow_app")

    # A submit waits behind the start of an evaluation, then finds the request taken. The owner may lock an RFQ row
    # for this, and change nothing (WITH CHECK false).
    op.execute("CREATE POLICY definer_lock ON rfqs FOR UPDATE TO docuflow_owner USING (true) WITH CHECK (false)")
    op.execute("""
        CREATE FUNCTION forbid_submit_under_evaluation() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        DECLARE rfq uuid;
        BEGIN
            SELECT q.rfq_id INTO rfq FROM supplier_quotes q WHERE q.id = NEW.quote_id;
            PERFORM 1 FROM rfqs WHERE id = rfq FOR SHARE;
            IF (SELECT status FROM rfqs WHERE id = rfq) IN ('evaluation', 'awarded') THEN RAISE EXCEPTION 'quote_closed'; END IF;
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER not_under_evaluation BEFORE UPDATE ON supplier_quote_versions FOR EACH ROW
                  WHEN (OLD.status = 'draft' AND NEW.status = 'submitted') EXECUTE FUNCTION forbid_submit_under_evaluation()""")


def downgrade() -> None:
    op.execute("DROP TRIGGER not_under_evaluation ON supplier_quote_versions")
    op.execute("DROP FUNCTION forbid_submit_under_evaluation()")
    op.execute("DROP POLICY definer_lock ON rfqs")
    op.execute("DROP TABLE quote_evaluations")
    op.execute("UPDATE rfqs SET status = 'closed' WHERE status IN ('evaluation', 'awarded')")
    op.execute("ALTER TABLE rfqs DROP CONSTRAINT rfqs_status_check")
    op.execute("ALTER TABLE rfqs ADD CONSTRAINT rfqs_status_check CHECK (status IN ('draft', 'published', 'closed', 'cancelled'))")
    _supplier_policies("'published', 'closed', 'cancelled'", "'published', 'closed'")
