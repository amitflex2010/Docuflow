"""One supplier's offer against one RFQ line, and whether a quote covers the whole request. Pure arithmetic."""
from dataclasses import dataclass
from decimal import Decimal

from app.services.quote_math import HUNDRED, line_net, money


@dataclass
class Offer:
    quantity: Decimal | None
    unit_code: str | None
    unit_price: Decimal | None
    discount_pct: Decimal
    tax_rate: Decimal
    net: Decimal | None
    tax: Decimal | None
    amount: Decimal | None
    delivery_days: int | None
    spec_response: str | None
    no_bid: bool
    short: bool = False
    over: bool = False
    other_unit: bool = False
    lowest: bool = False


def offer(line, rfq_line) -> Offer:
    priced = not line.no_bid and line.quantity is not None and line.unit_price is not None
    net = line_net(line.quantity, line.unit_price, line.discount_pct) if priced else None
    tax = money(net * line.tax_rate / HUNDRED) if priced else None
    return Offer(
        quantity=line.quantity, unit_code=line.unit_code, unit_price=line.unit_price, discount_pct=line.discount_pct,
        tax_rate=line.tax_rate, net=net, tax=tax, amount=net + tax if priced else None,
        delivery_days=line.line_delivery_days, spec_response=line.spec_response, no_bid=line.no_bid,
        short=priced and line.quantity < rfq_line.quantity,
        over=priced and line.quantity > rfq_line.quantity,
        other_unit=priced and bool(line.unit_code) and (line.unit_code or "").lower() != (rfq_line.unit_code or "").lower(),
    )


def comparable(found: Offer | None) -> bool:
    """Priced, for at least the quantity asked, in the unit asked."""
    return found is not None and found.amount is not None and not found.short and not found.other_unit


def flag(code: str, line_no: int | None, message: str) -> dict:
    return {"code": code, "line_no": line_no, "message": message}


def coverage(offers: dict[int, Offer], rfq_lines) -> tuple[bool, list[dict]]:
    """(does the quote cover every line as asked, what is wrong or worth knowing line by line)."""
    full, flags = True, []
    for line in rfq_lines:
        n = line.line_no
        found = offers.get(n)
        if found is None or found.no_bid or found.amount is None:
            full = False
            if found is not None and found.no_bid:
                flags.append(flag("no_bid", n, f"Line {n}: no bid."))
            else:
                flags.append(flag("not_quoted", n, f"Line {n}: not quoted."))
            continue
        if found.short:
            flags.append(flag("short_quantity", n, f"Line {n}: offers less than the quantity asked."))
        if found.over:
            flags.append(flag("over_quantity", n, f"Line {n}: quotes more than the quantity asked."))
        if found.other_unit:
            flags.append(flag("unit_mismatch", n, f"Line {n}: priced per {found.unit_code}, not {line.unit_code}."))
        if (line.specification or "").strip() and not (found.spec_response or "").strip():
            flags.append(flag("spec_unanswered", n, f"Line {n}: the specification was not answered."))
        full = full and comparable(found)
    return full, flags


def mark_lowest(offers: list[Offer]) -> None:
    """Lowest cost per unit, tax included, among the offers that can be compared."""
    usable = [o for o in offers if comparable(o)]
    if not usable:
        return
    cheapest = min(o.amount / o.quantity for o in usable)
    for o in usable:
        o.lowest = o.amount / o.quantity == cheapest
