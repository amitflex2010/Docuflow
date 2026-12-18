import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Answer = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class QuestionIn(BaseModel):
    question: Question


class AnswerIn(BaseModel):
    answer: Answer
    share_with_all: bool = False


class RevisionIn(BaseModel):
    days: int = Field(ge=1, le=7)
    reason: Reason


class BuyerClarificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    question: str
    asked_at: datetime
    answer: str | None
    answered_at: datetime | None
    share_with_all: bool


class SupplierClarificationOut(BaseModel):
    """What a supplier sees: its own questions, and answers shared with everyone, which never name the asker."""

    id: uuid.UUID
    question: str
    asked_at: datetime
    answer: str | None
    answered_at: datetime | None
    mine: bool
