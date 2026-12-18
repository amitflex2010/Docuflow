"""Quote arithmetic. The database applies the same rules when a version is submitted (submit_quote_version);
this is for previews, and a test holds the two to the same worked cases."""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
HUNDRED = Decimal(100)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Totals:
    subtotal: Decimal
    tax_total: Decimal
    grand_total: Decimal


def line_net(quantity: Decimal, unit_price: Decimal, discount_pct: Decimal) -> Decimal:
    return money(quantity * unit_price * (1 - discount_pct / HUNDRED))


def totals(lines, freight: Decimal) -> Totals:
    """Each priced line is rounded to 2 decimals before it is added, and so is its tax. No-bid and unpriced lines count for nothing."""
    subtotal = tax = Decimal(0)
    for line in lines:
        if line.no_bid or line.quantity is None or line.unit_price is None:
            continue
        net = line_net(line.quantity, line.unit_price, line.discount_pct)
        subtotal += net
        tax += money(net * line.tax_rate / HUNDRED)
    return Totals(subtotal, tax, money(subtotal + tax + freight))
