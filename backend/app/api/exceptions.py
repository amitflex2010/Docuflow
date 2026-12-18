import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.api.deps import TenantContext, require
from app.schemas import exceptions as s
from app.schemas.requisitions import FileLink
from app.services import files, match_exceptions
from app.services.masters import Missing
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1/exceptions", tags=["invoice exceptions"])
can_read = require("exceptions.read")
can_act = require("exceptions.act")
can_accept = require("exceptions.accept")


def _run(work):
    try:
        return work()
    except Missing:
        raise HTTPException(404, "Not found")
    except match_exceptions.Conflict as error:
        raise HTTPException(409, str(error))
    except match_exceptions.Invalid as error:
        raise HTTPException(422, str(error))
    except files.Rejected as error:
        raise HTTPException(422, error.reason)


@router.get("", response_model=list[s.ExceptionItem])
def queue(all: bool = False, context: TenantContext = Depends(can_read)):
    return match_exceptions.queue(context, all)


@router.get("/{exception_id}", response_model=s.ExceptionDetail)
def detail(exception_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return _run(lambda: match_exceptions.detail(context, exception_id))


@router.post("/{exception_id}/notes", status_code=201, response_model=s.ExceptionDetail)
def add_note(exception_id: uuid.UUID, note: str = Form(""), file: UploadFile | None = File(None),
             context: TenantContext = Depends(can_act), storage: Storage = Depends(get_storage)):
    # One byte over the limit is enough to know the file is too large.
    upload = None if file is None else (file.filename or "", file.file.read(files.MAX_FILE_BYTES + 1))

    def work():
        match_exceptions.add_note(context, storage, exception_id, note, upload)
        return match_exceptions.detail(context, exception_id)

    return _run(work)


@router.get("/{exception_id}/notes/{note_id}/file", response_model=FileLink)
def note_file(exception_id: uuid.UUID, note_id: uuid.UUID, context: TenantContext = Depends(can_read),
              storage: Storage = Depends(get_storage)):
    return {"url": _run(lambda: match_exceptions.file_url(context, storage, exception_id, note_id))}


@router.post("/{exception_id}/assign", response_model=s.ExceptionDetail)
def assign(exception_id: uuid.UUID, body: s.AssignIn, context: TenantContext = Depends(can_act)):
    return _run(lambda: match_exceptions.assign(context, exception_id, body.team))


@router.post("/{exception_id}/accept", response_model=s.ExceptionDetail)
def accept(exception_id: uuid.UUID, body: s.AcceptIn, context: TenantContext = Depends(can_accept)):
    return _run(lambda: match_exceptions.accept(context, exception_id, body.note, body.fingerprint))
