"""Single-use links sent by email. Only a hash of the token is stored."""
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.tables import EmailToken

PASSWORD_RESET = "password_reset"
INVITATION = "invitation"
SUPPLIER_INVITATION = "supplier_invitation"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(
    db: Session,
    purpose: str,
    email: str,
    ttl: timedelta,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    roles: list[str] | None = None,
    supplier_id: uuid.UUID | None = None,
) -> str:
    """Add a token and return the raw value to put in the link. The caller commits."""
    token = secrets.token_urlsafe(32)
    db.add(
        EmailToken(
            token_hash=_digest(token),
            purpose=purpose,
            email=email,
            user_id=user_id,
            tenant_id=tenant_id,
            roles=roles,
            supplier_id=supplier_id,
            expires_at=datetime.now(timezone.utc) + ttl,
        )
    )
    return token


def peek(db: Session, token: str, purpose: str) -> EmailToken | None:
    """The token's row if it is valid and unused, without using it up."""
    return db.scalar(
        select(EmailToken).where(
            EmailToken.token_hash == _digest(token),
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > datetime.now(timezone.utc),
        )
    )


def consume(db: Session, token: str, purpose: str) -> EmailToken | None:
    """Use the token up. Two requests with the same token cannot both succeed."""
    row = db.scalar(
        select(EmailToken)
        .where(
            EmailToken.token_hash == _digest(token),
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > datetime.now(timezone.utc),
        )
        .with_for_update()
    )
    if row is None:
        return None
    row.used_at = datetime.now(timezone.utc)
    return row


def recent(db: Session, purpose: str, email: str, since: timedelta, tenant_id: uuid.UUID | None = None) -> int:
    """How many links of this kind were issued to this address lately, used or not.

    Given a tenant, only that organization's links count, so one organization cannot
    use up another's allowance (or learn that the other has been writing to someone)."""
    query = select(func.count()).select_from(EmailToken).where(
        EmailToken.purpose == purpose,
        EmailToken.email == email,
        EmailToken.created_at > datetime.now(timezone.utc) - since,
    )
    if tenant_id is not None:
        query = query.where(EmailToken.tenant_id == tenant_id)
    return db.scalar(query)
