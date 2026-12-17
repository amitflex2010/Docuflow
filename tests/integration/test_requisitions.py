from datetime import date, timedelta

import pytest
from sqlalchemy import text

SOON = (date.today() + timedelta(days=10)).isoformat()


@pytest.fixture
def team(client, register, login, add_member):
    """Asha owns the organization; the others hold a role in it and sign in on demand."""
    owner = register("a@x.com", "Asha Traders")
    tenant = owner["tenant_id"]
    people = {"owner": owner}
    for name, role in [("req", "requester"), ("head", "department_head"), ("buyer", "purchase_manager"), ("other", "requester")]:
        person = register(f"{name}@x.com", f"{name} Co")
        add_member(tenant, person["user_id"], role)
        people[name] = person

    def as_user(name):
        login("a@x.com" if name == "owner" else f"{name}@x.com")
        client.put("/api/v1/session/tenant", json={"tenant_id": tenant})

    as_user("owner")
    unit = client.post("/api/v1/units", json={"code": "KG", "name": "Kilogram"}).json()
    item = client.post("/api/v1/items", json={"code": "RM-1", "name": "Steel rod", "unit_id": unit["id"]}).json()
    cost = client.post("/api/v1/cost-centres", json={"code": "CC1", "name": "Plant 1"}).json()
    dept = client.post("/api/v1/departments", json={"name": "Stores", "head_user_id": people["head"]["user_id"]}).json()
    other_dept = client.post("/api/v1/departments", json={"name": "Finance"}).json()
    client.put(f"/api/v1/departments/{dept['id']}/members", json={"user_ids": [people["req"]["user_id"], people["head"]["user_id"]]})
    client.put(f"/api/v1/departments/{other_dept['id']}/members", json={"user_ids": [people["other"]["user_id"]]})
    return {"as": as_user, "people": people, "unit": unit, "item": item, "cost": cost, "dept": dept, "other_dept": other_dept, "tenant": tenant}


def body(team, **extra):
    base = {
        "title": "Steel for line 2",
        "department_id": team["dept"]["id"],
        "cost_centre_id": team["cost"]["id"],
        "needed_by": SOON,
        "priority": "normal",
        "justification": "Stock is low",
        "lines": [
            {"description": "Steel rod 12mm", "quantity": "100", "unit_id": team["unit"]["id"], "estimated_unit_price": "55.50"},
            {"item_id": team["item"]["id"], "quantity": "2.5"},
        ],
    }
    return {**base, **extra}


def create(client, team, **extra):
    response = client.post("/api/v1/requisitions", json=body(team, **extra))
    assert response.status_code == 201, response.text
    return response.json()


def test_create_draft_with_several_lines(client, team):
    team["as"]("req")
    made = create(client, team)
    assert made["status"] == "draft" and made["number"] is None and made["version"] == 1
    assert made["requester_id"] == team["people"]["req"]["user_id"]
    assert [l["line_no"] for l in made["lines"]] == [1, 2]
    assert made["total_estimate"] == "5550.00"


def test_a_line_with_an_item_takes_its_description_and_unit(client, team):
    team["as"]("req")
    line = create(client, team)["lines"][1]
    assert line["description"] == "Steel rod" and line["unit_id"] == team["unit"]["id"] and line["quantity"] == "2.5000"


@pytest.mark.parametrize(
    "line",
    [
        {"description": "x", "quantity": "0", "unit": True},
        {"description": "x", "quantity": "-1", "unit": True},
        {"description": "x", "quantity": "1000000000", "unit": True},
        {"description": "x", "quantity": "abc", "unit": True},
        {"description": "x", "quantity": "1"},
        {"quantity": "1", "unit": True},
        {"description": "x", "quantity": "1", "unit": True, "estimated_unit_price": "-5"},
    ],
)
def test_bad_lines_are_refused(client, team, line):
    team["as"]("req")
    line = dict(line)
    if line.pop("unit", False):
        line["unit_id"] = team["unit"]["id"]
    assert client.post("/api/v1/requisitions", json=body(team, lines=[line])).status_code == 422


def test_title_and_department_are_required(client, team):
    team["as"]("req")
    assert client.post("/api/v1/requisitions", json=body(team, title="")).status_code == 422
    broken = body(team)
    del broken["department_id"]
    assert client.post("/api/v1/requisitions", json=broken).status_code == 422


def test_requester_must_belong_to_the_department(client, team):
    team["as"]("req")
    assert client.post("/api/v1/requisitions", json=body(team, department_id=team["other_dept"]["id"])).status_code == 422


def test_other_organizations_records_are_refused(client, team, register, login):
    register("z@x.com", "Zed Co")
    login("z@x.com")
    unit = client.post("/api/v1/units", json={"code": "KG", "name": "Kilogram"}).json()
    cost = client.post("/api/v1/cost-centres", json={"code": "CC9", "name": "Theirs"}).json()
    team["as"]("req")
    foreign_line = [{"description": "x", "quantity": "1", "unit_id": unit["id"]}]
    assert client.post("/api/v1/requisitions", json=body(team, lines=foreign_line)).status_code == 422
    assert client.post("/api/v1/requisitions", json=body(team, cost_centre_id=cost["id"])).status_code == 422


def test_submit_needs_lines_and_a_future_date(client, team):
    team["as"]("req")
    empty = create(client, team, lines=[])
    assert client.post(f"/api/v1/requisitions/{empty['id']}/submit").status_code == 422
    past = create(client, team, needed_by=(date.today() - timedelta(days=1)).isoformat())
    assert client.post(f"/api/v1/requisitions/{past['id']}/submit").status_code == 422
    undated = create(client, team, needed_by=None)
    assert client.post(f"/api/v1/requisitions/{undated['id']}/submit").status_code == 422


def test_submit_assigns_the_next_number_in_order(client, team):
    team["as"]("req")
    first, second = create(client, team), create(client, team)
    year = client.post(f"/api/v1/requisitions/{second['id']}/submit").json()
    assert year["number"].endswith("-0001") and year["number"].startswith("PR-") and year["status"] == "submitted"
    assert client.post(f"/api/v1/requisitions/{first['id']}/submit").json()["number"].endswith("-0002")


def test_edit_replaces_header_and_lines_and_checks_the_version(client, team):
    team["as"]("req")
    made = create(client, team)
    changed = body(team, title="New title", lines=[made["lines"][0] | {"quantity": "7"}], version=1)
    saved = client.put(f"/api/v1/requisitions/{made['id']}", json=changed)
    assert saved.status_code == 200 and saved.json()["title"] == "New title" and saved.json()["version"] == 2
    assert len(saved.json()["lines"]) == 1 and saved.json()["lines"][0]["quantity"] == "7.0000"
    assert client.put(f"/api/v1/requisitions/{made['id']}", json=changed).status_code == 409


def test_no_editing_after_submit_but_allowed_once_returned(client, team, owner_engine):
    team["as"]("req")
    made = create(client, team)
    client.post(f"/api/v1/requisitions/{made['id']}/submit")
    edit = body(team, title="Late change", version=1)
    assert client.put(f"/api/v1/requisitions/{made['id']}", json=edit).status_code == 409
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        assert c.execute(text("update purchase_requisitions set status = 'returned'")).rowcount == 1
    assert client.put(f"/api/v1/requisitions/{made['id']}", json=edit).status_code == 200


def test_only_the_requester_changes_it(client, team):
    team["as"]("req")
    made = create(client, team)
    for who in ["head", "buyer", "owner"]:
        team["as"](who)
        assert client.put(f"/api/v1/requisitions/{made['id']}", json=body(team, version=1)).status_code == 403, who
        assert client.post(f"/api/v1/requisitions/{made['id']}/submit").status_code == 403, who
        assert client.post(f"/api/v1/requisitions/{made['id']}/cancel").status_code == 403, who


def test_who_can_see_what(client, team):
    team["as"]("req")
    made = create(client, team)
    seen = {}
    for who in ["req", "head", "buyer", "owner", "other"]:
        team["as"](who)
        seen[who] = (
            client.get(f"/api/v1/requisitions/{made['id']}").status_code,
            [r["id"] for r in client.get("/api/v1/requisitions").json()],
        )
    assert seen["req"] == (200, [made["id"]])
    assert seen["head"] == (200, [made["id"]])
    assert seen["buyer"] == (200, [made["id"]])
    assert seen["other"] == (404, [])
    # The owner holds every permission, including requisitions.read_all.
    assert seen["owner"] == (200, [made["id"]])


def test_cancel_a_draft_but_not_a_submitted_one(client, team):
    team["as"]("req")
    draft, sent = create(client, team), create(client, team)
    assert client.post(f"/api/v1/requisitions/{draft['id']}/cancel").json()["status"] == "cancelled"
    client.post(f"/api/v1/requisitions/{sent['id']}/submit")
    assert client.post(f"/api/v1/requisitions/{sent['id']}/cancel").status_code == 409
    assert client.post(f"/api/v1/requisitions/{draft['id']}/submit").status_code == 409


def test_a_role_without_the_permission_cannot_create(client, team, register, add_member, login):
    auditor = register("aud@x.com", "Aud Co")
    add_member(team["tenant"], auditor["user_id"], "auditor")
    login("aud@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": team["tenant"]})
    # Auditors can read every requisition but not raise one.
    assert client.get("/api/v1/requisitions").status_code == 200
    assert client.post("/api/v1/requisitions", json=body(team)).status_code == 403


def test_every_transition_is_audited(client, team):
    team["as"]("req")
    made = create(client, team)
    client.put(f"/api/v1/requisitions/{made['id']}", json=body(team, version=1))
    client.post(f"/api/v1/requisitions/{made['id']}/submit")
    team["as"]("owner")
    actions = [e["action"] for e in client.get("/api/v1/audit-logs").json() if e["action"].startswith("requisition.")]
    assert sorted(actions) == ["requisition.created", "requisition.submitted", "requisition.updated"]
