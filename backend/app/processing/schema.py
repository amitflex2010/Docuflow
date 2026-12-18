"""The shape the model must return. Everything is text or null; code converts it."""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel

# Largest value the numeric(18,4) columns can hold.
MAX_NUMBER = Decimal("1e14")


class ItemData(BaseModel):
    description: str | None
    hsn_sac: str | None
    quantity: str | None
    unit: str | None
    unit_price: str | None
    discount: str | None
    tax_rate: str | None
    line_total: str | None


class InvoiceData(BaseModel):
    invoice_number: str | None
    invoice_date: str | None
    due_date: str | None
    po_number: str | None
    supplier_name: str | None
    supplier_gstin: str | None
    supplier_address: str | None
    supplier_state: str | None
    buyer_name: str | None
    buyer_gstin: str | None
    buyer_address: str | None
    buyer_state: str | None
    currency: str | None
    taxable_amount: str | None
    discount: str | None
    round_off: str | None
    cgst: str | None
    sgst: str | None
    igst: str | None
    cess: str | None
    total: str | None
    items: list[ItemData]
    document_type: str | None


_MONEY_MARKS = re.compile(r"₹|\brs\.?|\binr\b|/-|,|%", re.IGNORECASE)
# Indian invoices put the day before the month.
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y")
_UNITS = {
    "NOS": ("NO", "NOS", "PC", "PCS", "PIECE", "PIECES", "NUMBER", "NUMBERS"),
    "KG": ("KG", "KGS", "KILOGRAM", "KILOGRAMS"),
    "M": ("M", "MTR", "MTRS", "METER", "METERS", "METRE", "METRES"),
    "L": ("L", "LTR", "LTRS", "LITRE", "LITRES", "LITER", "LITERS"),
    "MT": ("MT", "TON", "TONS", "TONNE", "TONNES"),
    "SET": ("SET", "SETS"),
    "BOX": ("BOX", "BOXES"),
}


def to_decimal(value: str | None, limit: Decimal = MAX_NUMBER) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(_MONEY_MARKS.sub("", value).strip())
    except InvalidOperation:
        return None
    if not number.is_finite() or abs(number) >= limit:
        return None
    return number


def to_date(value: str | None) -> date | None:
    if value is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def to_invoice_date(value: str | None) -> date | None:
    """Like to_date, but also the day-first ways an Indian invoice writes a date."""
    if value is None:
        return None
    for pattern in _DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    return None


def to_currency(value: str | None) -> str | None:
    word = (value or "").strip().upper().rstrip(".")
    return "INR" if word in ("₹", "RS", "INR", "RUPEES") else word or None


def to_unit(value: str | None) -> str | None:
    word = (value or "").strip().upper().rstrip(".")
    return next((unit for unit, names in _UNITS.items() if word in names), word or None)


def to_gstin(value: str | None) -> str | None:
    return re.sub(r"\s", "", value or "").upper() or None


def to_document_type(value: str | None) -> str | None:
    word = re.sub(r"[\s-]", "_", (value or "").strip().lower())
    if not word:
        return None
    return word if word in ("invoice", "credit_note") else "other"
