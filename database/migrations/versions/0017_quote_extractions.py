"""What the AI read from a supplier's quote file: raw output and the normalized quote kept apart, for the supplier to confirm."""
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
ROLE = "docuflow_supplier"


def upgrade() -> None:
    op.execute("ALTER TABLE quote_attachments ADD UNIQUE (tenant_id, version_id, id)")
    op.execute("""
        CREATE TABLE quote_extractions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            version_id uuid NOT NULL,
            attachment_id uuid NOT NULL,
            supplier_id uuid NOT NULL,
            status text NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'processing', 'extracted', 'needs_review', 'unsupported', 'failed', 'applied')),
            attempts integer NOT NULL DEFAULT 0,
            locked_until timestamptz,
            raw jsonb,
            normalized jsonb,
            issues jsonb NOT NULL DEFAULT '[]'::jsonb,
            model text,
            input_tokens integer,
            output_tokens integer,
            error text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (attachment_id),
            FOREIGN KEY (tenant_id, version_id, attachment_id) REFERENCES quote_attachments (tenant_id, version_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON quote_extractions (tenant_id, version_id)")
    op.execute("ALTER TABLE quote_extractions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE quote_extractions FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON quote_extractions TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON quote_extractions TO docuflow_app")

    # Like stale_jobs(): only ids leave the function, and the caller must still set a tenant to read or change the row.
    op.execute("CREATE POLICY sweep ON quote_extractions FOR SELECT TO docuflow_owner USING (true)")
    op.execute("""
        CREATE FUNCTION stale_quote_extractions() RETURNS TABLE (tenant_id uuid, extraction_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT e.tenant_id, e.id FROM quote_extractions e
            WHERE (e.status = 'queued' AND e.updated_at < now() - interval '10 minutes')
               OR (e.status = 'processing' AND e.locked_until < now())
        $$""")
    op.execute("REVOKE ALL ON FUNCTION stale_quote_extractions() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION stale_quote_extractions() TO docuflow_app")

    # The supplier asks for a reading of its own draft's file, sees the outcome (never the raw model output), and may mark it applied.
    op.execute(f"GRANT SELECT (id, tenant_id, version_id, attachment_id, status, normalized, issues, error) ON quote_extractions TO {ROLE}")
    op.execute(f"GRANT INSERT (id, tenant_id, version_id, attachment_id, supplier_id, status) ON quote_extractions TO {ROLE}")
    op.execute(f"GRANT UPDATE (status) ON quote_extractions TO {ROLE}")
    op.execute(f"CREATE POLICY supplier_read ON quote_extractions FOR SELECT TO {ROLE} USING (tenant_id = {TENANT} AND supplier_id = {SUPPLIER})")
    op.execute(
        f"CREATE POLICY supplier_insert ON quote_extractions FOR INSERT TO {ROLE} WITH CHECK (tenant_id = {TENANT} AND supplier_id = {SUPPLIER} "
        f"AND status IN ('queued', 'unsupported') AND quote_version_editable(version_id))"
    )
    op.execute(
        f"CREATE POLICY supplier_update ON quote_extractions FOR UPDATE TO {ROLE} "
        f"USING (tenant_id = {TENANT} AND supplier_id = {SUPPLIER} AND status IN ('extracted', 'needs_review') AND quote_version_editable(version_id)) "
        f"WITH CHECK (tenant_id = {TENANT} AND supplier_id = {SUPPLIER} AND status = 'applied')"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION stale_quote_extractions()")
    op.execute("DROP TABLE quote_extractions")
    op.execute("ALTER TABLE quote_attachments DROP CONSTRAINT quote_attachments_tenant_id_version_id_id_key")
