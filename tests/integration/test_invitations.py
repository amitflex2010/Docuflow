import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text


def invite_token(body):
    return re.search(r"/accept-invitation\?token=([\w-]+)", body).group(1)


@pytest.fixture
def org(register, login):
    owner = register("a@x.com", "Asha Traders")
    login("a@x.com")
    return owner


def invite(client, email="new@x.com", roles=("accounts_executive",)):
    return client.post("/api/v1/invitations", json={"email": email, "roles": list(roles)})


def accept(client, token, **body):
    return client.post("/api/v1/invitations/accept", json={"token": token, **body})


def test_invite_sends_a_message_with_a_link(client, org, mailbox):
    assert invite(client).status_code == 201
    [(to, subject, body)] = mailbox
    assert to == "new@x.com" and "Asha Traders" in subject + body
    assert invite_token(body)


def test_new_person_accepts_and_is_signed_in_with_the_invited_roles(client, org, mailbox):
    invite(client, roles=["auditor", "accounts_executive"])
    token = invite_token(mailbox[0][2])
    client.cookies.clear()
    assert client.post("/api/v1/invitations/lookup", json={"token": token}).json() == {
        "email": "new@x.com",
        "organization": "Asha Traders",
        "account_exists": False,
    }
    assert accept(client, token, full_name="Nina", password="a good long password").status_code == 204
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["email"] == "new@x.com" and me["active_tenant_id"] == org["tenant_id"]
    assert sorted(me["organizations"][0]["roles"]) == ["accounts_executive", "auditor"]


def test_new_person_must_give_a_name_and_password(client, org, mailbox):
    invite(client)
    token = invite_token(mailbox[0][2])
    client.cookies.clear()
    assert accept(client, token).status_code == 422
    assert accept(client, token, full_name="Nina", password="short").status_code == 422
    assert accept(client, token, full_name="Nina", password="a good long password").status_code == 204


def test_existing_person_must_be_signed_in_as_that_email(client, org, mailbox, register, login):
    register("b@x.com", "Bala Mills")
    login("a@x.com")
    invite(client, "b@x.com", ["auditor"])
    token = invite_token(mailbox[0][2])
    client.cookies.clear()
    assert client.post("/api/v1/invitations/lookup", json={"token": token}).json()["account_exists"] is True
    assert accept(client, token).status_code == 401
    login("a@x.com")
    assert accept(client, token).status_code == 403
    login("b@x.com")
    assert accept(client, token).status_code == 204
    orgs = {o["name"]: o["roles"] for o in client.get("/api/v1/auth/me").json()["organizations"]}
    assert orgs["Asha Traders"] == ["auditor"] and orgs["Bala Mills"] == ["owner"]


def test_wrong_person_does_not_use_up_the_link(client, org, mailbox, register, login):
    register("b@x.com", "Bala Mills")
    register("c@x.com", "Chand Foods")
    login("a@x.com")
    invite(client, "b@x.com", ["auditor"])
    token = invite_token(mailbox[0][2])
    login("c@x.com")
    assert accept(client, token).status_code == 403
    login("b@x.com")
    assert accept(client, token).status_code == 204


def test_a_link_works_only_once(client, org, mailbox):
    invite(client)
    token = invite_token(mailbox[0][2])
    client.cookies.clear()
    assert accept(client, token, full_name="Nina", password="a good long password").status_code == 204
    client.cookies.clear()
    assert accept(client, token, full_name="Nina", password="a good long password").status_code == 400


def test_expired_link_is_refused(client, org, mailbox, owner_engine):
    invite(client)
    token = invite_token(mailbox[0][2])
    with owner_engine.begin() as c:
        c.execute(text("update email_tokens set expires_at = :t"), {"t": datetime.now(timezone.utc) - timedelta(minutes=1)})
    client.cookies.clear()
    assert accept(client, token, full_name="Nina", password="a good long password").status_code == 400
    assert client.post("/api/v1/invitations/lookup", json={"token": token}).status_code == 400


def test_a_current_member_cannot_be_invited(client, org):
    assert invite(client, "a@x.com").status_code == 409


def test_roles_must_be_known(client, org):
    assert invite(client, roles=["wizard"]).status_code == 422
    assert invite(client, roles=[]).status_code == 422


def test_admin_cannot_invite_an_owner(client, org, register, add_member, login):
    b = register("b@x.com", "Bala Mills")
    add_member(org["tenant_id"], b["user_id"], "admin")
    login("b@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": org["tenant_id"]})
    assert invite(client, roles=["owner"]).status_code == 403
    assert invite(client, roles=["auditor"]).status_code == 201


def test_accountant_cannot_invite(client, org, register, add_member, login):
    b = register("b@x.com", "Bala Mills")
    add_member(org["tenant_id"], b["user_id"], "accounts_executive")
    login("b@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": org["tenant_id"]})
    assert invite(client).status_code == 403


def test_invitation_and_joining_are_audited(client, org, mailbox, login):
    invite(client)
    token = invite_token(mailbox[0][2])
    client.cookies.clear()
    accept(client, token, full_name="Nina", password="a good long password")
    login("a@x.com")
    actions = [e["action"] for e in client.get("/api/v1/audit-logs").json()]
    assert "member.invited" in actions and "member.joined" in actions


def test_signed_in_person_opening_a_new_persons_link_becomes_the_new_person(client, org, mailbox):
    invite(client, "new@x.com", ["auditor"])
    token = invite_token(mailbox[0][2])
    # Still signed in as the owner who sent it.
    assert accept(client, token, full_name="Nina", password="a good long password").status_code == 204
    assert client.get("/api/v1/auth/me").json()["user"]["email"] == "new@x.com"
