"""Every query filters by tenant_id, in addition to row-level security."""
import uuid

from sqlalchemy import Row, select
from sqlalchemy.orm import Session

from app.models.tables import AuditLog, TenantUser, User


def roles_of(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[str] | None:
    return db.scalar(select(TenantUser.roles).where(TenantUser.tenant_id == tenant_id, TenantUser.user_id == user_id))


def _members(tenant_id: uuid.UUID):
    return (
        select(User.id.label("user_id"), User.email, User.full_name, TenantUser.roles)
        .join(TenantUser, TenantUser.user_id == User.id)
        .where(TenantUser.tenant_id == tenant_id)
    )


def list_members(db: Session, tenant_id: uuid.UUID) -> list[Row]:
    return list(db.execute(_members(tenant_id).order_by(User.email)))


def get_member(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> Row | None:
    return db.execute(_members(tenant_id).where(User.id == user_id)).first()


def recent_audit_logs(db: Session, tenant_id: uuid.UUID, limit: int = 100) -> list[AuditLog]:
    return list(
        db.scalars(
            select(AuditLog).where(AuditLog.tenant_id == tenant_id).order_by(AuditLog.created_at.desc()).limit(limit)
        )
    )


def lock_membership(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> TenantUser | None:
    return db.scalar(
        select(TenantUser).where(TenantUser.tenant_id == tenant_id, TenantUser.user_id == user_id).with_for_update()
    )


def lock_owner_count(db: Session, tenant_id: uuid.UUID) -> int:
    """Count owners while holding their rows, so two demotions cannot both succeed."""
    owners = db.scalars(
        select(TenantUser.user_id)
        .where(TenantUser.tenant_id == tenant_id, TenantUser.roles.contains(["owner"]))
        .order_by(TenantUser.user_id)
        .with_for_update()
    )
    return len(list(owners))
