"""Documents, processing jobs, extraction output and invoices."""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = ("documents", "document_pages", "processing_jobs", "extractions", "invoices", "invoice_items")

# Child rows name their parent by (tenant_id, id): a foreign key check ignores
# row-level security, so the tenant has to be part of the key.
DOCUMENT_FK = "FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE CASCADE"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE documents (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            uploaded_by uuid REFERENCES users(id) ON DELETE SET NULL,
            filename text NOT NULL,
            content_type text NOT NULL,
            extension text NOT NULL,
            size_bytes bigint NOT NULL,
            storage_key text NOT NULL,
            status text NOT NULL CHECK (status IN ('queued', 'processing', 'completed', 'failed', 'waiting')),
            page_count int,
            error text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id)
        )""")
    op.execute("CREATE INDEX ON documents (tenant_id, created_at DESC)")
    op.execute(f"""
        CREATE TABLE document_pages (
            tenant_id uuid NOT NULL,
            document_id uuid NOT NULL,
            page_number int NOT NULL,
            source text NOT NULL CHECK (source IN ('embedded', 'ocr')),
            text text NOT NULL,
            PRIMARY KEY (document_id, page_number),
            {DOCUMENT_FK}
        )""")
    op.execute(f"""
        CREATE TABLE processing_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL,
            document_id uuid NOT NULL,
            status text NOT NULL CHECK (status IN ('queued', 'running', 'retrying', 'succeeded', 'failed', 'waiting')),
            attempts int NOT NULL DEFAULT 0,
            error text,
            locked_until timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            {DOCUMENT_FK}
        )""")
    op.execute("""CREATE UNIQUE INDEX one_active_job ON processing_jobs (document_id)
                  WHERE status IN ('queued', 'running', 'retrying')""")
    op.execute(f"""
        CREATE TABLE extractions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL,
            document_id uuid NOT NULL UNIQUE,
            job_id uuid NOT NULL,
            provider text NOT NULL,
            model text NOT NULL,
            prompt_version text NOT NULL,
            duration_ms int NOT NULL,
            input_tokens int,
            output_tokens int,
            raw jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, job_id) REFERENCES processing_jobs (tenant_id, id) ON DELETE CASCADE,
            {DOCUMENT_FK}
        )""")
    op.execute(f"""
        CREATE TABLE invoices (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL,
            document_id uuid NOT NULL UNIQUE,
            supplier_name text, supplier_gstin text, supplier_address text, supplier_state text,
            buyer_name text, buyer_gstin text, buyer_address text, buyer_state text,
            invoice_number text, invoice_date date, due_date date, po_number text, currency text,
            taxable_amount numeric(18,2), discount numeric(18,2), round_off numeric(18,2),
            cgst numeric(18,2), sgst numeric(18,2), igst numeric(18,2), cess numeric(18,2),
            total numeric(18,2),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            {DOCUMENT_FK}
        )""")
    op.execute("""
        CREATE TABLE invoice_items (
            tenant_id uuid NOT NULL,
            invoice_id uuid NOT NULL,
            line_number int NOT NULL,
            description text, hsn_sac text, unit text,
            quantity numeric(18,4), unit_price numeric(18,4), discount numeric(18,2),
            tax_rate numeric(7,4), line_total numeric(18,2),
            PRIMARY KEY (invoice_id, line_number),
            FOREIGN KEY (tenant_id, invoice_id) REFERENCES invoices (tenant_id, id) ON DELETE CASCADE
        )""")

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO docuflow_app")

    # The one deliberate cross-tenant read: the sweeper needs to find stuck jobs.
    # Only ids leave the function; the caller still has to set a tenant to see rows.
    op.execute("CREATE POLICY sweep ON processing_jobs FOR SELECT TO docuflow_owner USING (true)")
    op.execute("""
        CREATE FUNCTION stale_jobs() RETURNS TABLE (tenant_id uuid, job_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT j.tenant_id, j.id FROM processing_jobs j
            WHERE (j.status IN ('queued', 'retrying') AND j.updated_at < now() - interval '10 minutes')
               OR (j.status = 'running' AND j.locked_until < now())
        $$""")
    op.execute("REVOKE ALL ON FUNCTION stale_jobs() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION stale_jobs() TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION stale_jobs()")
    op.execute("DROP TABLE invoice_items, invoices, extractions, processing_jobs, document_pages, documents")
