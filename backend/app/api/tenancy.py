import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import set_context
from app.api.deps import TenantContext, current_session, require
from app.models.tables import AuthSession
from app.core.db import get_db, set_context
from app.repositories import members
from app.schemas.tenancy import AuditLogOut, MemberOut, NewOrganization, NewRoles, OrganizationRef, SwitchTenant
from app.services import accounts
from app.services import members as member_changes

router = APIRouter(prefix="/api/v1", tags=["organizations"])


@router.get("/members", response_model=list[MemberOut])
def list_members(context: TenantContext = Depends(require("members.read"))):
    return members.list_members(context.db, context.tenant_id)


@router.get("/members/{user_id}", response_model=MemberOut)
def get_member(user_id: uuid.UUID, context: TenantContext = Depends(require("members.read"))):
    member = members.get_member(context.db, context.tenant_id, user_id)
    if member is None:
        raise HTTPException(404, "Member not found.")
    return member


@router.get("/audit-logs", response_model=list[AuditLogOut])
def audit_logs(context: TenantContext = Depends(require("audit.read"))):
    return members.recent_audit_logs(context.db, context.tenant_id)


@router.post("/organizations", status_code=201, response_model=OrganizationRef)
def create_organization(
    body: NewOrganization, session: AuthSession = Depends(current_session), db: Session = Depends(get_db)
):
    tenant = accounts.create_organization(db, session.user_id, body.name)
    db.commit()
    return OrganizationRef(id=tenant.id, name=tenant.name)


@router.put("/session/tenant", status_code=204)
def switch_tenant(
    body: SwitchTenant, session: AuthSession = Depends(current_session), db: Session = Depends(get_db)
):
    set_context(db, user_id=session.user_id)
    if members.roles_of(db, body.tenant_id, session.user_id) is None:
        raise HTTPException(404, "Organization not found.")
    session.active_tenant_id = body.tenant_id
    db.commit()


def _member_error(error: Exception) -> HTTPException:
    return {
        member_changes.NotFound: HTTPException(404, "Member not found."),
        member_changes.NotAllowed: HTTPException(403, "Only an owner can change ownership."),
        member_changes.LastOwner: HTTPException(409, "An organization needs at least one owner."),
        member_changes.InvalidRoles: HTTPException(422, "Choose one or more different, known roles."),
    }[type(error)]


@router.put("/members/{user_id}/roles", response_model=MemberOut)
def change_roles(user_id: uuid.UUID, body: NewRoles, context: TenantContext = Depends(require("members.manage"))):
    try:
        member_changes.set_roles(context, user_id, body.roles)
    except (member_changes.NotFound, member_changes.NotAllowed, member_changes.LastOwner, member_changes.InvalidRoles) as error:
        raise _member_error(error)
    # The commit ended the transaction, and with it the tenant setting.
    set_context(context.db, tenant_id=context.tenant_id)
    return members.get_member(context.db, context.tenant_id, user_id)


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, context: TenantContext = Depends(require("members.manage"))):
    try:
        member_changes.remove_member(context, user_id)
    except (member_changes.NotFound, member_changes.NotAllowed, member_changes.LastOwner) as error:
        raise _member_error(error)
