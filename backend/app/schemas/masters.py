import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.auth import Name

Code = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class UnitIn(BaseModel):
    code: Code
    name: Name


class UnitOut(Out, UnitIn):
    pass


class CategoryIn(BaseModel):
    name: Name


class CategoryOut(Out, CategoryIn):
    pass


class ItemIn(BaseModel):
    code: Code
    name: Name
    description: Text | None = None
    category_id: uuid.UUID | None = None
    unit_id: uuid.UUID
    active: bool = True


class ItemOut(Out, ItemIn):
    pass


class CostCentreIn(BaseModel):
    code: Code
    name: Name
    active: bool = True


class CostCentreOut(Out, CostCentreIn):
    pass


class DepartmentIn(BaseModel):
    name: Name
    head_user_id: uuid.UUID | None = None
    active: bool = True


class DepartmentOut(Out):
    name: str
    head_user_id: uuid.UUID | None
    active: bool
    member_ids: list[uuid.UUID] = []


class DepartmentMembers(BaseModel):
    user_ids: list[uuid.UUID]
