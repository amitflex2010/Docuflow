from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from sqlalchemy import text

from app.core.db import SessionLocal, set_context
from app.services import settings as org_settings


@pytest.fixture
def org(register, login):
    owner = register("a@x.com", "Asha Traders")
    login("a@x.com")
    return owner


def numbers(tenant_id, series, count=1, today=None):
    out = []
    for _ in range(count):
        with SessionLocal() as db:
            set_context(db, tenant_id=tenant_id)
            out.append(org_settings.next_number(db, tenant_id, series, today))
            db.commit()
    return out


def test_defaults(client, org):
    body = client.get("/api/v1/settings").json()
    assert body == {
        "name": "Asha Traders",
        "gstin": None,
        "address": None,
        "timezone": "Asia/Kolkata",
        "financial_year_start_month": 4,
    }


def test_update_is_saved_and_audited_with_before_and_after(client, org):
    response = client.put(
        "/api/v1/settings",
        json={"gstin": "27ABCDE1234F1Z5", "address": "Pune", "timezone": "Asia/Kolkata", "financial_year_start_month": 1},
    )
    assert response.status_code == 200
    assert client.get("/api/v1/settings").json()["gstin"] == "27ABCDE1234F1Z5"
    [entry] = [e for e in client.get("/api/v1/audit-logs").json() if e["action"] == "settings.changed"]
    assert entry["detail"]["before"]["gstin"] is None and entry["detail"]["after"]["gstin"] == "27ABCDE1234F1Z5"
    assert entry["detail"]["before"]["financial_year_start_month"] == 4 and entry["detail"]["after"]["financial_year_start_month"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"timezone": "Mars/Olympus"},
        {"gstin": "NOT-A-GSTIN"},
        {"gstin": "27abcde1234f1z5"},
        {"financial_year_start_month": 0},
        {"financial_year_start_month": 13},
    ],
)
def test_invalid_values_are_rejected(client, org, change):
    body = {"gstin": None, "address": None, "timezone": "Asia/Kolkata", "financial_year_start_month": 4, **change}
    assert client.put("/api/v1/settings", json=body).status_code == 422


def test_needs_settings_manage_to_change_and_members_read_to_view(client, org, register, add_member, login):
    b = register("b@x.com", "Bala Mills")
    add_member(org["tenant_id"], b["user_id"], "auditor")
    login("b@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": org["tenant_id"]})
    assert client.get("/api/v1/settings").status_code == 200
    body = {"gstin": None, "address": None, "timezone": "Asia/Kolkata", "financial_year_start_month": 4}
    assert client.put("/api/v1/settings", json=body).status_code == 403


def test_numbers_run_in_order_per_series(client, org):
    tenant = org["tenant_id"]
    today = date(2026, 12, 17)
    assert numbers(tenant, "requisition", 3, today) == ["PR-2026-27-0001", "PR-2026-27-0002", "PR-2026-27-0003"]
    assert numbers(tenant, "rfq", 1, today) == ["RFQ-2026-27-0001"]
    assert numbers(tenant, "purchase_order", 1, today) == ["PO-2026-27-0001"]
    assert numbers(tenant, "goods_receipt", 1, today) == ["GRN-2026-27-0001"]


def test_the_financial_year_changes_on_the_first_of_april(client, org):
    tenant = org["tenant_id"]
    assert numbers(tenant, "requisition", 1, date(2027, 3, 31)) == ["PR-2026-27-0001"]
    assert numbers(tenant, "requisition", 1, date(2027, 4, 1)) == ["PR-2027-28-0001"]


def test_calendar_year_organizations_use_the_year_alone(client, org, owner_engine):
    with owner_engine.begin() as c:
        c.execute(text("update tenants set financial_year_start_month = 1"))
    assert numbers(org["tenant_id"], "rfq", 1, date(2026, 12, 17)) == ["RFQ-2026-0001"]


def test_unknown_series_is_refused(client, org):
    with pytest.raises(ValueError):
        numbers(org["tenant_id"], "invoice")


def test_two_requests_at_once_get_different_numbers(client, org):
    tenant = org["tenant_id"]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: numbers(tenant, "requisition", 1, date(2026, 12, 17))[0], range(8)))
    assert len(set(results)) == 8


def test_a_rolled_back_request_does_not_use_a_number(client, org):
    tenant = org["tenant_id"]
    with SessionLocal() as db:
        set_context(db, tenant_id=tenant)
        first = org_settings.next_number(db, tenant, "requisition", date(2026, 12, 17))
        db.rollback()
    assert numbers(tenant, "requisition", 1, date(2026, 12, 17)) == [first]


def test_organizations_number_independently(client, org, register):
    other = register("b@x.com", "Bala Mills")
    today = date(2026, 12, 17)
    assert numbers(org["tenant_id"], "requisition", 2, today)[-1] == "PR-2026-27-0002"
    assert numbers(other["tenant_id"], "requisition", 1, today) == ["PR-2026-27-0001"]


def test_default_date_is_the_organizations_local_date(client, org, monkeypatch):
    from datetime import datetime, timezone

    # 19:30 UTC on 31 March is already 1 April, 01:00, in India: a new financial year.
    monkeypatch.setattr(org_settings, "_now", lambda: datetime(2027, 3, 31, 19, 30, tzinfo=timezone.utc))
    assert numbers(org["tenant_id"], "requisition") == ["PR-2027-28-0001"]


def test_one_organization_cannot_see_anothers_counters(client, org, register):
    other = register("b@x.com", "Bala Mills")
    numbers(org["tenant_id"], "requisition", 3, date(2026, 12, 17))
    with SessionLocal() as db:
        set_context(db, tenant_id=other["tenant_id"])
        assert db.scalar(text("select count(*) from number_sequences")) == 0
        assert org_settings.next_number(db, other["tenant_id"], "requisition", date(2026, 12, 17)) == "PR-2026-27-0001"


def test_counter_table_has_forced_row_security(migrated, owner_engine):
    with owner_engine.connect() as c:
        row = c.execute(
            text("select relrowsecurity, relforcerowsecurity from pg_class where relname = 'number_sequences'")
        ).one()
    assert tuple(row) == (True, True)
