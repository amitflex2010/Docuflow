"""Deterministic checks on an invoice's values. Pure: no database, no model.

A blocking issue stops the invoice being confirmed; the others can be accepted with a note.
A check runs only when the values it needs are there; a missing one is reported as missing."""
import re
from datetime import date
from decimal import Decimal

TOLERANCE = Decimal("1.00")  # rupees, for every arithmetic check
GSTIN_PATTERN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ZERO = Decimal(0)


def gstin_ok(value: str) -> bool:
    """Format and check digit only. It says nothing about whether the number is registered."""
    if not GSTIN_PATTERN.fullmatch(value):
        return False
    total = 0
    for position, character in enumerate(value[:14]):
        product = _DIGITS.index(character) * (2 if position % 2 else 1)
        total += product // 36 + product % 36
    return value[14] == _DIGITS[(36 - total % 36) % 36]


def number_key(value: str | None) -> str:
    """An invoice or order number without case or separators, for comparing."""
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _issue(code: str, message: str, blocking: bool = False) -> dict:
    return {"code": code, "message": message, "blocking": blocking}


def _near(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= TOLERANCE


def _net(item: dict) -> Decimal | None:
    if item.get("quantity") is None or item.get("unit_price") is None:
        return None
    return item["quantity"] * item["unit_price"] - (item.get("discount") or ZERO)


def check(invoice: dict | None, items: list[dict], *, order_number: str | None, master_gstin: str | None,
          duplicates: list[str], today: date, order_cancelled: bool = False) -> list[dict]:
    no_order = _issue("no_order", "Choose the purchase order this invoice is for.", True)
    if invoice is None:
        issues = [_issue("no_invoice", "Nothing has been read from the file. Enter the invoice by hand.", True)]
        return issues if order_number else issues + [no_order]

    issues = [] if order_number else [no_order]
    for name, label in (("invoice_number", "invoice number"), ("invoice_date", "invoice date"),
                        ("supplier_name", "supplier name"), ("total", "total")):
        if invoice.get(name) is None:
            issues.append(_issue(f"missing_{name}", f"The {label} is missing.", True))
    if invoice.get("document_type") in ("credit_note", "other"):
        kind = "a credit note" if invoice["document_type"] == "credit_note" else "something other than an invoice"
        issues.append(_issue("not_an_invoice", f"This looks like {kind}.", True))

    taxes = [invoice.get(name) or ZERO for name in ("cgst", "sgst", "igst", "cess")]
    cgst, sgst, igst, _ = taxes
    tax = sum(taxes, ZERO)
    taxable, total = invoice.get("taxable_amount"), invoice.get("total")
    discount, round_off = invoice.get("discount") or ZERO, invoice.get("round_off") or ZERO

    if taxable is None:
        issues.append(_issue("missing_taxable_amount", "The taxable amount is missing."))
    if not items:
        issues.append(_issue("no_lines", "No line items were read."))
    for number, item in enumerate(items, start=1):
        net, printed = _net(item), item.get("line_total")
        if net is None or printed is None:
            continue
        rate = item.get("tax_rate")
        if not _near(printed, net) and not (rate is not None and _near(printed, net * (1 + rate / 100))):
            issues.append(_issue("line_amount", f"Line {number}: the line total is not quantity × price less discount."))
    printed = [item.get("line_total") for item in items]
    if items and taxable is not None and all(value is not None for value in printed):
        added = sum(printed, ZERO)
        # Line totals may be before or after tax, and before or after a discount on the whole invoice.
        wanted = [taxable, taxable + discount] + ([total - round_off] if total is not None else [])
        if not any(_near(added, value) for value in wanted):
            issues.append(_issue("lines_total", "The line totals do not add up to the taxable amount."))
    if taxable is not None and total is not None:
        expected = taxable + tax + round_off
        if not (_near(total, expected) or _near(total, expected - discount)):
            issues.append(_issue("header_total", "Taxable amount, taxes and round-off do not add up to the total."))
    if (igst and (cgst or sgst)) or not _near(cgst, sgst):
        issues.append(_issue("tax_split", "Expected either IGST, or equal CGST and SGST."))
    if tax and items and all(_net(i) is not None and i.get("tax_rate") is not None for i in items):
        expected = sum((_net(i) * i["tax_rate"] / 100 for i in items), ZERO)
        if not _near(tax - (invoice.get("cess") or ZERO), expected):
            issues.append(_issue("tax_amount", "The tax does not follow from the line tax rates."))

    supplier_gstin, buyer_gstin = invoice.get("supplier_gstin"), invoice.get("buyer_gstin")
    if supplier_gstin and not gstin_ok(supplier_gstin):
        issues.append(_issue("gstin_invalid", "The supplier GSTIN is not a valid number."))
    if buyer_gstin and not gstin_ok(buyer_gstin):
        issues.append(_issue("buyer_gstin_invalid", "The buyer GSTIN is not a valid number."))
    if supplier_gstin and master_gstin and supplier_gstin != master_gstin:
        issues.append(_issue("gstin_mismatch", "The supplier GSTIN differs from the supplier's record."))
    if order_number and invoice.get("po_number") and number_key(invoice["po_number"]) != number_key(order_number):
        issues.append(_issue("po_mismatch", f"The invoice names order {invoice['po_number']}, not {order_number}."))
    if invoice.get("currency") and invoice["currency"] != "INR":
        issues.append(_issue("currency_not_inr", "The invoice is not in rupees."))
    if invoice.get("invoice_date") and invoice["invoice_date"] > today:
        issues.append(_issue("date_in_future", "The invoice date is in the future."))
    if order_cancelled:
        issues.append(_issue("order_cancelled", "The order was cancelled."))
    if duplicates:
        issues.append(_issue("possible_duplicate", f"Possibly a duplicate of {', '.join(duplicates[:5])}."))
    return issues
