import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.auth import Name


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    user_id: uuid.UUID
    email: str
    full_name: str
    roles: list[str]


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    detail: dict
    created_at: datetime


class NewOrganization(BaseModel):
    name: Name


class OrganizationRef(BaseModel):
    id: uuid.UUID
    name: str


class SwitchTenant(BaseModel):
    tenant_id: uuid.UUID


class NewRoles(BaseModel):
    roles: list[str]
