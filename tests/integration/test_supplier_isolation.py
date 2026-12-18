import uuid
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core import security
from app.core.config import settings
from app.core.db import SessionLocal, set_context
from app.services import supplier_accounts as accounts, tokens

INTERNAL_TABLES = [
    "purchase_requisitions", "suppliers", "supplier_contacts", "users", "sessions", "tenants", "tenant_users",
    "supplier_users", "supplier_sessions", "email_tokens", "documents", "audit_logs", "approval_tasks", "items",
]


def invite(owner_side, email, tenant_id, supplier_id):
    with SessionLocal() as db:
        token = tokens.issue(db, tokens.SUPPLIER_INVITATION, email, timedelta(days=7), tenant_id=tenant_id, supplier_id=supplier_id)
        db.commit()
    return token


def join(token, name="Ravi", password="correct horse battery"):
    with SessionLocal() as db:
        return accounts.create_from_invitation(db, token, name, password)


def test_supplier_role_cannot_read_any_internal_table(supplier_engine, migrated):
    for table in INTERNAL_TABLES:
        with supplier_engine.connect() as c:
            with pytest.raises(DBAPIError) as raised:
                c.execute(text(f"select count(*) from {table}"))
        assert "permission denied" in str(raised.value), table


EXPECTED = {
    ("delivery_notices", "SELECT"): {"id", "tenant_id", "order_id", "challan_number", "dispatched_on", "expected_on", "transporter", "notes", "created_at"},
    ("delivery_notice_lines", "SELECT"): {"id", "tenant_id", "notice_id", "rfq_line_no", "description", "unit_code", "quantity"},
    ("rfqs", "SELECT"): {"id", "tenant_id", "number", "title", "specification", "delivery_terms", "payment_terms", "deadline", "status", "published_at", "closed_at"},
    ("rfq_lines", "SELECT"): {"id", "tenant_id", "rfq_id", "line_no", "description", "quantity", "unit_code", "specification"},
    ("rfq_supplier_invitations", "SELECT"): {"id", "tenant_id", "rfq_id", "supplier_id", "status", "invited_at", "viewed_at", "revision_until", "outcome"},
    ("rfq_supplier_invitations", "UPDATE"): {"status", "viewed_at"},
    ("rfq_attachments", "SELECT"): {"id", "tenant_id", "rfq_id", "filename", "content_type", "size_bytes", "storage_key"},
    ("supplier_quotes", "SELECT"): {"id", "tenant_id", "rfq_id", "supplier_id", "created_at"},
    ("supplier_quotes", "INSERT"): {"id", "tenant_id", "rfq_id", "supplier_id"},
    ("supplier_quote_versions", "SELECT"): {
        "id", "tenant_id", "quote_id", "version_no", "status", "currency", "valid_until", "delivery_days", "warranty_months",
        "payment_terms", "freight", "notes", "edit_version", "subtotal", "tax_total", "grand_total", "submitted_at", "created_at",
    },
    ("supplier_quote_versions", "INSERT"): {"id", "tenant_id", "quote_id", "valid_until", "delivery_days", "warranty_months", "payment_terms", "freight", "notes"},
    ("supplier_quote_versions", "UPDATE"): {"valid_until", "delivery_days", "warranty_months", "payment_terms", "freight", "notes", "edit_version"},
    ("supplier_quote_lines", "SELECT"): {
        "id", "tenant_id", "version_id", "rfq_line_no", "description", "spec_response", "quantity", "unit_code", "unit_price",
        "discount_pct", "tax_rate", "line_delivery_days", "no_bid",
    },
    ("supplier_quote_lines", "INSERT"): {
        "id", "tenant_id", "version_id", "rfq_line_no", "description", "spec_response", "quantity", "unit_code", "unit_price",
        "discount_pct", "tax_rate", "line_delivery_days", "no_bid",
    },
    ("supplier_quote_lines", "UPDATE"): {
        "description", "spec_response", "quantity", "unit_code", "unit_price", "discount_pct", "tax_rate", "line_delivery_days", "no_bid",
    },
    ("quote_attachments", "SELECT"): {"id", "tenant_id", "version_id", "filename", "content_type", "size_bytes", "storage_key", "created_at"},
    ("quote_attachments", "INSERT"): {"id", "tenant_id", "version_id", "filename", "content_type", "size_bytes", "storage_key"},
    ("quote_events", "INSERT"): {"id", "tenant_id", "quote_id", "version_id", "kind", "detail"},
    # Who answered stays internal.
    ("rfq_clarifications", "SELECT"): {"id", "tenant_id", "rfq_id", "supplier_id", "question", "asked_at", "answer", "answered_at", "share_with_all"},
    ("rfq_clarifications", "INSERT"): {"id", "tenant_id", "rfq_id", "supplier_id", "question"},
    # What the AI read: the outcome, never the raw model output.
    ("quote_extractions", "SELECT"): {"id", "tenant_id", "version_id", "attachment_id", "status", "normalized", "issues", "error"},
    ("quote_extractions", "INSERT"): {"id", "tenant_id", "version_id", "attachment_id", "supplier_id", "status"},
    ("quote_extractions", "UPDATE"): {"status"},
    # Purchase orders: no award or RFQ ids, no creator, no approval fields. Answers go through a function.
    ("purchase_orders", "SELECT"): {"id", "tenant_id", "number", "supplier_id", "status", "sent_version", "acknowledged_version", "created_at"},
    ("purchase_order_versions", "SELECT"): {
        "id", "tenant_id", "order_id", "version_no", "status", "delivery_address", "delivery_terms", "payment_terms", "expected_delivery",
        "notes", "freight", "net_total", "tax_total", "total", "change_reason", "pdf_storage_key", "sent_at",
    },
    ("purchase_order_lines", "SELECT"): {
        "id", "tenant_id", "version_id", "line_no", "description", "specification", "quantity", "unit_code", "unit_price",
        "discount_pct", "tax_rate", "amount",
    },
}
# Rows the supplier may delete: only while a draft, enforced by row policy.
DELETABLE = {"supplier_quote_lines", "quote_attachments"}


def test_supplier_role_has_exactly_the_expected_privileges(owner_engine, migrated):
    """Every column the role can read or write, from the catalogue, against the list above."""
    granted: dict = {}
    with owner_engine.connect() as c:
        columns = c.execute(text(
            "select c.table_name, c.column_name from information_schema.columns c "
            "join information_schema.tables t using (table_schema, table_name) "
            "where c.table_schema = 'public' and t.table_type = 'BASE TABLE'")).all()
        for table, column in columns:
            for privilege in ("SELECT", "INSERT", "UPDATE", "REFERENCES"):
                if c.scalar(text("select has_column_privilege('docuflow_supplier', :t, :c, :p)"), {"t": table, "c": column, "p": privilege}):
                    granted.setdefault((table, privilege), set()).add(column)
        for table in {t for t, _ in columns}:
            for privilege in ("DELETE", "TRUNCATE", "TRIGGER"):
                allowed = privilege == "DELETE" and table in DELETABLE
                assert bool(c.scalar(text("select has_table_privilege('docuflow_supplier', :t, :p)"), {"t": table, "p": privilege})) == allowed, (table, privilege)
    assert granted == EXPECTED


def test_role_is_not_privileged(supplier_engine, migrated):
    with supplier_engine.connect() as c:
        row = c.execute(text("select current_user, rolsuper, rolbypassrls from pg_roles where rolname = current_user")).one()
    assert tuple(row) == ("docuflow_supplier", False, False)


def test_who_may_call_the_definer_functions(owner_engine, migrated):
    sql = "select has_function_privilege(:role, :fn, 'execute')"
    with owner_engine.connect() as c:
        allowed = lambda role, fn: c.scalar(text(sql), {"role": role, "fn": fn})
        assert allowed("docuflow_app", "supplier_login_lookup(text)") is True
        assert allowed("docuflow_supplier", "supplier_login_lookup(text)") is False
        assert allowed("docuflow_supplier", "supplier_session_lookup(text)") is True
        assert allowed("docuflow_app", "supplier_session_lookup(text)") is False
        assert allowed("docuflow_supplier", "supplier_session_end(text)") is True
        assert allowed("docuflow_app", "supplier_session_end(text)") is False
        answer = "respond_to_purchase_order(uuid, integer, text, text, uuid)"
        assert allowed("docuflow_supplier", answer) is True
        assert allowed("docuflow_app", answer) is False
        notice = "notify_dispatch(uuid, text, date, date, text, text, jsonb, uuid)"
        assert allowed("docuflow_supplier", notice) is True
        assert allowed("docuflow_app", notice) is False
        assert allowed("docuflow_supplier", "supplier_order_receipts(uuid)") is True
        assert allowed("docuflow_app", "supplier_order_receipts(uuid)") is False
        submit = "submit_invoice(uuid, uuid, uuid, text, text, text, bigint, text, text, boolean, uuid)"
        for fn in ("supplier_can_invoice(uuid)", submit, "supplier_order_invoices(uuid)"):
            assert allowed("docuflow_supplier", fn) is True
            assert allowed("docuflow_app", fn) is False


def test_an_invitation_creates_one_account_tied_to_its_supplier(supplier):
    tenant_id, supplier_id = supplier["a"]
    user = join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    assert (user.tenant_id, user.supplier_id, user.email) == (tenant_id, supplier_id, "ravi@s.com")


def test_an_invitation_link_works_once(supplier):
    tenant_id, supplier_id = supplier["a"]
    token = invite(None, "ravi@s.com", tenant_id, supplier_id)
    join(token)
    with pytest.raises(accounts.InvalidLink):
        join(token)


def test_a_made_up_or_wrong_purpose_token_is_refused(supplier):
    tenant_id, _ = supplier["a"]
    with pytest.raises(accounts.InvalidLink):
        join("not-a-token")
    with SessionLocal() as db:
        other = tokens.issue(db, tokens.INVITATION, "x@s.com", timedelta(days=1), tenant_id=tenant_id, roles=["auditor"])
        db.commit()
    with pytest.raises(accounts.InvalidLink):
        join(other)


def test_the_same_address_cannot_have_two_supplier_accounts(supplier):
    (ta, sa), (tb, sb) = supplier["a"], supplier["b"]
    join(invite(None, "ravi@s.com", ta, sa))
    with pytest.raises(accounts.AlreadyExists):
        join(invite(None, "ravi@s.com", tb, sb))


def test_an_account_cannot_point_at_another_organizations_supplier(supplier, owner_engine):
    (ta, _), (_, sb) = supplier["a"], supplier["b"]
    with SessionLocal() as db:
        set_context(db, tenant_id=ta)
        with pytest.raises(IntegrityError):
            db.execute(text("insert into supplier_users (tenant_id, supplier_id, email, full_name, password_hash) values (:t, :s, 'x@s.com', 'x', 'x')"), {"t": ta, "s": sb})


def test_accounts_are_invisible_across_organizations(supplier):
    (ta, sa), (tb, _) = supplier["a"], supplier["b"]
    join(invite(None, "ravi@s.com", ta, sa))
    with SessionLocal() as db:
        set_context(db, tenant_id=tb)
        assert db.scalar(text("select count(*) from supplier_users")) == 0
    with SessionLocal() as db:
        assert db.scalar(text("select count(*) from supplier_users")) == 0


def test_signing_in(supplier):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db:
        found = accounts.authenticate(db, "ravi@s.com", "correct horse battery")
        assert (found.tenant_id, found.supplier_id) == (tenant_id, supplier_id)
        assert accounts.authenticate(db, "ravi@s.com", "wrong password here") is None


def test_an_unknown_address_costs_the_same_as_a_wrong_password(supplier, monkeypatch):
    calls = []
    real = security.verify_password
    monkeypatch.setattr(security, "verify_password", lambda h, p: calls.append(1) or real(h, p))
    with SessionLocal() as db:
        assert accounts.authenticate(db, "nobody@s.com", "whatever password") is None
    assert calls == [1]


def test_a_deactivated_account_cannot_sign_in(supplier, owner_engine):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        db.execute(text("update supplier_users set active = false"))
    with SessionLocal() as db:
        assert accounts.authenticate(db, "ravi@s.com", "correct horse battery") is None


def test_a_session_resolves_through_the_supplier_role_only(supplier, supplier_engine, owner_engine):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db:
        identity = accounts.authenticate(db, "ravi@s.com", "correct horse battery")
        token = accounts.start_session(db, identity)
    from sqlalchemy.orm import Session
    with Session(supplier_engine) as db:
        who = accounts.lookup_session(db, token)
        assert (who.tenant_id, who.supplier_id) == (tenant_id, supplier_id)
        assert (who.buyer_name, who.supplier_name) == ("Tenant A", "Supplier a")
        assert accounts.lookup_session(db, "forged") is None
        accounts.end_session(db, token)
        db.commit()
    with Session(supplier_engine) as db:
        assert accounts.lookup_session(db, token) is None


def test_an_expired_session_does_not_resolve(supplier, supplier_engine, owner_engine):
    tenant_id, supplier_id = supplier["a"]
    join(invite(None, "ravi@s.com", tenant_id, supplier_id))
    with SessionLocal() as db:
        token = accounts.start_session(db, accounts.authenticate(db, "ravi@s.com", "correct horse battery"))
    with owner_engine.begin() as c:
        c.execute(text("update supplier_sessions set expires_at = now() - interval '1 minute'"))
    from sqlalchemy.orm import Session
    with Session(supplier_engine) as db:
        assert accounts.lookup_session(db, token) is None


# ---- what the supplier role sees through row security -------------------------------------------------------

from sqlalchemy.orm import Session  # noqa: E402

from helpers import as_supplier, seed_rfq  # noqa: E402


@pytest.fixture
def rfqs_seeded(supplier, two_tenants):
    (ta, sa), (tb, sb) = supplier["a"], supplier["b"]
    ua, ub = two_tenants["a"][1], two_tenants["b"][1]
    return {
        "a_own": seed_rfq(ta, ua, [sa]),
        "a_other": seed_rfq(ta, ua, []),
        "a_draft": seed_rfq(ta, ua, [sa], status="draft"),
        "a_cancelled": seed_rfq(ta, ua, [sa], status="cancelled"),
        "b_own": seed_rfq(tb, ub, [sb]),
        "ids": {"a": (ta, sa), "b": (tb, sb)},
    }


def visible(db, table="rfqs"):
    return {r[0] for r in db.execute(text(f"select id from {table}"))}


def test_with_no_context_the_supplier_role_sees_no_rows(supplier_engine, rfqs_seeded):
    with as_supplier(supplier_engine) as db:
        assert visible(db) == set() and visible(db, "rfq_supplier_invitations") == set() and visible(db, "rfq_lines") == set()


def test_a_supplier_sees_only_published_closed_or_cancelled_rfqs_it_was_invited_to(supplier_engine, rfqs_seeded):
    ta, sa = rfqs_seeded["ids"]["a"]
    with as_supplier(supplier_engine, ta, sa) as db:
        assert visible(db) == {rfqs_seeded["a_own"], rfqs_seeded["a_cancelled"]}


def test_lines_of_a_cancelled_rfq_are_withdrawn(supplier_engine, rfqs_seeded):
    ta, sa = rfqs_seeded["ids"]["a"]
    with as_supplier(supplier_engine, ta, sa) as db:
        rows = {r[0] for r in db.execute(text("select rfq_id from rfq_lines"))}
    assert rows == {rfqs_seeded["a_own"]}


def test_another_organizations_rfq_is_invisible_even_with_its_supplier_id_in_ours(supplier_engine, rfqs_seeded):
    (ta, sa), (tb, sb) = rfqs_seeded["ids"]["a"], rfqs_seeded["ids"]["b"]
    with as_supplier(supplier_engine, ta, sb) as db:  # our tenant, their supplier
        assert visible(db) == set()
    with as_supplier(supplier_engine, tb, sa) as db:  # their tenant, our supplier
        assert visible(db) == set()
    with as_supplier(supplier_engine, tb, sb) as db:
        assert visible(db) == {rfqs_seeded["b_own"]}


def test_columns_a_supplier_should_not_see_are_refused_by_the_database(supplier_engine, rfqs_seeded):
    ta, sa = rfqs_seeded["ids"]["a"]
    for statement in ("select requisition_id from rfqs", "select created_by from rfqs", "select contact_email from rfq_supplier_invitations",
                      "select source_line_no from rfq_lines", "select * from rfqs"):
        with as_supplier(supplier_engine, ta, sa) as db:
            with pytest.raises(DBAPIError) as raised:
                db.execute(text(statement))
        assert "permission denied" in str(raised.value), statement


def test_a_supplier_may_mark_an_invitation_viewed_but_nothing_else(supplier_engine, rfqs_seeded):
    ta, sa = rfqs_seeded["ids"]["a"]
    with as_supplier(supplier_engine, ta, sa) as db:
        done = db.execute(text("update rfq_supplier_invitations set status = 'viewed', viewed_at = now() where rfq_id = :r"), {"r": rfqs_seeded["a_own"]})
        assert done.rowcount == 1
        db.commit()
    for statement in ("update rfq_supplier_invitations set contact_email = 'evil@x.example'", "update rfqs set title = 'mine now'",
                      "delete from rfq_supplier_invitations", "insert into rfq_supplier_invitations (tenant_id) values (null)"):
        with as_supplier(supplier_engine, ta, sa) as db:
            with pytest.raises(DBAPIError):
                db.execute(text(statement))


def test_a_supplier_cannot_forge_a_response_or_touch_another_suppliers_invitation(supplier_engine, rfqs_seeded):
    (ta, sa), (tb, sb) = rfqs_seeded["ids"]["a"], rfqs_seeded["ids"]["b"]
    with as_supplier(supplier_engine, ta, sa) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("update rfq_supplier_invitations set status = 'responded'"))
    with as_supplier(supplier_engine, ta, sa) as db:
        done = db.execute(text("update rfq_supplier_invitations set status = 'declined' where supplier_id = :s"), {"s": sb})
        assert done.rowcount == 0
