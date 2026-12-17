import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import TenantContext, require
from app.schemas import requisitions as s
from app.services import attachments, files, masters, requisitions
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1/requisitions", tags=["requisitions"])
can_create = require("requisitions.create")
can_see = require("masters.read")  # everyone who can sign in to the organization may ask; scoping decides what they get


def guarded(call):
    try:
        return call()
    except masters.Missing:
        raise HTTPException(404, "Requisition not found.")
    except masters.BadReference:
        raise HTTPException(422, "It refers to something that is not in this organization.")
    except requisitions.Invalid as error:
        raise HTTPException(422, error.message)
    except requisitions.Forbidden:
        raise HTTPException(403, "Only the person who raised it can do that.")
    except requisitions.WrongState:
        raise HTTPException(409, "It cannot be changed in its current state.")
    except requisitions.Stale:
        raise HTTPException(409, "Someone changed it since you opened it. Reload and try again.")


@router.get("", response_model=list[s.RequisitionOut])
def list_requisitions(status: str | None = None, context: TenantContext = Depends(can_see)):
    return requisitions.list_visible(context, status)


@router.post("", status_code=201, response_model=s.RequisitionOut)
def create(body: s.RequisitionIn, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.create(context, body.model_dump()))


@router.get("/{requisition_id}", response_model=s.RequisitionOut)
def read(requisition_id: uuid.UUID, context: TenantContext = Depends(can_see)):
    return guarded(lambda: requisitions.get(context, requisition_id))


@router.put("/{requisition_id}", response_model=s.RequisitionOut)
def update(requisition_id: uuid.UUID, body: s.RequisitionUpdate, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.update(context, requisition_id, body.model_dump()))


@router.post("/{requisition_id}/submit", response_model=s.RequisitionOut)
def submit(requisition_id: uuid.UUID, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.submit(context, requisition_id))


@router.post("/{requisition_id}/cancel", response_model=s.RequisitionOut)
def cancel(requisition_id: uuid.UUID, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.cancel(context, requisition_id))


MAX_BYTES = files.MAX_FILE_BYTES + 1


@router.post("/{requisition_id}/attachments", status_code=201, response_model=s.AttachmentUpload)
def add_attachments(
    requisition_id: uuid.UUID,
    response: Response,
    uploads: list[UploadFile] = File(..., alias="files"),
    context: TenantContext = Depends(can_create),
    storage: Storage = Depends(get_storage),
):
    incoming = [(u.filename or "", u.file.read(MAX_BYTES)) for u in uploads]
    try:
        accepted, rejected = guarded(lambda: attachments.add(context, storage, requisition_id, incoming))
    except attachments.TooMany:
        raise HTTPException(422, f"A requisition can have at most {attachments.MAX_ATTACHMENTS} attachments.")
    if not accepted:
        response.status_code = 422
    return {"attachments": accepted, "rejected": rejected}


@router.get("/{requisition_id}/attachments", response_model=list[s.AttachmentOut])
def list_attachments(requisition_id: uuid.UUID, context: TenantContext = Depends(can_see)):
    return guarded(lambda: attachments.list_for(context, requisition_id))


@router.get("/{requisition_id}/attachments/{attachment_id}/file", response_model=s.FileLink)
def attachment_file(
    requisition_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: TenantContext = Depends(can_see),
    storage: Storage = Depends(get_storage),
):
    return {"url": guarded(lambda: attachments.file_url(context, storage, requisition_id, attachment_id))}


@router.delete("/{requisition_id}/attachments/{attachment_id}", status_code=204)
def remove_attachment(
    requisition_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: TenantContext = Depends(can_create),
    storage: Storage = Depends(get_storage),
):
    guarded(lambda: attachments.remove(context, storage, requisition_id, attachment_id))
