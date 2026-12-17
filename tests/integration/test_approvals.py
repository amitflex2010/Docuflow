from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from helpers import body, create


def submitted(client, team, who="req", **extra):
    team["as"](who)
    made = create(client, team, **extra)
    sent = client.post(f"/api/v1/requisitions/{made['id']}/submit")
    assert sent.status_code == 200, sent.text
    return sent.json()


def inbox(client, team, who):
    team["as"](who)
    response = client.get("/api/v1/approvals/inbox")
    assert response.status_code == 200, response.text
    return response.json()


def decide(client, task, action, reason=None):
    return client.post(f"/api/v1/approvals/tasks/{task['task_id']}/{action}", json={"reason": reason})


def test_department_head_receives_the_task_and_others_do_not(client, team):
    made = submitted(client, team)
    tasks = inbox(client, team, "head")
    assert [t["requisition_id"] for t in tasks] == [made["id"]]
    assert tasks[0]["number"] == made["number"] and tasks[0]["title"] == made["title"]
    # A purchasing manager can approve in general, but this task is the head's.
    assert inbox(client, team, "buyer") == []
    assert decide(client, tasks[0], "approve").status_code == 403


def test_approve_moves_the_requisition_to_approved_and_it_is_listed_for_rfq(client, team):
    made = submitted(client, team)
    [task] = inbox(client, team, "head")
    assert decide(client, task, "approve").status_code == 200
    assert client.get(f"/api/v1/requisitions/{made['id']}").json()["status"] == "approved"
    assert [r["id"] for r in client.get("/api/v1/requisitions?status=approved").json()] == [made["id"]]
    assert inbox(client, team, "head") == []
    team["as"]("owner")
    actions = [e["action"] for e in client.get("/api/v1/audit-logs").json()]
    assert "requisition.approved" in actions


@pytest.mark.parametrize("action,state", [("reject", "rejected"), ("return", "returned")])
def test_reject_and_return_need_a_reason_and_set_the_state(client, team, action, state):
    made = submitted(client, team)
    [task] = inbox(client, team, "head")
    assert decide(client, task, action).status_code == 422
    assert decide(client, task, action, "   ").status_code == 422
    assert decide(client, task, action, "Price too high").status_code == 200
    team["as"]("req")
    assert client.get(f"/api/v1/requisitions/{made['id']}").json()["status"] == state
    history = client.get(f"/api/v1/requisitions/{made['id']}/approval").json()
    assert history[0]["status"] == state and history[0]["tasks"][0]["reason"] == "Price too high"


def test_a_decided_task_cannot_be_decided_again(client, team):
    submitted(client, team)
    [task] = inbox(client, team, "head")
    assert decide(client, task, "approve").status_code == 200
    assert decide(client, task, "approve").status_code == 409
    assert decide(client, task, "reject", "changed my mind").status_code == 409


def test_returned_requisition_can_be_edited_and_resubmitted_with_a_new_task(client, team):
    made = submitted(client, team)
    [task] = inbox(client, team, "head")
    decide(client, task, "return", "Add quotes")
    team["as"]("req")
    edit = body(team, title="Steel, with quotes", version=made["version"])
    assert client.put(f"/api/v1/requisitions/{made['id']}", json=edit).status_code == 200
    again = client.post(f"/api/v1/requisitions/{made['id']}/submit").json()
    assert again["number"] == made["number"] and again["status"] == "submitted"
    assert len(inbox(client, team, "head")) == 1
    assert len(client.get(f"/api/v1/requisitions/{made['id']}/approval").json()) == 2


def test_nobody_approves_their_own_requisition(client, team):
    # The head raises one in their own department: it goes to another approver, never to them.
    made = submitted(client, team, who="head")
    assert inbox(client, team, "head") == []
    [task] = inbox(client, team, "owner")
    assert task["requisition_id"] == made["id"]
    team["as"]("head")
    assert decide(client, task, "approve").status_code == 403


def test_holding_an_approver_role_does_not_let_you_approve_your_own(client, team):
    # The buyer can create and approve requisitions. Put them in a department with no head.
    team["as"]("owner")
    client.put(f"/api/v1/departments/{team['other_dept']['id']}/members", json={"user_ids": [team["people"]["buyer"]["user_id"], team["people"]["other"]["user_id"]]})
    made = submitted(client, team, who="buyer", department_id=team["other_dept"]["id"])
    assert inbox(client, team, "buyer") == []
    [task] = inbox(client, team, "owner")
    team["as"]("buyer")
    assert decide(client, task, "approve").status_code == 403
    assert client.get(f"/api/v1/requisitions/{made['id']}").json()["status"] == "submitted"


def test_no_head_means_other_approvers_who_can_see_it_decide(client, team):
    made = submitted(client, team, who="other", department_id=team["other_dept"]["id"])
    for who in ["buyer", "owner"]:
        assert [t["requisition_id"] for t in inbox(client, team, who)] == [made["id"]], who
    # The Stores head can approve in general but cannot even open a Finance requisition.
    assert inbox(client, team, "head") == []
    team["as"]("head")
    assert client.get(f"/api/v1/requisitions/{made['id']}").status_code == 404
    [task] = inbox(client, team, "buyer")
    team["as"]("head")
    assert decide(client, task, "approve").status_code == 403
    team["as"]("buyer")
    assert decide(client, task, "approve").status_code == 200


def test_a_head_without_the_permission_is_treated_as_no_head(client, team):
    team["as"]("owner")
    client.put(f"/api/v1/members/{team['people']['head']['user_id']}/roles", json={"roles": ["requester"]})
    made = submitted(client, team)
    team["as"]("head")
    assert client.get("/api/v1/approvals/inbox").status_code == 403  # no longer an approver at all
    assert [t["requisition_id"] for t in inbox(client, team, "buyer")] == [made["id"]]


def test_permission_is_checked_again_when_deciding(client, team):
    submitted(client, team)
    [task] = inbox(client, team, "head")
    team["as"]("owner")
    client.put(f"/api/v1/members/{team['people']['head']['user_id']}/roles", json={"roles": ["requester"]})
    team["as"]("head")
    assert decide(client, task, "approve").status_code == 403
    # It is not stuck: anyone who may approve and can see it takes over.
    [taken] = inbox(client, team, "buyer")
    assert taken["task_id"] == task["task_id"]
    assert decide(client, taken, "approve").status_code == 200


def test_removing_the_head_hands_their_task_to_the_pool(client, team):
    submitted(client, team)
    [task] = inbox(client, team, "head")
    team["as"]("owner")
    assert client.delete(f"/api/v1/members/{team['people']['head']['user_id']}").status_code == 204
    assert [t["task_id"] for t in inbox(client, team, "buyer")] == [task["task_id"]]


def test_a_sole_approver_who_is_the_requester_cannot_submit(client, register, login):
    owner = register("solo@x.com", "Solo Co")
    login("solo@x.com")
    unit = client.post("/api/v1/units", json={"code": "KG", "name": "Kilogram"}).json()
    dept = client.post("/api/v1/departments", json={"name": "Stores"}).json()
    client.put(f"/api/v1/departments/{dept['id']}/members", json={"user_ids": [owner["user_id"]]})
    cost = client.post("/api/v1/cost-centres", json={"code": "C", "name": "C"}).json()
    team = {"dept": dept, "unit": unit, "cost": cost, "item": {"id": None}}
    made = client.post("/api/v1/requisitions", json=body(team, lines=[{"description": "x", "quantity": "1", "unit_id": unit["id"]}])).json()
    response = client.post(f"/api/v1/requisitions/{made['id']}/submit")
    assert response.status_code == 422 and "approve" in response.json()["detail"]


def test_strangers_see_no_tasks_and_cannot_decide(client, team):
    submitted(client, team)
    [task] = inbox(client, team, "head")
    team["as"]("other")
    assert client.get("/api/v1/approvals/inbox").status_code == 403  # no approvals.read
    assert decide(client, task, "approve").status_code == 403
    team["as"]("req")
    assert client.get("/api/v1/approvals/inbox").status_code == 403  # no approvals.read


def test_comments_follow_requisition_visibility(client, team):
    made = submitted(client, team)
    url = f"/api/v1/requisitions/{made['id']}/comments"
    team["as"]("req")
    assert client.post(url, json={"body": "Urgent for line 2"}).status_code == 201
    team["as"]("head")
    assert client.post(url, json={"body": "Checking stock"}).status_code == 201
    assert [c["body"] for c in client.get(url).json()] == ["Urgent for line 2", "Checking stock"]
    team["as"]("other")
    assert client.get(url).status_code == 404
    assert client.post(url, json={"body": "hello"}).status_code == 404
    team["as"]("req")
    assert client.post(url, json={"body": " "}).status_code == 422


def test_two_simultaneous_approvals_leave_one_winner(client, team):
    from fastapi.testclient import TestClient

    from app.main import app

    submitted(client, team)
    [task] = inbox(client, team, "head")

    def approve(_):
        with TestClient(app) as other:
            other.post("/api/v1/auth/login", json={"email": "head@x.com", "password": "correct horse battery"})
            other.put("/api/v1/session/tenant", json={"tenant_id": team["tenant"]})
            return decide(other, task, "approve").status_code

    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(approve, range(2)))
    assert codes == [200, 409]


def test_two_first_submits_at_once_seed_one_policy(client, team, owner_engine):
    from fastapi.testclient import TestClient

    from app.main import app

    drafts = {}
    for who in ["req", "head"]:
        team["as"](who)
        drafts[who] = create(client, team)["id"]

    def submit(who):
        with TestClient(app) as other:
            other.post("/api/v1/auth/login", json={"email": f"{who}@x.com", "password": "correct horse battery"})
            other.put("/api/v1/session/tenant", json={"tenant_id": team["tenant"]})
            return other.post(f"/api/v1/requisitions/{drafts[who]}/submit").status_code

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(submit, ["req", "head"])) == [200, 200]
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        assert c.scalar(text("select count(*) from approval_policies where object_type = 'requisition'")) == 1


def test_tasks_and_comments_are_invisible_to_other_organizations(client, team, register, login, owner_engine):
    made = submitted(client, team)
    register("z@x.com", "Zed Co")
    login("z@x.com")
    assert client.get("/api/v1/approvals/inbox").json() == []
    assert client.get(f"/api/v1/requisitions/{made['id']}/comments").status_code == 404
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', (select id::text from tenants where name = 'Zed Co'), true)"))
        assert c.scalar(text("select count(*) from approval_tasks")) == 0
        assert c.scalar(text("select count(*) from comments")) == 0
