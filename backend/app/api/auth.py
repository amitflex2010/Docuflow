from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, current_session
from app.core.config import settings
from app.core.db import get_db
from app.core.permissions import permissions_for
from app.models.tables import AuthSession, User
from app.schemas.auth import LoginRequest, MeResponse, OrganizationOut, RegisterRequest, RegisterResponse, UserOut
from app.services import accounts, sessions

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
