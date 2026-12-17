"""Inviting people to an organization by email."""
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.api.deps import TenantContext
from app.core.config import settings
from app.core.db import set_context
from app.core.security import hash_password
from app.models.tables import AuditLog, Tenant, TenantUser, User
from app.repositories import members
from app.services import members as member_changes, tokens

INVITATION_TTL = timedelta(days=7)


class AlreadyMember(Exception):
    pass


class TooMany(Exception):
    pass


INVITATIONS_PER_ADDRESS_PER_DAY = 10


class InvalidLink(Exception):
    pass


class NeedsDetails(Exception):
    pass


class WrongAccount(Exception):
    pass


def invite(context: TenantContext, email: str, roles: list[str]) -> tuple[str, str]:
    """Record an invitation. Returns (subject, body) for the email; the caller sends it."""
    roles = member_changes.validate_roles(roles)
    if "owner" in roles and "owner" not in context.roles:
        raise member_changes.NotAllowed
    user = context.db.scalar(select(User).where(User.email == email))
    if user is not None and members.roles_of(context.db, context.tenant_id, user.id) is not None:
        raise AlreadyMember
    if tokens.recent(context.db, tokens.INVITATION, email, timedelta(days=1), context.tenant_id) >= INVITATIONS_PER_ADDRESS_PER_DAY:
        raise TooMany
    organization = context.db.get(Tenant, context.tenant_id).name
    token = tokens.issue(
        context.db, tokens.INVITATION, email, INVITATION_TTL, tenant_id=context.tenant_id, roles=roles
    )
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action="member.invited",
            detail={"email": email, "roles": roles},
        )
    )
    context.db.commit()
    link = f"{settings.app_url}/accept-invitation?token={token}"
    return (
        f"You are invited to {organization} on DocuFlow",
        f"You have been invited to join {organization} on DocuFlow.\n\n{link}\n\n"
        "The link works once and expires in 7 days.",
    )


def lookup(db, token: str) -> tuple[str, str, bool]:
    row = tokens.peek(db, token, tokens.INVITATION)
    if row is None:
        raise InvalidLink
    organization = db.get(Tenant, row.tenant_id).name
    exists = db.scalar(select(User.id).where(User.email == row.email)) is not None
    return row.email, organization, exists


def accept(
    db, token: str, signed_in_user: User | None, full_name: str | None, password: str | None
) -> tuple[uuid.UUID, uuid.UUID]:
    """Add the person to the organization and return (user id, tenant id). The caller commits.

    The link is used up only when everything checks out, so a wrong attempt does not waste it.
    """
    row = tokens.peek(db, token, tokens.INVITATION)
    if row is None:
        raise InvalidLink
    existing = db.scalar(select(User).where(User.email == row.email))
    if existing is not None:
        if signed_in_user is None:
            raise PermissionError
        if signed_in_user.id != existing.id:
            raise WrongAccount
        user = existing
    else:
        if not full_name or not password:
            raise NeedsDetails
        user = None
    # Use the link up now; two requests cannot both pass this point.
    row = tokens.consume(db, token, tokens.INVITATION)
    if row is None:
        raise InvalidLink
    if user is None:
        user = User(
            id=uuid.uuid4(),
            email=row.email,
            password_hash=hash_password(password),
            full_name=full_name,
        )
        db.add(user)
        db.flush()
    set_context(db, tenant_id=row.tenant_id)
    if members.roles_of(db, row.tenant_id, user.id) is not None:
        raise AlreadyMember
    db.add(TenantUser(tenant_id=row.tenant_id, user_id=user.id, roles=list(row.roles)))
    db.add(
        AuditLog(
            tenant_id=row.tenant_id,
            user_id=user.id,
            action="member.joined",
            detail={"email": row.email, "roles": list(row.roles)},
        )
    )
    db.flush()
    return user.id, row.tenant_id
