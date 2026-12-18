"""What each organization scores quotes on, and how much each thing weighs."""
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE evaluation_criteria (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            key text NOT NULL,
            name text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('price', 'delivery', 'warranty', 'manual')),
            weight integer NOT NULL CHECK (weight BETWEEN 1 AND 100),
            position integer NOT NULL,
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, key))""")
    op.execute("ALTER TABLE evaluation_criteria ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE evaluation_criteria FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON evaluation_criteria TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    # The list is replaced as a whole; an evaluation keeps its own copy.
    op.execute("GRANT SELECT, INSERT, DELETE ON evaluation_criteria TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE evaluation_criteria")
