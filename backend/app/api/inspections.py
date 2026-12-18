import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import TenantContext, require
from app.api.receipts import uploaded
from app.api.rfqs import guarded
from app.schemas import receipts as s
from app.schemas.purchase_orders import ReasonIn
from app.schemas.requisitions import AttachmentOut, AttachmentUpload, FileLink
from app.services import approvals, inspections, rfqs
from app.services import receipt_attachments as attachments
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1/inspections", tags=["quality inspections"])
can_read = require("receipts.read")
can_inspect = require("inspections.record")


@router.post("", status_code=201, response_model=s.InspectionOut)
def create(body: s.InspectionIn, context: TenantContext = Depends(can_inspect)):
    try:
        return guarded(lambda: inspections.create(context, body.model_dump()))
    except approvals.Forbidden:
        raise HTTPException(403, "Goods are inspected by someone other than whoever recorded their receipt.")


@router.get("", response_model=list[s.InspectionOut])
def list_inspections(receipt_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: inspections.list_for(context, receipt_id))


@router.post("/{inspection_id}/reverse", response_model=s.InspectionOut)
def reverse(inspection_id: uuid.UUID, body: ReasonIn, context: TenantContext = Depends(can_inspect)):
    return guarded(lambda: inspections.reverse(context, inspection_id, body.reason))


def _add(context, storage, inspection_id, incoming):
    inspection = inspections.find(context, inspection_id)
    if inspection.status != "posted":
        raise rfqs.WrongState
    return attachments.add(context, storage, inspection.receipt_id, incoming, inspection.id)


@router.post("/{inspection_id}/attachments", status_code=201, response_model=AttachmentUpload)
def add_attachments(inspection_id: uuid.UUID, response: Response, uploads: list[UploadFile] = File(..., alias="files"),
                    context: TenantContext = Depends(can_inspect), storage: Storage = Depends(get_storage)):
    return uploaded(response, uploads, lambda incoming: _add(context, storage, inspection_id, incoming))


@router.get("/{inspection_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(inspection_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: attachments.list_for(context, inspections.find(context, inspection_id).receipt_id, inspection_id))


@router.get("/{inspection_id}/attachments/{attachment_id}/file", response_model=FileLink)
def attachment_file(inspection_id: uuid.UUID, attachment_id: uuid.UUID, context: TenantContext = Depends(can_read),
                    storage: Storage = Depends(get_storage)):
    return {"url": guarded(lambda: attachments.file_url(
        context, storage, inspections.find(context, inspection_id).receipt_id, attachment_id))}
