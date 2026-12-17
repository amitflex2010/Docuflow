"""Several roles per member, replacing the single role."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Forced row-level security would hide every row from the migration.
    op.execute("ALTER TABLE tenant_users NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_users ADD COLUMN roles text[]")
    op.execute("""
        UPDATE tenant_users SET roles = ARRAY[CASE role
            WHEN 'accountant' THEN 'accounts_executive'
            WHEN 'approver' THEN 'finance_approver'
            ELSE role END]""")
    op.execute("ALTER TABLE tenant_users ALTER COLUMN roles SET NOT NULL")
    op.execute("ALTER TABLE tenant_users ADD CONSTRAINT has_a_role CHECK (cardinality(roles) > 0)")
    op.execute("ALTER TABLE tenant_users DROP COLUMN role")
    op.execute("ALTER TABLE tenant_users FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE tenant_users NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_users ADD COLUMN role text")
    # Anything with no old equivalent becomes the least powerful old role.
    op.execute("""
        UPDATE tenant_users SET role = CASE roles[1]
            WHEN 'owner' THEN 'owner'
            WHEN 'admin' THEN 'admin'
            WHEN 'accounts_executive' THEN 'accountant'
            ELSE 'approver' END""")
    op.execute("ALTER TABLE tenant_users ALTER COLUMN role SET NOT NULL")
    op.execute("ALTER TABLE tenant_users ADD CONSTRAINT tenant_users_role_check CHECK (role IN ('owner', 'admin', 'accountant', 'approver'))")
    op.execute("ALTER TABLE tenant_users DROP COLUMN roles")
    op.execute("ALTER TABLE tenant_users FORCE ROW LEVEL SECURITY")
