"""Server-side sessions. The cookie holds a random token; only its hash is stored."""
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tables import AuthSession


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user_id: uuid.UUID, tenant_id: uuid.UUID | None) -> str:
    """Add a session and return the raw token. The caller commits."""
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.session_hours)
    db.add(AuthSession(token_hash=_digest(token), user_id=user_id, active_tenant_id=tenant_id, expires_at=expires))
    return token


def find_session(db: Session, token: str) -> AuthSession | None:
    return db.scalar(
        select(AuthSession).where(AuthSession.token_hash == _digest(token), AuthSession.expires_at > func.now())
    )


def end_session(db: Session, token: str) -> None:
    db.execute(delete(AuthSession).where(AuthSession.token_hash == _digest(token)))


def end_all_sessions(db: Session, user_id: uuid.UUID) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
