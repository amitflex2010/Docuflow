"""Invoice lines paired with order lines, the results of matching, and the differences found."""
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
KEYS = """tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            document_id uuid NOT NULL,"""
DOCUMENT = "FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE CASCADE"


def _guard(table: str, grants: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute(f"GRANT {grants} ON {table} TO docuflow_app")


def upgrade() -> None:
    op.execute("ALTER TABLE invoice_items ADD COLUMN order_line integer, ADD COLUMN is_freight boolean NOT NULL DEFAULT false")
    op.execute("ALTER TABLE documents ADD COLUMN match_status text CHECK (match_status IN ('matched', 'exception'))")
    op.execute(f"""
        CREATE TABLE match_results (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            {KEYS}
            order_id uuid NOT NULL,
            status text NOT NULL CHECK (status IN ('matched', 'exception', 'approved')),
            policy_version integer NOT NULL,
            input_hash text NOT NULL,
            snapshot jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            {DOCUMENT},
            FOREIGN KEY (tenant_id, order_id) REFERENCES purchase_orders (tenant_id, id))""")
    op.execute("CREATE INDEX ON match_results (tenant_id, document_id, created_at)")
    _guard("match_results", "SELECT, INSERT")
    op.execute(f"""
        CREATE TABLE match_exceptions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            {KEYS}
            key text NOT NULL,
            type text NOT NULL,
            line integer NOT NULL,
            message text NOT NULL,
            acceptable boolean NOT NULL,
            team text NOT NULL CHECK (team IN ('accounts', 'purchase', 'warehouse', 'qc')),
            fingerprint text NOT NULL,
            status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'accepted', 'closed')),
            decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
            decided_note text,
            decided_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, document_id, key),
            {DOCUMENT})""")
    _guard("match_exceptions", "SELECT, INSERT, UPDATE")


def downgrade() -> None:
    op.execute("DROP TABLE match_exceptions")
    op.execute("DROP TABLE match_results")
    op.execute("ALTER TABLE documents DROP COLUMN match_status")
    op.execute("ALTER TABLE invoice_items DROP COLUMN order_line, DROP COLUMN is_freight")
