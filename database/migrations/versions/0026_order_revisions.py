"""A revision that is dropped is marked, not deleted, so its approval history stays."""
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def _statuses(values: str) -> None:
    op.execute("ALTER TABLE purchase_order_versions DROP CONSTRAINT purchase_order_versions_status_check")
    op.execute(f"ALTER TABLE purchase_order_versions ADD CONSTRAINT purchase_order_versions_status_check CHECK (status IN ({values}))")


def upgrade() -> None:
    _statuses("'draft', 'approval_pending', 'approved', 'sent', 'superseded', 'discarded'")


def downgrade() -> None:
    op.execute("DELETE FROM purchase_order_versions WHERE status = 'discarded'")
    _statuses("'draft', 'approval_pending', 'approved', 'sent', 'superseded'")
