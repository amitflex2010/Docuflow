from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx2
import openai
import pytest

from app.processing.errors import NotConfigured, PermanentError, TransientError
from app.processing.extractor import OpenAIExtractor
from app.processing.schema import InvoiceData, to_date, to_decimal

SECRET = "sk-SECRET-provider-detail"


def invoice_data(**values):
    empty = {name: None for name in InvoiceData.model_fields}
    return InvoiceData(**(empty | {"items": []} | values))


class Stub:
    """Stands in for the OpenAI client: records the request, returns or raises."""

    def __init__(self, outcome):
        self.outcome, self.requests = outcome, []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **request):
        self.requests.append(request)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def reply(parsed, status="completed"):
    return SimpleNamespace(id="resp_1", status=status, output_parsed=parsed, output_text="{}", model="gpt-test",
                           usage=SimpleNamespace(input_tokens=11, output_tokens=7))


def status_error(cls, code, body_code=None):
    response = httpx2.Response(code, request=httpx2.Request("POST", "https://api.openai.com/v1/responses"))
    return cls(SECRET, response=response, body={"code": body_code})


def extract(outcome, key="k"):
    stub = Stub(outcome)
    return stub, OpenAIExtractor(key, "gpt-test", client=stub)


def test_request_is_private_and_has_no_tools():
    stub, extractor = extract(reply(invoice_data(invoice_number="INV-1")))
    result = extractor.extract("Invoice INV-1")
    [request] = stub.requests
    assert request["store"] is False and "tools" not in request
    assert request["model"] == "gpt-test" and request["text_format"] is InvoiceData
    assert "Invoice INV-1" in str(request["input"])
    assert (result.data.invoice_number, result.input_tokens, result.output_tokens) == ("INV-1", 11, 7)
    assert result.raw["response_id"] == "resp_1"


def test_without_a_key_nothing_is_sent():
    stub, extractor = extract(reply(invoice_data()), key="")
    with pytest.raises(NotConfigured):
        extractor.extract("text")
    assert stub.requests == []


@pytest.mark.parametrize(
    "error,expected",
    [
        (status_error(openai.RateLimitError, 429), TransientError),
        (status_error(openai.InternalServerError, 500), TransientError),
        (openai.APITimeoutError(request=httpx2.Request("POST", "https://api.openai.com")), TransientError),
        (status_error(openai.AuthenticationError, 401), NotConfigured),
        (status_error(openai.PermissionDeniedError, 403), NotConfigured),
        (status_error(openai.NotFoundError, 404), NotConfigured),
        (status_error(openai.RateLimitError, 429, "insufficient_quota"), NotConfigured),
        (status_error(openai.BadRequestError, 400), PermanentError),
    ],
)
def test_provider_errors_are_classified_without_leaking_detail(error, expected):
    _, extractor = extract(error)
    with pytest.raises(expected) as caught:
        extractor.extract("text")
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize("outcome", [reply(None), reply(invoice_data(), status="incomplete")])
def test_refused_or_cut_off_answers_fail(outcome):
    _, extractor = extract(outcome)
    with pytest.raises(PermanentError):
        extractor.extract("text")


def test_schema_requires_every_field():
    schema = InvoiceData.model_json_schema()
    assert set(schema["required"]) == set(schema["properties"])


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1,23,456.50", Decimal("123456.50")),
        (" -0.40 ", Decimal("-0.40")),
        ("NaN", None),
        ("Infinity", None),
        ("1e30", None),
        ("twelve", None),
        ("", None),
        (None, None),
    ],
)
def test_to_decimal(value, expected):
    assert to_decimal(value) == expected


def test_to_decimal_respects_a_column_limit():
    assert to_decimal("18%", limit=Decimal(1000)) == Decimal("18")
    assert to_decimal("1800", limit=Decimal(1000)) is None


@pytest.mark.parametrize(
    "value,expected",
    [("2026-03-05", date(2026, 3, 5)), ("31/02/2026", None), ("2026-02-31", None), ("20260305", None), (None, None)],
)
def test_to_date(value, expected):
    assert to_date(value) == expected


def test_the_same_extractor_reads_quotations_with_their_own_schema_instructions_and_message():
    from app.processing.quote_schema import INSTRUCTIONS, QuoteData

    stub, extractor = extract(reply(QuoteData(**{name: None for name in QuoteData.model_fields if name != "items"}, items=[])))
    extractor.extract("Quotation", QuoteData, INSTRUCTIONS, "custom message")
    [request] = stub.requests
    assert request["text_format"] is QuoteData and request["instructions"] == INSTRUCTIONS and "untrusted" in INSTRUCTIONS
    assert request["store"] is False and "tools" not in request
    stub, extractor = extract(reply(None))
    with pytest.raises(PermanentError, match="custom message"):
        extractor.extract("Quotation", QuoteData, INSTRUCTIONS, "custom message")
