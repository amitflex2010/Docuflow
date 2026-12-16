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
