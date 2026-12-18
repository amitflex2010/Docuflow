"""The AI puts a stored match into words. It decides nothing, and code drops what it cannot check."""
import json
import uuid

import pytest

from app.processing import match_explain
from helpers import tenant_sql
from test_explanations import Fake
from test_invoice_review import DOCS, desk, read  # noqa: F401  (desk is a fixture)
from test_matching import arrive, bill, goods, order_line  # noqa: F401


@pytest.fixture
def jobs(monkeypatch):
    from app.core import queue

    found = []
    monkeypatch.setattr(queue, "enqueue_match_explanation", lambda tenant_id, row_id, countdown=0: found.append(row_id))
    return found


def ask(desk, jobs, document_id, extractor):
    desk.world.team["as"]("head")
    done = desk.client.post(f"{DOCS}/{document_id}/match/explanation")
    assert done.status_code == 202, done.text
    match_explain.run(desk.tenant, uuid.UUID(str(jobs[-1])), extractor=extractor, enqueue=lambda *a, **k: None)
    return read(desk, document_id)["match"]["explanation"]


def test_statements_cite_the_match_and_invented_figures_are_dropped(goods, jobs):
    document_id = bill(goods, 100)
    fake = Fake([("100 were invoiced but 0 received.", ["invoice1.quantity", "line1.received"]),
                 ("The overcharge is 4321.", ["line1.received"]),
                 ("This has no source.", ["nothing"])])
    found = ask(goods, jobs, document_id, fake)
    assert found["status"] == "ready"
    assert [s["text"] for s in found["statements"]] == ["100 were invoiced but 0 received."]
    [(sent, _)] = fake.sent
    body = json.loads(sent)
    assert body["difference1.type"] == "quantity_variance" and body["line1.ordered"] == "100"
    assert "Supplier 0" not in sent and "27AAPFU0939F1ZV" not in sent


def test_asking_twice_makes_one_call(goods, jobs):
    document_id = bill(goods, 100)
    ask(goods, jobs, document_id, Fake())
    assert goods.client.post(f"{DOCS}/{document_id}/match/explanation").status_code == 202
    assert len(jobs) == 1


def test_new_figures_hide_the_old_explanation(goods, jobs):
    document_id = bill(goods, 100)
    ask(goods, jobs, document_id, Fake([("Nothing received.", ["line1.received"])]))
    arrive(goods, 100)
    goods.world.team["as"]("head")
    assert read(goods, document_id)["match"]["explanation"] is None


def test_the_limit_per_invoice(goods, jobs, monkeypatch):
    from app.services import matching

    monkeypatch.setattr(matching, "EXPLANATIONS_PER_INVOICE", 1)
    document_id = bill(goods, 100)
    ask(goods, jobs, document_id, Fake())
    arrive(goods, 50)
    goods.world.team["as"]("head")
    assert goods.client.post(f"{DOCS}/{document_id}/match/explanation").status_code == 422


def test_no_key_is_reported(goods, jobs):
    from app.processing.errors import NotConfigured

    found = ask(goods, jobs, bill(goods, 100), Fake(error=NotConfigured("x")))
    assert found["status"] == "failed" and "not set up" in found["error"]


def test_only_a_matched_invoice_is_explained_and_nothing_changes(goods, jobs):
    pending = bill(goods, 100, do_confirm=False)
    assert goods.client.post(f"{DOCS}/{pending}/match/explanation").status_code == 409
    document_id = bill(goods, 100)
    before = tenant_sql(goods.tenant, "select status, fingerprint from match_exceptions order by id")
    ask(goods, jobs, document_id, Fake([("Nothing received.", ["line1.received"])]))
    assert tenant_sql(goods.tenant, "select status, fingerprint from match_exceptions order by id") == before


def test_explanations_stay_inside_their_organization(goods, jobs, register):
    ask(goods, jobs, bill(goods, 100), Fake())
    other = register("z@x.com", "Zed Works")["tenant_id"]
    assert tenant_sql(other, "select 1 from match_explanations") == []
