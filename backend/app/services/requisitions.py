"""Purchase requisitions: draft, edit, submit and cancel."""
import uuid
from decimal import Decimal

from sqlalchemy import delete, func, or_, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, Department, DepartmentMember, Item, Requisition, RequisitionLine
from app.services import approvals
from app.services import settings as org_settings
from app.services.masters import Missing, _jsonable, _save


class Forbidden(Exception):
    pass


class WrongState(Exception):
    pass


class Stale(Exception):
    pass


class Invalid(Exception):
    def __init__(self, message: str):
        self.message = message


EDITABLE = {"draft", "returned"}


def _audit(context: TenantContext, action: str, detail: dict) -> None:
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action, detail=detail))


def _visible(context: TenantContext):
    """A person sees their own requisitions, their department's if they head it, or all with read_all."""
    if "requisitions.read_all" in context.permissions:
        return Requisition.tenant_id == context.tenant_id
    headed = select(Department.id).where(Department.tenant_id == context.tenant_id, Department.head_user_id == context.user_id)
    return (Requisition.tenant_id == context.tenant_id) & or_(
        Requisition.requester_id == context.user_id, Requisition.department_id.in_(headed)
    )


def find(context: TenantContext, requisition_id: uuid.UUID, lock: bool = False) -> Requisition:
    """The requisition if this person may see it; otherwise it does not exist for them."""
    query = select(Requisition).where(_visible(context), Requisition.id == requisition_id)
    found = context.db.scalar(query.with_for_update() if lock else query)
    if found is None:
        raise Missing
    return found


def _lines(context: TenantContext, requisition_id: uuid.UUID) -> list[RequisitionLine]:
    return list(
        context.db.scalars(
            select(RequisitionLine)
            .where(RequisitionLine.tenant_id == context.tenant_id, RequisitionLine.requisition_id == requisition_id)
            .order_by(RequisitionLine.line_no)
        )
    )


def view(context: TenantContext, requisition: Requisition) -> dict:
    lines = _lines(context, requisition.id)
    total = sum((l.quantity * (l.estimated_unit_price or 0) for l in lines), Decimal(0))
    data = {c.name: getattr(requisition, c.name) for c in Requisition.__table__.columns}
    return {**data, "lines": lines, "total_estimate": f"{total:.2f}"}


def list_visible(context: TenantContext, status: str | None = None) -> list[dict]:
    query = select(Requisition).where(_visible(context))
    if status:
        query = query.where(Requisition.status == status)
    rows = context.db.scalars(query.order_by(Requisition.created_at.desc()))
    return [view(context, r) for r in rows]


def get(context: TenantContext, requisition_id: uuid.UUID) -> dict:
    return view(context, find(context, requisition_id))


def _check_department(context: TenantContext, department_id: uuid.UUID) -> None:
    belongs = context.db.scalar(
        select(DepartmentMember.user_id).where(
            DepartmentMember.tenant_id == context.tenant_id,
            DepartmentMember.department_id == department_id,
            DepartmentMember.user_id == context.user_id,
        )
    )
    if belongs is None:
        raise Invalid("You can only raise requisitions for a department you belong to.")


def _write_lines(context: TenantContext, requisition_id: uuid.UUID, lines: list[dict]) -> None:
    items = {}
    wanted = {l["item_id"] for l in lines if l["item_id"]}
    if wanted:
        items = {
            i.id: i
            for i in context.db.scalars(select(Item).where(Item.tenant_id == context.tenant_id, Item.id.in_(wanted)))
        }
    for number, line in enumerate(lines, start=1):
        item = items.get(line["item_id"]) if line["item_id"] else None
        if line["item_id"] and item is None:
            raise Invalid("A line refers to an item that is not in this organization.")
        description = line["description"] or (item.name if item else None)
        unit_id = line["unit_id"] or (item.unit_id if item else None)
        if not description:
            raise Invalid(f"Line {number} needs a description or an item.")
        if unit_id is None:
            raise Invalid(f"Line {number} needs a unit.")
        context.db.add(
            RequisitionLine(
                tenant_id=context.tenant_id,
                requisition_id=requisition_id,
                line_no=number,
                item_id=line["item_id"],
                description=description,
                quantity=line["quantity"],
                unit_id=unit_id,
                estimated_unit_price=line["estimated_unit_price"],
                specification=line["specification"],
            )
        )


def _header(values: dict) -> dict:
    return {k: v for k, v in values.items() if k not in {"lines", "version"}}


def create(context: TenantContext, values: dict) -> dict:
    _check_department(context, values["department_id"])
    requisition = Requisition(tenant_id=context.tenant_id, requester_id=context.user_id, **_header(values))
    context.db.add(requisition)
    _save(context)
    _write_lines(context, requisition.id, values["lines"])
    _save(context)
    _audit(context, "requisition.created", {"id": str(requisition.id), "lines": len(values["lines"])})
    context.db.commit()
    return view(context, requisition)


def _own_editable(context: TenantContext, requisition_id: uuid.UUID) -> Requisition:
    requisition = find(context, requisition_id, lock=True)
    if requisition.requester_id != context.user_id:
        raise Forbidden
    return requisition


def update(context: TenantContext, requisition_id: uuid.UUID, values: dict) -> dict:
    requisition = _own_editable(context, requisition_id)
    if requisition.status not in EDITABLE:
        raise WrongState
    if values["version"] != requisition.version:
        raise Stale
    _check_department(context, values["department_id"])
    for key, value in _header(values).items():
        setattr(requisition, key, value)
    requisition.version += 1
    context.db.execute(
        delete(RequisitionLine).where(
            RequisitionLine.tenant_id == context.tenant_id, RequisitionLine.requisition_id == requisition_id
        )
    )
    context.db.flush()
    _write_lines(context, requisition_id, values["lines"])
    _save(context)
    _audit(context, "requisition.updated", {"id": str(requisition_id), "version": requisition.version})
    context.db.commit()
    return view(context, requisition)


def submit(context: TenantContext, requisition_id: uuid.UUID) -> dict:
    requisition = _own_editable(context, requisition_id)
    if requisition.status not in EDITABLE:
        raise WrongState
    if not _lines(context, requisition_id):
        raise Invalid("Add at least one line before submitting.")
    if requisition.needed_by is None:
        raise Invalid("Say when it is needed before submitting.")
    if requisition.needed_by < org_settings.local_today(context.db, context.tenant_id):
        raise Invalid("The needed-by date is in the past.")
    if requisition.number is None:
        # Numbers are taken at submit, so abandoned drafts leave no gaps.
        requisition.number = org_settings.next_number(context.db, context.tenant_id, "requisition")
    requisition.status = "submitted"
    requisition.submitted_at = context.db.scalar(select(func.now()))
    try:
        approvals.start(context, requisition)
    except approvals.NoApprover:
        context.db.rollback()
        raise Invalid("Nobody else can approve this requisition. Ask an owner to give someone the approver role.")
    _audit(context, "requisition.submitted", {"id": str(requisition_id), "number": requisition.number})
    context.db.commit()
    return view(context, requisition)


def cancel(context: TenantContext, requisition_id: uuid.UUID) -> dict:
    requisition = _own_editable(context, requisition_id)
    if requisition.status not in EDITABLE:
        raise WrongState
    requisition.status = "cancelled"
    _audit(context, "requisition.cancelled", {"id": str(requisition_id)})
    context.db.commit()
    return view(context, requisition)
