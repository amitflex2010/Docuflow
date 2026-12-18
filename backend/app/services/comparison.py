"""The submitted quotes of a closed RFQ side by side. During an evaluation, exactly the versions it pinned."""
import uuid
from dataclasses import asdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.api.deps import TenantContext
from app.models.tables import Requisition, Supplier, SupplierQuote, SupplierQuoteLine, SupplierQuoteVersion
from app.services import comparison_math as math, evaluations, quote_review, rfqs, scoring
from app.services.quote_math import money


def today() -> date:
    """Validity and delivery are calendar questions, asked in India where these buyers are."""
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def view(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    from app.services import awards  # awards is built on this comparison

    rfq = rfqs.find(context, rfq_id)
    if rfq.status not in evaluations.OPENED:
        raise quote_review.Sealed
    evaluation = evaluations.active(context, rfq_id)
    pinned = list(evaluation.versions.values()) if evaluation else list(evaluations.latest_submitted(context, rfq_id).values())
    found = context.db.execute(
        select(SupplierQuoteVersion, SupplierQuote.supplier_id, Supplier.name)
        .join(SupplierQuote, (SupplierQuote.tenant_id == SupplierQuoteVersion.tenant_id) & (SupplierQuote.id == SupplierQuoteVersion.quote_id))
        .join(Supplier, (Supplier.tenant_id == SupplierQuote.tenant_id) & (Supplier.id == SupplierQuote.supplier_id))
        .where(SupplierQuoteVersion.tenant_id == context.tenant_id, SupplierQuoteVersion.id.in_(pinned))
        .order_by(Supplier.name, Supplier.id)
    ).all()
    rfq_lines = rfqs._lines(context, rfq_id)
    needed_by = context.db.scalar(
        select(Requisition.needed_by).where(Requisition.tenant_id == context.tenant_id, Requisition.id == rfq.requisition_id)
    )
    now, previous = today(), awards.last_prices(context, rfq_id)
    quotes, by_line = [], {line.line_no: {} for line in rfq_lines}
    for version, supplier_id, name in found:
        lines = context.db.scalars(
            select(SupplierQuoteLine).where(SupplierQuoteLine.tenant_id == context.tenant_id, SupplierQuoteLine.version_id == version.id)
        )
        offers = {}
        for line in lines:
            rfq_line = next((r for r in rfq_lines if r.line_no == line.rfq_line_no), None)
            if rfq_line is not None:
                offers[line.rfq_line_no] = math.offer(line, rfq_line)
        full, flags = math.coverage(offers, rfq_lines)
        days = max([version.delivery_days, *(o.delivery_days for o in offers.values() if o.amount is not None and o.delivery_days is not None)])
        expired = version.valid_until < now
        if expired:
            flags.append(math.flag("validity_expired", None, f"The prices were valid until {version.valid_until:%d %b %Y}."))
        if needed_by is not None and now + timedelta(days=days) > needed_by:
            flags.append(math.flag("late_delivery", None, f"Delivery in {days} days is after the date needed, {needed_by:%d %b %Y}."))
        quotes.append({
            "supplier_id": supplier_id, "supplier_name": name, "version_id": version.id, "version_no": version.version_no,
            "net_total": version.subtotal, "tax_total": version.tax_total, "freight": money(version.freight),
            "landed_total": version.grand_total, "delivery_days": days, "warranty_months": version.warranty_months,
            "payment_terms": version.payment_terms, "valid_until": version.valid_until, "notes": version.notes,
            "full_coverage": full, "expired": expired, "flags": flags,
        })
        for number, found_offer in offers.items():
            by_line[number][supplier_id] = found_offer
    criteria = (evaluation.criteria if evaluation else None) or evaluations.criteria(context)
    marks = evaluation.manual_scores if evaluation else {}
    scored = scoring.score(quotes, criteria, marks)
    for q in quotes:
        q.update(scored[q["supplier_id"]])
        q["manual_notes"] = {k: m["note"] for k, m in marks.get(str(q["supplier_id"]), {}).items() if m.get("note")}
    expired = {q["supplier_id"] for q in quotes if q["expired"]}
    lines = []
    for line in rfq_lines:
        math.mark_lowest([o for supplier, o in by_line[line.line_no].items() if supplier not in expired])
        lines.append({
            "line_no": line.line_no, "description": line.description, "requested_quantity": line.quantity, "unit_code": line.unit_code,
            "specification": line.specification, "last_awarded": previous.get(line.line_no),
            "offers": {str(q["supplier_id"]): _out(by_line[line.line_no].get(q["supplier_id"])) for q in quotes},
        })
    return {
        "lines": lines,
        "quotes": quotes,
        "criteria": criteria,
        "terms": {"delivery_terms": rfq.delivery_terms, "payment_terms": rfq.payment_terms, "needed_by": needed_by},
    }


def _out(found: math.Offer | None) -> dict | None:
    return None if found is None else asdict(found)
