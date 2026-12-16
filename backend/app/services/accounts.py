import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import set_context
from app.core.security import hash_password
from app.models.tables import AuditLog, Tenant, TenantUser, User


class EmailTaken(Exception):
    pass


def create_organization(db: Session, user_id: uuid.UUID, name: str) -> Tenant:
    """Create a tenant owned by user_id. The caller commits."""
    tenant = Tenant(id=uuid.uuid4(), name=name)
    db.add(tenant)
    db.flush()
    set_context(db, tenant_id=tenant.id)
    db.add(TenantUser(tenant_id=tenant.id, user_id=user_id, role="owner"))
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
