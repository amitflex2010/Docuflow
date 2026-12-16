import uuid
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# hide_parameters keeps password hashes and invoice data out of error logs.
engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


def set_context(db: Session, *, user_id: uuid.UUID | None = None, tenant_id: uuid.UUID | None = None) -> None:
    """Tell row-level security who is asking. Lasts until the transaction ends."""
    for name, value in (("app.user_id", user_id), ("app.tenant_id", tenant_id)):
        if value is not None:
            db.execute(text("select set_config(:name, :value, true)"), {"name": name, "value": str(value)})
