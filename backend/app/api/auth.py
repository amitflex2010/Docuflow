from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, current_session
from app.core.config import settings
from app.core.db import get_db
from app.core.permissions import permissions_for
from sqlalchemy import select

from app.models.tables import AuthSession, User
from app.schemas.auth import (
    LoginRequest,
    MeResponse,
    OrganizationOut,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegisterRequest,
    RegisterResponse,
    UserOut,
)
from app.services import accounts, email, sessions, tokens

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


@router.post("/register", status_code=201, response_model=RegisterResponse)
def register(body: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    try:
        user, tenant = accounts.register(db, body.email, body.password, body.full_name, body.organization_name)
    except accounts.EmailTaken:
        raise HTTPException(409, "An account with this email already exists.")
    token = sessions.create_session(db, user.id, tenant.id)
    db.commit()
    _set_cookie(response, token)
    return RegisterResponse(user_id=user.id, tenant_id=tenant.id)


@router.post("/login", status_code=204)
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = accounts.authenticate(db, body.email, body.password)
    if user is None:
        raise HTTPException(401, "Email or password is incorrect.")
    organizations = accounts.organizations_for(db, user.id)
    token = sessions.create_session(db, user.id, organizations[0][0].id if organizations else None)
    db.commit()
    _set_cookie(response, token)


@router.post("/logout", status_code=204)
def logout(
    response: Response, token: str | None = Cookie(None, alias=SESSION_COOKIE), db: Session = Depends(get_db)
):
    if token:
        sessions.end_session(db, token)
        db.commit()
    response.delete_cookie(SESSION_COOKIE)


@router.get("/me", response_model=MeResponse)
def me(session: AuthSession = Depends(current_session), db: Session = Depends(get_db)):
    user = db.get(User, session.user_id)
    organizations = accounts.organizations_for(db, user.id)
    roles_by_tenant = {tenant.id: roles for tenant, roles in organizations}
    active = session.active_tenant_id if session.active_tenant_id in roles_by_tenant else None
    return MeResponse(
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        active_tenant_id=active,
        organizations=[OrganizationOut(id=t.id, name=t.name, roles=roles) for t, roles in organizations],
        permissions=sorted(permissions_for(roles_by_tenant[active])) if active else [],
    )


RESET_LIMIT_PER_HOUR = 3


@router.post("/password-reset", status_code=202)
def request_password_reset(body: PasswordResetRequest, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Always the same answer, so this cannot be used to find out who has an account."""
    user = db.scalar(select(User).where(User.email == body.email))
    if user is not None and tokens.recent(db, tokens.PASSWORD_RESET, user.email, timedelta(hours=1)) < RESET_LIMIT_PER_HOUR:
        token = tokens.issue(db, tokens.PASSWORD_RESET, user.email, timedelta(hours=1), user_id=user.id)
        db.commit()
        link = f"{settings.app_url}/reset-password?token={token}"
        background.add_task(
            email.send,
            user.email,
            "Reset your DocuFlow password",
            f"Use this link to choose a new password. It works once and expires in 1 hour.\n\n{link}\n\n"
            "If you did not ask for this, you can ignore this email.",
        )
    return {"detail": "If that email has an account, a reset link is on its way."}


@router.post("/password-reset/confirm", status_code=204)
def confirm_password_reset(body: PasswordResetConfirm, db: Session = Depends(get_db)):
    row = tokens.consume(db, body.token, tokens.PASSWORD_RESET)
    if row is None:
        raise HTTPException(400, "This link is invalid or has expired. Ask for a new one.")
    accounts.set_password(db, row.user_id, body.password)
    sessions.end_all_sessions(db, row.user_id)
    db.commit()
