import uuid

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import TenantContext, require
from app.api.rfqs import guarded
from app.schemas import receipts as s
from app.services import approvals
from app.services import receipts

router = APIRouter(prefix="/api/v1/receipts", tags=["goods receipts"])
can_read = require("receipts.read")
can_record = require("receipts.record")


@router.get("/orders", response_model=list[s.ReceivableOrder])
def receivable_orders(context: TenantContext = Depends(can_read)):
    return receipts.receivable_orders(context)


@router.get("", response_model=list[s.ReceiptOut])
def list_receipts(order_id: uuid.UUID | None = None, page: int = Query(1, ge=1, le=10000),
                  context: TenantContext = Depends(can_read)):
    return receipts.list_all(context, order_id, page)


@router.post("", status_code=201, response_model=s.ReceiptOut)
def create(body: s.ReceiptCreate, context: TenantContext = Depends(can_record)):
    return guarded(lambda: receipts.create(context, body.model_dump()))


@router.get("/{receipt_id}", response_model=s.ReceiptOut)
def read(receipt_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: receipts.view(context, receipt_id))


@router.put("/{receipt_id}", response_model=s.ReceiptOut)
def update(receipt_id: uuid.UUID, body: s.ReceiptIn, context: TenantContext = Depends(can_record)):
    return guarded(lambda: receipts.update(context, receipt_id, body.model_dump()))


@router.post("/{receipt_id}/discard", response_model=s.ReceiptOut)
def discard(receipt_id: uuid.UUID, context: TenantContext = Depends(can_record)):
    return guarded(lambda: receipts.discard(context, receipt_id))


# Who may post depends on the quantities, so it is decided inside.
@router.post("/{receipt_id}/post", response_model=s.ReceiptOut)
def post(receipt_id: uuid.UUID, body: s.PostIn, context: TenantContext = Depends(can_read)):
    try:
        return guarded(lambda: receipts.post(context, receipt_id, body.override_reason))
    except approvals.Forbidden:
        raise HTTPException(403, "Receiving this needs someone else who is allowed to, such as a purchase manager for more than was ordered.")
