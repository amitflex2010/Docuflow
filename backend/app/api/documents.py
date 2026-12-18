import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import TenantContext, require
from app.schemas.documents import (
    ConfirmIn, DocumentDetail, DocumentOut, FileLink, InvoiceIn, OrderChoice, RejectIn, UploadResult,
)
from app.services import documents, files, invoice_review, matching
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
can_upload = require("documents.upload")
can_retry = require("documents.retry")
can_read = require("documents.read")
can_review = require("invoices.review")


@router.post("", status_code=201, response_model=UploadResult)
def upload(
    response: Response,
    uploads: list[UploadFile] = File(..., alias="files"),
    context: TenantContext = Depends(can_upload),
    storage: Storage = Depends(get_storage),
):
    if len(uploads) > files.MAX_FILES:
        raise HTTPException(422, f"Upload at most {files.MAX_FILES} files at a time.")
    # One byte over the limit is enough to know a file is too large.
    incoming = ((u.filename or "", u.file.read(files.MAX_FILE_BYTES + 1)) for u in uploads)
    accepted, rejected = documents.upload(context, storage, incoming)
    if not accepted:
        response.status_code = 422
    return {"documents": accepted, "rejected": rejected}


def _missing():
    return HTTPException(404, "Document not found.")


@router.get("", response_model=list[DocumentOut])
def list_documents(context: TenantContext = Depends(can_read)):
    return invoice_review.rows(context, documents.recent(context))


@router.get("/orders", response_model=list[OrderChoice])
def invoice_orders(context: TenantContext = Depends(can_review)):
    """The orders an invoice may be linked to."""
    return invoice_review.orders(context)


def _detail(context: TenantContext, document_id: uuid.UUID) -> dict:
    found = documents.detail(context, document_id)
    if found is None:
        raise _missing()
    return found | invoice_review.extras(context, found["document"])


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return _detail(context, document_id)


def _review(context: TenantContext, document_id: uuid.UUID, action) -> dict:
    try:
        found = action()
    except invoice_review.Conflict as error:
        raise HTTPException(409, str(error))
    except invoice_review.Invalid as error:
        raise HTTPException(422, str(error))
    if not found:
        raise _missing()
    return _detail(context, document_id)


@router.put("/{document_id}/invoice", response_model=DocumentDetail)
def correct(document_id: uuid.UUID, body: InvoiceIn, context: TenantContext = Depends(can_review)):
    return _review(context, document_id, lambda: invoice_review.save(context, document_id, body.model_dump()))


@router.post("/{document_id}/confirm", response_model=DocumentDetail)
def confirm(document_id: uuid.UUID, body: ConfirmIn, context: TenantContext = Depends(can_review)):
    return _review(context, document_id, lambda: invoice_review.confirm(context, document_id, body.edit_version, body.note))


@router.post("/{document_id}/match", response_model=DocumentDetail)
def match_again(document_id: uuid.UUID, context: TenantContext = Depends(can_review)):
    return _review(context, document_id, lambda: invoice_review.match_again(context, document_id))


@router.post("/{document_id}/match/explanation", status_code=202, response_model=DocumentDetail)
def explain_match(document_id: uuid.UUID, context: TenantContext = Depends(can_review)):
    try:
        return _review(context, document_id, lambda: matching.request_explanation(context, document_id))
    except matching.Unmatched:
        raise HTTPException(409, "Only a confirmed, matched invoice can be explained.")
    except matching.Limit:
        raise HTTPException(422, "This invoice has been explained as many times as it can be.")


@router.post("/{document_id}/reject", response_model=DocumentDetail)
def reject(document_id: uuid.UUID, body: RejectIn, context: TenantContext = Depends(can_review)):
    return _review(context, document_id, lambda: invoice_review.reject(context, document_id, body.edit_version, body.reason))


@router.get("/{document_id}/file", response_model=FileLink)
def get_file(
    document_id: uuid.UUID,
    context: TenantContext = Depends(can_read),
    storage: Storage = Depends(get_storage),
):
    url = documents.file_url(context, storage, document_id)
    if url is None:
        raise _missing()
    return FileLink(url=url)


@router.post("/{document_id}/retry", status_code=202)
def retry(document_id: uuid.UUID, context: TenantContext = Depends(can_retry)):
    try:
        found = documents.retry(context, document_id)
    except documents.NotRetryable:
        raise HTTPException(409, "Only failed or waiting documents can be processed again.")
    if not found:
        raise _missing()
