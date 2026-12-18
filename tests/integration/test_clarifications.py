import logging

import pytest

from helpers import tenant_sql, url


def ask(browser, world, question="Is galvanizing included?"):
    return browser.post(f"/api/v1/portal/rfqs/{world.rfq}/clarifications", json={"question": question})


def mine(browser, world):
    return browser.get(f"/api/v1/portal/rfqs/{world.rfq}/clarifications").json()


def buyer_list(world):
    world.team["as"]("buyer")
    return world.client.get(f"/api/v1/rfqs/{world.rfq}/clarifications").json()


def answer(world, cid, text="Yes, hot-dip.", share=False):
    world.team["as"]("buyer")
    return world.client.post(f"/api/v1/rfqs/{world.rfq}/clarifications/{cid}/answer", json={"answer": text, "share_with_all": share})


def test_a_supplier_asks_and_the_buyer_sees_who_asked(world):
    made = ask(world.a, world)
    assert made.status_code == 201, made.text
    [row] = buyer_list(world)
    assert row["question"] == "Is galvanizing included?" and row["supplier_name"] == "Supplier 0" and row["answer"] is None
    [seen] = mine(world.a, world)
    assert seen["question"] == row["question"] and seen["answer"] is None and seen["mine"] is True


def test_a_private_answer_reaches_only_the_asker(world, mailbox):
    cid = ask(world.a, world).json()["id"]
    before = len(mailbox)
    done = answer(world, cid, "Yes, hot-dip.")
    assert done.status_code == 200, done.text
    assert mine(world.a, world)[0]["answer"] == "Yes, hot-dip."
    assert mine(world.b, world) == []
    [(to, subject, text)] = mailbox[before:]
    assert to == "s0@x.example" and "Yes, hot-dip" not in text  # the email points to the portal, it does not carry the answer


def test_a_shared_answer_reaches_everyone_without_naming_the_asker(world):
    cid = ask(world.a, world).json()["id"]
    assert mine(world.b, world) == []  # an unanswered question is nobody else's business
    answer(world, cid, "Yes, hot-dip.", share=True)
    [theirs] = mine(world.b, world)
    assert theirs["question"] == "Is galvanizing included?" and theirs["answer"] == "Yes, hot-dip." and theirs["mine"] is False
    assert "Supplier 0" not in str(theirs) and "supplier_id" not in str(theirs) and "answered_by" not in str(theirs)
    # Nor can the database role read who answered.
    assert theirs.get("asked_by") is None


def test_an_answer_can_be_given_only_once(world):
    cid = ask(world.a, world).json()["id"]
    assert answer(world, cid).status_code == 200
    assert answer(world, cid, "Changed my mind").status_code == 409
    assert mine(world.a, world)[0]["answer"] == "Yes, hot-dip."


def test_the_answer_must_say_something(world):
    cid = ask(world.a, world).json()["id"]
    assert answer(world, cid, "   ").status_code == 422
    assert answer(world, cid, "x" * 4001).status_code == 422


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_a_question_has_a_length_limit(world, question):
    assert ask(world.a, world, question).status_code == 422


def test_twenty_questions_per_rfq_per_supplier(world):
    for n in range(20):
        assert ask(world.a, world, f"Question {n}").status_code == 201
    assert ask(world.a, world, "One too many").status_code == 422
    assert ask(world.b, world, "But B may ask").status_code == 201


def test_no_questions_after_the_deadline_except_with_that_suppliers_grant(world):
    tenant_sql(world.tenant, "update rfqs set deadline = now() - interval '1 minute' where id = :r", r=world.rfq)
    assert ask(world.a, world).status_code == 409
    world.team["as"]("buyer")
    inv = {i["supplier_name"]: i for i in world.client.get(f"/api/v1/rfqs/{world.rfq}").json()["invitations"]}["Supplier 0"]
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/invitations/{inv['id']}/allow-revision", json={"days": 1, "reason": "Late questions"}).status_code == 200
    assert ask(world.a, world).status_code == 201  # the grant is that supplier's alone
    assert ask(world.b, world).status_code == 409


def test_a_supplier_that_declined_cannot_ask(world):
    world.b.post(f"/api/v1/portal/rfqs/{world.rfq}/decline")
    assert ask(world.b, world).status_code == 409


def test_a_supplier_cannot_ask_on_an_rfq_it_was_not_invited_to(world, two_tenants):
    from helpers import seed_rfq

    ta, ua = two_tenants["a"]
    foreign = seed_rfq(ta, ua, [])
    assert world.a.post(f"/api/v1/portal/rfqs/{foreign}/clarifications", json={"question": "hi"}).status_code == 404
    assert world.a.get(f"/api/v1/portal/rfqs/{foreign}/clarifications").status_code == 404


def test_answering_someone_elses_clarification_in_another_organization_is_not_found(world):
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/rfqs/{world.rfq}/clarifications/00000000-0000-0000-0000-000000000000/answer", json={"answer": "x", "share_with_all": False}).status_code == 404


def test_requesters_cannot_read_or_answer_and_the_events_hold_no_addresses(world, caplog):
    cid = ask(world.a, world).json()["id"]
    caplog.set_level(logging.DEBUG)
    answer(world, cid)
    for who in ("req", "head"):
        world.team["as"](who)
        assert world.client.get(f"/api/v1/rfqs/{world.rfq}/clarifications").status_code == 403
        assert world.client.post(f"/api/v1/rfqs/{world.rfq}/clarifications/{cid}/answer", json={"answer": "x", "share_with_all": False}).status_code == 403
    world.team["as"]("buyer")
    events = world.client.get(f"/api/v1/rfqs/{world.rfq}/events").json()
    assert "clarification_answered" in [e["kind"] for e in events]
    assert "s0@x.example" not in str(events) and "s0@x.example" not in caplog.text and "hot-dip" not in caplog.text


def test_clarifications_never_cross_organizations(world, two_tenants):
    ask(world.a, world)
    other = two_tenants["b"][0]
    assert tenant_sql(other, "select count(*) from rfq_clarifications")[0][0] == 0
