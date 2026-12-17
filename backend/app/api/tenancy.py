import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, current_session, require_role, tenant_context
from app.core.db import get_db, set_context
from app.models.tables import AuthSession
from app.repositories import members
from app.schemas.tenancy import AuditLogOut, MemberOut, NewOrganization, OrganizationRef, SwitchTenant
from app.services import accounts

router = APIRouter(prefix="/api/v1", tags=["organizations"])


@router.get("/members", response_model=list[MemberOut])
def list_members(context: TenantContext = Depends(tenant_context)):
    return members.list_members(context.db, context.tenant_id)


@router.get("/members/{user_id}", response_model=MemberOut)
def get_member(user_id: uuid.UUID, context: TenantContext = Depends(tenant_context)):
    member = members.get_member(context.db, context.tenant_id, user_id)
    if member is None:
        raise HTTPException(404, "Member not found.")
    return member


@router.get("/audit-logs", response_model=list[AuditLogOut])
def audit_logs(context: TenantContext = Depends(require_role("owner", "admin"))):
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
    if members.role_of(db, body.tenant_id, session.user_id) is None:
        raise HTTPException(404, "Organization not found.")
    session.active_tenant_id = body.tenant_id
    db.commit()
