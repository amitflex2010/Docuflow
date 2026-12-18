import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.api.deps import TenantContext, require
from app.schemas import approvals as s
from app.services import approvals, comments, rfq_mail
from app.services.masters import Missing

router = APIRouter(prefix="/api/v1", tags=["approvals"])
can_see_requisitions = require("masters.read")


@router.get("/approvals/inbox", response_model=list[s.InboxItem])
def inbox(context: TenantContext = Depends(require("approvals.read"))):
    return approvals.inbox(context)


@router.post("/approvals/tasks/{task_id}/{action}", status_code=200)
def decide(
    task_id: uuid.UUID,
    action: Literal["approve", "reject", "return"],
    body: s.Decision,
    background: BackgroundTasks,
    context: TenantContext = Depends(require("approvals.read")),
):
    try:
        deliveries = approvals.decide(context, task_id, action, body.reason)
    except approvals.NotFound:
        raise HTTPException(404, "Task not found.")
    except approvals.Forbidden:
        raise HTTPException(403, "This approval is not yours to decide.")
    except approvals.WrongState:
        raise HTTPException(409, "This has already been decided or is no longer waiting.")
    except approvals.ReasonRequired:
        raise HTTPException(422, "Give a reason.")
    except approvals.Refused as error:
        raise HTTPException(409, error.message)
    if deliveries:
        background.add_task(rfq_mail.send_outcomes, context.tenant_id, deliveries)
    return {"detail": "Done."}


def _missing(call):
    try:
        return call()
    except Missing:
        raise HTTPException(404, "Requisition not found.")


@router.get("/requisitions/{requisition_id}/approval", response_model=list[s.InstanceOut])
def history(requisition_id: uuid.UUID, context: TenantContext = Depends(can_see_requisitions)):
    return _missing(lambda: comments.history(context, requisition_id))


@router.get("/requisitions/{requisition_id}/comments", response_model=list[s.CommentOut])
def list_comments(requisition_id: uuid.UUID, context: TenantContext = Depends(can_see_requisitions)):
    return _missing(lambda: comments.list_comments(context, requisition_id))


@router.post("/requisitions/{requisition_id}/comments", status_code=201, response_model=s.CommentOut)
def add_comment(requisition_id: uuid.UUID, body: s.CommentIn, context: TenantContext = Depends(can_see_requisitions)):
    return _missing(lambda: comments.add_comment(context, requisition_id, body.body))
