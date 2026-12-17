"""Comments and approval history on a requisition, visible to whoever may see the requisition."""
import uuid

from sqlalchemy import select

from app.api.deps import TenantContext
from app.models.tables import ApprovalInstance, ApprovalTask, Comment
from app.services import requisitions

OBJECT = "requisition"


def list_comments(context: TenantContext, requisition_id: uuid.UUID) -> list[Comment]:
    requisitions.find(context, requisition_id)
    return list(
        context.db.scalars(
            select(Comment)
            .where(Comment.tenant_id == context.tenant_id, Comment.object_type == OBJECT, Comment.object_id == requisition_id)
            .order_by(Comment.created_at, Comment.id)
        )
    )


def add_comment(context: TenantContext, requisition_id: uuid.UUID, body: str) -> Comment:
    requisitions.find(context, requisition_id)
    comment = Comment(
        tenant_id=context.tenant_id, object_type=OBJECT, object_id=requisition_id, user_id=context.user_id, body=body
    )
    context.db.add(comment)
    context.db.commit()
    return comment


def history(context: TenantContext, requisition_id: uuid.UUID) -> list[dict]:
    requisitions.find(context, requisition_id)
    instances = context.db.scalars(
        select(ApprovalInstance)
        .where(
            ApprovalInstance.tenant_id == context.tenant_id,
            ApprovalInstance.object_type == OBJECT,
            ApprovalInstance.object_id == requisition_id,
        )
        .order_by(ApprovalInstance.created_at)
    ).all()
    result = []
    for instance in instances:
        tasks = context.db.scalars(
            select(ApprovalTask)
            .where(ApprovalTask.tenant_id == context.tenant_id, ApprovalTask.instance_id == instance.id)
            .order_by(ApprovalTask.step_no)
        ).all()
        result.append({"id": instance.id, "status": instance.status, "policy_version": instance.policy_version, "tasks": tasks})
    return result
