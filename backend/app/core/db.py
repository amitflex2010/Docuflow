import uuid
from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# hide_parameters keeps password hashes and invoice data out of error logs.
engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

_SETTINGS = {"tenant_id": "app.tenant_id", "user_id": "app.user_id", "supplier_id": "app.supplier_id"}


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


def set_context(
    db: Session,
    *,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    supplier_id: uuid.UUID | None = None,
) -> None:
    """Tell row-level security who is asking, for this transaction and the ones after it in this session."""
    values = {}
    if user_id is not None:
        values["user_id"] = str(user_id)
    if tenant_id is not None:
        values["tenant_id"] = str(tenant_id)
    if supplier_id is not None:
        values["supplier_id"] = str(supplier_id)
    db.info.setdefault("rls", {}).update(values)
    _apply(db.connection(), values)


_supplier_sessions: sessionmaker | None = None


def get_supplier_db() -> Iterator[Session]:
    """A session connected as the supplier role: it can reach nothing but RFQ data addressed to the supplier."""
    global _supplier_sessions
    if _supplier_sessions is None:
        if not settings.supplier_database_url:
            raise RuntimeError("SUPPLIER_DATABASE_URL is not set")
        _supplier_sessions = sessionmaker(
            create_engine(settings.supplier_database_url, pool_pre_ping=True, hide_parameters=True),
            expire_on_commit=False,
        )
    with _supplier_sessions() as db:
        yield db


def set_supplier_context(db: Session, tenant_id: uuid.UUID, supplier_id: uuid.UUID) -> None:
    """Scope this session to one supplier of one organization: the database does the rest."""
    set_context(db, tenant_id=tenant_id, supplier_id=supplier_id)
