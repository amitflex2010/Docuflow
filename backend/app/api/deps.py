import uuid
from dataclasses import dataclass

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db, set_context
from app.core.permissions import permissions_for
from app.models.tables import AuthSession
from app.repositories import members
from app.services import sessions

SESSION_COOKIE = "docuflow_session"


def current_session(
    token: str | None = Cookie(None, alias=SESSION_COOKIE), db: Session = Depends(get_db)
) -> AuthSession:
    session = sessions.find_session(db, token) if token else None
    if session is None:
        raise HTTPException(401, "Sign in to continue.")
    return session


@dataclass(frozen=True)
class TenantContext:
    db: Session
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    roles: tuple[str, ...]
    permissions: frozenset[str]


def tenant_context(
    session: AuthSession = Depends(current_session), db: Session = Depends(get_db)
) -> TenantContext:
    """The only source of tenant identity. Membership is re-checked on every request."""
    tenant_id = session.active_tenant_id
    roles = None
    if tenant_id is not None:
        # Tenant only: adding the user would also expose their memberships elsewhere.
        set_context(db, tenant_id=tenant_id)
        roles = members.roles_of(db, tenant_id, session.user_id)
    if roles is None:
        raise HTTPException(403, "You do not have access to an organization. Choose one you belong to.")
    return TenantContext(
        db=db,
        user_id=session.user_id,
        tenant_id=tenant_id,
        roles=tuple(roles),
        permissions=permissions_for(roles),
    )


def require(permission: str):
    def dependency(context: TenantContext = Depends(tenant_context)) -> TenantContext:
        if permission not in context.permissions:
            raise HTTPException(403, "Your role does not allow this.")
        return context

    return dependency
