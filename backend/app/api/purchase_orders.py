import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.api.deps import TenantContext, require
from app.api.rfqs import guarded
from app.schemas import deliveries as d
from app.schemas import purchase_orders as s
from app.schemas.requisitions import FileLink
from app.services import approvals, deliveries, po_mail
from app.services import purchase_orders as orders
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1/purchase-orders", tags=["purchase orders"])
can_read = require("purchase_orders.read")
can_manage = require("purchase_orders.manage")


@router.post("/from-award/{award_id}", status_code=201, response_model=list[s.OrderOut])
def from_award(award_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: orders.from_award(context, award_id))


@router.get("", response_model=list[s.OrderItem])
def list_orders(
    status: str | None = None, supplier_id: uuid.UUID | None = None, page: int = Query(1, ge=1, le=10000),
    context: TenantContext = Depends(can_read),
):
    return orders.list_all(context, status, supplier_id, page)


@router.get("/{order_id}", response_model=s.OrderOut)
def read(order_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: orders.view(context, order_id))


@router.put("/{order_id}/draft", response_model=s.OrderOut)
def update_draft(order_id: uuid.UUID, body: s.DraftIn, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: orders.update_draft(context, order_id, body.model_dump()))


@router.post("/{order_id}/submit", response_model=s.OrderOut)
def submit(order_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    try:
        return guarded(lambda: orders.submit(context, order_id))
    except approvals.NoApprover:
        raise HTTPException(409, "Nobody else can approve this order. Give another person a role that can approve it.")


@router.post("/{order_id}/send", response_model=s.OrderOut)
def send(order_id: uuid.UUID, background: BackgroundTasks, context: TenantContext = Depends(can_manage),
         storage: Storage = Depends(get_storage)):
    view, delivery = guarded(lambda: orders.send(context, storage, order_id))
    background.add_task(po_mail.send, context.tenant_id, delivery)
    return view


@router.get("/{order_id}/schedule", response_model=list[d.ScheduleOut])
def schedule(order_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: deliveries.schedule(context, order_id))


@router.put("/{order_id}/schedule", response_model=list[d.ScheduleOut])
def replace_schedule(order_id: uuid.UUID, body: d.ScheduleIn, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: deliveries.replace_schedule(context, order_id, body.model_dump()["rows"]))


@router.get("/{order_id}/notices", response_model=list[d.NoticeOut])
def notices(order_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: deliveries.notices(context, order_id))


@router.get("/{order_id}/pdf", response_model=FileLink)
def pdf(order_id: uuid.UUID, version: int | None = None, context: TenantContext = Depends(can_read),
        storage: Storage = Depends(get_storage)):
    return {"url": guarded(lambda: orders.pdf_url(context, storage, order_id, version))}


def permitted(call):
    try:
        return guarded(call)
    except orders.GoodsReceived:
        raise HTTPException(409, "Goods have been received against this order. Close it instead.")
    except approvals.Forbidden:
        raise HTTPException(403, "Ending an order that was sent needs someone who can approve orders.")


@router.post("/{order_id}/revisions", response_model=s.OrderOut)
def revise(order_id: uuid.UUID, body: s.ReasonIn, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: orders.revise(context, order_id, body.reason))


@router.delete("/{order_id}/revisions", response_model=s.OrderOut)
def discard_revision(order_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: orders.discard_revision(context, order_id))


# Cancel and close check the permission inside: it depends on whether the order was ever sent.
@router.post("/{order_id}/cancel", response_model=s.OrderOut)
def cancel(order_id: uuid.UUID, body: s.ReasonIn, background: BackgroundTasks, context: TenantContext = Depends(can_read)):
    view, delivery = permitted(lambda: orders.cancel(context, order_id, body.reason))
    if delivery:
        background.add_task(po_mail.send, context.tenant_id, delivery, po_mail.cancel_text)
    return view


@router.post("/{order_id}/close", response_model=s.OrderOut)
def close(order_id: uuid.UUID, body: s.ReasonIn, context: TenantContext = Depends(can_read)):
    return permitted(lambda: orders.close(context, order_id, body.reason))
