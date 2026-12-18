import uuid

import pytest

import samples
from app.processing import quote_pipeline
from app.processing.errors import NotConfigured, PermanentError, TransientError
from app.processing.extractor import NO_KEY, OpenAIExtractor, Result
from app.processing.quote_schema import QuoteData, QuoteItemData
from app.processing.text import Page
from app.services.storage import get_storage
from app.worker import sweep_stale_quote_extractions
from helpers import draft_of, save, tenant_sql, url
from test_attachments import workbook


def item(**over):
    base = {"description": None, "quantity": None, "unit": "kg", "unit_price": None, "discount": None, "tax_rate": "18", "line_total": None, "delivery_days": None}
    return QuoteItemData(**{**base, **over})


def canned(number, **over):
    base = {
        "document_type": "quotation", "supplier_name": "Supplier 0", "rfq_reference": number, "valid_until": "2099-01-31",
        "delivery_days": "10", "warranty": "12 months", "payment_terms": "Net 45", "freight": "100", "currency": "INR",
        "items": [
            item(description="Line 1: Steel rod 12mm", quantity="100", unit_price="50", line_total="5000"),
            item(description="Line 2: Steel rod", quantity="2.5", unit_price="60", line_total="150"),
        ],
    }
    return QuoteData(**{**base, **over})


class Fake:
    provider = "fake"

    def __init__(self, data=None, error=None, during=None):
        self.data, self.error, self.during, self.calls, self.texts = data, error, during, 0, []

    def extract(self, text, schema=None, instructions=None, unusable=None):
        self.calls += 1
        self.texts.append(text)
        if self.during:
            self.during()
        if self.error:
            raise self.error
        return Result(self.data, {"output_text": "{raw}"}, "fake-1", 11, 7)


def number_of(world):
    world.team["as"]("buyer")
    return world.client.get(f"/api/v1/rfqs/{world.rfq}").json()["number"]


def upload(world, name="q.pdf", data=None):
    save(world.a, world)
    done = world.a.post(url(world, "/attachments"), files=[("files", (name, data or samples.pdf(), "application/octet-stream"))])
    assert done.status_code == 201, done.text


def extractions(browser, world):
    return browser.get(url(world, "/extractions")).json()


def run(world, extraction, extractor, enqueue=None, read=None):
    kwargs = {} if read is None else {"read": read}
    return quote_pipeline.run(
        uuid.UUID(str(world.tenant)), uuid.UUID(extraction["id"]), storage=get_storage(),
        extractor=extractor, enqueue=enqueue or (lambda *a, **k: None), **kwargs,
    )


@pytest.fixture
def uploaded(world):
    upload(world)
    [extraction] = extractions(world.a, world)
    return extraction


def codes(extraction):
    return {i["code"] for i in extraction["issues"]}


def test_uploading_a_quote_file_queues_exactly_one_reading(world, quote_jobs):
    upload(world)
    [one] = extractions(world.a, world)
    assert one["status"] == "queued" and one["filename"] == "q.pdf" and one["issues"] == []
    assert quote_jobs == [(uuid.UUID(str(world.tenant)), uuid.UUID(one["id"]))]
    assert "raw" not in one


def test_an_excel_file_is_marked_unsupported_and_never_queued(world, quote_jobs):
    upload(world, "sheet.xlsx", workbook())
    [one] = extractions(world.a, world)
    assert one["status"] == "unsupported" and codes(one) == {"unsupported_file"} and quote_jobs == []


def test_running_stores_the_raw_output_and_the_normalized_quote_apart(world, uploaded):
    fake = Fake(canned(number_of(world)))
    assert run(world, uploaded, fake) == "extracted"
    [seen] = extractions(world.a, world)
    assert seen["status"] == "extracted" and seen["issues"] == [] and seen["normalized"]["header"]["delivery_days"] == 10
    assert [l["rfq_line_no"] for l in seen["normalized"]["lines"]] == [1, 2] and "raw" not in seen
    [row] = tenant_sql(world.tenant, "select raw, normalized, model, input_tokens, output_tokens, locked_until from quote_extractions")
    assert row.raw["output_text"] == "{raw}" and row.raw["fields"]["document_type"] == "quotation" and row.raw != row.normalized
    assert (row.model, row.input_tokens, row.output_tokens, row.locked_until) == ("fake-1", 11, 7, None)
    # Reading never touches the quote itself.
    assert draft_of(world.a.get(url(world)).json())["lines"][0]["unit_price"] == "55.5000"


def test_running_twice_does_not_call_the_model_twice(world, uploaded):
    fake = Fake(canned(number_of(world)))
    assert run(world, uploaded, fake) == "extracted"
    assert run(world, uploaded, fake) == "skipped" and fake.calls == 1


@pytest.mark.parametrize(
    "over,code",
    [
        ({"document_type": "invoice"}, "not_a_quotation"),
        ({"rfq_reference": "RFQ-1999-00-0042"}, "rfq_reference_mismatch"),
        ({"currency": "USD"}, "currency_not_inr"),
        ({"valid_until": None}, "missing_valid_until"),
        ({"items": [item(description="Line 1: Steel rod 12mm", quantity="100", unit_price="50", line_total="9999"), item(description="Line 2: Steel rod", quantity="1", unit_price="1")]}, "total_mismatch"),
        ({"items": [item(description="Line 1: Steel rod 12mm", quantity="100", unit_price="50"), item(description="Hydraulic jack", quantity="1", unit_price="9")]}, "unmatched_item"),
        ({"items": [item(description="Line 1: Steel rod 12mm", quantity="100", unit_price="50")]}, "unmapped_rfq_line"),
    ],
)
def test_every_doubtful_reading_ends_in_review_and_changes_nothing(world, uploaded, over, code):
    before = world.a.get(url(world)).json()
    assert run(world, uploaded, Fake(canned(number_of(world), **over))) == "needs_review"
    [seen] = extractions(world.a, world)
    assert seen["status"] == "needs_review" and code in codes(seen)
    assert all(i["message"] for i in seen["issues"])
    assert world.a.get(url(world)).json() == before


def test_a_scanned_file_with_nothing_readable_goes_to_review_without_asking_the_model(world, uploaded):
    def nothing(data, extension):
        raise PermanentError("No readable text was found.")

    fake = Fake(canned(number_of(world)))
    assert run(world, uploaded, fake, read=nothing) == "needs_review"
    [seen] = extractions(world.a, world)
    assert codes(seen) == {"unreadable"} and "No readable text" in seen["issues"][0]["message"] and fake.calls == 0


def test_the_text_sent_to_the_model_is_what_was_read(world, uploaded):
    fake = Fake(canned(number_of(world)))
    run(world, uploaded, fake, read=lambda data, ext: [Page(1, "ocr", "Quotation ABC "), Page(2, "ocr", "Total 5000")])
    assert fake.texts == ["Quotation ABC\n\nTotal 5000"]


def test_transient_errors_retry_with_a_delay_then_fail_readably(world, uploaded):
    fake = Fake(error=TransientError("OpenAI is busy or unreachable."))
    later = []
    enqueue = lambda tenant, eid, countdown=0: later.append(countdown)
    assert run(world, uploaded, fake, enqueue) == "queued"
    assert run(world, uploaded, fake, enqueue) == "queued"
    assert run(world, uploaded, fake, enqueue) == "failed"
    assert fake.calls == 3 and len(later) == 2 and later[0] < later[1]
    [seen] = extractions(world.a, world)
    assert seen["status"] == "failed" and seen["error"] == "OpenAI is busy or unreachable."
    assert run(world, uploaded, fake) == "skipped"


def test_a_permanent_failure_says_so_and_is_not_retried(world, uploaded):
    fake = Fake(error=PermanentError("The AI could not read this document."))
    assert run(world, uploaded, fake) == "failed" and run(world, uploaded, fake) == "skipped"
    assert extractions(world.a, world)[0]["error"] == "The AI could not read this document."


def test_a_missing_key_is_a_readable_failure_never_an_exception_or_a_leak(world, uploaded):
    assert run(world, uploaded, OpenAIExtractor("", "any-model")) == "failed"
    [seen] = extractions(world.a, world)
    assert seen["status"] == "failed" and "enter your quote by hand" in seen["error"].lower()
    assert "OPENAI" not in str(seen) and ".env" not in str(seen) and NO_KEY not in str(seen)
    assert "OPENAI" not in str(tenant_sql(world.tenant, "select error from quote_extractions"))


def test_an_unexpected_error_is_logged_not_shown(world, uploaded):
    assert run(world, uploaded, Fake(error=RuntimeError("secret internals"))) == "failed"
    [seen] = extractions(world.a, world)
    assert "secret" not in str(seen) and seen["error"]


def test_a_reading_that_lost_its_claim_writes_nothing(world, uploaded):
    def taken_over():
        tenant_sql(world.tenant, "update quote_extractions set attempts = attempts + 1")

    assert run(world, uploaded, Fake(canned(number_of(world)), during=taken_over)) == "skipped"
    assert tenant_sql(world.tenant, "select normalized from quote_extractions")[0][0] is None


def test_one_supplier_cannot_see_or_apply_anothers_reading(world, uploaded):
    run(world, uploaded, Fake(canned(number_of(world))))
    assert extractions(world.b, world) == []
    stolen = world.b.post(url(world, f"/extractions/{uploaded['id']}/apply"), json={"edit_version": 1})
    assert stolen.status_code == 404


def apply(world, extraction, edit_version=None, browser=None):
    version = edit_version if edit_version is not None else draft_of(world.a.get(url(world)).json())["edit_version"]
    return (browser or world.a).post(url(world, f"/extractions/{extraction['id']}/apply"), json={"edit_version": version})


def test_applying_copies_the_values_into_the_draft_only_when_asked_and_never_submits(world, uploaded):
    run(world, uploaded, Fake(canned(number_of(world))))
    done = apply(world, uploaded)
    assert done.status_code == 200, done.text
    draft = draft_of(done.json())
    assert (draft["delivery_days"], draft["payment_terms"], str(draft["valid_until"]), draft["status"]) == (10, "Net 45", "2099-01-31", "draft")
    assert [(l["rfq_line_no"], l["unit_price"]) for l in draft["lines"]] == [(1, "50.0000"), (2, "60.0000")]
    assert draft["edit_version"] > 1 and draft["submitted_at"] is None
    assert extractions(world.a, world)[0]["status"] == "applied"
    assert apply(world, uploaded).status_code == 409  # once


def test_applying_needs_the_current_edit_version(world, uploaded):
    run(world, uploaded, Fake(canned(number_of(world))))
    before = world.a.get(url(world)).json()
    assert apply(world, uploaded, edit_version=99).status_code == 409
    assert world.a.get(url(world)).json() == before and extractions(world.a, world)[0]["status"] == "extracted"


def test_lines_that_matched_nothing_are_left_out_when_applying(world, uploaded):
    items = [item(description="Line 1: Steel rod 12mm", quantity="100", unit_price="50"), item(description="Hydraulic jack", quantity="1", unit_price="9")]
    run(world, uploaded, Fake(canned(number_of(world), items=items)))
    draft = draft_of(apply(world, uploaded).json())
    assert [l["rfq_line_no"] for l in draft["lines"]] == [1]


def test_something_with_nothing_to_apply_is_refused(world, uploaded):
    run(world, uploaded, Fake(canned(number_of(world), document_type="invoice")))
    assert apply(world, uploaded).status_code == 422


def test_a_reading_not_finished_cannot_be_applied(world, uploaded):
    assert apply(world, uploaded).status_code == 409


def test_nothing_can_be_applied_after_the_quote_is_submitted(world, uploaded):
    run(world, uploaded, Fake(canned(number_of(world))))
    version = draft_of(world.a.get(url(world)).json())["edit_version"]
    assert world.a.post(url(world, "/submit")).status_code == 200
    assert apply(world, uploaded, edit_version=version).status_code == 409
    assert world.a.get(url(world)).json()["versions"][0]["lines"][0]["unit_price"] == "55.5000"


def test_removing_the_file_removes_its_reading(world, uploaded):
    attachment = draft_of(world.a.get(url(world)).json())["attachments"][0]["id"]
    assert world.a.delete(url(world, f"/attachments/{attachment}")).status_code == 204
    assert extractions(world.a, world) == []


def test_the_sweep_requeues_stuck_readings_only(world, uploaded, quote_jobs):
    quote_jobs.clear()
    assert sweep_stale_quote_extractions() == 0
    tenant_sql(world.tenant, "update quote_extractions set status = 'processing', locked_until = now() - interval '1 minute'")
    assert sweep_stale_quote_extractions() == 1
    assert quote_jobs == [(uuid.UUID(str(world.tenant)), uuid.UUID(uploaded["id"]))]
    tenant_sql(world.tenant, "update quote_extractions set status = 'queued', updated_at = now() - interval '1 hour'")
    assert sweep_stale_quote_extractions() == 1
    tenant_sql(world.tenant, "update quote_extractions set status = 'failed'")
    assert sweep_stale_quote_extractions() == 0


def test_extractions_never_cross_organizations(world, uploaded, two_tenants):
    other = two_tenants["b"][0]
    assert tenant_sql(other, "select count(*) from quote_extractions")[0][0] == 0


TOO_MANY = "Too many files were read today. Enter your quote by hand."


def test_one_supplier_can_only_have_so_many_files_read_in_a_day(world, quote_jobs):
    save(world.a, world)

    def send():
        done = world.a.post(url(world, "/attachments"), files=[("files", ("q.pdf", samples.pdf(), "application/octet-stream"))])
        assert done.status_code == 201, done.text
        return done.json()["attachments"][0]["id"]

    for _ in range(20):
        world.a.delete(url(world, f"/attachments/{send()}"))  # removing a file does not give its reading back
    assert len(quote_jobs) == 20
    last = send()
    assert len(quote_jobs) == 20  # stored, not sent to be read
    [reading] = [r for r in extractions(world.a, world) if r["attachment_id"] == last]
    assert reading["status"] == "unsupported" and reading["issues"][0]["message"] == TOO_MANY
