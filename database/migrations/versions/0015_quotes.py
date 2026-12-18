"""Supplier quotes: versions that freeze on submit, with the rules enforced by the database."""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SUPPLIER = "NULLIF(current_setting('app.supplier_id', true), '')::uuid"
ROLE = "docuflow_supplier"
TABLES = ("supplier_quotes", "supplier_quote_versions", "supplier_quote_lines", "quote_attachments", "quote_events")


def upgrade() -> None:
    op.execute("ALTER TABLE rfq_supplier_invitations ADD COLUMN revision_until timestamptz, ADD COLUMN revision_reason text")
    op.execute("ALTER TABLE rfq_supplier_invitations ADD UNIQUE (tenant_id, rfq_id, supplier_id)")
    op.execute("""
        CREATE TABLE supplier_quotes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            rfq_id uuid NOT NULL,
            supplier_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (rfq_id, supplier_id),
            FOREIGN KEY (tenant_id, rfq_id, supplier_id) REFERENCES rfq_supplier_invitations (tenant_id, rfq_id, supplier_id))""")
    op.execute("""
        CREATE TABLE supplier_quote_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            quote_id uuid NOT NULL,
            version_no integer NOT NULL,
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'submitted')),
            currency text NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
            valid_until date,
            delivery_days integer CHECK (delivery_days BETWEEN 0 AND 3650),
            warranty_months integer CHECK (warranty_months BETWEEN 0 AND 600),
            payment_terms text,
            freight numeric(18,4) NOT NULL DEFAULT 0 CHECK (freight >= 0 AND freight < 1000000000000),
            notes text,
            edit_version integer NOT NULL DEFAULT 1,
            subtotal numeric(18,2),
            tax_total numeric(18,2),
            grand_total numeric(18,2),
            submitted_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (quote_id, version_no),
            CHECK ((status = 'submitted') = (submitted_at IS NOT NULL)),
            FOREIGN KEY (tenant_id, quote_id) REFERENCES supplier_quotes (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE UNIQUE INDEX one_open_draft ON supplier_quote_versions (quote_id) WHERE status = 'draft'")
    op.execute("""
        CREATE TABLE supplier_quote_lines (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            version_id uuid NOT NULL,
            rfq_line_no integer NOT NULL,
            description text NOT NULL,
            spec_response text,
            quantity numeric(18,4) CHECK (quantity > 0 AND quantity < 1000000000),
            unit_code text,
            unit_price numeric(18,4) CHECK (unit_price >= 0 AND unit_price < 1000000000000),
            discount_pct numeric(7,4) NOT NULL DEFAULT 0 CHECK (discount_pct BETWEEN 0 AND 100),
            tax_rate numeric(7,4) NOT NULL DEFAULT 0 CHECK (tax_rate BETWEEN 0 AND 100),
            line_delivery_days integer CHECK (line_delivery_days BETWEEN 0 AND 3650),
            no_bid boolean NOT NULL DEFAULT false,
            UNIQUE (version_id, rfq_line_no),
            FOREIGN KEY (tenant_id, version_id) REFERENCES supplier_quote_versions (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("""
        CREATE TABLE quote_attachments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            version_id uuid NOT NULL,
            filename text NOT NULL,
            content_type text NOT NULL,
            size_bytes bigint NOT NULL,
            storage_key text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, version_id) REFERENCES supplier_quote_versions (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("""
        CREATE TABLE quote_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            quote_id uuid NOT NULL,
            version_id uuid,
            kind text NOT NULL,
            detail jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, quote_id) REFERENCES supplier_quotes (tenant_id, id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX ON supplier_quote_lines (tenant_id, version_id)")
    op.execute("CREATE INDEX ON quote_attachments (tenant_id, version_id)")
    op.execute("CREATE INDEX ON quote_events (tenant_id, quote_id, created_at)")
    op.execute("CREATE INDEX ON supplier_quotes (tenant_id, rfq_id)")

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {table} TO docuflow_app USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO docuflow_app")

    # ---- functions the rules are written in (SECURITY DEFINER, like the other cross-organization helpers) ----------
    op.execute(f"""
        CREATE FUNCTION quote_may_edit(p_rfq uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (
                SELECT 1 FROM rfq_supplier_invitations i
                JOIN rfqs r ON r.tenant_id = i.tenant_id AND r.id = i.rfq_id
                WHERE i.tenant_id = {TENANT} AND i.supplier_id = {SUPPLIER} AND i.rfq_id = p_rfq
                  AND i.status <> 'declined'
                  AND ((r.status = 'published' AND r.deadline > now())
                       OR (r.status IN ('published', 'closed') AND i.revision_until > now())))
        $$""")
    op.execute(f"""
        CREATE FUNCTION quote_version_editable(p_version uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (
                SELECT 1 FROM supplier_quote_versions v
                JOIN supplier_quotes q ON q.tenant_id = v.tenant_id AND q.id = v.quote_id
                WHERE v.id = p_version AND v.status = 'draft' AND v.tenant_id = {TENANT} AND q.supplier_id = {SUPPLIER}
                  AND quote_may_edit(q.rfq_id))
        $$""")
    op.execute(f"""
        CREATE FUNCTION quote_may_start(p_quote uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (SELECT 1 FROM supplier_quotes q WHERE q.id = p_quote AND q.tenant_id = {TENANT}
                           AND q.supplier_id = {SUPPLIER} AND quote_may_edit(q.rfq_id))
        $$""")
    op.execute("""
        CREATE FUNCTION submit_quote_version(p_version uuid) RETURNS timestamptz
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE
            v record;
            stamp timestamptz := now();
            sub numeric; tax numeric; changed integer;
        BEGIN
            -- Lock the version first: a save or an upload committing now finishes before anything is read below, and one that
            -- starts later waits here. (Each statement of this function sees what has been committed by then.)
            PERFORM 1 FROM supplier_quote_versions
             WHERE id = p_version AND tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid FOR UPDATE;
            SELECT ver.id, ver.tenant_id, ver.status, ver.valid_until, ver.delivery_days, ver.freight, qt.id AS quote_id,
                   qt.rfq_id, qt.supplier_id INTO v
            FROM supplier_quote_versions ver
            JOIN supplier_quotes qt ON qt.tenant_id = ver.tenant_id AND qt.id = ver.quote_id
            WHERE ver.id = p_version
              AND ver.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
              AND qt.supplier_id = NULLIF(current_setting('app.supplier_id', true), '')::uuid;
            IF NOT FOUND THEN RAISE EXCEPTION 'quote_not_found'; END IF;
            IF v.status <> 'draft' THEN RAISE EXCEPTION 'quote_already_submitted'; END IF;
            IF NOT quote_may_edit(v.rfq_id) THEN RAISE EXCEPTION 'quote_closed'; END IF;
            IF v.valid_until IS NULL OR v.delivery_days IS NULL THEN RAISE EXCEPTION 'quote_incomplete_header'; END IF;
            -- Validity is a calendar date in India, where these buyers are.
            IF v.valid_until < (now() AT TIME ZONE 'Asia/Kolkata')::date THEN RAISE EXCEPTION 'quote_validity_past'; END IF;
            IF EXISTS (SELECT 1 FROM supplier_quote_lines l WHERE l.version_id = v.id AND NOT EXISTS (
                    SELECT 1 FROM rfq_lines rl WHERE rl.tenant_id = v.tenant_id AND rl.rfq_id = v.rfq_id AND rl.line_no = l.rfq_line_no)) THEN
                RAISE EXCEPTION 'quote_unknown_line';
            END IF;
            IF EXISTS (SELECT 1 FROM supplier_quote_lines l WHERE l.version_id = v.id AND NOT l.no_bid
                       AND (l.quantity IS NULL OR l.unit_price IS NULL)) THEN
                RAISE EXCEPTION 'quote_incomplete_line';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM supplier_quote_lines l WHERE l.version_id = v.id AND NOT l.no_bid) THEN
                RAISE EXCEPTION 'quote_no_priced_line';
            END IF;
            -- Each line is rounded to 2 decimals (half up) before it is added, and so is its tax.
            SELECT COALESCE(sum(x.net), 0), COALESCE(sum(round(x.net * x.tax_rate / 100, 2)), 0) INTO sub, tax
            FROM (SELECT round(l.quantity * l.unit_price * (1 - l.discount_pct / 100), 2) AS net, l.tax_rate
                  FROM supplier_quote_lines l WHERE l.version_id = v.id AND NOT l.no_bid) x;
            UPDATE supplier_quote_versions
               SET status = 'submitted', submitted_at = stamp, subtotal = sub, tax_total = tax,
                   grand_total = round(sub + tax + v.freight, 2)
             WHERE id = v.id AND status = 'draft';
            -- Two submits at once: the second waits on the row, then finds it no longer a draft.
            GET DIAGNOSTICS changed = ROW_COUNT;
            IF changed = 0 THEN RAISE EXCEPTION 'quote_already_submitted'; END IF;
            UPDATE rfq_supplier_invitations SET status = 'responded'
             WHERE tenant_id = v.tenant_id AND rfq_id = v.rfq_id AND supplier_id = v.supplier_id;
            INSERT INTO quote_events (tenant_id, quote_id, version_id, kind) VALUES (v.tenant_id, v.quote_id, v.id, 'submitted');
            RETURN stamp;
        END $$""")
    op.execute("""
        CREATE FUNCTION number_quote_version() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        BEGIN
            -- Numbers are the database's to give, so a supplier cannot skip or reuse one.
            SELECT COALESCE(max(version_no), 0) + 1 INTO NEW.version_no FROM supplier_quote_versions WHERE quote_id = NEW.quote_id;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER number_version BEFORE INSERT ON supplier_quote_versions FOR EACH ROW EXECUTE FUNCTION number_quote_version()")
    op.execute("""
        CREATE FUNCTION forbid_submitted_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp AS $$
        DECLARE frozen boolean;
        BEGIN
            IF TG_TABLE_NAME = 'supplier_quote_versions' THEN
                frozen := OLD.status = 'submitted';
            ELSE
                -- Wait behind a submit of this version, then read what it left.
                PERFORM 1 FROM supplier_quote_versions WHERE id = OLD.version_id FOR SHARE;
                SELECT status = 'submitted' INTO frozen FROM supplier_quote_versions WHERE id = OLD.version_id;
            END IF;
            -- A cascade from a deleted organization is not a change to a quote.
            IF frozen AND pg_trigger_depth() = 1 THEN RAISE EXCEPTION 'quote_immutable'; END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$""")
    op.execute("CREATE FUNCTION forbid_late_quote_line() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER "
               "SET search_path = public, pg_temp AS $$ BEGIN "
               "PERFORM 1 FROM supplier_quote_versions WHERE id = NEW.version_id FOR SHARE; "
               "IF (SELECT status FROM supplier_quote_versions WHERE id = NEW.version_id) = 'submitted' THEN RAISE EXCEPTION 'quote_immutable'; END IF; "
               "RETURN NEW; END $$")
    for table in ("supplier_quote_versions", "supplier_quote_lines", "quote_attachments"):
        op.execute(f"CREATE TRIGGER frozen BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION forbid_submitted_change()")
    for table in ("supplier_quote_lines", "quote_attachments"):
        op.execute(f"CREATE TRIGGER frozen_insert BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION forbid_late_quote_line()")
    for fn in ("quote_may_edit(uuid)", "quote_version_editable(uuid)", "quote_may_start(uuid)", "submit_quote_version(uuid)"):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {ROLE}")
    # (Trigger functions are not granted to anyone.)

    # ---- what the definer functions (run as the owner role) may touch -----------------------------------------------
    op.execute("CREATE POLICY definer ON supplier_quotes FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer ON supplier_quote_versions FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer_update ON supplier_quote_versions FOR UPDATE TO docuflow_owner USING (status = 'draft') WITH CHECK (status = 'submitted')")
    op.execute("CREATE POLICY definer ON supplier_quote_lines FOR SELECT TO docuflow_owner USING (true)")
    op.execute("CREATE POLICY definer ON quote_events FOR INSERT TO docuflow_owner WITH CHECK (true)")
    op.execute("""CREATE POLICY definer_update ON rfq_supplier_invitations FOR UPDATE TO docuflow_owner
                  USING (status IN ('invited', 'viewed', 'responded')) WITH CHECK (status = 'responded')""")
    op.execute("CREATE POLICY definer ON rfq_lines FOR SELECT TO docuflow_owner USING (true)")

    # ---- the supplier role: its own rows only, drafts only, while the RFQ accepts quotes -----------------------------
    own = f"tenant_id = {TENANT}"
    op.execute(f"GRANT SELECT (id, tenant_id, rfq_id, supplier_id, created_at), INSERT (id, tenant_id, rfq_id, supplier_id) ON supplier_quotes TO {ROLE}")
    op.execute(f"CREATE POLICY supplier_read ON supplier_quotes FOR SELECT TO {ROLE} USING ({own} AND supplier_id = {SUPPLIER})")
    op.execute(
        f"CREATE POLICY supplier_insert ON supplier_quotes FOR INSERT TO {ROLE} "
        f"WITH CHECK ({own} AND supplier_id = {SUPPLIER} AND quote_may_edit(rfq_id))"
    )
    op.execute(f"""GRANT SELECT (id, tenant_id, quote_id, version_no, status, currency, valid_until, delivery_days, warranty_months,
                   payment_terms, freight, notes, edit_version, subtotal, tax_total, grand_total, submitted_at, created_at)
                   ON supplier_quote_versions TO {ROLE}""")
    op.execute(f"""GRANT INSERT (id, tenant_id, quote_id, valid_until, delivery_days, warranty_months, payment_terms, freight, notes)
                   ON supplier_quote_versions TO {ROLE}""")
    op.execute(f"""GRANT UPDATE (valid_until, delivery_days, warranty_months, payment_terms, freight, notes, edit_version)
                   ON supplier_quote_versions TO {ROLE}""")
    op.execute(
        f"CREATE POLICY supplier_read ON supplier_quote_versions FOR SELECT TO {ROLE} USING ({own} AND "
        f"EXISTS (SELECT 1 FROM supplier_quotes q WHERE q.tenant_id = supplier_quote_versions.tenant_id AND q.id = supplier_quote_versions.quote_id))"
    )
    op.execute(f"CREATE POLICY supplier_insert ON supplier_quote_versions FOR INSERT TO {ROLE} WITH CHECK ({own} AND quote_may_start(quote_id))")
    op.execute(
        f"CREATE POLICY supplier_update ON supplier_quote_versions FOR UPDATE TO {ROLE} "
        f"USING ({own} AND quote_version_editable(id)) WITH CHECK ({own} AND quote_version_editable(id))"
    )
    cols = "id, tenant_id, version_id, rfq_line_no, description, spec_response, quantity, unit_code, unit_price, discount_pct, tax_rate, line_delivery_days, no_bid"
    op.execute(f"GRANT SELECT ({cols}), INSERT ({cols}) ON supplier_quote_lines TO {ROLE}")
    op.execute(f"""GRANT UPDATE (description, spec_response, quantity, unit_code, unit_price, discount_pct, tax_rate, line_delivery_days, no_bid)
                   ON supplier_quote_lines TO {ROLE}""")
    op.execute(f"GRANT DELETE ON supplier_quote_lines TO {ROLE}")
    acols = "id, tenant_id, version_id, filename, content_type, size_bytes, storage_key"
    op.execute(f"GRANT SELECT ({acols}, created_at), INSERT ({acols}) ON quote_attachments TO {ROLE}")
    op.execute(f"GRANT DELETE ON quote_attachments TO {ROLE}")
    op.execute(f"GRANT INSERT (id, tenant_id, quote_id, version_id, kind, detail) ON quote_events TO {ROLE}")
    for table in ("supplier_quote_lines", "quote_attachments"):
        op.execute(
            f"CREATE POLICY supplier_read ON {table} FOR SELECT TO {ROLE} USING ({own} AND "
            f"EXISTS (SELECT 1 FROM supplier_quote_versions v WHERE v.tenant_id = {table}.tenant_id AND v.id = {table}.version_id))"
        )
        op.execute(f"CREATE POLICY supplier_insert ON {table} FOR INSERT TO {ROLE} WITH CHECK ({own} AND quote_version_editable(version_id))")
        op.execute(f"CREATE POLICY supplier_delete ON {table} FOR DELETE TO {ROLE} USING ({own} AND quote_version_editable(version_id))")
    op.execute(f"CREATE POLICY supplier_update ON supplier_quote_lines FOR UPDATE TO {ROLE} USING ({own} AND quote_version_editable(version_id)) WITH CHECK ({own} AND quote_version_editable(version_id))")
    op.execute(f"CREATE POLICY supplier_insert ON quote_events FOR INSERT TO {ROLE} WITH CHECK ({own} AND EXISTS (SELECT 1 FROM supplier_quotes q WHERE q.tenant_id = quote_events.tenant_id AND q.id = quote_events.quote_id))")
    # The portal now also reads when a revision window ends.
    op.execute(f"GRANT SELECT (revision_until) ON rfq_supplier_invitations TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE SELECT (revision_until) ON rfq_supplier_invitations FROM {ROLE}")
    op.execute("DROP POLICY definer_update ON rfq_supplier_invitations")
    op.execute("DROP POLICY definer ON rfq_lines")
    op.execute("DROP TABLE quote_events, quote_attachments, supplier_quote_lines, supplier_quote_versions, supplier_quotes")
    op.execute("DROP FUNCTION submit_quote_version(uuid), quote_may_start(uuid), quote_version_editable(uuid), quote_may_edit(uuid)")
    op.execute("DROP FUNCTION number_quote_version(), forbid_submitted_change(), forbid_late_quote_line()")
    op.execute("ALTER TABLE rfq_supplier_invitations DROP CONSTRAINT rfq_supplier_invitations_tenant_id_rfq_id_supplier_id_key")
    op.execute("ALTER TABLE rfq_supplier_invitations DROP COLUMN revision_until, DROP COLUMN revision_reason")
