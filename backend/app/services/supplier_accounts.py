"""Supplier portal accounts and sessions. A supplier person is not a member of the organization."""
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.core.db import set_context
from app.models.tables import SupplierSession, SupplierUser
from app.services import tokens

# Checked against when an address is unknown, so a wrong address costs what a wrong password costs.
_DUMMY_HASH = security.hash_password("not a real password")


class InvalidLink(Exception):
    pass


class AlreadyExists(Exception):
    pass


@dataclass(frozen=True)
class Identity:
    """Who is signed in: enough to scope the database, nothing more."""

    supplier_user_id: uuid.UUID
    tenant_id: uuid.UUID
    supplier_id: uuid.UUID
    buyer_name: str = ""
    supplier_name: str = ""
    email: str = ""
    full_name: str = ""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_from_invitation(db: Session, token: str, full_name: str, password: str) -> SupplierUser:
    """Use up an invitation link to make the account. Commits."""
    row = tokens.consume(db, token, tokens.SUPPLIER_INVITATION)
    if row is None or row.tenant_id is None or row.supplier_id is None:
        raise InvalidLink
    set_context(db, tenant_id=row.tenant_id)
    user = SupplierUser(
        tenant_id=row.tenant_id,
        supplier_id=row.supplier_id,
        email=row.email,
        full_name=full_name,
        password_hash=security.hash_password(password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AlreadyExists from None
    return user


def authenticate(db: Session, email: str, password: str) -> Identity | None:
    """The account for these credentials, or None. Runs as the application role."""
    row = db.execute(text("select * from supplier_login_lookup(:e)"), {"e": email}).first()
    hashed = row.password_hash if row else _DUMMY_HASH
    ok = security.verify_password(hashed, password)
    if row is None or not ok or not row.active:
        return None
    return Identity(supplier_user_id=row.id, tenant_id=row.tenant_id, supplier_id=row.supplier_id)


def start_session(db: Session, identity: Identity) -> str:
    """Add a session and return the raw token for the cookie. Commits."""
    set_context(db, tenant_id=identity.tenant_id)
    token = secrets.token_urlsafe(32)
    db.add(
        SupplierSession(
            token_hash=_digest(token),
            tenant_id=identity.tenant_id,
            supplier_user_id=identity.supplier_user_id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_hours),
        )
    )
    db.commit()
    return token


def lookup_session(db: Session, token: str) -> Identity | None:
    """Resolve a cookie to a supplier. Runs as the supplier role, which can do nothing else with sessions."""
    row = db.execute(text("select * from supplier_session_lookup(:h)"), {"h": _digest(token)}).first()
    if row is None:
        return None
    return Identity(
        row.supplier_user_id, row.tenant_id, row.supplier_id, row.buyer_name, row.supplier_name, row.email, row.full_name
    )


def end_session(db: Session, token: str) -> None:
    db.execute(text("select supplier_session_end(:h)"), {"h": _digest(token)})
