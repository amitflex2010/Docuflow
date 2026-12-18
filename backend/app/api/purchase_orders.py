import uuid

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import TenantContext, require
from app.api.rfqs import guarded
from app.schemas import purchase_orders as s
from app.services import approvals
from app.services import purchase_orders as orders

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
