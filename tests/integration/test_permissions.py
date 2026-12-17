import pytest

import samples
from app.core.permissions import PERMISSIONS, SYSTEM_ROLES, permissions_for


@pytest.fixture
def two_orgs(register):
    return register("a@x.com", "Asha Traders"), register("b@x.com", "Bala Mills")


@pytest.fixture
def join(client, two_orgs, add_member, login):
    """Sign in as b, who holds the given roles in a's organization."""
    a, b = two_orgs

    def _join(*roles):
        add_member(a["tenant_id"], b["user_id"], list(roles))
        login("b@x.com")
        assert client.put("/api/v1/session/tenant", json={"tenant_id": a["tenant_id"]}).status_code == 204

    return _join


def upload(client):
    return client.post("/api/v1/documents", files=[("files", ("a.pdf", samples.pdf(), "application/pdf"))])


def test_every_role_has_only_known_permissions():
    assert all(perms <= PERMISSIONS for perms in SYSTEM_ROLES.values())
    assert set(SYSTEM_ROLES) >= {"owner", "admin", "requester", "accounts_executive", "finance_approver", "auditor"}


def test_owner_has_every_permission():
    assert SYSTEM_ROLES["owner"] == PERMISSIONS


def test_unknown_roles_grant_nothing():
    assert permissions_for(["wizard"]) == frozenset()


def test_me_lists_permissions_for_the_active_organization(client, two_orgs, login):
    login("a@x.com")
    me = client.get("/api/v1/auth/me").json()
    assert me["permissions"] == sorted(PERMISSIONS)
    assert me["organizations"][0]["roles"] == ["owner"]


def test_accounts_executive_uploads_but_cannot_read_the_audit_log(client, join):
    join("accounts_executive")
    assert upload(client).status_code == 201
    assert client.get("/api/v1/audit-logs").status_code == 403


def test_auditor_reads_but_cannot_upload(client, join):
    join("auditor")
    assert client.get("/api/v1/documents").status_code == 200
    assert client.get("/api/v1/audit-logs").status_code == 200
    assert upload(client).status_code == 403


def test_roles_combine(client, join):
    join("auditor", "accounts_executive")
    assert client.get("/api/v1/audit-logs").status_code == 200
    assert upload(client).status_code == 201


def test_role_change_is_audited_with_before_and_after(client, two_orgs, join, login):
    a, b = two_orgs
    join("accounts_executive")
    login("a@x.com")
    response = client.put(f"/api/v1/members/{b['user_id']}/roles", json={"roles": ["auditor"]})
    assert response.status_code == 200 and response.json()["roles"] == ["auditor"]
    [entry] = [e for e in client.get("/api/v1/audit-logs").json() if e["action"] == "member.roles_changed"]
    assert entry["detail"] == {"user_id": b["user_id"], "before": ["accounts_executive"], "after": ["auditor"]}


def test_sole_owner_cannot_be_demoted_or_removed(client, two_orgs, login):
    a, _ = two_orgs
    login("a@x.com")
    assert client.put(f"/api/v1/members/{a['user_id']}/roles", json={"roles": ["admin"]}).status_code == 409
    assert client.delete(f"/api/v1/members/{a['user_id']}").status_code == 409


def test_a_second_owner_makes_demotion_possible(client, two_orgs, add_member, login):
    a, b = two_orgs
    add_member(a["tenant_id"], b["user_id"], "owner")
    login("a@x.com")
    assert client.put(f"/api/v1/members/{a['user_id']}/roles", json={"roles": ["admin"]}).status_code == 200


def test_admin_cannot_grant_or_remove_owner(client, two_orgs, join):
    a, b = two_orgs
    join("admin")
    assert client.put(f"/api/v1/members/{b['user_id']}/roles", json={"roles": ["owner"]}).status_code == 403
    assert client.put(f"/api/v1/members/{a['user_id']}/roles", json={"roles": ["admin"]}).status_code == 403
    assert client.delete(f"/api/v1/members/{a['user_id']}").status_code == 403


@pytest.mark.parametrize("roles", [["wizard"], [], ["admin", "admin"]])
def test_unknown_or_empty_roles_are_rejected(client, two_orgs, login, add_member, roles):
    a, b = two_orgs
    add_member(a["tenant_id"], b["user_id"], "auditor")
    login("a@x.com")
    assert client.put(f"/api/v1/members/{b['user_id']}/roles", json={"roles": roles}).status_code == 422


def test_changing_roles_needs_members_manage(client, two_orgs, join):
    a, b = two_orgs
    join("accounts_manager")
    assert client.put(f"/api/v1/members/{b['user_id']}/roles", json={"roles": ["auditor"]}).status_code == 403


def test_removed_member_loses_access(client, two_orgs, join, login):
    a, b = two_orgs
    join("auditor")
    login("a@x.com")
    assert client.delete(f"/api/v1/members/{b['user_id']}").status_code == 204
    login("b@x.com")
    assert client.put("/api/v1/session/tenant", json={"tenant_id": a["tenant_id"]}).status_code == 404


def test_other_organizations_member_cannot_be_changed(client, two_orgs, login):
    _, b = two_orgs
    login("a@x.com")
    assert client.put(f"/api/v1/members/{b['user_id']}/roles", json={"roles": ["auditor"]}).status_code == 404
