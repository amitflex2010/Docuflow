"""Does an invoice agree with what was ordered, received and accepted? Pure: plain values in, differences out.

Nothing here reads the database or calls a model. Quantity and unit messages carry no prices, because warehouse
and quality staff read them."""
import re
from decimal import Decimal

from app.processing.schema import to_unit

ZERO = Decimal(0)
# Differences a manager may accept. The others have to be put right.
ACCEPTABLE = {"duplicate", "over_invoiced", "quantity_variance", "missing_qc", "rate_variance", "tax_variance",
              "freight_variance", "total_variance"}
TEAMS = {"over_invoiced": "warehouse", "quantity_variance": "warehouse", "missing_qc": "qc", "rate_variance": "purchase",
         "tax_variance": "purchase", "freight_variance": "purchase", "total_variance": "purchase"}
# The only differences shown to someone who may not see prices.
QUANTITY_TYPES = ("over_invoiced", "quantity_variance", "missing_qc", "unit_mismatch")
_FREIGHT = re.compile(r"\b(freight|transport(ation)?|cartage)\b", re.IGNORECASE)


def _plain(value) -> str:
    """A number written one way, so the same figures give the same fingerprint."""
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


def _words(value: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (value or "").lower()))


def pair(items: list[dict], lines: dict) -> list[dict]:
    """Which order line each invoice line is for. What a person chose is kept; the rest is suggested."""
    found = []
    for item in items:
        chosen, freight = item.get("order_line"), bool(item.get("is_freight"))
        if chosen is None and not freight:
            if _FREIGHT.search(item.get("description") or ""):
                freight = True
            elif len(lines) == 1:
                chosen = next(iter(lines))
            else:
                words = _words(item.get("description"))
                scores = sorted(
                    ((len(words & other) / max(1, min(len(words), len(other))), number)
                     for number, other in ((n, _words(line["description"])) for n, line in lines.items())),
                    reverse=True,
                )
                if scores and scores[0][0] >= 0.5 and (len(scores) == 1 or scores[0][0] > scores[1][0]):
                    chosen = scores[0][1]
        found.append({"order_line": None if freight else chosen, "freight": freight})
    return found


def _net(item: dict) -> Decimal | None:
    """The line before tax, after its discount."""
    if item.get("quantity") is None or item.get("unit_price") is None:
        return None
    return item["quantity"] * item["unit_price"] - (item.get("discount") or ZERO)


def _freight_amount(item: dict) -> Decimal | None:
    net = _net(item)
    return item.get("line_total") if net is None else net


def claims(items: list[dict], pairs: list[dict]) -> tuple[dict, Decimal]:
    """What an invoice takes of each order line's quantity, and of the order's freight."""
    quantities, freight = {}, ZERO
    for item, to in zip(items, pairs):
        if to["freight"]:
            freight += _freight_amount(item) or ZERO
        elif to["order_line"] is not None and item.get("quantity") is not None:
            quantities[to["order_line"]] = quantities.get(to["order_line"], ZERO) + item["quantity"]
    return quantities, freight


def _difference(kind: str, line: int, message: str, *figures) -> dict:
    return {"key": f"{kind}:{line}", "type": kind, "line": line, "message": message, "acceptable": kind in ACCEPTABLE,
            "team": TEAMS.get(kind, "accounts"), "fingerprint": "|".join(_plain(v) for v in (kind, line, *figures))}


def _name(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _same_supplier(invoice: dict, supplier: dict) -> bool:
    ours, theirs = supplier.get("gstin"), invoice.get("supplier_gstin")
    if ours and theirs:
        return ours.upper() == theirs.upper()
    a, b = _name(invoice.get("supplier_name")), _name(supplier.get("name"))
    return bool(a and b) and (a in b or b in a)


def match(invoice: dict, items: list[dict], *, lines: dict, supplier: dict, order_cancelled: bool, duplicates: list[str],
          claimed: dict, claimed_freight: Decimal, freight: Decimal, amount_tolerance: Decimal) -> list[dict]:
    found = []
    if not _same_supplier(invoice, supplier):
        found.append(_difference("supplier_mismatch", 0, f"The invoice is not from {supplier.get('name')}, the order's supplier.",
                                 invoice.get("supplier_name"), invoice.get("supplier_gstin"), supplier.get("gstin")))
    if order_cancelled:
        found.append(_difference("order_cancelled", 0, "The order was cancelled."))
    if duplicates:
        found.append(_difference("duplicate", 0, f"Possibly a duplicate of {', '.join(duplicates[:5])}.", *sorted(duplicates)))
    if not items:
        found.append(_difference("no_lines", 0, "The invoice has no line items to compare."))

    pairs = pair(items, lines)
    expected, comparable = ZERO, bool(items)  # what the total should come to, if every line could be worked out
    for number, (item, to) in enumerate(zip(items, pairs), start=1):
        rate = item.get("tax_rate")
        if to["freight"]:
            amount = _freight_amount(item)
            if amount is None:
                found.append(_difference("incomplete_line", number, f"Invoice line {number} has no amount."))
                comparable = False
            else:
                expected += amount * (1 + (rate or ZERO) / 100)
            continue
        line = lines.get(to["order_line"])
        if line is None:
            found.append(_difference("unpaired_line", number, f"Invoice line {number} is not paired with a line of the order.",
                                     item.get("description")))
            comparable = False
            continue
        net = _net(item)
        if net is None or item["quantity"] <= 0:
            found.append(_difference("incomplete_line", number, f"Invoice line {number} needs a quantity and a price.",
                                     item.get("quantity"), item.get("unit_price")))
            comparable = False
            continue
        unit, wanted = to_unit(item.get("unit")), to_unit(line["unit"])
        if unit and wanted and unit != wanted:
            found.append(_difference("unit_mismatch", number, f"Invoice line {number} is in {unit}; the order line is in {wanted}.",
                                     unit, wanted))
        price = (net / item["quantity"]).quantize(Decimal("0.0001"))
        if price > (line["price"] * (1 + line["price_pct"] / 100)).quantize(Decimal("0.0001")):
            found.append(_difference("rate_variance", number,
                                     f"Invoice line {number} bills {_money(price)} a unit; the order says {_money(line['price'])}.",
                                     price, line["price"], line["price_pct"], item["quantity"]))
        if rate is not None and rate != line["tax_rate"]:
            found.append(_difference("tax_variance", number,
                                     f"Invoice line {number} charges {_plain(rate)}% tax; the order says {_plain(line['tax_rate'])}%.",
                                     rate, line["tax_rate"], net))
        expected += net * (1 + (line["tax_rate"] if rate is None else rate) / 100)

    quantities, billed_freight = claims(items, pairs)
    for number, quantity in quantities.items():
        line = lines.get(number)
        if line is None:
            continue
        before = claimed.get(number, ZERO)
        total, allow = before + quantity, 1 + line["quantity_pct"] / 100
        usable = line["received"] - line["rejected"]
        ceiling = {"order": line["ordered"], "receipt": usable, "inspection": line["accepted"]}[line["mode"]]
        if total <= ceiling * allow:
            continue
        said = f"Order line {number} ({line['description']}): {_plain(total)} invoiced"
        said += f" including {_plain(before)} on earlier invoices" if before else ""
        if total > max(line["ordered"], ceiling) * allow:
            kind, said = "over_invoiced", f"{said}, but {_plain(line['ordered'])} ordered."
        elif line["mode"] == "inspection" and total <= usable * allow:
            kind, said = "missing_qc", f"{said}, but inspection has accepted {_plain(line['accepted'])}."
        else:
            kind = "quantity_variance"
            said = f"{said}, but {_plain(ceiling)} {'accepted' if line['mode'] == 'inspection' else 'received and not rejected'}."
        found.append(_difference(kind, number, said, total, ceiling, line["ordered"], line["quantity_pct"]))

    if billed_freight and claimed_freight + billed_freight > freight + amount_tolerance:
        found.append(_difference("freight_variance", 0,
                                 f"Freight billed comes to {_money(claimed_freight + billed_freight)}; the order allows {_money(freight)}.",
                                 claimed_freight + billed_freight, freight))
    total = invoice.get("total")
    # Against what its own lines bill: a wrong price or tax rate is its own difference, and accepting it must not
    # let a total that goes further through.
    if comparable and total is not None and total > expected + amount_tolerance:
        found.append(_difference("total_variance", 0,
                                 f"The invoice totals {_money(total)}; its lines come to {_money(expected)}.",
                                 total, expected.quantize(Decimal("0.01"))))
    return found
