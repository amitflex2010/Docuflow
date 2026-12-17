import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import TenantContext, require
from app.schemas.documents import DocumentDetail, DocumentOut, FileLink, UploadResult
from app.services import documents, files
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
can_upload = require("documents.upload")
can_retry = require("documents.retry")
can_read = require("documents.read")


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
    return documents.recent(context)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    found = documents.detail(context, document_id)
    if found is None:
        raise _missing()
    return found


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
