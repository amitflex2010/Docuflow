import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import TenantContext, require
from app.schemas import awards as aw, clarifications as cs, comparison as cmp, quotes as qs, requisitions as req_schemas, rfqs as s
from app.services import approvals, awards, clarifications, comparison, evaluations, explanations, files, masters, quote_review, rfq_attachments, rfq_mail, rfqs
from app.services.storage import Storage, get_storage

router = APIRouter(prefix="/api/v1", tags=["rfqs"])
can_read = require("rfqs.read")
can_manage = require("rfqs.manage")


def guarded(call):
    try:
        return call()
    except masters.Missing:
        raise HTTPException(404, "Not found.")
    except masters.BadReference:
        raise HTTPException(422, "It refers to something that is not in this organization.")
    except rfqs.Invalid as error:
        raise HTTPException(422, error.message)
    except rfqs.WrongState:
        raise HTTPException(409, "It cannot be changed in its current state.")
    except rfqs.Stale:
        raise HTTPException(409, "Someone changed it since you opened it. Reload and try again.")
    except quote_review.Sealed:
        raise HTTPException(409, "Quotes open when the request closes.")


@router.post("/requisitions/{requisition_id}/rfqs", status_code=201, response_model=s.RfqOut)
def create(requisition_id: uuid.UUID, body: s.RfqCreate, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: rfqs.create_from_requisition(context, requisition_id, body.model_dump()))


@router.get("/rfqs", response_model=list[s.RfqOut])
def list_rfqs(status: str | None = None, context: TenantContext = Depends(can_read)):
    return rfqs.list_all(context, status)


@router.get("/rfqs/{rfq_id}", response_model=s.RfqOut)
def read(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: rfqs.get(context, rfq_id))


@router.put("/rfqs/{rfq_id}", response_model=s.RfqOut)
def update(rfq_id: uuid.UUID, body: s.RfqUpdate, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: rfqs.update(context, rfq_id, body.model_dump()))


@router.put("/rfqs/{rfq_id}/invitations", response_model=s.RfqOut)
def set_invitations(rfq_id: uuid.UUID, body: s.Invitations, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: rfqs.set_invitations(context, rfq_id, [e.model_dump() for e in body.suppliers]))


@router.post("/rfqs/{rfq_id}/publish", response_model=s.RfqOut)
def publish(rfq_id: uuid.UUID, background: BackgroundTasks, context: TenantContext = Depends(can_manage)):
    view, deliveries = guarded(lambda: rfqs.publish(context, rfq_id))
    # After the response, and after the commit: a slow mail server must not hold up or undo the publish.
    background.add_task(rfq_mail.send_invitations, context.tenant_id, deliveries)
    return view


@router.post("/rfqs/{rfq_id}/close", response_model=s.RfqOut)
def close(rfq_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: rfqs.close(context, rfq_id))


@router.post("/rfqs/{rfq_id}/cancel", response_model=s.RfqOut)
def cancel(rfq_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: rfqs.cancel(context, rfq_id))


@router.get("/rfqs/{rfq_id}/events", response_model=list[s.EventOut])
def events(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: rfqs.events(context, rfq_id))


MAX_BYTES = files.MAX_FILE_BYTES + 1


@router.post("/rfqs/{rfq_id}/attachments", status_code=201, response_model=req_schemas.AttachmentUpload)
def add_attachments(
    rfq_id: uuid.UUID,
    response: Response,
    uploads: list[UploadFile] = File(..., alias="files"),
    context: TenantContext = Depends(can_manage),
    storage: Storage = Depends(get_storage),
):
    incoming = [(u.filename or "", u.file.read(MAX_BYTES)) for u in uploads]
    try:
        accepted, rejected = guarded(lambda: rfq_attachments.add(context, storage, rfq_id, incoming))
    except rfq_attachments.TooMany:
        raise HTTPException(422, f"An RFQ can have at most {rfq_attachments.MAX_ATTACHMENTS} attachments.")
    if not accepted:
        response.status_code = 422
    return {"attachments": accepted, "rejected": rejected}


@router.get("/rfqs/{rfq_id}/attachments", response_model=list[req_schemas.AttachmentOut])
def list_attachments(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: rfq_attachments.list_for(context, rfq_id))


@router.get("/rfqs/{rfq_id}/attachments/{attachment_id}/file", response_model=req_schemas.FileLink)
def attachment_file(
    rfq_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: TenantContext = Depends(can_read),
    storage: Storage = Depends(get_storage),
):
    return {"url": guarded(lambda: rfq_attachments.file_url(context, storage, rfq_id, attachment_id))}


@router.delete("/rfqs/{rfq_id}/attachments/{attachment_id}", status_code=204)
def remove_attachment(
    rfq_id: uuid.UUID,
    attachment_id: uuid.UUID,
    context: TenantContext = Depends(can_manage),
    storage: Storage = Depends(get_storage),
):
    guarded(lambda: rfq_attachments.remove(context, storage, rfq_id, attachment_id))


@router.post("/rfqs/{rfq_id}/evaluation", response_model=s.RfqOut)
def start_evaluation(rfq_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: evaluations.start(context, rfq_id))


@router.post("/rfqs/{rfq_id}/evaluation/reopen", response_model=s.RfqOut)
def reopen_evaluation(rfq_id: uuid.UUID, body: s.ReasonIn, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: evaluations.reopen(context, rfq_id, body.reason))


@router.put("/rfqs/{rfq_id}/evaluation/scores", status_code=204)
def score_by_hand(rfq_id: uuid.UUID, body: cmp.ScoreIn, context: TenantContext = Depends(can_manage)):
    guarded(lambda: evaluations.set_score(context, rfq_id, body.supplier_id, body.key, body.score, body.note))


@router.post("/rfqs/{rfq_id}/recommend-award", status_code=201, response_model=aw.AwardOut)
def recommend_award(rfq_id: uuid.UUID, body: aw.RecommendIn, context: TenantContext = Depends(require("awards.recommend"))):
    try:
        return guarded(lambda: awards.recommend(context, rfq_id, body.model_dump()))
    except approvals.NoApprover:
        raise HTTPException(409, "Nobody else can approve this award. Give another person a role that can approve it.")


@router.get("/rfqs/{rfq_id}/awards", response_model=list[aw.AwardOut])
def award_history(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: awards.history(context, rfq_id))


@router.post("/rfqs/{rfq_id}/evaluation/explanation", status_code=202)
def ask_for_explanation(rfq_id: uuid.UUID, context: TenantContext = Depends(can_manage)):
    guarded(lambda: explanations.request(context, rfq_id))


@router.get("/rfqs/{rfq_id}/evaluation/explanation", response_model=cmp.ExplanationOut | None)
def read_explanation(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: explanations.read(context, rfq_id))


@router.get("/rfqs/{rfq_id}/comparison", response_model=cmp.ComparisonOut)
def compare(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: comparison.view(context, rfq_id))


@router.get("/rfqs/{rfq_id}/quotes", response_model=qs.ReviewOut)
def quotes_of(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: quote_review.view(context, rfq_id))


@router.get("/rfqs/{rfq_id}/quotes/{quote_id}/versions/{number}", response_model=qs.ReviewVersionOut)
def quote_version(
    rfq_id: uuid.UUID,
    quote_id: uuid.UUID,
    number: int,
    context: TenantContext = Depends(can_read),
    storage: Storage = Depends(get_storage),
):
    return guarded(lambda: quote_review.version(context, storage, rfq_id, quote_id, number))


@router.post("/rfqs/{rfq_id}/invitations/{invitation_id}/allow-revision", response_model=s.RfqOut)
def allow_revision(
    rfq_id: uuid.UUID,
    invitation_id: uuid.UUID,
    body: cs.RevisionIn,
    background: BackgroundTasks,
    context: TenantContext = Depends(can_manage),
):
    view, delivery = guarded(lambda: quote_review.allow_revision(context, rfq_id, invitation_id, body.days, body.reason))
    background.add_task(rfq_mail.send_revision_notice, context.tenant_id, delivery)
    return view


@router.get("/rfqs/{rfq_id}/clarifications", response_model=list[cs.BuyerClarificationOut])
def list_clarifications(rfq_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: clarifications.buyer_list(context, rfq_id))


@router.post("/rfqs/{rfq_id}/clarifications/{clarification_id}/answer", response_model=cs.BuyerClarificationOut)
def answer_clarification(
    rfq_id: uuid.UUID,
    clarification_id: uuid.UUID,
    body: cs.AnswerIn,
    background: BackgroundTasks,
    context: TenantContext = Depends(can_manage),
):
    row, delivery = guarded(lambda: clarifications.answer(context, rfq_id, clarification_id, body.answer, body.share_with_all))
    background.add_task(rfq_mail.send_answer_notice, context.tenant_id, delivery)
    return row
