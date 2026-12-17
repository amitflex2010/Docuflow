from sqlalchemy import text

from app.core.config import settings


def test_login_then_me(client, register, login):
    ids = register()
    login()
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["email"] == "a@x.com"
    assert me["active_tenant_id"] == ids["tenant_id"]
    assert me["organizations"] == [{"id": ids["tenant_id"], "name": "Asha Traders", "roles": ["owner"]}]


def test_registration_signs_the_user_in(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "a@x.com", "password": "correct horse battery", "full_name": "A", "organization_name": "O"},
    )
    assert client.get("/api/v1/auth/me").status_code == 200


def test_cookie_flags_and_token_stored_hashed(client, register, owner_engine):
    register()
    response = client.post("/api/v1/auth/login", json={"email": "a@x.com", "password": "correct horse battery"})
    header = response.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header
    token = client.cookies["docuflow_session"]
    with owner_engine.connect() as c:
        hashes = set(c.scalars(text("select token_hash from sessions")))
    assert token not in hashes


def test_login_accepts_email_in_any_case(client, register, login):
    register()
    login(email="  A@X.COM ")


def test_wrong_password_and_unknown_email_look_identical(client, register):
    register()
    wrong = client.post("/api/v1/auth/login", json={"email": "a@x.com", "password": "wrong horse battery"})
    unknown = client.post("/api/v1/auth/login", json={"email": "z@x.com", "password": "wrong horse battery"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_me_without_cookie_is_401(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_invalidates_the_cookie(client, register, login):
    register()
    token = login()
    assert client.post("/api/v1/auth/logout").status_code == 204
    client.cookies.set("docuflow_session", token)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_expired_session_is_401(client, register, login, owner_engine):
    register()
    login()
    with owner_engine.begin() as c:
        c.execute(text("update sessions set expires_at = now() - interval '1 second'"))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_foreign_origin_is_403(client, register):
    register()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "a@x.com", "password": "correct horse battery"},
        headers={"Origin": "http://evil.example"},
    )
    assert response.status_code == 403
    assert "set-cookie" not in response.headers


def test_allowed_origin_passes(client, register):
    register()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "a@x.com", "password": "correct horse battery"},
        headers={"Origin": settings.allowed_origins[0]},
    )
    assert response.status_code == 204
