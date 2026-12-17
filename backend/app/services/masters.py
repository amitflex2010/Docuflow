"""Reference data the rest of the system points at: units, items, departments, cost centres."""
import uuid

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import TenantContext
from app.models.tables import AuditLog, Department, DepartmentMember


class Conflict(Exception):
    """That code or name is already used."""


class BadReference(Exception):
    """It points at something that does not exist in this organization."""


class Missing(Exception):
    pass


def _save(context: TenantContext) -> None:
    try:
        context.db.flush()
    except IntegrityError as error:
        context.db.rollback()
        state = getattr(error.orig, "sqlstate", None)
        if state == "23505":
            raise Conflict from error
        if state == "23503":
            raise BadReference from error
        raise


def _audit(context: TenantContext, action: str, detail: dict) -> None:
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action, detail=detail))


def _jsonable(values: dict) -> dict:
    return {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in values.items()}


def list_rows(context: TenantContext, model) -> list:
    return list(context.db.scalars(select(model).where(model.tenant_id == context.tenant_id).order_by(model.created_at)))


def find(context: TenantContext, model, row_id: uuid.UUID):
    row = context.db.scalar(select(model).where(model.tenant_id == context.tenant_id, model.id == row_id))
    if row is None:
        raise Missing
    return row


def create(context: TenantContext, model, name: str, values: dict):
    row = model(tenant_id=context.tenant_id, **values)
    context.db.add(row)
    _save(context)
    _audit(context, f"{name}.created", {"id": str(row.id), **_jsonable(values)})
    context.db.commit()
    return row


def update(context: TenantContext, model, name: str, row_id: uuid.UUID, values: dict):
    row = find(context, model, row_id)
    before = {key: getattr(row, key) for key in values}
    for key, value in values.items():
        setattr(row, key, value)
    _save(context)
    _audit(context, f"{name}.updated", {"id": str(row_id), "before": _jsonable(before), "after": _jsonable(values)})
    context.db.commit()
    return row


def members_by_department(context: TenantContext) -> dict[uuid.UUID, list[uuid.UUID]]:
    found: dict[uuid.UUID, list[uuid.UUID]] = {}
    for member in context.db.scalars(select(DepartmentMember).where(DepartmentMember.tenant_id == context.tenant_id)):
        found.setdefault(member.department_id, []).append(member.user_id)
    return found


def department_view(department: Department, members: dict[uuid.UUID, list[uuid.UUID]]) -> dict:
    return {
        "id": department.id,
        "name": department.name,
        "head_user_id": department.head_user_id,
        "active": department.active,
        "member_ids": sorted(members.get(department.id, [])),
    }


def set_department_members(context: TenantContext, department_id: uuid.UUID, user_ids: list[uuid.UUID]) -> None:
    find(context, Department, department_id)
    before = members_by_department(context).get(department_id, [])
    context.db.execute(
        delete(DepartmentMember).where(
            DepartmentMember.tenant_id == context.tenant_id, DepartmentMember.department_id == department_id
        )
    )
    for user_id in dict.fromkeys(user_ids):
        context.db.add(DepartmentMember(tenant_id=context.tenant_id, department_id=department_id, user_id=user_id))
    _save(context)
    _audit(
        context,
        "departments.members_changed",
        {"id": str(department_id), "before": [str(u) for u in before], "after": [str(u) for u in dict.fromkeys(user_ids)]},
    )
    context.db.commit()
