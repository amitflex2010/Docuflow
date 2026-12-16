from sqlalchemy import create_engine, text

from app.core.config import settings


def test_app_role_cannot_bypass_rls():
    with create_engine(settings.database_url).connect() as c:
        row = c.execute(text("select current_user, rolsuper, rolbypassrls from pg_roles where rolname = current_user")).one()
    assert tuple(row) == ("docuflow_app", False, False)
