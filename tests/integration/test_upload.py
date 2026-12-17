import uuid

import pytest
from sqlalchemy import select, text

import samples
from app.core.db import SessionLocal, set_context
from app.models.tables import AuditLog, Document, ProcessingJob


def upload(client, *files, **kwargs):
    return client.post("/api/v1/documents", files=[("files", f) for f in files], **kwargs)


def rows(tenant_id, model):
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=uuid.UUID(tenant_id))
        return list(db.scalars(select(model)))


@pytest.mark.parametrize(
    "name,data,content_type",
    [
        ("a.pdf", samples.pdf(), "application/pdf"),
        ("a.PNG", samples.image("PNG"), "image/png"),
        ("a.jpeg", samples.image("JPEG"), "image/jpeg"),
    ],
)
def test_accepted_file_is_stored_and_queued(client, signed_in, enqueued, name, data, content_type):
    # The declared content type is deliberately wrong: content decides.
    response = upload(client, (name, data, "text/plain"))
    assert response.status_code == 201, response.text
    assert response.json()["rejected"] == []
    tenant = signed_in["tenant_id"]
    [document] = rows(tenant, Document)
    [job] = rows(tenant, ProcessingJob)
    assert document.content_type == content_type
    assert document.status == job.status == "queued"
    assert document.storage_key.startswith(f"documents/{tenant}/")
    assert [(str(t), j) for t, j in enqueued] == [(tenant, job.id)]
    assert "document.uploaded" in [a.action for a in rows(tenant, AuditLog)]


@pytest.mark.parametrize(
    "name,data",
    [
        ("evil.pdf", b"<html><script>alert(1)</script></html>"),
        ("run.exe", b"MZ\x90\x00"),
        ("empty.pdf", b""),
        ("picture.pdf", samples.image("PNG")),
        ("big.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024 - 4)),
    ],
)
def test_bad_file_is_rejected_and_nothing_stored(client, signed_in, enqueued, name, data):
    response = upload(client, (name, data, "application/pdf"))
    assert response.status_code == 422
    assert response.json()["rejected"][0]["filename"] == name
    assert rows(signed_in["tenant_id"], Document) == [] and enqueued == []


def test_good_files_are_kept_when_one_is_bad(client, signed_in):
    response = upload(client, ("a.pdf", samples.pdf(), "application/pdf"), ("b.pdf", b"nope", "application/pdf"))
    assert response.status_code == 201
    assert [d["filename"] for d in response.json()["documents"]] == ["a.pdf"]
    assert [r["filename"] for r in response.json()["rejected"]] == ["b.pdf"]


def test_more_than_20_files_is_refused(client, signed_in):
    response = upload(client, *[(f"{n}.pdf", b"%PDF-1", "application/pdf") for n in range(21)])
    assert response.status_code == 422
    assert rows(signed_in["tenant_id"], Document) == []


def test_oversized_request_is_refused_by_declared_length(client, signed_in):
    response = client.post(
        "/api/v1/documents",
        content=b"x",
        headers={"Content-Length": str(300 * 1024 * 1024), "Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413


def test_oversized_streamed_body_is_cut_off(client, signed_in):
    def stream():
        yield b'--b\r\nContent-Disposition: form-data; name="files"; filename="a.pdf"\r\n\r\n%PDF-'
        for _ in range(205):
            yield b"0" * (1024 * 1024)
        yield b"\r\n--b--\r\n"

    response = client.post("/api/v1/documents", content=stream(), headers={"Content-Type": "multipart/form-data; boundary=b"})
    assert response.status_code == 413


def test_other_endpoints_refuse_large_bodies(client):
    response = client.post("/api/v1/auth/login", content=b"x" * (2 * 1024 * 1024))
    assert response.status_code == 413


def test_approver_cannot_upload(client, signed_in, owner_engine):
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": signed_in["tenant_id"]})
        c.execute(text("update tenant_users set roles = array['finance_approver']"))
    assert upload(client, ("a.pdf", samples.pdf(), "application/pdf")).status_code == 403


def test_signed_out_cannot_upload(client):
    assert upload(client, ("a.pdf", samples.pdf(), "application/pdf")).status_code == 401


def test_filename_is_cleaned(client, signed_in):
    response = upload(client, ("..\\folder/in\tvoice.pdf", samples.pdf(), "application/pdf"))
    [name] = [d["filename"] for d in response.json()["documents"]]
    assert name.endswith(".pdf") and not any(ch in name for ch in "\\/\t\r\n\x00")


def test_broker_failure_does_not_fail_the_upload(monkeypatch):
    from app.core import queue

    monkeypatch.undo()  # use the real enqueue

    def broken(*args, **kwargs):
        raise OSError("redis is down")

    monkeypatch.setattr(queue.celery_app, "send_task", broken)
    queue.enqueue(uuid.uuid4(), uuid.uuid4())  # must not raise


def test_the_same_file_twice_is_refused_the_second_time(client, signed_in, enqueued):
    data = samples.pdf()
    first = upload(client, ("a.pdf", data, "application/pdf"))
    assert first.status_code in (200, 201, 202) and len(enqueued) == 1
    again = upload(client, ("copy of a.pdf", data, "application/pdf"))
    body = again.json()
    assert [r["filename"] for r in body["rejected"]] == ["copy of a.pdf"]
    assert "already uploaded" in body["rejected"][0]["reason"]
    assert len(enqueued) == 1  # nothing new was queued


def test_the_same_file_twice_in_one_request_is_stored_once(client, signed_in, enqueued):
    data = samples.pdf()
    body = upload(client, ("a.pdf", data, "application/pdf"), ("b.pdf", data, "application/pdf")).json()
    assert len(body["rejected"]) == 1 and len(enqueued) == 1


def test_a_failed_document_may_be_uploaded_again(client, signed_in, enqueued, owner_engine):
    data = samples.pdf()
    tenant_id = upload(client, ("a.pdf", data, "application/pdf")) and signed_in["tenant_id"]
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        c.execute(text("update documents set status = 'failed'"))
    assert upload(client, ("a.pdf", data, "application/pdf")).json()["rejected"] == []


def test_another_organization_may_upload_the_same_file(client, register, login, enqueued):
    data = samples.pdf()
    register("a@x.com", "A Co")
    register("b@x.com", "B Co")
    login("a@x.com")
    upload(client, ("a.pdf", data, "application/pdf"))
    login("b@x.com")
    assert upload(client, ("a.pdf", data, "application/pdf")).json()["rejected"] == []


@pytest.mark.parametrize("path,body", [("/api/v1/units", {"code": "KG", "name": "Kilo\u0000gram"}), ("/api/v1/departments", {"name": "Sto\u0000res"})])
def test_a_nul_character_in_a_name_is_a_client_error_not_a_crash(client, signed_in, path, body):
    assert client.post(path, json=body).status_code == 422


def test_a_failed_database_write_leaves_no_stored_file(client, signed_in, storage_spy, failing_commit):
    failing_commit()
    with pytest.raises(RuntimeError):
        upload(client, ("a.pdf", samples.pdf(), "application/pdf"), ("b.png", samples.image("PNG"), "image/png"))
    assert len(storage_spy["put"]) == 2
    assert sorted(storage_spy["delete"]) == sorted(storage_spy["put"])
