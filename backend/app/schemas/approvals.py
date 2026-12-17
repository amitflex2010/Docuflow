import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class InboxItem(BaseModel):
    task_id: uuid.UUID
    step_no: int
    requisition_id: uuid.UUID
    number: str | None
    title: str
    requester_id: uuid.UUID
    department_id: uuid.UUID
    needed_by: date | None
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
