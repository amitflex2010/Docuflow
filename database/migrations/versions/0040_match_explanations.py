"""AI explanations of a match: exactly what was sent, what came back, and what survived the check."""
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE match_explanations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            document_id uuid NOT NULL,
            payload jsonb NOT NULL,
            payload_hash text NOT NULL,
            status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
            attempts integer NOT NULL DEFAULT 0,
            statements jsonb NOT NULL DEFAULT '[]'::jsonb,
            dropped integer NOT NULL DEFAULT 0,
            raw jsonb,
            model text,
            prompt_version text,
            input_tokens integer,
            output_tokens integer,
            duration_ms integer,
            error text,
            locked_until timestamptz,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON match_explanations (tenant_id, document_id, created_at)")
    op.execute("ALTER TABLE match_explanations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE match_explanations FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON match_explanations TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON match_explanations TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE match_explanations")
