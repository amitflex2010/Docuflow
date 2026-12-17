import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import set_context
from app.core.security import hash_password, verify_password
from app.models.tables import AuditLog, Tenant, TenantUser, User


class EmailTaken(Exception):
    pass


def create_organization(db: Session, user_id: uuid.UUID, name: str) -> Tenant:
    """Create a tenant owned by user_id. The caller commits."""
    tenant = Tenant(id=uuid.uuid4(), name=name)
    db.add(tenant)
    db.flush()
    set_context(db, tenant_id=tenant.id)
    db.add(TenantUser(tenant_id=tenant.id, user_id=user_id, roles=["owner"]))
    db.add(AuditLog(tenant_id=tenant.id, user_id=user_id, action="organization.created", detail={"name": name}))
    db.flush()
    return tenant


def register(db: Session, email: str, password: str, full_name: str, organization_name: str) -> tuple[User, Tenant]:
    """Create a user and their first organization. The caller commits."""
    user = User(id=uuid.uuid4(), email=email, password_hash=hash_password(password), full_name=full_name)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) != "23505":
            raise
        db.rollback()
        raise EmailTaken from error
    return user, create_organization(db, user.id, organization_name)


_DUMMY_HASH = hash_password("no-such-account")


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email))
    # Verify even for unknown emails so response time does not reveal accounts.
    ok = verify_password(user.password_hash if user else _DUMMY_HASH, password)
    return user if user and ok else None


def organizations_for(db: Session, user_id: uuid.UUID) -> list[tuple[Tenant, str]]:
    set_context(db, user_id=user_id)
    rows = db.execute(
        select(Tenant, TenantUser.roles)
        .join(TenantUser, TenantUser.tenant_id == Tenant.id)
        .where(TenantUser.user_id == user_id)
        .order_by(TenantUser.created_at, Tenant.name)
    )
    return [(tenant, list(roles)) for tenant, roles in rows]


def set_password(db: Session, user_id: uuid.UUID, password: str) -> None:
    user = db.get(User, user_id)
    user.password_hash = hash_password(password)
