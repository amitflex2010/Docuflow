import uuid

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import TenantContext, require
from app.models.tables import CostCentre, Department, Item, ItemCategory, Unit
from app.schemas import masters as s
from app.services import masters

router = APIRouter(prefix="/api/v1", tags=["masters"])
can_read = require("masters.read")
can_manage = require("masters.manage")

PROBLEMS = {
    masters.Conflict: HTTPException(409, "That code or name is already in use."),
    masters.BadReference: HTTPException(422, "It refers to something that is not in this organization."),
    masters.Missing: HTTPException(404, "Not found."),
}


def guarded(call):
    try:
        return call()
    except (masters.Conflict, masters.BadReference, masters.Missing) as error:
        raise PROBLEMS[type(error)]


def resource(path: str, model, body, out):
    """Add list, create and update routes for one simple kind of reference data."""

    @router.get(f"/{path}", response_model=list[out], name=f"list {path}")
    def list_all(context: TenantContext = Depends(can_read)):
        return masters.list_rows(context, model)

    @router.post(f"/{path}", status_code=201, response_model=out, name=f"create {path}")
    def create(data: body, context: TenantContext = Depends(can_manage)):
        return guarded(lambda: masters.create(context, model, path, data.model_dump()))

    @router.put(f"/{path}/{{row_id}}", response_model=out, name=f"update {path}")
    def update(row_id: uuid.UUID, data: body, context: TenantContext = Depends(can_manage)):
        return guarded(lambda: masters.update(context, model, path, row_id, data.model_dump()))


resource("units", Unit, s.UnitIn, s.UnitOut)
resource("item-categories", ItemCategory, s.CategoryIn, s.CategoryOut)
resource("items", Item, s.ItemIn, s.ItemOut)
resource("cost-centres", CostCentre, s.CostCentreIn, s.CostCentreOut)


@router.get("/departments", response_model=list[s.DepartmentOut])
def list_departments(context: TenantContext = Depends(can_read)):
    members = masters.members_by_department(context)
    return [masters.department_view(d, members) for d in masters.list_rows(context, Department)]


@router.post("/departments", status_code=201, response_model=s.DepartmentOut)
def create_department(data: s.DepartmentIn, context: TenantContext = Depends(can_manage)):
    row = guarded(lambda: masters.create(context, Department, "departments", data.model_dump()))
    return masters.department_view(row, {})


@router.put("/departments/{row_id}", response_model=s.DepartmentOut)
def update_department(row_id: uuid.UUID, data: s.DepartmentIn, context: TenantContext = Depends(can_manage)):
    row = guarded(lambda: masters.update(context, Department, "departments", row_id, data.model_dump()))
    return masters.department_view(row, masters.members_by_department(context))


@router.put("/departments/{row_id}/members", response_model=s.DepartmentOut)
def set_members(row_id: uuid.UUID, data: s.DepartmentMembers, context: TenantContext = Depends(can_manage)):
    guarded(lambda: masters.set_department_members(context, row_id, data.user_ids))
    row = masters.find(context, Department, row_id)
    return masters.department_view(row, masters.members_by_department(context))
