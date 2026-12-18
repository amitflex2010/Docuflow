"""The purchase order as a PDF. Pure: everything it prints is handed to it."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.quote_math import money

STYLES = getSampleStyleSheet()
BODY, HEADING, TITLE = STYLES["BodyText"], STYLES["Heading3"], STYLES["Title"]


def _p(text, style=BODY) -> Paragraph:
    # The built-in fonts only draw Latin-1; anything else is shown as "?" rather than failing the order.
    safe = str(text).encode("cp1252", "replace").decode("cp1252")
    return Paragraph(escape(safe).replace("\n", "<br/>"), style)


def _number(value) -> str:
    return f"{value.normalize():f}"


def _party(title: str, party: dict) -> list:
    block = [_p(title, HEADING), _p(party["name"])]
    if party.get("address"):
        block.append(_p(party["address"]))
    if party.get("gstin"):
        block.append(_p(f"GSTIN: {party['gstin']}"))
    return block


def _table(rows, widths, **kwargs) -> Table:
    table = Table(rows, colWidths=widths, splitInRow=1, **kwargs)  # one very long cell may run onto the next page
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.grey)]))
    return table


def build(order: dict) -> bytes:
    out = BytesIO()
    document = SimpleDocTemplate(out, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                                 title=order["number"], author=order["buyer"]["name"])
    story = [
        _p("Purchase Order", TITLE),
        _p(f"{order['number']}    Version {order['version_no']}    Date {order['date']:%d %b %Y}", HEADING),
        Table([[_party("From", order["buyer"]), _party("To", order["supplier"])]], colWidths=[90 * mm, 90 * mm],
              style=[("VALIGN", (0, 0), (-1, -1), "TOP")], splitInRow=1),
        Spacer(1, 4 * mm),
    ]
    terms = [("Deliver to", order["delivery_address"]), ("Expected delivery", f"{order['expected_delivery']:%d %b %Y}"),
             ("Delivery terms", order["delivery_terms"]), ("Payment terms", order["payment_terms"]),
             ("Change", order["change_reason"])]
    story += [_table([[_p(k), _p(v)] for k, v in terms if v], [35 * mm, 145 * mm]), Spacer(1, 4 * mm)]
    rows = [[_p(h) for h in ("#", "Item", "Quantity", "Rate (INR)", "Disc %", "GST %", "Amount (INR)")]]
    for line in order["lines"]:
        item = [_p(line["description"])] + ([_p(line["specification"])] if line["specification"] else [])
        rows.append([
            _p(line["line_no"]), item, _p(f"{_number(line['quantity'])} {line['unit_code'] or ''}"), _p(money(line["unit_price"])),
            _p(_number(line["discount_pct"])), _p(_number(line["tax_rate"])), _p(money(line["amount"])),
        ])
    story.append(_table(rows, [8 * mm, 66 * mm, 24 * mm, 24 * mm, 15 * mm, 15 * mm, 28 * mm], repeatRows=1))
    sums = [("Net", "net_total"), ("GST", "tax_total"), ("Freight", "freight"), ("Total", "total")]
    story += [Spacer(1, 3 * mm), _table([[_p(f"{name} (INR)"), _p(money(order[key]))] for name, key in sums], [40 * mm, 35 * mm], hAlign="RIGHT")]
    if order["notes"]:
        story += [_p("Notes", HEADING), _p(order["notes"])]
    document.build(story)
    return out.getvalue()
