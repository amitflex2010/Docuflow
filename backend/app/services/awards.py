"""Who is recommended for each line, the second person's decision, and what the suppliers are told.

Every path that changes an award locks the RFQ row first."""
import json
import uuid
from decimal import Decimal

from sqlalchemy import func, select, text

from app.api.deps import TenantContext
from app.core.permissions import roles_granting
from app.models.tables import (
    ApprovalInstance,
    ApprovalPolicy,
    ApprovalTask,
    AuditLog,
    Item,
    QuoteEvaluation,
    Rfq,
    RfqInvitation,
    Supplier,
    SupplierAward,
    SupplierAwardLine,
    SupplierQuoteVersion,
    TenantUser,
)
from app.services import approvals, comparison, evaluations, rfqs
from app.services.quote_math import money

OBJECT = "award"
APPROVE, APPROVE_HIGH = "awards.approve", "awards.approve_high"
POLICY_DEFAULT = {"high_value_threshold": "500000.00", "high_value_category_ids": [], "notify_unsuccessful": True}
DEFAULT_STEPS = [{"step": 1, "approver": "anyone", "permission": APPROVE, **POLICY_DEFAULT}]


def policy(context: TenantContext) -> ApprovalPolicy:
    return approvals._policy(context, OBJECT, DEFAULT_STEPS)


def _settings(step: dict) -> dict:
    return {key: step[key] for key in POLICY_DEFAULT}


def read_policy(context: TenantContext) -> dict:
    step = policy(context).steps[0]
    context.db.commit()
    return _settings(step)


def replace_policy(context: TenantContext, values: dict) -> dict:
    """A new version; approvals already under way keep the one they started under."""
    current = policy(context)
    step = {
        **current.steps[0],
        **values,
        "high_value_threshold": f"{values['high_value_threshold']:.2f}",
        "high_value_category_ids": [str(i) for i in values["high_value_category_ids"]],
    }
    current.active = False
    context.db.add(
        ApprovalPolicy(tenant_id=context.tenant_id, object_type=OBJECT, version=current.version + 1, steps=[step])
    )
    context.db.add(
        AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="award_policy.changed",
                 detail={"before": _settings(current.steps[0]), "after": _settings(step)})
    )
    context.db.commit()
    return _settings(step)


def _active_suppliers(context: TenantContext, ids: set[uuid.UUID]) -> bool:
    found = context.db.scalar(
        select(func.count()).select_from(Supplier)
        .where(Supplier.tenant_id == context.tenant_id, Supplier.id.in_(ids), Supplier.status == "active")
    )
    return found == len(ids)


def _permission(context: TenantContext, step: dict, rfq_id: uuid.UUID, line_nos: list[int], total: Decimal) -> str:
    if total > Decimal(step["high_value_threshold"]):
        return APPROVE_HIGH
    lines = {line.line_no: line for line in rfqs._lines(context, rfq_id)}
    item_ids = [lines[n].item_id for n in line_nos if lines[n].item_id is not None]
    categories = context.db.scalars(select(Item.category_id).where(Item.tenant_id == context.tenant_id, Item.id.in_(item_ids)))
    listed = set(step["high_value_category_ids"])
    return APPROVE_HIGH if any(str(c) in listed for c in categories if c is not None) else APPROVE


def recommend(context: TenantContext, rfq_id: uuid.UUID, values: dict) -> dict:
    rfq = rfqs.find(context, rfq_id, lock=True)
    evaluation = evaluations.active(context, rfq_id, lock=True)
    if rfq.status != "evaluation" or evaluation is None or evaluations.live_award(context, rfq_id):
        raise rfqs.WrongState
    compared = comparison.view(context, rfq_id)
    quotes = {q["supplier_id"]: q for q in compared["quotes"]}
    if any(q["full_coverage"] and not q["expired"] and q["total"] is None for q in quotes.values()):
        raise rfqs.Invalid("Enter every manual score before recommending a supplier.")
    by_line = {line["line_no"]: line for line in compared["lines"]}
    chosen = []
    for pick in sorted(values["lines"], key=lambda p: p["line_no"]):
        number, supplier = pick["line_no"], pick["supplier_id"]
        line, quote = by_line.get(number), quotes.get(supplier)
        offer = line["offers"].get(str(supplier)) if line and quote else None
        if offer is None or offer["amount"] is None:
            raise rfqs.Invalid(f"Line {number} has no price from that supplier.")
        if quote["expired"]:
            raise rfqs.Invalid(f"{quote['supplier_name']}'s prices are no longer valid.")
        chosen.append((number, supplier, offer, quote))
    winners = {supplier for _, supplier, _, _ in chosen}
    if not _active_suppliers(context, winners):
        raise rfqs.Invalid("Only an active supplier can be awarded.")
    override = values.get("override_reason") or None
    if override is None and any(quotes[s]["rank"] != 1 for s in winners):
        raise rfqs.Invalid("Give a reason for choosing a quote that did not score highest.")
    # Freight is what the supplier quoted for its whole offer, charged once to each winner.
    total = money(sum(offer["amount"] for _, _, offer, _ in chosen) + sum(quotes[s]["freight"] for s in winners))

    active = policy(context)
    permission = _permission(context, active.steps[0], rfq_id, [n for n, _, _, _ in chosen], total)
    others = context.db.scalar(
        select(func.count()).select_from(TenantUser).where(
            TenantUser.tenant_id == context.tenant_id,
            TenantUser.user_id != context.user_id,
            TenantUser.roles.overlap(roles_granting(permission, "approvals.read")),
        )
    )
    if not others:
        raise approvals.NoApprover

    kept = ("supplier_id", "supplier_name", "version_id", "landed_total", "total", "rank", "scores", "manual_notes",
            "full_coverage", "expired", "flags")
    snapshot = {"criteria": compared["criteria"], "quotes": [{k: q[k] for k in kept} for q in compared["quotes"]]}
    award = SupplierAward(
        id=uuid.uuid4(), tenant_id=context.tenant_id, rfq_id=rfq_id, evaluation_id=evaluation.id,
        justification=values["justification"], override_reason=override, total=total, required_permission=permission,
        snapshot=json.loads(json.dumps(snapshot, default=str)), recommended_by=context.user_id,
    )
    context.db.add(award)
    context.db.flush()
    for number, supplier, offer, quote in chosen:
        context.db.add(
            SupplierAwardLine(
                tenant_id=context.tenant_id, award_id=award.id, rfq_line_no=number, supplier_id=supplier,
                version_id=quote["version_id"], quantity=offer["quantity"], unit_code=offer["unit_code"],
                unit_price=offer["unit_price"], discount_pct=offer["discount_pct"], tax_rate=offer["tax_rate"],
                amount=offer["amount"],
            )
        )
    instance = ApprovalInstance(id=uuid.uuid4(), tenant_id=context.tenant_id, object_type=OBJECT, object_id=award.id,
                                policy_id=active.id, policy_version=active.version)
    context.db.add(instance)
    context.db.flush()
    context.db.add(ApprovalTask(tenant_id=context.tenant_id, instance_id=instance.id, step_no=1, assignee_permission=permission))
    rfqs._event(context, rfq_id, "award_recommended", award_id=str(award.id))
    rfqs._audit(context, "award.recommended", rfq, award_id=str(award.id), total=str(total), override=override)
    context.db.commit()
    return _view(context, award)


def _view(context: TenantContext, award: SupplierAward) -> dict:
    rows = context.db.execute(
        select(SupplierAwardLine, Supplier.name)
        .join(Supplier, (Supplier.tenant_id == SupplierAwardLine.tenant_id) & (Supplier.id == SupplierAwardLine.supplier_id))
        .where(SupplierAwardLine.tenant_id == context.tenant_id, SupplierAwardLine.award_id == award.id)
        .order_by(SupplierAwardLine.rfq_line_no)
    ).all()
    data = {c.name: getattr(award, c.name) for c in SupplierAward.__table__.columns}
    data["total"] = money(award.total)
    data["lines"] = [
        {"line_no": line.rfq_line_no, "supplier_id": line.supplier_id, "supplier_name": name, "quantity": line.quantity,
         "unit_code": line.unit_code, "unit_price": line.unit_price, "amount": money(line.amount)}
        for line, name in rows
    ]
    return data


def history(context: TenantContext, rfq_id: uuid.UUID) -> list[dict]:
    rfqs.find(context, rfq_id)
    rows = context.db.scalars(
        select(SupplierAward)
        .where(SupplierAward.tenant_id == context.tenant_id, SupplierAward.rfq_id == rfq_id)
        .order_by(SupplierAward.created_at.desc())
    )
    return [_view(context, award) for award in rows]


def _check_still_true(context: TenantContext, award: SupplierAward) -> None:
    """Days can pass between the recommendation and the decision."""
    lines = context.db.execute(
        select(SupplierAwardLine.supplier_id, SupplierQuoteVersion.valid_until)
        .join(SupplierQuoteVersion, (SupplierQuoteVersion.tenant_id == SupplierAwardLine.tenant_id)
              & (SupplierQuoteVersion.id == SupplierAwardLine.version_id))
        .where(SupplierAwardLine.tenant_id == context.tenant_id, SupplierAwardLine.award_id == award.id)
    ).all()
    if any(valid_until < comparison.today() for _, valid_until in lines):
        raise approvals.Refused("A recommended quote is no longer valid. Reject it and ask for a new quote.")
    if not _active_suppliers(context, {supplier for supplier, _ in lines}):
        raise approvals.Refused("A recommended supplier is no longer active.")


def decide(context: TenantContext, task: ApprovalTask, instance: ApprovalInstance, action: str, reason: str | None) -> list[dict]:
    """The caller holds the task row. Returns the emails to send once this has committed."""
    award = context.db.scalar(
        select(SupplierAward).where(SupplierAward.tenant_id == context.tenant_id, SupplierAward.id == instance.object_id)
    )
    rfq = rfqs.find(context, award.rfq_id, lock=True)
    context.db.refresh(award, with_for_update=True)
    if award.recommended_by == context.user_id or task.assignee_permission not in context.permissions:
        raise approvals.Forbidden
    if task.status != "pending" or award.status != "pending" or rfq.status != "evaluation":
        raise approvals.WrongState
    if action != "approve" and reason is None:
        raise approvals.ReasonRequired
    if action == "approve":
        _check_still_true(context, award)
    outcome = approvals.OUTCOMES[action][0]
    now = context.db.scalar(select(func.now()))
    task.status, task.decided_by, task.decided_at, task.reason = outcome, context.user_id, now, reason
    instance.status, instance.decided_at = outcome, now
    deliveries = _tell(context, rfq, award) if action == "approve" else []
    # Set last: once it says approved the database lets nothing change it.
    award.status, award.decided_by, award.decided_at, award.decision_reason = outcome, context.user_id, now, reason
    rfqs._event(context, rfq.id, f"award_{outcome}", award_id=str(award.id))
    rfqs._audit(context, f"award.{outcome}", rfq, award_id=str(award.id), reason=reason)
    context.db.commit()
    return deliveries


def _tell(context: TenantContext, rfq: Rfq, award: SupplierAward) -> list[dict]:
    """Mark every supplier that quoted, and list who is to be written to."""
    rfq.status = "awarded"
    winners = set(context.db.scalars(
        select(SupplierAwardLine.supplier_id)
        .where(SupplierAwardLine.tenant_id == context.tenant_id, SupplierAwardLine.award_id == award.id)
    ))
    evaluation = context.db.get(QuoteEvaluation, award.evaluation_id)
    notify_others = policy(context).steps[0]["notify_unsuccessful"]
    deliveries = []
    invitations = context.db.scalars(
        select(RfqInvitation).where(RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == rfq.id)
    )
    for invitation in invitations:
        if str(invitation.supplier_id) not in evaluation.versions:
            continue
        selected = invitation.supplier_id in winners
        invitation.outcome = "selected" if selected else "not_selected"
        if selected or notify_others:
            deliveries.append({
                "invitation_id": invitation.id, "supplier_id": invitation.supplier_id, "to": invitation.contact_email,
                "rfq_id": rfq.id, "rfq_number": rfq.number, "title": rfq.title, "deadline": rfq.deadline,
                "selected": selected,
            })
    return deliveries


def inbox(context: TenantContext) -> list[dict]:
    """Pending awards this person may decide, never one they recommended."""
    rows = context.db.execute(
        select(ApprovalTask, SupplierAward, Rfq)
        .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .join(SupplierAward, SupplierAward.id == ApprovalInstance.object_id)
        .join(Rfq, Rfq.id == SupplierAward.rfq_id)
        .where(
            ApprovalTask.tenant_id == context.tenant_id,
            ApprovalTask.status == "pending",
            ApprovalInstance.object_type == OBJECT,
            ApprovalTask.assignee_permission.in_(sorted(context.permissions)),
            SupplierAward.recommended_by != context.user_id,
        )
        .order_by(ApprovalTask.created_at)
    ).all()
    return [
        {
            "task_id": task.id, "step_no": task.step_no, "object_type": OBJECT, "object_id": award.id, "rfq_id": rfq.id,
            "number": rfq.number, "title": rfq.title, "requester_id": award.recommended_by,
            "total_estimate": f"{award.total:.2f}", "submitted_at": award.created_at,
        }
        for task, award, rfq in rows
    ]


def last_prices(context: TenantContext, rfq_id: uuid.UUID) -> dict[int, dict]:
    """line_no -> what was last agreed for the same catalogue item in the same unit, after discount."""
    rows = context.db.execute(
        text(
            "SELECT DISTINCT ON (l.line_no) l.line_no, "
            "round(al.unit_price * (1 - al.discount_pct / 100), 4) AS unit_price, a.decided_at AS awarded_at "
            "FROM rfq_lines l "
            "JOIN rfq_lines past ON past.tenant_id = l.tenant_id AND past.item_id = l.item_id AND past.rfq_id <> l.rfq_id "
            "JOIN supplier_awards a ON a.tenant_id = past.tenant_id AND a.rfq_id = past.rfq_id AND a.status = 'approved' "
            "JOIN supplier_award_lines al ON al.tenant_id = a.tenant_id AND al.award_id = a.id AND al.rfq_line_no = past.line_no "
            "WHERE l.tenant_id = :t AND l.rfq_id = :r AND lower(al.unit_code) = lower(l.unit_code) "
            "ORDER BY l.line_no, a.decided_at DESC"
        ),
        {"t": context.tenant_id, "r": rfq_id},
    )
    return {row.line_no: {"unit_price": row.unit_price, "awarded_at": row.awarded_at} for row in rows}
