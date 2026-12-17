from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, TenantContext, require
from app.api.auth import _set_cookie
from app.core.db import get_db
from app.models.tables import User
from app.schemas.invitations import InvitationAccept, InvitationLookup, InvitationRequest, TokenBody
from app.services import email, invitations, sessions
from app.services import members as member_changes

router = APIRouter(prefix="/api/v1/invitations", tags=["invitations"])

LINK_PROBLEM = "This invitation link is invalid or has expired. Ask for a new one."


@router.post("", status_code=201)
def create(
    body: InvitationRequest, background: BackgroundTasks, context: TenantContext = Depends(require("members.manage"))
):
    try:
        subject, text = invitations.invite(context, body.email, body.roles)
    except member_changes.InvalidRoles:
        raise HTTPException(422, "Choose one or more different, known roles.")
    except member_changes.NotAllowed:
        raise HTTPException(403, "Only an owner can invite another owner.")
    except invitations.TooMany:
        raise HTTPException(429, "Too many invitations were sent to that address today. Try again tomorrow.")
    except invitations.AlreadyMember:
        raise HTTPException(409, "That person already belongs to this organization.")
    background.add_task(email.send, body.email, subject, text)
    return {"detail": "Invitation sent."}


@router.post("/lookup", response_model=InvitationLookup)
def lookup(body: TokenBody, db: Session = Depends(get_db)):
    try:
        address, organization, exists = invitations.lookup(db, body.token)
    except invitations.InvalidLink:
        raise HTTPException(400, LINK_PROBLEM)
    return InvitationLookup(email=address, organization=organization, account_exists=exists)


@router.post("/accept", status_code=204)
def accept(
    body: InvitationAccept,
    response: Response,
    cookie: str | None = Cookie(None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
):
    session = sessions.find_session(db, cookie) if cookie else None
    signed_in = db.get(User, session.user_id) if session else None
    try:
        user_id, tenant_id = invitations.accept(db, body.token, signed_in, body.full_name, body.password)
    except invitations.InvalidLink:
        raise HTTPException(400, LINK_PROBLEM)
    except invitations.NeedsDetails:
        raise HTTPException(422, "Give your name and a password of at least 10 characters.")
    except PermissionError:
        raise HTTPException(401, "Sign in with the invited email address, then open the link again.")
    except invitations.WrongAccount:
        raise HTTPException(403, "This invitation was sent to a different email address.")
    except invitations.AlreadyMember:
        db.rollback()
        raise HTTPException(409, "You already belong to this organization.")
    # A newly created account gets its own session, even if someone else was signed in.
    if signed_in is None or signed_in.id != user_id:
        token = sessions.create_session(db, user_id, tenant_id)
        db.commit()
        _set_cookie(response, token)
    else:
        session.active_tenant_id = tenant_id
        db.commit()
