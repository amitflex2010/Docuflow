"""Judging the quotes of a closed RFQ. Starting an evaluation pins each supplier's latest submitted version, and from
then on no supplier can add or change anything, until the buyer reopens it."""
import uuid

from sqlalchemy import delete, func, select, update

from app.api.deps import TenantContext
from app.models.tables import AuditLog, EvaluationCriterion, QuoteEvaluation, RfqInvitation, SupplierAward, SupplierQuote, SupplierQuoteVersion
from app.services import rfqs, scoring

# The states in which the buyer may see quotes: the request has closed.
OPENED = ("closed", "evaluation", "awarded")


def latest_submitted(context: TenantContext, rfq_id: uuid.UUID) -> dict[uuid.UUID, uuid.UUID]:
    """supplier_id -> the id of its latest submitted version."""
    rows = context.db.execute(
        select(SupplierQuote.supplier_id, SupplierQuoteVersion.id)
        .join(SupplierQuoteVersion, (SupplierQuoteVersion.tenant_id == SupplierQuote.tenant_id) & (SupplierQuoteVersion.quote_id == SupplierQuote.id))
        .where(SupplierQuote.tenant_id == context.tenant_id, SupplierQuote.rfq_id == rfq_id, SupplierQuoteVersion.status == "submitted")
        .order_by(SupplierQuoteVersion.version_no)
    )
    return {supplier: version for supplier, version in rows}


def active(context: TenantContext, rfq_id: uuid.UUID, lock: bool = False) -> QuoteEvaluation | None:
    query = select(QuoteEvaluation).where(
        QuoteEvaluation.tenant_id == context.tenant_id, QuoteEvaluation.rfq_id == rfq_id, QuoteEvaluation.active
    )
    return context.db.scalar(query.with_for_update() if lock else query)


def start(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    # The lock comes first: a submit under a revision grant either finishes before the versions are read, or is refused.
    rfq = rfqs.find(context, rfq_id, lock=True)
    if rfq.status != "closed":
        raise rfqs.WrongState
    ended = context.db.execute(
        update(RfqInvitation)
        .where(RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == rfq_id, RfqInvitation.revision_until > func.now())
        .values(revision_until=None)
    ).rowcount
    versions = latest_submitted(context, rfq_id)
    if not versions:
        context.db.rollback()
        raise rfqs.Invalid("No supplier has submitted a quote, so there is nothing to evaluate.")
    rfq.status = "evaluation"
    context.db.add(
        QuoteEvaluation(
            tenant_id=context.tenant_id, rfq_id=rfq_id, created_by=context.user_id,
            versions={str(supplier): str(version) for supplier, version in versions.items()},
            criteria=criteria(context),  # a copy: changing the settings later does not move this evaluation
        )
    )
    rfqs._event(context, rfq_id, "evaluation_started", quotes=len(versions), grants_ended=ended)
    rfqs._audit(context, "rfq.evaluation_started", rfq, quotes=len(versions))
    context.db.commit()
    return rfqs.view(context, rfq)


def reopen(context: TenantContext, rfq_id: uuid.UUID, reason: str) -> dict:
    """Back to closed, for example to let a supplier revise. The next evaluation is a new one."""
    rfq = rfqs.find(context, rfq_id, lock=True)
    if rfq.status != "evaluation" or live_award(context, rfq_id):
        raise rfqs.WrongState
    evaluation = active(context, rfq_id, lock=True)
    if evaluation is not None:
        evaluation.active = False
    rfq.status = "closed"
    rfqs._event(context, rfq_id, "evaluation_reopened")
    rfqs._audit(context, "rfq.evaluation_reopened", rfq, reason=reason)
    context.db.commit()
    return rfqs.view(context, rfq)


def criteria(context: TenantContext) -> list[dict]:
    """The organization's scoring list, or the standard one until it has made its own."""
    rows = context.db.scalars(
        select(EvaluationCriterion).where(EvaluationCriterion.tenant_id == context.tenant_id).order_by(EvaluationCriterion.position)
    ).all()
    if not rows:
        return [dict(row) for row in scoring.DEFAULTS]
    return [{"key": r.key, "name": r.name, "kind": r.kind, "weight": r.weight} for r in rows]


def replace_criteria(context: TenantContext, rows: list[dict]) -> list[dict]:
    before = criteria(context)
    context.db.execute(delete(EvaluationCriterion).where(EvaluationCriterion.tenant_id == context.tenant_id))
    manual = 0
    for position, row in enumerate(rows):
        key = row["kind"]
        if key == "manual":
            manual += 1
            key = f"manual_{manual}"
        context.db.add(EvaluationCriterion(tenant_id=context.tenant_id, key=key, position=position, **row))
    context.db.flush()
    after = criteria(context)
    context.db.add(
        AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="evaluation_criteria.changed",
                 detail={"before": before, "after": after})
    )
    context.db.commit()
    return after


def set_score(context: TenantContext, rfq_id: uuid.UUID, supplier_id: uuid.UUID, key: str, value: int, note: str | None) -> None:
    rfq = rfqs.find(context, rfq_id, lock=True)
    evaluation = active(context, rfq_id, lock=True)
    if rfq.status != "evaluation" or evaluation is None or live_award(context, rfq_id):
        raise rfqs.WrongState
    if str(supplier_id) not in evaluation.versions:
        raise rfqs.Invalid("That supplier's quote is not part of this evaluation.")
    if not any(c["key"] == key and c["kind"] == "manual" for c in evaluation.criteria):
        raise rfqs.Invalid("That is not a criterion scored by hand.")
    marks = dict(evaluation.manual_scores)
    before = marks.get(str(supplier_id), {}).get(key)
    marks[str(supplier_id)] = {**marks.get(str(supplier_id), {}), key: {"score": value, "note": note}}
    evaluation.manual_scores = marks
    rfqs._audit(context, "rfq.scored", rfq, supplier_id=str(supplier_id), key=key, score=value,
                previous=None if before is None else before["score"])
    context.db.commit()


def live_award(context: TenantContext, rfq_id: uuid.UUID) -> bool:
    """Is a recommendation waiting for a decision, or already approved?"""
    found = context.db.scalar(
        select(SupplierAward.id).where(
            SupplierAward.tenant_id == context.tenant_id, SupplierAward.rfq_id == rfq_id,
            SupplierAward.status.in_(("pending", "approved")),
        )
    )
    return found is not None
