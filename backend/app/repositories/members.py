"""Every query filters by tenant_id, in addition to row-level security."""
import uuid

from sqlalchemy import Row, select
from sqlalchemy.orm import Session

from app.models.tables import AuditLog, TenantUser, User


def role_of(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return db.scalar(select(TenantUser.role).where(TenantUser.tenant_id == tenant_id, TenantUser.user_id == user_id))


def _members(tenant_id: uuid.UUID):
    return (
        select(User.id.label("user_id"), User.email, User.full_name, TenantUser.role)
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
