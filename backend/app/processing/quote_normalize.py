"""Turn what the model read into a quote the supplier can check. Pure and deterministic: no database, no model.

Nothing here is trusted. A value that cannot be read becomes null and an issue; an item that does not clearly belong to
one RFQ line is left unmatched. Any issue sends the extraction to review."""
import re
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from app.processing.quote_schema import QuoteData
from app.processing.schema import to_date, to_decimal

MATCH_THRESHOLD = 0.6
MAX_ITEMS = 200
QUOTATION_TYPES = {"quotation", "quote", "offer", "proposal", "proforma"}
RUPEE_NAMES = {"inr", "rs", "rupee", "rupees", "₹"}
UNIT_GROUPS = [
    {"kg", "kgs", "kilogram", "kilograms", "kilo", "kilos"},
    {"nos", "no", "pcs", "pc", "piece", "pieces", "unit", "units", "each", "ea"},
    {"m", "mtr", "mtrs", "meter", "meters", "metre", "metres"},
    {"l", "ltr", "ltrs", "litre", "litres", "liter", "liters"},
    {"g", "gm", "gms", "gram", "grams"},
    {"t", "ton", "tons", "tonne", "tonnes", "mt"},
    {"box", "boxes"},
    {"set", "sets"},
]
LINE_NUMBER = re.compile(r"^\s*(?:(?:line|item|sl|sr)\.?\s*(?:no\.?)?\s*#?\s*|#\s*)(\d{1,4})\b", re.I)


@dataclass(frozen=True)
class RfqLineInfo:
    line_no: int
    description: str
    quantity: Decimal
    unit_code: str | None


@dataclass
class Normalized:
    header: dict
    lines: list[dict]
    issues: list[dict] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "needs_review" if self.issues else "extracted"

    def stored(self) -> dict:
        return {"header": self.header, "lines": self.lines}


def _issue(code: str, message: str, **extra) -> dict:
    return {"code": code, "message": message, **extra}


def _plain(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _squash(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _unit(value: str | None) -> str:
    word = _plain(value)
    return next((sorted(group)[0] for group in UNIT_GROUPS if word in group), word)


def _number(value: str | None, limit: Decimal | None = None) -> Decimal | None:
    return to_decimal(value) if limit is None else to_decimal(value, limit)


def _whole(value: str | None, top: int) -> int | None:
    number = to_decimal(value)
    if number is None or number != number.to_integral_value() or not 0 <= number <= top:
        return None
    return int(number)


def _warranty_months(value: str | None) -> int | None:
    if not value:
        return None
    found = re.search(r"(\d+(?:\.\d+)?)\s*(year|yr|month|mo)?", value.lower())
    if not found:
        return None
    months = Decimal(found.group(1)) * (12 if found.group(2) in ("year", "yr") else 1)
    return int(months) if months == months.to_integral_value() and months <= 600 else None


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, _plain(a), _plain(b)).ratio()


def _match(items, rfq_lines):
    """item index -> RFQ line_no. An explicit "Line 2" first, then the single clearly best description; each used once."""
    taken: dict[int, int] = {}
    used: set[int] = set()
    known = {line.line_no for line in rfq_lines}
    for index, item in enumerate(items):
        found = LINE_NUMBER.match(item.description or "")
        if found and int(found.group(1)) in known and int(found.group(1)) not in used:
            taken[index] = int(found.group(1))
            used.add(int(found.group(1)))
    for index, item in enumerate(items):
        if index in taken or not item.description:
            continue
        scores = sorted(((_similarity(item.description, line.description), line.line_no) for line in rfq_lines if line.line_no not in used), reverse=True)
        if scores and scores[0][0] >= MATCH_THRESHOLD and (len(scores) == 1 or scores[0][0] > scores[1][0]):
            taken[index] = scores[0][1]
            used.add(scores[0][1])
    return taken


def normalize(data: QuoteData, rfq_lines: list[RfqLineInfo], rfq_number: str) -> Normalized:
    if (data.document_type or "").strip().lower() not in QUOTATION_TYPES:
        return Normalized({}, [], [_issue("not_a_quotation", "This does not look like a quotation, so nothing was filled in. Enter your quote by hand.")])

    issues: list[dict] = []
    if data.rfq_reference and _squash(rfq_number) not in _squash(data.rfq_reference):
        issues.append(_issue("rfq_reference_mismatch", f"The document refers to {data.rfq_reference.strip()[:60]}, not to this request ({rfq_number})."))
    if data.currency and _plain(data.currency) not in RUPEE_NAMES:
        issues.append(_issue("currency_not_inr", "The document seems to be priced in another currency. Only rupees (INR) are accepted."))

    valid_until = to_date(data.valid_until)
    if valid_until is None:
        issues.append(_issue("missing_valid_until", "No valid-until date could be read. Enter it."))
    delivery_days = _whole(data.delivery_days, 3650)
    if delivery_days is None:
        issues.append(_issue("missing_delivery", "No delivery time could be read. Enter the number of days."))
    freight = _number(data.freight)
    header = {
        "valid_until": valid_until.isoformat() if valid_until else None,
        "delivery_days": delivery_days,
        "warranty_months": _warranty_months(data.warranty),
        "payment_terms": (data.payment_terms or "").strip()[:2000] or None,
        "freight": _money(freight) if freight is not None and freight >= 0 else None,
    }

    items = [i for i in data.items[:MAX_ITEMS] if i.description or i.unit_price]
    matched = _match(items, rfq_lines)
    by_no = {line.line_no: line for line in rfq_lines}
    lines: list[dict] = []
    for index, item in enumerate(items):
        number = matched.get(index)
        label = (item.description or "an item").strip()[:60]
        if number is None:
            issues.append(_issue("unmatched_item", f"“{label}” could not be matched to one line of the request, so it was left out."))
        rfq_line = by_no.get(number)
        price = _number(item.unit_price)
        quantity = _number(item.quantity)
        quantity = quantity if quantity is not None and quantity > 0 else None
        discount = _number(item.discount)
        discount = discount if discount is not None and 0 <= discount <= 100 else Decimal(0)
        tax = _number(item.tax_rate)
        tax = tax if tax is not None and 0 <= tax <= 100 else Decimal(0)
        if price is not None and price < 0:
            price = None
        if rfq_line is not None:
            if item.unit and _unit(item.unit) != _unit(rfq_line.unit_code):
                issues.append(_issue("unit_mismatch", f"Line {number} was priced per “{item.unit.strip()[:20]}”, but the request asks for {rfq_line.unit_code}.", line_no=number))
            if price is None:
                issues.append(_issue("missing_price", f"No price could be read for line {number}.", line_no=number))
        expected = None if price is None or quantity is None else quantity * price * (1 - discount / 100)
        total = _number(item.line_total)
        if expected is not None and total is not None and abs(total - expected) > expected * Decimal("0.01"):
            issues.append(_issue("total_mismatch", f"The line total printed for “{label}” does not match quantity × price.", line_no=number))
        lines.append({
            "rfq_line_no": number,
            "description": (item.description or "").strip()[:2000],
            "quantity": _money(quantity if quantity is not None else (rfq_line.quantity if rfq_line else None)),
            "unit_code": rfq_line.unit_code if rfq_line else None,
            "unit_price": _money(price),
            "discount_pct": _money(discount),
            "tax_rate": _money(tax),
            "line_delivery_days": _whole(item.delivery_days, 3650),
        })
    for line in rfq_lines:
        if line.line_no not in matched.values():
            issues.append(_issue("unmapped_rfq_line", f"Nothing was found for line {line.line_no} of the request ({line.description[:60]}).", line_no=line.line_no))
    return Normalized(header, lines, issues)
