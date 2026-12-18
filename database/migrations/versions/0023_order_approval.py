"""Who sent an order for approval: that person may not decide it."""
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE purchase_order_versions ADD COLUMN submitted_by uuid REFERENCES users(id) ON DELETE SET NULL, "
               "ADD COLUMN submitted_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE purchase_order_versions DROP COLUMN submitted_by, DROP COLUMN submitted_at")
    op.execute("DELETE FROM approval_instances WHERE object_type = 'purchase_order'")
    op.execute("DELETE FROM approval_policies WHERE object_type = 'purchase_order'")
