"""Emailed single-use links: password reset and invitations."""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No row-level security: a row is reachable only by presenting its token,
    # of which only a hash is stored.
    op.execute("""
        CREATE TABLE email_tokens (
            token_hash text PRIMARY KEY,
            purpose text NOT NULL CHECK (purpose IN ('password_reset', 'invitation')),
            email text NOT NULL,
            user_id uuid REFERENCES users(id) ON DELETE CASCADE,
            tenant_id uuid REFERENCES tenants(id) ON DELETE CASCADE,
            roles text[],
            expires_at timestamptz NOT NULL,
            used_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX ON email_tokens (user_id)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON email_tokens TO docuflow_app")


def downgrade() -> None:
    op.execute("DROP TABLE email_tokens")
