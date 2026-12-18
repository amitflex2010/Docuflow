"""Approval workflow. Policy version 1 has one step; later versions add steps without new tables."""
import json
import uuid

from sqlalchemy import func, select, text

from app.api.deps import TenantContext
from app.core.permissions import permissions_for, roles_granting
from app.models.tables import (
    ApprovalInstance,
    ApprovalPolicy,
    ApprovalTask,
    AuditLog,
    Department,
    Requisition,
    RequisitionLine,
    TenantUser,
)
from app.repositories import members

REQUISITION = "requisition"
DEFAULT_STEPS = [{"step": 1, "approver": "department_head", "permission": "requisitions.approve"}]


class NoApprover(Exception):
    pass


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


class WrongState(Exception):
    pass


class ReasonRequired(Exception):
    pass


class Refused(Exception):
    """Cannot be approved as things stand now."""

    def __init__(self, message: str):
        self.message = message


def _policy(context: TenantContext, object_type: str, steps: list = DEFAULT_STEPS) -> ApprovalPolicy:
    """The active policy, created on first use. Two first uses at once make one row."""
    context.db.execute(
        text(
            "INSERT INTO approval_policies (tenant_id, object_type, version, steps, active) "
            "VALUES (:t, :o, 1, CAST(:s AS jsonb), true) ON CONFLICT (tenant_id, object_type, version) DO NOTHING"
        ),
        {"t": context.tenant_id, "o": object_type, "s": json.dumps(steps)},
    )
    return context.db.scalar(
        select(ApprovalPolicy)
        .where(
            ApprovalPolicy.tenant_id == context.tenant_id,
            ApprovalPolicy.object_type == object_type,
            ApprovalPolicy.active,
        )
        .order_by(ApprovalPolicy.version.desc())
        .limit(1)
    )


def _usable_head(context: TenantContext, requisition: Requisition, permission: str) -> uuid.UUID | None:
    """The department head, if they can really act: not the requester, still a member, still allowed."""
    department = context.db.scalar(
        select(Department).where(Department.tenant_id == context.tenant_id, Department.id == requisition.department_id)
    )
    head = department.head_user_id if department else None
    if head is None or head == requisition.requester_id:
        return None
    roles = members.roles_of(context.db, context.tenant_id, head)
    if roles is None or permission not in permissions_for(roles):
        return None
    return head


# Whoever is not named for a task may still take it if they can approve AND see every
# requisition: otherwise they would be approving something they cannot open.
SEES_ALL = "requisitions.read_all"


def _someone_else_can_approve(context: TenantContext, requester_id: uuid.UUID, permission: str) -> bool:
    count = context.db.scalar(
        select(func.count())
        .select_from(TenantUser)
        .where(
            TenantUser.tenant_id == context.tenant_id,
            TenantUser.user_id != requester_id,
            TenantUser.roles.overlap(roles_granting(permission, SEES_ALL)),
        )
    )
    return count > 0


def _live_assignee(task: ApprovalTask, roles_by_user: dict[uuid.UUID, list[str]]) -> uuid.UUID | None:
    """The named person, if they still belong and may still approve. Otherwise the task is unassigned."""
    roles = roles_by_user.get(task.assignee_user_id) if task.assignee_user_id else None
    if roles is not None and task.assignee_permission in permissions_for(roles):
        return task.assignee_user_id
    return None


def _may_take(context: TenantContext, task: ApprovalTask, roles_by_user: dict[uuid.UUID, list[str]]) -> bool:
    assignee = _live_assignee(task, roles_by_user)
    if assignee is not None:
        return assignee == context.user_id and task.assignee_permission in context.permissions
    return task.assignee_permission in context.permissions and SEES_ALL in context.permissions


def _member_roles(context: TenantContext) -> dict[uuid.UUID, list[str]]:
    rows = context.db.execute(
        select(TenantUser.user_id, TenantUser.roles).where(TenantUser.tenant_id == context.tenant_id)
    ).all()
    return {user_id: list(roles) for user_id, roles in rows}


def start(context: TenantContext, requisition: Requisition) -> None:
    """Open an approval for a submitted requisition. The caller commits."""
    policy = _policy(context, REQUISITION)
    step = policy.steps[0]
    permission = step["permission"]
    head = _usable_head(context, requisition, permission) if step["approver"] == "department_head" else None
    if head is None and not _someone_else_can_approve(context, requisition.requester_id, permission):
        raise NoApprover
    instance = ApprovalInstance(
        tenant_id=context.tenant_id,
        object_type=REQUISITION,
        object_id=requisition.id,
        policy_id=policy.id,
        policy_version=policy.version,
    )
    context.db.add(instance)
    context.db.flush()
    context.db.add(
        ApprovalTask(
            tenant_id=context.tenant_id,
            instance_id=instance.id,
            step_no=step["step"],
            assignee_user_id=head,
            assignee_permission=permission,
        )
    )


def _total(requisition_id):
    return (
        select(func.coalesce(func.sum(RequisitionLine.quantity * func.coalesce(RequisitionLine.estimated_unit_price, 0)), 0))
        .where(RequisitionLine.requisition_id == requisition_id)
        .scalar_subquery()
    )


def inbox(context: TenantContext) -> list[dict]:
    """Pending requisitions and awards this person may act on, never their own."""
    from app.services import awards, purchase_orders  # both build on this module

    rows = context.db.execute(
        select(ApprovalTask, Requisition, _total(Requisition.id).label("total"))
        .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .join(Requisition, Requisition.id == ApprovalInstance.object_id)
        .where(
            ApprovalTask.tenant_id == context.tenant_id,
            ApprovalTask.status == "pending",
            ApprovalTask.assignee_permission.in_(sorted(context.permissions)),
            Requisition.requester_id != context.user_id,
        )
        .order_by(ApprovalTask.created_at)
    ).all()
    roles_by_user = _member_roles(context)
    rows = [row for row in rows if _may_take(context, row[0], roles_by_user)]
    return awards.inbox(context) + purchase_orders.inbox(context) + [
        {
            "task_id": task.id,
            "step_no": task.step_no,
            "object_type": REQUISITION,
            "object_id": requisition.id,
            "requisition_id": requisition.id,
            "number": requisition.number,
            "title": requisition.title,
            "requester_id": requisition.requester_id,
            "department_id": requisition.department_id,
            "needed_by": requisition.needed_by,
            "total_estimate": f"{total:.2f}",
            "submitted_at": requisition.submitted_at,
        }
        for task, requisition, total in rows
    ]


OUTCOMES = {"approve": ("approved", "requisition.approved"), "reject": ("rejected", "requisition.rejected"), "return": ("returned", "requisition.returned")}


def decide(context: TenantContext, task_id: uuid.UUID, action: str, reason: str | None) -> list[dict]:
    """Returns the emails to send once the decision has committed."""
    task = context.db.scalar(
        select(ApprovalTask).where(ApprovalTask.tenant_id == context.tenant_id, ApprovalTask.id == task_id).with_for_update()
    )
    if task is None:
        raise NotFound
    instance = context.db.scalar(
        select(ApprovalInstance).where(ApprovalInstance.tenant_id == context.tenant_id, ApprovalInstance.id == task.instance_id)
    )
    reason = (reason or "").strip() or None
    if instance.object_type != REQUISITION:
        from app.services import awards, purchase_orders

        handlers = {awards.OBJECT: awards.decide, purchase_orders.OBJECT: purchase_orders.decide}
        return handlers[instance.object_type](context, task, instance, action, reason)
    requisition = context.db.scalar(
        select(Requisition).where(Requisition.tenant_id == context.tenant_id, Requisition.id == instance.object_id).with_for_update()
    )
    # Checked now, not only when the task was created: people's roles change.
    if requisition.requester_id == context.user_id or not _may_take(context, task, _member_roles(context)):
        raise Forbidden
    if task.status != "pending" or requisition.status != "submitted":
        raise WrongState
    if action != "approve" and reason is None:
        raise ReasonRequired
    outcome, audit_action = OUTCOMES[action]
    now = context.db.scalar(select(func.now()))
    task.status, task.decided_by, task.decided_at, task.reason = outcome, context.user_id, now, reason
    instance.status, instance.decided_at = outcome, now
    requisition.status = outcome
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action=audit_action,
            detail={"id": str(requisition.id), "number": requisition.number, "reason": reason},
        )
    )
    context.db.commit()
    return []
