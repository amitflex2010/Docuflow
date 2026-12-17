import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.services import email


def link_token(body):
    return re.search(r"/reset-password\?token=([\w-]+)", body).group(1)


@pytest.fixture
def account(register):
    return register("a@x.com", "Asha Traders")


def request_reset(client, address="a@x.com"):
    return client.post("/api/v1/auth/password-reset", json={"email": address})


def confirm(client, token, password="a brand new password"):
    return client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "password": password})


def test_known_email_gets_one_message_with_a_working_link(client, account, mailbox):
    assert request_reset(client).status_code == 202
    [(to, subject, body)] = mailbox
    assert to == "a@x.com" and "password" in subject.lower()
    assert confirm(client, link_token(body)).status_code == 204


def test_unknown_email_gets_nothing_and_the_same_answer(client, account, mailbox):
    known = request_reset(client)
    mailbox.clear()
    unknown = request_reset(client, "nobody@x.com")
    assert mailbox == []
    assert (unknown.status_code, unknown.json()) == (known.status_code, known.json())


def test_new_password_works_and_old_stops(client, account, mailbox, login):
    request_reset(client)
    confirm(client, link_token(mailbox[0][2]))
    assert client.post("/api/v1/auth/login", json={"email": "a@x.com", "password": "correct horse battery"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "a@x.com", "password": "a brand new password"}).status_code == 204


def test_every_session_of_that_user_ends(client, account, mailbox, login):
    login("a@x.com")
    assert client.get("/api/v1/auth/me").status_code == 200
    request_reset(client)
    confirm(client, link_token(mailbox[0][2]))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_a_link_works_only_once(client, account, mailbox):
    request_reset(client)
    token = link_token(mailbox[0][2])
    assert confirm(client, token).status_code == 204
    assert confirm(client, token, "yet another password").status_code == 400


def test_expired_link_is_refused(client, account, mailbox, owner_engine):
    request_reset(client)
    token = link_token(mailbox[0][2])
    with owner_engine.begin() as c:
        c.execute(text("update email_tokens set expires_at = :t"), {"t": datetime.now(timezone.utc) - timedelta(minutes=1)})
    assert confirm(client, token).status_code == 400


def test_made_up_token_is_refused(client, account):
    assert confirm(client, "not-a-real-token").status_code == 400


def test_only_a_hash_of_the_token_is_stored(client, account, mailbox, owner_engine):
    request_reset(client)
    token = link_token(mailbox[0][2])
    with owner_engine.begin() as c:
        stored = c.scalar(text("select token_hash from email_tokens"))
    assert stored != token and token not in stored


def test_weak_password_is_rejected_and_link_survives(client, account, mailbox):
    request_reset(client)
    token = link_token(mailbox[0][2])
    assert confirm(client, token, "short").status_code == 422
    assert confirm(client, token).status_code == 204


def test_a_failing_mail_server_does_not_change_the_answer(client, account, monkeypatch):
    def boom(*_):
        raise OSError("mail server down")

    monkeypatch.setattr(email, "deliver", boom)
    assert request_reset(client).status_code == 202
