import io
import json
import logging

import pytest

from app.core.logging import JsonFormatter
from app.main import app
from app.services.storage import get_storage


@pytest.fixture
def log_output():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("docuflow")
    logger.addHandler(handler)
    yield stream
    logger.removeHandler(handler)


def test_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_ready_all_up(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"database": True, "redis": True, "storage": True}


def test_ready_reports_down_dependency(client):
    class Down:
        def healthy(self):
            return False

    app.dependency_overrides[get_storage] = Down
    try:
        response = client.get("/health/ready")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {"database": True, "redis": True, "storage": False}


def test_request_log_has_no_secrets(client, register, login, log_output):
    register()
    token = login()
    response = client.get("/api/v1/auth/me?secret=hunter2")
    text = log_output.getvalue()
    line = json.loads(text.strip().splitlines()[-1])
    assert line["method"] == "GET" and line["path"] == "/api/v1/auth/me" and line["status"] == 200
    assert line["request_id"] == response.headers["X-Request-ID"]
    assert line["duration_ms"] >= 0
    for secret in ("correct horse battery", token, "hunter2"):
        assert secret not in text


def test_refused_requests_are_logged(client, log_output):
    client.post("/api/v1/auth/logout", headers={"Origin": "http://evil.example"})
    assert json.loads(log_output.getvalue().strip().splitlines()[-1])["status"] == 403


def test_database_errors_do_not_print_parameters():
    from app.core.db import engine

    assert engine.hide_parameters is True
