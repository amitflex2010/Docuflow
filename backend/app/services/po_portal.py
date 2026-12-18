"""What a supplier sees of its purchase orders. Every query runs as the supplier database role, which can read
only its own orders that have been sent, and only their sent versions; the filters here are a second lock."""
import json
import uuid

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.services import invoice_portal
from app.services.masters import Missing
from app.services.portal import PortalContext
from app.services.quote_math import money
from app.services.storage import Storage

# How far a buyer's revision has got is the buyer's business: the supplier only learns that one is coming.
HIDDEN = {"draft": "revision_pending", "approval_pending": "revision_pending", "approved": "revision_pending"}
MONEY = ("freight", "net_total", "tax_total", "total")
REFUSALS = {
    "order_cancelled": "This order has been cancelled.",
    "order_closed": "This order is closed.",
    "order_answered": "You have already answered this order.",
    "order_being_revised": "The buyer is revising this order. You will be told when the new version is sent.",
    "order_superseded": "A newer version of this order has been sent. Read that one before answering.",
}
HEADER = (
    "SELECT o.id, o.number, o.status, o.sent_version, o.acknowledged_version, v.total, v.expected_delivery, v.sent_at "
    "FROM purchase_orders o JOIN purchase_order_versions v ON v.tenant_id = o.tenant_id AND v.order_id = o.id "
    "AND v.version_no = o.sent_version WHERE o.tenant_id = :t AND o.supplier_id = :s"
)


def _item(context: PortalContext, row) -> dict:
    data = dict(row._mapping)
    data["status"] = HIDDEN.get(data["status"], data["status"])
    data["total"] = money(data["total"])
    return {**data, "buyer_name": context.buyer_name}


def list_orders(context: PortalContext) -> list[dict]:
    rows = context.db.execute(text(HEADER + " ORDER BY v.sent_at DESC, o.number DESC"), {"t": context.tenant_id, "s": context.supplier_id})
    return [_item(context, row) for row in rows]


def _header(context: PortalContext, order_id: uuid.UUID) -> dict:
    row = context.db.execute(text(HEADER + " AND o.id = :o"), {"t": context.tenant_id, "s": context.supplier_id, "o": order_id}).first()
    if row is None:
        raise Missing
    return _item(context, row)


def _versions(context: PortalContext, order_id: uuid.UUID) -> list[dict]:
    params = {"t": context.tenant_id, "o": order_id}
    versions = [dict(row._mapping) for row in context.db.execute(text(
        "SELECT id, version_no, status, delivery_address, delivery_terms, payment_terms, expected_delivery, notes, "
        "freight, net_total, tax_total, total, change_reason, pdf_storage_key, sent_at FROM purchase_order_versions "
        "WHERE tenant_id = :t AND order_id = :o ORDER BY version_no DESC"), params)]
    for version in versions:
        for key in MONEY:
            version[key] = money(version[key])
        version["lines"] = [
            {**line._mapping, "amount": money(line.amount)}
            for line in context.db.execute(text(
                "SELECT line_no, description, specification, quantity, unit_code, unit_price, discount_pct, tax_rate, amount "
                "FROM purchase_order_lines WHERE tenant_id = :t AND version_id = :v ORDER BY line_no"),
                {"t": context.tenant_id, "v": version["id"]})
        ]
    return versions


def detail(context: PortalContext, order_id: uuid.UUID) -> dict:
    return {**_header(context, order_id), "versions": _versions(context, order_id), "notices": _notices(context, order_id),
            "invoices": invoice_portal.listed(context, order_id), "can_invoice": invoice_portal.can_invoice(context, order_id),
            "receipts": [dict(row._mapping) for row in context.db.execute(
                text("SELECT * FROM supplier_order_receipts(:o)"), {"o": order_id})]}


def _notices(context: PortalContext, order_id: uuid.UUID) -> list[dict]:
    params = {"t": context.tenant_id, "o": order_id}
    notices = [dict(row._mapping) for row in context.db.execute(text(
        "SELECT id, challan_number, dispatched_on, expected_on, transporter, notes, created_at FROM delivery_notices "
        "WHERE tenant_id = :t AND order_id = :o ORDER BY created_at DESC"), params)]
    for notice in notices:
        notice["lines"] = [dict(row._mapping) for row in context.db.execute(text(
            "SELECT rfq_line_no, description, unit_code, quantity FROM delivery_notice_lines "
            "WHERE tenant_id = :t AND notice_id = :n ORDER BY rfq_line_no"), {"t": context.tenant_id, "n": notice["id"]})]
    return notices


def submit_invoice(context: PortalContext, storage: Storage, order_id: uuid.UUID, filename: str, data: bytes) -> dict:
    _header(context, order_id)  # 404 unless it is this supplier's sent order
    invoice_portal.submit(context, storage, order_id, filename, data)
    return detail(context, order_id)


def pdf_url(context: PortalContext, storage: Storage, order_id: uuid.UUID, version_no: int | None) -> str:
    header = _header(context, order_id)
    wanted = version_no or header["sent_version"]
    found = next((v for v in _versions(context, order_id) if v["version_no"] == wanted), None)
    if found is None or not found["pdf_storage_key"]:
        raise Missing
    return storage.signed_url(context.tenant_id, found["pdf_storage_key"])


class Refused(Exception):
    def __init__(self, message: str):
        self.message = message


class NoteRequired(Exception):
    pass


def respond(context: PortalContext, order_id: uuid.UUID, version_no: int, decision: str, note: str | None) -> dict:
    """The database function takes the order's lock and applies the rules; this role cannot write an order itself."""
    try:
        context.db.execute(
            text("SELECT respond_to_purchase_order(:o, :v, :d, :n, :u)"),
            {"o": order_id, "v": version_no, "d": decision, "n": note, "u": context.supplier_user_id},
        )
        context.db.commit()
    except DBAPIError as error:
        context.db.rollback()
        said = str(error)
        if "order_not_found" in said:
            raise Missing from error
        if "order_note_required" in said:
            raise NoteRequired from error
        message = next((m for code, m in REFUSALS.items() if code in said), None)
        if message is None:
            raise
        raise Refused(message) from error
    return detail(context, order_id)


NOTICE_REFUSALS = {
    "notice_not_accepted": (409, "Goods can be announced only for an order you have accepted."),
    "notice_invalid_line": (422, "Each line must be on the order, once, and within the ordered quantity."),
    "notice_invalid": (422, "Give the challan number, at least one line, and an arrival date on or after dispatch."),
    "notice_limit": (409, "This order already has as many notices as it can take."),
}


class NoticeRefused(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def notify(context: PortalContext, order_id: uuid.UUID, values: dict) -> dict:
    lines = [{"line_no": line["line_no"], "quantity": str(line["quantity"])} for line in values["lines"]]
    try:
        context.db.execute(
            text("SELECT notify_dispatch(:o, :challan_number, :dispatched_on, :expected_on, :transporter, :notes, CAST(:l AS jsonb), :u)"),
            {**{k: values[k] for k in ("challan_number", "dispatched_on", "expected_on", "transporter", "notes")},
             "o": order_id, "l": json.dumps(lines), "u": context.supplier_user_id},
        )
        context.db.commit()
    except DBAPIError as error:
        context.db.rollback()
        said = str(error.orig)
        if "order_not_found" in said:
            raise Missing from error
        found = next((m for code, m in NOTICE_REFUSALS.items() if code in said.split()), None)
        if found is None:
            raise
        raise NoticeRefused(*found) from error
    return detail(context, order_id)
