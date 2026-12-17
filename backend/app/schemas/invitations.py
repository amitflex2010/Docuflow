from pydantic import BaseModel, Field

from app.schemas.auth import Email, Name


class InvitationRequest(BaseModel):
    email: Email
    roles: list[str]


class TokenBody(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class InvitationLookup(BaseModel):
    email: str
    organization: str
    account_exists: bool


class InvitationAccept(TokenBody):
    # Only for someone who has no account yet.
    full_name: Name | None = None
    password: str | None = Field(None, min_length=10, max_length=128)
