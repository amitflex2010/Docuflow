"""What the database itself enforces about supplier quotes, whatever the application code does."""
import threading
import time
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import SessionLocal, set_context
from helpers import QUOTE_CASES, as_supplier, seed_rfq, tenant_sql


@pytest.fixture
def world(supplier, two_tenants):
    """Tenant A has a published RFQ for its supplier plus a second supplier invited to it; tenant B has its own."""
    (ta, sa), (tb, sb) = supplier["a"], supplier["b"]
    ua, ub = two_tenants["a"][1], two_tenants["b"][1]
    other = uuid.uuid4()
    tenant_sql(ta, "insert into suppliers (id, tenant_id, name) values (:i, :t, 'Rival')", i=other, t=ta)
    rfq = seed_rfq(ta, ua, [sa, other], lines=3)
    rfq_b = seed_rfq(tb, ub, [sb])
    return {"ta": ta, "sa": sa, "other": other, "rfq": rfq, "tb": tb, "sb": sb, "rfq_b": rfq_b}


def start(engine, tenant, supplier, rfq, **header):
    """Create a quote with a draft version as the supplier role; returns (quote_id, version_id)."""
    values = {"valid_until": "2099-01-01", "delivery_days": 14, "freight": 0, **header}
    with as_supplier(engine, tenant, supplier) as db:
        quote = db.scalar(text("insert into supplier_quotes (tenant_id, rfq_id, supplier_id) values (:t, :r, :s) returning id"), {"t": tenant, "r": rfq, "s": supplier})
        version = db.scalar(
            text(
                "insert into supplier_quote_versions (tenant_id, quote_id, valid_until, delivery_days, freight) "
                "values (:t, :q, :valid_until, :delivery_days, :freight) returning id"
            ),
            {"t": tenant, "q": quote, **values},
        )
        db.commit()
    return quote, version


def add_line(engine, tenant, supplier, version, line_no=1, qty="10", price="100", disc="0", tax="0", no_bid=False):
    with as_supplier(engine, tenant, supplier) as db:
        db.execute(
            text(
                "insert into supplier_quote_lines (tenant_id, version_id, rfq_line_no, description, quantity, unit_code, unit_price, discount_pct, tax_rate, no_bid) "
                "values (:t, :v, :n, 'Steel rod', :q, 'KG', :p, :d, :x, :nb)"
            ),
            {"t": tenant, "v": version, "n": line_no, "q": None if no_bid else qty, "p": None if no_bid else price, "d": disc, "x": tax, "nb": no_bid},
        )
        db.commit()


def submit(engine, tenant, supplier, version):
    with as_supplier(engine, tenant, supplier) as db:
        stamp = db.scalar(text("select submit_quote_version(:v)"), {"v": version})
        db.commit()
        return stamp


def refused(engine, tenant, supplier, version, code):
    with as_supplier(engine, tenant, supplier) as db:
        with pytest.raises(DBAPIError) as raised:
            db.execute(text("select submit_quote_version(:v)"), {"v": version})
    assert code in str(raised.value), str(raised.value)[:200]


def test_a_supplier_builds_its_own_draft(supplier_engine, world):
    quote, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        db.execute(text("update supplier_quote_versions set delivery_days = 21, edit_version = edit_version + 1 where id = :v"), {"v": version})
        db.commit()
        row = db.execute(text("select version_no, status, delivery_days, edit_version from supplier_quote_versions where id = :v"), {"v": version}).one()
    assert tuple(row) == (1, "draft", 21, 2)


def test_other_suppliers_and_organizations_see_nothing_of_it(supplier_engine, world):
    quote, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    for tenant, who in ((world["ta"], world["other"]), (world["tb"], world["sb"]), (world["tb"], world["sa"]), (world["ta"], world["sb"])):
        with as_supplier(supplier_engine, tenant, who) as db:
            for table in ("supplier_quotes", "supplier_quote_versions", "supplier_quote_lines", "quote_attachments"):
                assert db.scalar(text(f"select count(*) from {table}")) == 0, (table, who)
    with as_supplier(supplier_engine) as db:  # no context at all
        assert db.scalar(text("select count(*) from supplier_quote_versions")) == 0


def test_a_supplier_cannot_start_a_quote_on_an_rfq_it_was_not_invited_to(supplier_engine, world, two_tenants):
    stranger = seed_rfq(world["ta"], two_tenants["a"][1], [world["other"]])
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("insert into supplier_quotes (tenant_id, rfq_id, supplier_id) values (:t, :r, :s)"), {"t": world["ta"], "r": stranger, "s": world["sa"]})
    with as_supplier(supplier_engine, world["ta"], world["other"]) as db:  # impersonating another supplier's row
        with pytest.raises(DBAPIError):
            db.execute(text("insert into supplier_quotes (tenant_id, rfq_id, supplier_id) values (:t, :r, :s)"), {"t": world["ta"], "r": world["rfq"], "s": world["sa"]})


@pytest.mark.parametrize("column,value", [("status", "'submitted'"), ("submitted_at", "now()"), ("grand_total", "1"), ("subtotal", "1"), ("tax_total", "1"), ("version_no", "9")])
def test_a_supplier_cannot_write_what_only_the_database_may_set(supplier_engine, world, column, value):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        with pytest.raises(DBAPIError) as raised:
            db.execute(text(f"update supplier_quote_versions set {column} = {value} where id = :v"), {"v": version})
    assert "permission denied" in str(raised.value)


@pytest.mark.parametrize("freight,lines,subtotal,tax_total,grand_total", QUOTE_CASES)
def test_submitting_freezes_totals_computed_by_the_database(supplier_engine, world, freight, lines, subtotal, tax_total, grand_total):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"], freight=freight)
    for number, (qty, price, disc, tax, no_bid) in enumerate(lines, start=1):
        add_line(supplier_engine, world["ta"], world["sa"], version, number, qty, price, disc, tax, no_bid)
    stamp = submit(supplier_engine, world["ta"], world["sa"], version)
    row = tenant_sql(world["ta"], "select status, subtotal, tax_total, grand_total, submitted_at from supplier_quote_versions where id = :v", v=version)[0]
    assert (row.status, row.subtotal, row.tax_total, row.grand_total) == ("submitted", Decimal(subtotal), Decimal(tax_total), Decimal(grand_total))
    assert row.submitted_at == stamp  # the database's own clock


def test_submitting_marks_the_invitation_responded_and_logs_it(supplier_engine, world):
    quote, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    submit(supplier_engine, world["ta"], world["sa"], version)
    status = tenant_sql(world["ta"], "select status from rfq_supplier_invitations where rfq_id = :r and supplier_id = :s", r=world["rfq"], s=world["sa"])[0][0]
    kinds = [r[0] for r in tenant_sql(world["ta"], "select kind from quote_events where quote_id = :q", q=quote)]
    assert status == "responded" and kinds == ["submitted"]
    other = tenant_sql(world["ta"], "select status from rfq_supplier_invitations where supplier_id = :s", s=world["other"])[0][0]
    assert other == "invited"


@pytest.mark.parametrize(
    "setup,code",
    [
        ("no_lines", "quote_no_priced_line"),
        ("all_no_bid", "quote_no_priced_line"),
        ("half_priced", "quote_incomplete_line"),
        ("unknown_line", "quote_unknown_line"),
        ("no_delivery", "quote_incomplete_header"),
        ("past_validity", "quote_validity_past"),
    ],
)
def test_submitting_an_unfinished_quote_is_refused(supplier_engine, world, setup, code):
    header = {"no_delivery": {"delivery_days": None}, "past_validity": {"valid_until": "2020-01-01"}}.get(setup, {})
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"], **header)
    t, s = world["ta"], world["sa"]
    if setup == "all_no_bid":
        add_line(supplier_engine, t, s, version, no_bid=True)
    elif setup == "half_priced":
        with as_supplier(supplier_engine, t, s) as db:
            db.execute(text("insert into supplier_quote_lines (tenant_id, version_id, rfq_line_no, description, quantity) values (:t, :v, 1, 'x', 5)"), {"t": t, "v": version})
            db.commit()
    elif setup == "unknown_line":
        add_line(supplier_engine, t, s, version, line_no=1)
        add_line(supplier_engine, t, s, version, line_no=77)
    elif setup != "no_lines":
        add_line(supplier_engine, t, s, version)
    refused(supplier_engine, t, s, version, code)
    assert tenant_sql(t, "select status from supplier_quote_versions where id = :v", v=version)[0][0] == "draft"


def test_the_second_of_two_submits_is_refused(supplier_engine, world):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    submit(supplier_engine, world["ta"], world["sa"], version)
    refused(supplier_engine, world["ta"], world["sa"], version, "quote_already_submitted")


def test_another_supplier_cannot_submit_it(supplier_engine, world):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    refused(supplier_engine, world["ta"], world["other"], version, "quote_not_found")
    refused(supplier_engine, world["tb"], world["sb"], version, "quote_not_found")


def frozen(world, supplier_engine):
    quote, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        db.execute(text("insert into quote_attachments (tenant_id, version_id, filename, content_type, size_bytes, storage_key) values (:t, :v, 'q.pdf', 'application/pdf', 1, 'k')"), {"t": world["ta"], "v": version})
        db.commit()
    submit(supplier_engine, world["ta"], world["sa"], version)
    return quote, version


@pytest.mark.parametrize(
    "statement",
    [
        "update supplier_quote_versions set delivery_days = 1",
        "delete from supplier_quote_versions",
        "update supplier_quote_lines set unit_price = 1",
        "delete from supplier_quote_lines",
        "update quote_attachments set filename = 'z'",
        "delete from quote_attachments",
    ],
)
def test_a_submitted_version_cannot_be_changed_by_anyone(supplier_engine, world, statement):
    _, version = frozen(world, supplier_engine)
    # The supplier's own policies no longer let it touch the row at all.
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        try:
            assert db.execute(text(statement)).rowcount == 0
        except DBAPIError:
            pass
    # The application role has the grants, so the trigger is what refuses.
    with SessionLocal() as db:
        set_context(db, tenant_id=world["ta"])
        with pytest.raises(DBAPIError) as raised:
            db.execute(text(statement))
        assert "quote_immutable" in str(raised.value)


def test_lines_cannot_be_added_to_a_submitted_version(supplier_engine, world):
    _, version = frozen(world, supplier_engine)
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("insert into supplier_quote_lines (tenant_id, version_id, rfq_line_no, description) values (:t, :v, 2, 'late')"), {"t": world["ta"], "v": version})


def passed_deadline(world):
    tenant_sql(world["ta"], "update rfqs set deadline = now() - interval '1 minute' where id = :r", r=world["rfq"])


def test_after_the_deadline_the_database_refuses_edits_and_submits(supplier_engine, world):
    quote, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    passed_deadline(world)
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        assert db.execute(text("update supplier_quote_versions set delivery_days = 3 where id = :v"), {"v": version}).rowcount == 0
        with pytest.raises(DBAPIError):
            db.execute(text("insert into supplier_quote_lines (tenant_id, version_id, rfq_line_no, description) values (:t, :v, 2, 'late')"), {"t": world["ta"], "v": version})
    refused(supplier_engine, world["ta"], world["sa"], version, "quote_closed")


def grant(world, interval, rfq=None, supplier=None):
    tenant_sql(
        world["ta"],
        "update rfq_supplier_invitations set revision_until = now() + (:i)::interval where rfq_id = :r and supplier_id = :s",
        i=interval, r=rfq or world["rfq"], s=supplier or world["sa"],
    )


def test_a_live_revision_grant_allows_one_supplier_after_the_deadline(supplier_engine, world):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    passed_deadline(world)
    grant(world, "1 hour")
    submit(supplier_engine, world["ta"], world["sa"], version)  # allowed for the supplier with the grant
    # The rival has no grant: it cannot even start.
    with as_supplier(supplier_engine, world["ta"], world["other"]) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("insert into supplier_quotes (tenant_id, rfq_id, supplier_id) values (:t, :r, :s)"), {"t": world["ta"], "r": world["rfq"], "s": world["other"]})


def test_an_expired_revision_grant_is_no_grant(supplier_engine, world):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    passed_deadline(world)
    grant(world, "-1 minute")
    refused(supplier_engine, world["ta"], world["sa"], version, "quote_closed")


def test_a_revision_grant_does_not_reopen_a_cancelled_rfq(supplier_engine, world):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    tenant_sql(world["ta"], "update rfqs set status = 'cancelled' where id = :r", r=world["rfq"])
    grant(world, "1 hour")
    refused(supplier_engine, world["ta"], world["sa"], version, "quote_closed")


def test_a_declined_invitation_cannot_quote(supplier_engine, world):
    tenant_sql(world["ta"], "update rfq_supplier_invitations set status = 'declined' where supplier_id = :s", s=world["sa"])
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("insert into supplier_quotes (tenant_id, rfq_id, supplier_id) values (:t, :r, :s)"), {"t": world["ta"], "r": world["rfq"], "s": world["sa"]})


def test_a_second_draft_and_numbering_after_a_submit(supplier_engine, world):
    quote, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    add_line(supplier_engine, world["ta"], world["sa"], version)
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        with pytest.raises(DBAPIError):  # only one open draft per quote
            db.execute(text("insert into supplier_quote_versions (tenant_id, quote_id) values (:t, :q)"), {"t": world["ta"], "q": quote})
    submit(supplier_engine, world["ta"], world["sa"], version)
    with as_supplier(supplier_engine, world["ta"], world["sa"]) as db:
        number = db.scalar(text("insert into supplier_quote_versions (tenant_id, quote_id) values (:t, :q) returning version_no"), {"t": world["ta"], "q": quote})
    assert number == 2


def test_the_buyers_side_sees_its_own_organizations_quotes_only(supplier_engine, world):
    _, version = start(supplier_engine, world["ta"], world["sa"], world["rfq"])
    start(supplier_engine, world["tb"], world["sb"], world["rfq_b"])
    assert len(tenant_sql(world["ta"], "select id from supplier_quote_versions")) == 1
    assert len(tenant_sql(world["tb"], "select id from supplier_quote_versions")) == 1
    assert tenant_sql(world["tb"], "select id from supplier_quote_versions where id = :v", v=version) == []


# ---- a write and a submit at the same moment (a second tab) -------------------------------------------------------
def in_background(work):
    """Run `work` on another thread; returns (thread, errors)."""
    errors: list[Exception] = []

    def run():
        try:
            work()
        except Exception as error:  # read by the test
            errors.append(error)

    thread = threading.Thread(target=run)
    thread.start()
    return thread, errors


def test_a_save_committing_during_submit_cannot_leave_totals_that_disagree_with_the_lines(supplier_engine, world):
    ta, sa = world["ta"], world["sa"]
    _quote, version = start(supplier_engine, ta, sa, world["rfq"])
    add_line(supplier_engine, ta, sa, version, qty="10", price="100")
    with as_supplier(supplier_engine, ta, sa) as saving:
        saving.execute(text("update supplier_quote_versions set edit_version = 2 where id = :v"), {"v": version})
        saving.execute(text("update supplier_quote_lines set unit_price = 999 where version_id = :v"), {"v": version})
        thread, errors = in_background(lambda: submit(supplier_engine, ta, sa, version))
        time.sleep(1)  # the submit is now waiting for this transaction
        saving.commit()
    thread.join(15)
    assert not thread.is_alive() and not errors, errors
    with as_supplier(supplier_engine, ta, sa) as db:
        total = db.scalar(text("select subtotal from supplier_quote_versions where id = :v"), {"v": version})
        price = db.scalar(text("select unit_price from supplier_quote_lines where version_id = :v"), {"v": version})
    assert total == price * 10


@pytest.mark.parametrize(
    "statement",
    [
        "insert into quote_attachments (tenant_id, version_id, filename, content_type, size_bytes, storage_key) values (:t, :v, 'late.pdf', 'application/pdf', 1, 'k')",
        "insert into supplier_quote_lines (tenant_id, version_id, rfq_line_no, description, quantity, unit_price) values (:t, :v, 2, 'late', 1, 1)",
        "delete from supplier_quote_lines where tenant_id = :t and version_id = :v",
    ],
)
def test_a_write_that_arrives_during_submit_waits_and_is_then_refused_or_changes_nothing(supplier_engine, world, statement):
    ta, sa = world["ta"], world["sa"]
    _quote, version = start(supplier_engine, ta, sa, world["rfq"])
    add_line(supplier_engine, ta, sa, version)

    def write():
        with as_supplier(supplier_engine, ta, sa) as db:
            db.execute(text(statement), {"t": ta, "v": version})
            db.commit()

    with as_supplier(supplier_engine, ta, sa) as submitting:
        submitting.execute(text("select submit_quote_version(:v)"), {"v": version})
        thread, errors = in_background(write)
        time.sleep(1)
        submitting.commit()
    thread.join(15)
    assert not thread.is_alive()
    with as_supplier(supplier_engine, ta, sa) as db:
        lines = db.scalar(text("select count(*) from supplier_quote_lines where version_id = :v"), {"v": version})
        files = db.scalar(text("select count(*) from quote_attachments where version_id = :v"), {"v": version})
    assert (lines, files) == (1, 0), errors
