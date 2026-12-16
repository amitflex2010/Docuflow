from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import TenantContext, require_role
from app.schemas.documents import UploadResult
from app.services import documents, files
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/documents", tags=["documents"])
can_upload = require_role("owner", "admin", "accountant")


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
