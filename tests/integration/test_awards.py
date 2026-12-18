"""Recommending a supplier, a second person approving it, and what each supplier is told."""
import threading
import time
from datetime import date

import pytest
from sqlalchemy import text

from helpers import PRICED, accept, ready, tenant_sql, token_for, url
from test_comparison import SECOND, by_name, compare
from test_quote_review import close, submit

WHY = "Lowest landed cost and on time."


def evaluate(world, b_price="70"):
    """Both suppliers quote both lines, A cheaper; marks are equal, so A ranks first. Returns their ids."""
    submit(world.a, world, lines=[PRICED, SECOND], delivery_days=5)
    submit(world.b, world, lines=[{**PRICED, "unit_price": b_price}, SECOND], delivery_days=5)
    close(world)
    return start_and_mark(world)


def start_and_mark(world):
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation").status_code == 200
    view = compare(world).json()
    ids = [by_name(view, "Supplier 0")["supplier_id"], by_name(view, "Supplier 1")["supplier_id"]]
    for supplier in ids:
        mark = {"supplier_id": supplier, "key": "manual_1", "score": 80}
        assert world.client.put(f"/api/v1/rfqs/{world.rfq}/evaluation/scores", json=mark).status_code == 204
    return ids


def recommend(world, *picks, who="buyer", **over):
    world.team["as"](who)
    body = {"lines": [{"line_no": n + 1, "supplier_id": s} for n, s in enumerate(picks)], "justification": WHY, **over}
    return world.client.post(f"/api/v1/rfqs/{world.rfq}/recommend-award", json=body)


def awards(world):
    return world.client.get(f"/api/v1/rfqs/{world.rfq}/awards").json()


def tasks(world, who="owner"):
    world.team["as"](who)
    return [i for i in world.client.get("/api/v1/approvals/inbox").json() if i["object_type"] == "award"]


def decide(world, task_id, action="approve", who="owner", reason=None):
    world.team["as"](who)
    return world.client.post(f"/api/v1/approvals/tasks/{task_id}/{action}", json={"reason": reason})


def rfq_status(world):
    return tenant_sql(world.tenant, "select status from rfqs where id = :r", r=world.rfq)[0][0]


def set_roles(world, name, *roles):
    tenant_sql(world.tenant, "update tenant_users set roles = :r where user_id = :u", r=list(roles), u=world.team["people"][name]["user_id"])


def outcome_mail(world):
    return [(to, subject, body) for to, subject, body in world.mailbox if "selected" in subject]


def test_recommending_records_the_totals_and_a_snapshot_and_asks_someone_else(world):
    a, b = evaluate(world)
    done = recommend(world, a, a)
    assert done.status_code == 201, done.text
    award = done.json()
    # 5894.10 + 2.5 x 60 with 18% tax (177.00), and freight 50 once.
    assert award["status"] == "pending" and award["total"] == "6121.10"
    assert [(l["line_no"], l["supplier_name"], l["amount"]) for l in award["lines"]] == [(1, "Supplier 0", "5894.10"), (2, "Supplier 0", "177.00")]
    assert award["required_permission"] == "awards.approve" and award["override_reason"] is None
    [snapshot] = tenant_sql(world.tenant, "select snapshot from supplier_awards")
    assert {q["supplier_name"] for q in snapshot[0]["quotes"]} == {"Supplier 0", "Supplier 1"}
    assert snapshot[0]["criteria"] and snapshot[0]["quotes"][0]["total"]
    assert tasks(world, "buyer") == []  # never your own
    [task] = tasks(world)
    assert task["rfq_id"] == world.rfq and task["total_estimate"] == "6121.10"
    assert recommend(world, a, a).status_code == 409  # one at a time
    assert outcome_mail(world) == []


def test_what_may_be_recommended(world):
    a, b = evaluate(world)
    assert recommend(world).status_code == 422  # no lines
    assert recommend(world, a, a, justification=" ").status_code == 422
    assert recommend(world, a, str(world.tenant)).status_code == 422
    twice = {"lines": [{"line_no": 1, "supplier_id": a}, {"line_no": 1, "supplier_id": b}], "justification": WHY}
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/recommend-award", json=twice).status_code == 422
    assert recommend(world, a, a, who="req").status_code == 403


def test_marks_must_be_in_and_there_must_be_an_evaluation(world):
    submit(world.a, world, lines=[PRICED, SECOND], delivery_days=5)
    close(world)
    supplier = by_name(compare(world).json(), "Supplier 0")["supplier_id"]
    assert recommend(world, supplier, supplier).status_code == 409
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation").status_code == 200
    refused = recommend(world, supplier, supplier)
    assert refused.status_code == 422 and "score" in refused.json()["detail"]


def test_passing_over_the_top_score_needs_a_reason(world):
    a, b = evaluate(world)
    refused = recommend(world, a, b)
    assert refused.status_code == 422 and "reason" in refused.json()["detail"]
    split = recommend(world, a, b, override_reason="B holds this item in stock.")
    assert split.status_code == 201
    assert split.json()["total"] == "6171.10"  # 5894.10 + 177.00, and 50 freight for each winner


def test_an_expired_quote_or_a_blocked_supplier_cannot_be_recommended(world, monkeypatch):
    a, b = evaluate(world)
    tenant_sql(world.tenant, "update suppliers set status = 'blocked' where id = :s", s=b)
    assert recommend(world, b, b, override_reason="x").status_code == 422
    from app.services import comparison

    monkeypatch.setattr(comparison, "today", lambda: date(2199, 1, 1))
    assert recommend(world, a, a, override_reason="x").status_code == 422


def test_nobody_else_to_approve_is_refused(world):
    a, b = evaluate(world)
    world.team["as"]("owner")
    set_roles(world, "owner", "requester")
    refused = recommend(world, a, a)
    assert refused.status_code == 409 and "approve" in refused.json()["detail"]
    assert tenant_sql(world.tenant, "select count(*) from supplier_awards")[0][0] == 0


def test_the_recommender_and_people_without_the_permission_cannot_approve(world):
    a, b = evaluate(world)
    recommend(world, a, a)
    [task] = tasks(world)
    assert decide(world, task["task_id"], who="buyer").status_code == 403
    assert decide(world, task["task_id"], who="head").status_code == 403
    set_roles(world, "owner", "department_head")
    assert decide(world, task["task_id"], who="owner").status_code == 403


def test_a_high_value_or_listed_category_needs_the_higher_permission(world, register, login, add_member):
    other = register("pm@x.com", "PM Co")
    add_member(world.tenant, other["user_id"], "purchase_manager")
    a, b = evaluate(world)
    world.team["as"]("owner")
    policy = world.client.get("/api/v1/settings/award-policy").json()
    assert policy == {"high_value_threshold": "500000.00", "high_value_category_ids": [], "notify_unsuccessful": True}
    assert world.client.put("/api/v1/settings/award-policy", json={**policy, "high_value_threshold": "100"}).status_code == 200
    high = recommend(world, a, a).json()
    assert high["required_permission"] == "awards.approve_high"
    [task] = tasks(world)
    login("pm@x.com")
    world.client.put("/api/v1/session/tenant", json={"tenant_id": world.tenant})
    assert world.client.post(f"/api/v1/approvals/tasks/{task['task_id']}/approve", json={}).status_code == 403
    assert decide(world, task["task_id"], "return", reason="Check the grade").status_code == 200

    [category] = tenant_sql(world.tenant, "insert into item_categories (tenant_id, name) values (:t, 'Critical') returning id", t=world.tenant)
    tenant_sql(world.tenant, "update items set category_id = :c", c=category[0])
    world.team["as"]("owner")
    listed = {**policy, "high_value_category_ids": [str(category[0])]}
    assert world.client.put("/api/v1/settings/award-policy", json=listed).status_code == 200
    assert recommend(world, a, a).json()["required_permission"] == "awards.approve_high"
    world.team["as"]("buyer")
    assert world.client.put("/api/v1/settings/award-policy", json=policy).status_code == 403


def test_approval_awards_the_rfq_and_tells_each_supplier_only_its_own_outcome(world):
    a, b = evaluate(world)
    recommend(world, a, a)
    [task] = tasks(world)
    assert world.a.get(f"/api/v1/portal/rfqs/{world.rfq}").json()["outcome"] is None
    assert decide(world, task["task_id"]).status_code == 200
    assert rfq_status(world) == "awarded"
    assert awards(world)[0]["status"] == "approved"
    assert world.a.get(f"/api/v1/portal/rfqs/{world.rfq}").json()["outcome"] == "selected"
    assert world.b.get(f"/api/v1/portal/rfqs/{world.rfq}").json()["outcome"] == "not_selected"
    sent = {to: (subject, body) for to, subject, body in outcome_mail(world)}
    assert "not selected" not in sent["s0@x.example"][0] and "not selected" in sent["s1@x.example"][0]
    for word in ("Supplier 0", "6121", "55.5"):
        assert word not in sent["s1@x.example"][1]
    actions = {r[0] for r in tenant_sql(world.tenant, "select action from audit_logs where action like 'award.%'")}
    assert actions == {"award.recommended", "award.approved"}
    for statement in ("update supplier_awards set total = 0", "delete from supplier_award_lines", "update supplier_award_lines set amount = 0"):
        with pytest.raises(Exception):
            tenant_sql(world.tenant, statement)
    added = ("insert into supplier_award_lines (tenant_id, award_id, rfq_line_no, supplier_id, version_id, quantity, unit_price, "
             "discount_pct, tax_rate, amount) select tenant_id, award_id, 99, supplier_id, version_id, 1, 1, 0, 0, 1 "
             "from supplier_award_lines limit 1")
    with pytest.raises(Exception, match="award_approved"):
        tenant_sql(world.tenant, added)  # nor can a line be slipped in
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation/reopen", json={"reason": "x"}).status_code == 409


def test_unsuccessful_suppliers_are_not_written_to_when_the_policy_says_so(world):
    a, b = evaluate(world)
    world.team["as"]("owner")
    policy = world.client.get("/api/v1/settings/award-policy").json()
    world.client.put("/api/v1/settings/award-policy", json={**policy, "notify_unsuccessful": False})
    recommend(world, a, a)
    assert decide(world, tasks(world)[0]["task_id"]).status_code == 200
    assert [to for to, _, _ in outcome_mail(world)] == ["s0@x.example"]


@pytest.mark.parametrize("action", ["reject", "return"])
def test_a_refused_recommendation_leaves_the_evaluation_open(world, action):
    a, b = evaluate(world)
    recommend(world, a, a)
    world.team["as"]("buyer")
    mark = {"supplier_id": a, "key": "manual_1", "score": 10}
    assert world.client.put(f"/api/v1/rfqs/{world.rfq}/evaluation/scores", json=mark).status_code == 409
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/evaluation/reopen", json={"reason": "x"}).status_code == 409
    [task] = tasks(world)
    assert decide(world, task["task_id"], action).status_code == 422
    assert decide(world, task["task_id"], action, reason="Ask again").status_code == 200
    assert rfq_status(world) == "evaluation" and outcome_mail(world) == []
    assert awards(world)[0]["decision_reason"] == "Ask again"
    assert recommend(world, a, a).status_code == 201
    assert [x["status"] for x in awards(world)][0] == "pending"


def test_approval_is_refused_when_the_facts_have_changed(world, monkeypatch):
    a, b = evaluate(world)
    recommend(world, a, a)
    [task] = tasks(world)
    tenant_sql(world.tenant, "update suppliers set status = 'blocked' where id = :s", s=a)
    assert decide(world, task["task_id"]).status_code == 409
    tenant_sql(world.tenant, "update suppliers set status = 'active' where id = :s", s=a)
    from app.services import comparison

    monkeypatch.setattr(comparison, "today", lambda: date(2199, 1, 1))
    refused = decide(world, task["task_id"])
    assert refused.status_code == 409 and "valid" in refused.json()["detail"]
    assert rfq_status(world) == "evaluation"
    assert decide(world, task["task_id"], "reject", reason="Expired").status_code == 200


def test_two_decisions_at_once_give_one_result(world):
    from app.core.db import SessionLocal, set_context

    a, b = evaluate(world)
    recommend(world, a, a)
    [task] = tasks(world)
    answered = []
    with SessionLocal() as db:
        set_context(db, tenant_id=world.tenant)
        db.execute(text("select 1 from approval_tasks where id = :i for update"), {"i": task["task_id"]})
        db.execute(text("update approval_tasks set status = 'rejected' where id = :i"), {"i": task["task_id"]})
        thread = threading.Thread(target=lambda: answered.append(decide(world, task["task_id"]).status_code))
        thread.start()
        time.sleep(1)
        db.commit()
    thread.join(15)
    assert answered == [409]
    assert rfq_status(world) == "evaluation"


def test_the_last_award_price_shows_on_a_later_rfq_for_the_same_item(world, client, team, portal):
    a, b = evaluate(world)
    recommend(world, a, a)
    assert decide(world, tasks(world)[0]["task_id"]).status_code == 200
    from helpers import invite, draft

    rfq, _ = draft(client, team)
    supplier = next(s for s in client.get("/api/v1/suppliers").json() if s["name"] == "Supplier 0")
    supplier = client.get(f"/api/v1/suppliers/{supplier['id']}").json()
    assert invite(client, rfq, supplier).status_code == 200
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/publish").status_code == 200
    world.rfq = rfq["id"]
    submit(world.a, world, lines=[PRICED, SECOND], delivery_days=5)
    close(world)
    lines = compare(world).json()["lines"]
    assert lines[0]["last_awarded"] is None  # a free-text line has no item to match
    assert lines[1]["last_awarded"]["unit_price"] == "60.0000"


def test_another_organization_cannot_see_or_decide_an_award(world, register, login):
    a, b = evaluate(world)
    recommend(world, a, a)
    [task] = tasks(world)
    register("rival@x.com", "Rival Co")
    login("rival@x.com")
    assert world.client.get(f"/api/v1/rfqs/{world.rfq}/awards").status_code == 404
    assert world.client.post(f"/api/v1/approvals/tasks/{task['task_id']}/approve", json={}).status_code == 404
    assert world.client.get("/api/v1/approvals/inbox").json() == []


def test_a_settings_save_that_collides_with_another_says_so(world):
    world.team["as"]("owner")
    policy = world.client.get("/api/v1/settings/award-policy").json()
    # What the other person's save leaves behind: the version number this save is about to use.
    tenant_sql(world.tenant, "insert into approval_policies (tenant_id, object_type, version, steps, active) "
               "select tenant_id, object_type, version + 1, steps, false from approval_policies where object_type = 'award'")
    refused = world.client.put("/api/v1/settings/award-policy", json=policy)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Someone else saved these settings. Reload and try again."
