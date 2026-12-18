"""The supplier portal. Separate cookie, separate database role, separate routes from the buyer's side."""
import uuid

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core import queue
from app.core.db import get_db, get_supplier_db, set_supplier_context
from app.schemas.deliveries import NoticeIn
from app.schemas import clarifications as cs, portal as s, quotes as qs
from app.schemas.requisitions import AttachmentUpload, FileLink
from app.services import clarifications, files, invoice_portal, masters, po_mail, po_portal, portal, quote_attachments, quote_extractions, quotes, supplier_accounts as accounts, throttle
from app.services.portal import PortalContext
from app.services.storage import Storage, get_storage

SUPPLIER_COOKIE = "docuflow_supplier_session"
LOGIN_FAILURES = 10
router = APIRouter(prefix="/api/v1/portal", tags=["portal"])


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SUPPLIER_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def portal_context(
    token: str | None = Cookie(None, alias=SUPPLIER_COOKIE), db: Session = Depends(get_supplier_db)
) -> PortalContext:
    """The only source of supplier identity. It scopes the database connection before anything is read."""
    who = accounts.lookup_session(db, token) if token else None
    if who is None:
        raise HTTPException(401, "Sign in to continue.")
    set_supplier_context(db, who.tenant_id, who.supplier_id)
    return PortalContext(
        db, who.supplier_user_id, who.tenant_id, who.supplier_id, who.buyer_name, who.supplier_name, who.email, who.full_name
    )


BAD_LOGIN = "Email or password is incorrect."


@router.post("/accept", status_code=201, response_model=s.MeOut)
def accept(body: s.AcceptIn, response: Response, db: Session = Depends(get_db)):
    """Use an invitation link to make an account, and sign in."""
    try:
        user = accounts.create_from_invitation(db, body.token, body.full_name, body.password)
    except accounts.InvalidLink:
        raise HTTPException(400, "This link is not valid, or has expired or been used.")
    except accounts.AlreadyExists:
        raise HTTPException(409, "An account already exists for this address. Sign in instead.")
    identity = accounts.Identity(user.id, user.tenant_id, user.supplier_id)
    _set_cookie(response, accounts.start_session(db, identity))
    return {"email": user.email, "full_name": user.full_name, "supplier_name": "", "buyer_name": ""}


@router.post("/login", status_code=204)
def login(body: s.LoginIn, response: Response, db: Session = Depends(get_db)):
    if throttle.blocked("supplier-login", body.email, LOGIN_FAILURES):
        raise HTTPException(401, BAD_LOGIN)
    identity = accounts.authenticate(db, body.email, body.password)
    if identity is None:
        throttle.record_failure("supplier-login", body.email)
        raise HTTPException(401, BAD_LOGIN)
    throttle.clear("supplier-login", body.email)
    _set_cookie(response, accounts.start_session(db, identity))


@router.post("/logout", status_code=204)
def logout(
    response: Response, token: str | None = Cookie(None, alias=SUPPLIER_COOKIE), db: Session = Depends(get_supplier_db)
):
    if token:
        accounts.end_session(db, token)
        db.commit()
    response.delete_cookie(SUPPLIER_COOKIE)


@router.get("/me", response_model=s.MeOut)
def me(context: PortalContext = Depends(portal_context)):
    return {"email": context.email, "full_name": context.full_name, "supplier_name": context.supplier_name, "buyer_name": context.buyer_name}


@router.get("/rfqs", response_model=list[s.PortalRfqItem])
def list_rfqs(context: PortalContext = Depends(portal_context)):
    return portal.list_rfqs(context)


@router.get("/rfqs/{rfq_id}", response_model=s.PortalRfq)
def read(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    try:
        return portal.detail(context, rfq_id)
    except masters.Missing:
        raise HTTPException(404, "Not found.")


@router.get("/rfqs/{rfq_id}/attachments/{attachment_id}/file", response_model=FileLink)
def attachment_file(
    rfq_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: PortalContext = Depends(portal_context),
    storage: Storage = Depends(get_storage),
):
    try:
        return {"url": portal.attachment_url(context, storage, rfq_id, attachment_id)}
    except masters.Missing:
        raise HTTPException(404, "Not found.")


def guarded(call):
    """Answer a quote action, turning its refusals into the right status and a readable message."""
    try:
        return call()
    except masters.Missing:
        raise HTTPException(404, "Not found.")
    except quotes.Invalid as error:
        raise HTTPException(422, error.message)
    except quotes.Refused as error:  # not accepting, nothing to submit, someone saved first
        raise HTTPException(409, error.message)


@router.get("/rfqs/{rfq_id}/quote", response_model=qs.QuoteView)
def read_quote(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: quotes.view(context, rfq_id))


@router.put("/rfqs/{rfq_id}/quote", response_model=qs.QuoteView)
def save_quote(rfq_id: uuid.UUID, body: qs.QuoteIn, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: quotes.save_draft(context, rfq_id, body.model_dump()))


@router.post("/rfqs/{rfq_id}/quote/revise", response_model=qs.QuoteView)
def revise_quote(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: quotes.revise(context, rfq_id))


@router.post("/rfqs/{rfq_id}/quote/submit", response_model=qs.QuoteView)
def submit_quote(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: quotes.submit(context, rfq_id))


@router.post("/rfqs/{rfq_id}/decline", status_code=204)
def decline(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    guarded(lambda: quotes.decline(context, rfq_id))


MAX_BYTES = files.MAX_FILE_BYTES + 1


@router.post("/rfqs/{rfq_id}/quote/attachments", status_code=201, response_model=AttachmentUpload)
def add_quote_files(
    rfq_id: uuid.UUID,
    response: Response,
    uploads: list[UploadFile] = File(..., alias="files"),
    context: PortalContext = Depends(portal_context),
    storage: Storage = Depends(get_storage),
):
    incoming = [(u.filename or "", u.file.read(MAX_BYTES)) for u in uploads]
    try:
        accepted, rejected = guarded(lambda: quote_attachments.add(context, storage, rfq_id, incoming))
    except quote_attachments.TooMany:
        raise HTTPException(422, f"A quote can have at most {quote_attachments.MAX_ATTACHMENTS} files.")
    if not accepted:
        response.status_code = 422
    return {"attachments": accepted, "rejected": rejected}


@router.get("/rfqs/{rfq_id}/quote/attachments/{attachment_id}/file", response_model=FileLink)
def quote_file(
    rfq_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: PortalContext = Depends(portal_context),
    storage: Storage = Depends(get_storage),
):
    return {"url": guarded(lambda: quote_attachments.file_url(context, storage, rfq_id, attachment_id))}


@router.delete("/rfqs/{rfq_id}/quote/attachments/{attachment_id}", status_code=204)
def remove_quote_file(
    rfq_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: PortalContext = Depends(portal_context),
    storage: Storage = Depends(get_storage),
):
    guarded(lambda: quote_attachments.remove(context, storage, rfq_id, attachment_id))


@router.get("/rfqs/{rfq_id}/clarifications", response_model=list[cs.SupplierClarificationOut])
def read_clarifications(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: clarifications.supplier_list(context, rfq_id))


@router.post("/rfqs/{rfq_id}/clarifications", status_code=201, response_model=cs.SupplierClarificationOut)
def ask_clarification(rfq_id: uuid.UUID, body: cs.QuestionIn, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: clarifications.ask(context, rfq_id, body.question))


@router.get("/rfqs/{rfq_id}/quote/extractions", response_model=list[qs.ExtractionOut])
def read_extractions(rfq_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: quote_extractions.list_for(context, rfq_id))


@router.post("/rfqs/{rfq_id}/quote/extractions/{extraction_id}/apply", response_model=qs.QuoteView)
def apply_extraction(rfq_id: uuid.UUID, extraction_id: uuid.UUID, body: qs.ApplyIn, context: PortalContext = Depends(portal_context)):
    return guarded(lambda: quote_extractions.apply(context, rfq_id, extraction_id, body.edit_version))


def _found(call):
    try:
        return call()
    except masters.Missing:
        raise HTTPException(404, "Not found.")


@router.get("/orders", response_model=list[s.PortalOrderItem])
def list_orders(context: PortalContext = Depends(portal_context)):
    return po_portal.list_orders(context)


@router.get("/orders/{order_id}", response_model=s.PortalOrder)
def read_order(order_id: uuid.UUID, context: PortalContext = Depends(portal_context)):
    return _found(lambda: po_portal.detail(context, order_id))


@router.get("/orders/{order_id}/pdf", response_model=FileLink)
def order_pdf(order_id: uuid.UUID, version: int | None = None, context: PortalContext = Depends(portal_context),
              storage: Storage = Depends(get_storage)):
    return {"url": _found(lambda: po_portal.pdf_url(context, storage, order_id, version))}


@router.post("/orders/{order_id}/invoices", status_code=201, response_model=s.PortalOrder)
def send_invoice(order_id: uuid.UUID, upload: UploadFile = File(..., alias="file"),
                 context: PortalContext = Depends(portal_context), storage: Storage = Depends(get_storage)):
    data = upload.file.read(files.MAX_FILE_BYTES + 1)  # one byte over is enough to know it is too large
    try:
        return _found(lambda: po_portal.submit_invoice(context, storage, order_id, upload.filename or "", data))
    except files.Rejected as error:
        raise HTTPException(422, error.reason)
    except invoice_portal.Refused as error:
        raise HTTPException(409, error.message)


@router.post("/orders/{order_id}/notices", status_code=201, response_model=s.PortalOrder)
def notify(order_id: uuid.UUID, body: NoticeIn, context: PortalContext = Depends(portal_context)):
    try:
        return _found(lambda: po_portal.notify(context, order_id, body.model_dump()))
    except po_portal.NoticeRefused as error:
        raise HTTPException(error.status, error.message)


@router.post("/orders/{order_id}/acknowledge", response_model=s.PortalOrder)
def acknowledge(order_id: uuid.UUID, body: s.OrderAnswer, background: BackgroundTasks,
                context: PortalContext = Depends(portal_context)):
    try:
        done = _found(lambda: po_portal.respond(context, order_id, body.version_no, body.decision, body.note))
    except po_portal.NoteRequired:
        raise HTTPException(422, "Say why, so the buyer can act on it.")
    except po_portal.Refused as error:
        raise HTTPException(409, error.message)
    background.add_task(po_mail.send_answer, context.tenant_id, order_id, body.decision)
    if body.decision == "accepted":  # the agreed price may have changed
        background.add_task(queue.enqueue_match, context.tenant_id, order_id)
    return done
