"""How strictly invoices are matched: one policy per organization, with overrides by item category."""
import pytest

from helpers import tenant_sql

URL = "/api/v1/settings/match-policy"


def body(**values):
    return dict(mode="receipt", quantity_pct="0", price_pct="0", amount="1", categories=[]) | values


@pytest.fixture
def owner(team):
    team["as"]("owner")
    return team


def category(client, name="Steel"):
    made = client.post("/api/v1/item-categories", json={"name": name})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def test_defaults_before_anything_is_saved(client, owner):
    found = client.get(URL).json()
    assert found == {"version": 0, "mode": "receipt", "quantity_pct": "0", "price_pct": "0", "amount": "1", "categories": []}


def test_saving_bumps_the_version_and_is_audited(client, owner):
    one = category(client)
    wanted = body(mode="inspection", price_pct="2.5", categories=[{"category_id": one, "mode": "order", "quantity_pct": "5", "price_pct": "0"}])
    assert client.put(URL, json=wanted).json()["version"] == 1
    found = client.put(URL, json=wanted | {"amount": "5"}).json()
    assert (found["version"], found["mode"], found["amount"]) == (2, "inspection", "5.00")
    assert found["categories"] == wanted["categories"]
    audits = tenant_sql(owner["tenant"], "select detail from audit_logs where action = 'settings.match_policy_changed' order by created_at")
    assert len(audits) == 2 and audits[1].detail["after"]["amount"] == "5"


def test_a_category_must_be_ours_and_listed_once(client, owner):
    one = category(client)
    entry = {"category_id": one, "mode": "order", "quantity_pct": "0", "price_pct": "0"}
    assert client.put(URL, json=body(categories=[entry, entry])).status_code == 422
    stranger = entry | {"category_id": "00000000-0000-0000-0000-000000000001"}
    assert client.put(URL, json=body(categories=[stranger])).status_code == 422


@pytest.mark.parametrize("over", [{"quantity_pct": "-1"}, {"price_pct": "101"}, {"amount": "-0.01"}, {"mode": "none"}])
def test_percentages_outside_0_to_100_are_refused(client, owner, over):
    assert client.put(URL, json=body(**over)).status_code == 422


def test_only_an_admin_changes_it(client, team):
    team["as"]("buyer")
    assert client.get(URL).status_code == 200
    assert client.put(URL, json=body()).status_code == 403


def test_policy_stays_inside_the_organization(client, owner, register, login):
    client.put(URL, json=body(mode="order"))
    register("z@x.com", "Zed Works")
    login("z@x.com")
    assert client.get(URL).json()["version"] == 0
