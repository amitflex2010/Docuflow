"""The shape the model must return. Everything is text or null; code converts it."""
import re
from datetime import date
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


def to_decimal(value: str | None, limit: Decimal = MAX_NUMBER) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(value.replace(",", "").replace("%", "").strip())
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
