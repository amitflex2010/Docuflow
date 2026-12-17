import uuid
from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# hide_parameters keeps password hashes and invoice data out of error logs.
engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

_SETTINGS = {"tenant_id": "app.tenant_id", "user_id": "app.user_id"}


def _apply(connection, values: dict) -> None:
    for key, name in _SETTINGS.items():
        if key in values:
            connection.execute(text("select set_config(:name, :value, true)"), {"name": name, "value": values[key]})


@event.listens_for(Session, "after_begin")
def _reapply_context(session, transaction, connection) -> None:
    """A commit ends the transaction and with it the setting: start each new one scoped the same way."""
    _apply(connection, session.info.get("rls", {}))


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


def set_context(db: Session, *, user_id: uuid.UUID | None = None, tenant_id: uuid.UUID | None = None) -> None:
    """Tell row-level security who is asking, for this transaction and the ones after it in this session."""
    values = {}
    if user_id is not None:
        values["user_id"] = str(user_id)
    if tenant_id is not None:
        values["tenant_id"] = str(tenant_id)
    db.info.setdefault("rls", {}).update(values)
    _apply(db.connection(), values)
