import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile

from app.api.deps import TenantContext, require
from app.api.rfqs import guarded
from app.schemas import receipts as s
from app.schemas.purchase_orders import ReasonIn
from app.schemas.requisitions import AttachmentOut, AttachmentUpload, FileLink
from app.services import approvals
from app.services import receipt_attachments as attachments
from app.services import receipts
from app.services.files import MAX_FILE_BYTES
from app.services.storage import Storage, get_storage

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


@router.post("/{receipt_id}/reverse", response_model=s.ReceiptOut)
def reverse(receipt_id: uuid.UUID, body: ReasonIn, context: TenantContext = Depends(can_read)):
    if not {"receipts.record", "receipts.override"} & context.permissions:
        raise HTTPException(403, "Reversing a receipt needs someone who records or overrides receipts.")
    return guarded(lambda: receipts.reverse(context, receipt_id, body.reason))


# Who may post depends on the quantities, so it is decided inside.
@router.post("/{receipt_id}/post", response_model=s.ReceiptOut)
def post(receipt_id: uuid.UUID, body: s.PostIn, context: TenantContext = Depends(can_read)):
    try:
        return guarded(lambda: receipts.post(context, receipt_id, body.override_reason))
    except approvals.Forbidden:
        raise HTTPException(403, "You cannot post this receipt. More than was ordered needs a purchase manager or admin who did not enter it; anything else is posted by the warehouse.")


def uploaded(response: Response, uploads: list[UploadFile], call) -> dict:
    """Shared by receipt and inspection evidence."""
    incoming = [(u.filename or "", u.file.read(MAX_FILE_BYTES + 1)) for u in uploads]
    try:
        accepted, rejected = guarded(lambda: call(incoming))
    except attachments.TooMany:
        raise HTTPException(422, f"At most {attachments.MAX_ATTACHMENTS} files can be attached.")
    if not accepted:
        response.status_code = 422
    return {"attachments": accepted, "rejected": rejected}


@router.post("/{receipt_id}/attachments", status_code=201, response_model=AttachmentUpload)
def add_attachments(receipt_id: uuid.UUID, response: Response, uploads: list[UploadFile] = File(..., alias="files"),
                    context: TenantContext = Depends(can_record), storage: Storage = Depends(get_storage)):
    return uploaded(response, uploads, lambda incoming: attachments.add(context, storage, receipt_id, incoming))


@router.get("/{receipt_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(receipt_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: attachments.list_for(context, receipt_id))


@router.get("/{receipt_id}/attachments/{attachment_id}/file", response_model=FileLink)
def attachment_file(receipt_id: uuid.UUID, attachment_id: uuid.UUID, context: TenantContext = Depends(can_read),
                    storage: Storage = Depends(get_storage)):
    return {"url": guarded(lambda: attachments.file_url(context, storage, receipt_id, attachment_id))}


@router.delete("/{receipt_id}/attachments/{attachment_id}", status_code=204)
def remove_attachment(receipt_id: uuid.UUID, attachment_id: uuid.UUID, context: TenantContext = Depends(can_record),
                      storage: Storage = Depends(get_storage)):
    guarded(lambda: attachments.remove(context, storage, receipt_id, attachment_id))
