import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class InboxItem(BaseModel):
    task_id: uuid.UUID
    step_no: int
    object_type: str  # "requisition", "award" or "purchase_order"
    object_id: uuid.UUID
    rfq_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    differences: list[str] | None = None
    requisition_id: uuid.UUID | None = None
    number: str | None
    title: str
    requester_id: uuid.UUID | None  # for an award, who recommended it
    department_id: uuid.UUID | None = None
    needed_by: date | None = None
    total_estimate: str
    submitted_at: datetime | None


class Decision(BaseModel):
    reason: Annotated[str, StringConstraints(max_length=1000)] | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    step_no: int
    status: str
    assignee_user_id: uuid.UUID | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reason: str | None


class InstanceOut(BaseModel):
    id: uuid.UUID
    status: str
    policy_version: int
    tasks: list[TaskOut]


class CommentIn(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    user_id: uuid.UUID | None
    body: str
    created_at: datetime
