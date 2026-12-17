import pytest
from sqlalchemy import text

from app.core.permissions import PERMISSIONS, SYSTEM_ROLES, roles_granting


@pytest.fixture
def org(register, login):
    owner = register("a@x.com", "Asha Traders")
    login("a@x.com")
    return owner


def post(client, path, body):
    return client.post(f"/api/v1/{path}", json=body)


def make_unit(client, code="KG", name="Kilogram"):
    response = post(client, "units", {"code": code, "name": name})
    assert response.status_code == 201, response.text
    return response.json()


def test_roles_granting_lists_exactly_the_roles_with_a_permission():
    assert set(roles_granting("masters.manage")) == {r for r, p in SYSTEM_ROLES.items() if "masters.manage" in p}
    assert "owner" in roles_granting("requisitions.approve")
    assert roles_granting("no.such.permission") == []
    assert "masters.manage" in PERMISSIONS


def test_roles_granting_several_permissions_means_all_of_them():
    both = set(roles_granting("requisitions.approve", "requisitions.read_all"))
    assert both == set(roles_granting("requisitions.approve")) & set(roles_granting("requisitions.read_all"))
    assert "department_head" not in both and {"owner", "admin", "purchase_manager"} <= both


RESOURCES = [
    ("units", {"code": "KG", "name": "Kilogram"}, {"name": "Kilograms"}),
    ("item-categories", {"name": "Raw material"}, {"name": "Raw materials"}),
    ("cost-centres", {"code": "CC1", "name": "Plant 1"}, {"name": "Plant One"}),
    ("departments", {"name": "Stores"}, {"name": "Main stores"}),
]


@pytest.mark.parametrize("path,body,change", RESOURCES)
def test_create_list_and_update(client, org, path, body, change):
    created = post(client, path, body)
    assert created.status_code == 201
    row = created.json()
    assert client.get(f"/api/v1/{path}").json() == [row]
    updated = client.put(f"/api/v1/{path}/{row['id']}", json={**body, **change})
    assert updated.status_code == 200
    assert {k: updated.json()[k] for k in change} == change
    actions = [e["action"] for e in client.get("/api/v1/audit-logs").json()]
    assert actions.count(f"{path}.created") == 1 and actions.count(f"{path}.updated") == 1


@pytest.mark.parametrize("path,body,change", RESOURCES)
def test_duplicates_are_refused(client, org, path, body, change):
    assert post(client, path, body).status_code == 201
    assert post(client, path, body).status_code == 409


def test_item_uses_unit_and_category(client, org):
    unit = make_unit(client)
    category = post(client, "item-categories", {"name": "Raw material"}).json()
    item = post(client, "items", {"code": "RM-1", "name": "Steel rod", "unit_id": unit["id"], "category_id": category["id"]})
    assert item.status_code == 201
    assert item.json()["unit_id"] == unit["id"] and item.json()["active"] is True
    assert post(client, "items", {"code": "RM-1", "name": "Again", "unit_id": unit["id"]}).status_code == 409


def test_item_cannot_use_another_organizations_unit(client, org, register, login):
    register("b@x.com", "Bala Mills")
    login("b@x.com")
    theirs = make_unit(client)
    login("a@x.com")
    response = post(client, "items", {"code": "RM-1", "name": "Steel rod", "unit_id": theirs["id"]})
    assert response.status_code == 422


def test_other_organizations_see_nothing_and_cannot_update(client, org, register, login):
    unit = make_unit(client)
    register("b@x.com", "Bala Mills")
    login("b@x.com")
    assert client.get("/api/v1/units").json() == []
    assert client.put(f"/api/v1/units/{unit['id']}", json={"code": "KG", "name": "Hacked"}).status_code == 404


@pytest.mark.parametrize("body", [{"code": "", "name": "x"}, {"code": "KG", "name": ""}, {"code": "K G!", "name": "x"}])
def test_bad_codes_and_names_are_refused(client, org, body):
    assert post(client, "units", body).status_code == 422


def test_department_head_must_belong_to_the_organization(client, org, register, add_member, login):
    other = register("b@x.com", "Bala Mills")
    login("a@x.com")
    assert post(client, "departments", {"name": "Stores", "head_user_id": other["user_id"]}).status_code == 422
    add_member(org["tenant_id"], other["user_id"], "department_head")
    login("a@x.com")
    made = post(client, "departments", {"name": "Stores", "head_user_id": other["user_id"]})
    assert made.status_code == 201 and made.json()["head_user_id"] == other["user_id"]


def test_removing_a_member_clears_their_headship_and_membership(client, org, register, add_member, login):
    other = register("b@x.com", "Bala Mills")
    add_member(org["tenant_id"], other["user_id"], "department_head")
    login("a@x.com")
    dept = post(client, "departments", {"name": "Stores", "head_user_id": other["user_id"]}).json()
    assert client.put(f"/api/v1/departments/{dept['id']}/members", json={"user_ids": [other["user_id"]]}).status_code == 200
    assert client.delete(f"/api/v1/members/{other['user_id']}").status_code == 204
    after = client.get("/api/v1/departments").json()[0]
    assert after["head_user_id"] is None and after["member_ids"] == []


def test_department_members_must_belong_to_the_organization(client, org, register, login):
    other = register("b@x.com", "Bala Mills")
    login("a@x.com")
    dept = post(client, "departments", {"name": "Stores"}).json()
    response = client.put(f"/api/v1/departments/{dept['id']}/members", json={"user_ids": [other["user_id"]]})
    assert response.status_code == 422


@pytest.mark.parametrize("role,can_write", [("auditor", False), ("requester", False), ("purchase_manager", True)])
def test_permissions_decide_who_can_write(client, org, register, add_member, login, role, can_write):
    b = register("b@x.com", "Bala Mills")
    add_member(org["tenant_id"], b["user_id"], role)
    login("b@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": org["tenant_id"]})
    assert client.get("/api/v1/units").status_code == 200
    assert post(client, "units", {"code": "KG", "name": "Kilogram"}).status_code == (201 if can_write else 403)


def test_every_tenant_table_has_forced_row_security(migrated, owner_engine):
    """The rule for every sprint: a table with tenant_id must be isolated by the database."""
    with owner_engine.connect() as c:
        rows = c.execute(
            text(
                """
                select c.relname, c.relrowsecurity, c.relforcerowsecurity
                from information_schema.columns col
                join pg_class c on c.relname = col.table_name and c.relkind = 'r'
                join pg_namespace n on n.oid = c.relnamespace and n.nspname = col.table_schema
                where col.column_name = 'tenant_id' and col.table_schema = 'public'
                order by c.relname"""
            )
        ).all()
    unprotected = [r.relname for r in rows if not (r.relrowsecurity and r.relforcerowsecurity)]
    # email_tokens is reached only by presenting a token, of which only a hash is stored.
    assert unprotected == ["email_tokens"]
    assert {"units", "items", "departments", "number_sequences", "tenant_users"} <= {r.relname for r in rows}
