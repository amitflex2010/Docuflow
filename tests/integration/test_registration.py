import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import verify_password
from app.main import app


@pytest.fixture
def client(migrated, clean_database):
    with TestClient(app) as c:
        yield c


def payload(**overrides):
    data = {
        "email": "a@x.com",
        "password": "correct horse battery",
        "full_name": "Asha",
        "organization_name": "Asha Traders",
    }
    return data | overrides


def test_register_creates_user_and_organization(client, owner_engine):
    response = client.post("/api/auth/register", json=payload())
    assert response.status_code == 201
    body = response.json()
    with owner_engine.connect() as c:
        # The owner role is also bound by forced RLS, so set the context.
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": body["tenant_id"]})
        role = c.scalar(text("select role from tenant_users where user_id = :u"), {"u": body["user_id"]})
        action = c.scalar(text("select action from audit_logs"))
        stored = c.scalar(text("select password_hash from users"))
    assert role == "owner"
    assert action == "organization.created"
    assert stored.startswith("$argon2")
    assert verify_password(stored, "correct horse battery")
    assert not verify_password(stored, "wrong horse battery")


def test_duplicate_email_ignores_case_and_spaces(client, owner_engine):
    assert client.post("/api/auth/register", json=payload()).status_code == 201
    again = client.post("/api/auth/register", json=payload(email=" A@X.com "))
    assert again.status_code == 409
    with owner_engine.connect() as c:
        assert c.scalar(text("select count(*) from users")) == 1
        assert c.scalar(text("select count(*) from tenants")) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "123456789"},
        {"password": "x" * 129},
        {"organization_name": "   "},
        {"full_name": " "},
        {"email": "not-an-email"},
    ],
)
def test_invalid_input_rejected(client, overrides):
    assert client.post("/api/auth/register", json=payload(**overrides)).status_code == 422
