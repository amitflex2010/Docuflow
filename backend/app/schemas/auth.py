import uuid
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, EmailStr, Field, StringConstraints


def _normalize_email(value):
    return value.strip().lower() if isinstance(value, str) else value


Email = Annotated[EmailStr, BeforeValidator(_normalize_email)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RegisterRequest(BaseModel):
    email: Email
    password: str = Field(min_length=10, max_length=128)
    full_name: Name
    organization_name: Name


class RegisterResponse(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    roles: list[str]


class MeResponse(BaseModel):
    user: UserOut
    active_tenant_id: uuid.UUID | None
    organizations: list[OrganizationOut]
    permissions: list[str]


class PasswordResetRequest(BaseModel):
    email: Email


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=10, max_length=128)
