"""Requests for quotation: header, lines, invited suppliers, an event log and attachments."""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = ("rfqs", "rfq_lines", "rfq_supplier_invitations", "rfq_events", "rfq_attachments")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE rfqs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            number text,
            requisition_id uuid NOT NULL,
            title text NOT NULL,
            specification text,
            delivery_terms text,
            payment_terms text,
            deadline timestamptz,
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'closed', 'cancelled')),
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            published_at timestamptz,
            closed_at timestamptz,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, requisition_id) REFERENCES purchase_requisitions (tenant_id, id))""")
    op.execute("CREATE UNIQUE INDEX rfq_number ON rfqs (tenant_id, number) WHERE number IS NOT NULL")
    op.execute("CREATE INDEX ON rfqs (tenant_id, requisition_id)")
    op.execute("CREATE INDEX ON rfqs (tenant_id, status, deadline)")
    op.execute("""
        CREATE TABLE rfq_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            line_no integer NOT NULL,
            source_line_no integer,
            item_id uuid,
            description text NOT NULL,
            quantity numeric(18,4) NOT NULL CHECK (quantity > 0 AND quantity < 1000000000),
            unit_id uuid NOT NULL,
            specification text,
            UNIQUE (rfq_id, line_no),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id),
            FOREIGN KEY (tenant_id, unit_id) REFERENCES units (tenant_id, id))""")
    op.execute("""
        CREATE TABLE rfq_supplier_invitations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            supplier_id uuid NOT NULL,
            contact_id uuid REFERENCES supplier_contacts(id) ON DELETE SET NULL,
            contact_email text NOT NULL,
            status text NOT NULL DEFAULT 'invited' CHECK (status IN ('invited', 'viewed', 'declined', 'responded')),
            invited_at timestamptz,
            viewed_at timestamptz,
            reminded_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (rfq_id, supplier_id),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id))""")
    op.execute("""
        CREATE TABLE rfq_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            invitation_id uuid,
            kind text NOT NULL,
            detail jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON rfq_events (tenant_id, rfq_id, created_at)")
    op.execute("""
        CREATE TABLE rfq_attachments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            filename text NOT NULL,
            content_type text NOT NULL,
            size_bytes bigint NOT NULL,
            storage_key text NOT NULL,
            uploaded_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, rfq_id) REFERENCES rfqs (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON rfq_attachments (tenant_id, rfq_id)")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE rfq_attachments, rfq_events, rfq_supplier_invitations, rfq_lines, rfqs")
