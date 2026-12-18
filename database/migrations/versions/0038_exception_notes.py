"""What people said and attached while resolving a difference. Added to, never edited."""
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE exception_notes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            exception_id uuid NOT NULL,
            user_id uuid REFERENCES users(id) ON DELETE SET NULL,
            kind text NOT NULL CHECK (kind IN ('note', 'assigned', 'accepted')),
            note text NOT NULL,
            filename text,
            content_type text,
            size_bytes bigint,
            storage_key text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, exception_id) REFERENCES match_exceptions (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON exception_notes (tenant_id, exception_id)")
    op.execute("ALTER TABLE exception_notes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE exception_notes FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON exception_notes TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    op.execute("GRANT SELECT, INSERT ON exception_notes TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE exception_notes")
