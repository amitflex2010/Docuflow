"""Supplier portal identities, and the functions the portal role may call."""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    # The supplier role is created outside migrations (it needs a superuser): see README.
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'docuflow_supplier') THEN
                RAISE EXCEPTION 'The database role docuflow_supplier does not exist. See "Supplier portal role" in the README.';
            END IF;
        END $$""")

    op.execute("ALTER TABLE email_tokens ADD COLUMN supplier_id uuid")
    op.execute("ALTER TABLE email_tokens DROP CONSTRAINT email_tokens_purpose_check")
    op.execute(
        "ALTER TABLE email_tokens ADD CONSTRAINT email_tokens_purpose_check "
        "CHECK (purpose IN ('password_reset', 'invitation', 'supplier_invitation'))"
    )

    op.execute("""
        CREATE TABLE supplier_users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            supplier_id uuid NOT NULL,
            email text NOT NULL UNIQUE,
            full_name text NOT NULL,
            password_hash text NOT NULL,
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers (tenant_id, id))""")
    op.execute("""
        CREATE TABLE supplier_sessions (
            token_hash text PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            supplier_user_id uuid NOT NULL,
            expires_at timestamptz NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, supplier_user_id) REFERENCES supplier_users (tenant_id, id) ON DELETE CASCADE)""")
    for table in ("supplier_users", "supplier_sessions"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
    # The definer functions below run as the owner and must see across organizations:
    # a sign-in or a session arrives knowing nothing but an address or a token.
    op.execute("CREATE POLICY definer ON supplier_users FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer ON supplier_sessions FOR ALL TO docuflow_owner USING (true) WITH CHECK (true)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON supplier_users TO docuflow_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON supplier_sessions TO docuflow_app")

    op.execute("""
        CREATE FUNCTION supplier_login_lookup(p_email text)
        RETURNS TABLE (id uuid, tenant_id uuid, supplier_id uuid, password_hash text, active boolean)
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT u.id, u.tenant_id, u.supplier_id, u.password_hash, u.active
            FROM supplier_users u WHERE u.email = p_email
        $$""")
    op.execute("""
        CREATE FUNCTION supplier_session_lookup(p_hash text)
        RETURNS TABLE (supplier_user_id uuid, tenant_id uuid, supplier_id uuid, buyer_name text, supplier_name text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE sess record;
        BEGIN
            SELECT ss.tenant_id AS t, u.id AS uid, u.supplier_id AS sid INTO sess
            FROM supplier_sessions ss
            JOIN supplier_users u ON u.tenant_id = ss.tenant_id AND u.id = ss.supplier_user_id
            WHERE ss.token_hash = p_hash AND ss.expires_at > now() AND u.active;
            IF NOT FOUND THEN RETURN; END IF;
            -- Names live in tables that are tenant-scoped: scope this transaction to the session's own tenant.
            PERFORM set_config('app.tenant_id', sess.t::text, true);
            RETURN QUERY
                SELECT sess.uid, sess.t, sess.sid, o.name, s.name
                FROM tenants o JOIN suppliers s ON s.tenant_id = o.id
                WHERE o.id = sess.t AND s.id = sess.sid;
        END $$""")
    op.execute("""
        CREATE FUNCTION supplier_session_end(p_hash text) RETURNS void
        LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            DELETE FROM supplier_sessions WHERE token_hash = p_hash
        $$""")
    for fn, role in (
        ("supplier_login_lookup(text)", "docuflow_app"),
        ("supplier_session_lookup(text)", "docuflow_supplier"),
        ("supplier_session_end(text)", "docuflow_supplier"),
    ):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {role}")


def downgrade() -> None:
    op.execute("DROP FUNCTION supplier_session_end(text), supplier_session_lookup(text), supplier_login_lookup(text)")
    op.execute("DROP TABLE supplier_sessions, supplier_users")
    op.execute("DELETE FROM email_tokens WHERE purpose = 'supplier_invitation'")
    op.execute("ALTER TABLE email_tokens DROP CONSTRAINT email_tokens_purpose_check")
    op.execute("ALTER TABLE email_tokens ADD CONSTRAINT email_tokens_purpose_check CHECK (purpose IN ('password_reset', 'invitation'))")
    op.execute("ALTER TABLE email_tokens DROP COLUMN supplier_id")
