from fastapi import Cookie, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.tables import AuthSession
from app.services import sessions

SESSION_COOKIE = "docuflow_session"


def current_session(
    token: str | None = Cookie(None, alias=SESSION_COOKIE), db: Session = Depends(get_db)
) -> AuthSession:
    session = sessions.find_session(db, token) if token else None
    if session is None:
        raise HTTPException(401, "Sign in to continue.")
    return session
