"""Changing who belongs to an organization and what they may do."""
import uuid

from app.api.deps import TenantContext
from app.core.permissions import SYSTEM_ROLES
from app.models.tables import AuditLog
from app.repositories import members


class NotFound(Exception):
    pass


class NotAllowed(Exception):
    pass


class LastOwner(Exception):
    pass


class InvalidRoles(Exception):
    pass


def validate_roles(roles: list[str]) -> list[str]:
    if not roles or len(set(roles)) != len(roles) or any(role not in SYSTEM_ROLES for role in roles):
        raise InvalidRoles
    return roles


def _guard(context: TenantContext, owners: int, before: list[str], after: list[str]):
    """Only an owner may grant or take away ownership, and one owner must always remain."""
    changes_ownership = ("owner" in before) != ("owner" in after)
    if changes_ownership and "owner" not in context.roles:
        raise NotAllowed
    if "owner" in before and "owner" not in after and owners <= 1:
        raise LastOwner


def _audit(context: TenantContext, action: str, user_id: uuid.UUID, before, after) -> None:
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action=action,
            detail={"user_id": str(user_id), "before": before, "after": after},
        )
    )


def set_roles(context: TenantContext, user_id: uuid.UUID, roles: list[str]) -> None:
    roles = validate_roles(roles)
    # Owners are locked first, in a fixed order, so two demotions at once cannot deadlock.
    owners = members.lock_owner_count(context.db, context.tenant_id)
    membership = members.lock_membership(context.db, context.tenant_id, user_id)
    if membership is None:
        raise NotFound
    before = list(membership.roles)
    _guard(context, owners, before, roles)
    membership.roles = roles
    _audit(context, "member.roles_changed", user_id, before, roles)
    context.db.commit()


def remove_member(context: TenantContext, user_id: uuid.UUID) -> None:
    owners = members.lock_owner_count(context.db, context.tenant_id)
    membership = members.lock_membership(context.db, context.tenant_id, user_id)
    if membership is None:
        raise NotFound
    before = list(membership.roles)
    _guard(context, owners, before, [])
    context.db.delete(membership)
    _audit(context, "member.removed", user_id, before, [])
    context.db.commit()
