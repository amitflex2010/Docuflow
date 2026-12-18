import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator


class PickIn(BaseModel):
    line_no: int
    supplier_id: uuid.UUID


class RecommendIn(BaseModel):
    lines: Annotated[list[PickIn], Field(min_length=1, max_length=200)]
    justification: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    override_reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None

    @model_validator(mode="after")
    def one_supplier_a_line(self):
        if len({p.line_no for p in self.lines}) != len(self.lines):
            raise ValueError("Each line goes to one supplier.")
        return self


class AwardLineOut(BaseModel):
    line_no: int
    supplier_id: uuid.UUID
    supplier_name: str
    quantity: Decimal
    unit_code: str | None
    unit_price: Decimal
    amount: Decimal


class AwardOut(BaseModel):
    id: uuid.UUID
    status: str
    justification: str
    override_reason: str | None
    total: Decimal
    required_permission: str
    recommended_by: uuid.UUID | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_reason: str | None
    created_at: datetime
    lines: list[AwardLineOut]


class AwardPolicy(BaseModel):
    high_value_threshold: Annotated[Decimal, Field(ge=0, le=Decimal("999999999999"), decimal_places=2)]
    high_value_category_ids: Annotated[list[uuid.UUID], Field(max_length=100)] = []
    notify_unsuccessful: bool = True
