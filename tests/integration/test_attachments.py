import io
import zipfile
from datetime import date, timedelta

import pytest
from sqlalchemy import text

import samples
from helpers import create

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def workbook(macro=False) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        kind = "macroEnabled.12" if macro else "sheet.main+xml"
        z.writestr("[Content_Types].xml", f'<Types><Override PartName="/xl/workbook.xml" ContentType="application/vnd.ms-excel.{kind}"/></Types>')
        z.writestr("xl/workbook.xml", "<workbook/>")
        if macro:
            z.writestr("xl/vbaProject.bin", b"\x00macro")
    return out.getvalue()


def attach(client, requisition, *files):
    return client.post(
        f"/api/v1/requisitions/{requisition['id']}/attachments",
        files=[("files", (name, data, "application/octet-stream")) for name, data in files],
    )


@pytest.fixture
def draft(client, team):
    team["as"]("req")
    return create(client, team)


def test_upload_list_and_open(client, draft):
    response = attach(client, draft, ("quote.pdf", samples.pdf()), ("sheet.xlsx", workbook()))
    assert response.status_code == 201 and len(response.json()["attachments"]) == 2
    listed = client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json()
    assert sorted(a["filename"] for a in listed) == ["quote.pdf", "sheet.xlsx"]
    link = client.get(f"/api/v1/requisitions/{draft['id']}/attachments/{listed[0]['id']}/file").json()["url"]
    assert link.startswith("http")


@pytest.mark.parametrize(
    "name,data",
    [
        ("macro.xlsm", workbook(macro=True)),
        ("renamed.xlsx", workbook(macro=True)),
        ("fake.xlsx", b"PK\x03\x04 not really a workbook"),
        ("notes.txt", b"hello"),
        ("empty.pdf", b""),
        ("wrongname.pdf", workbook()),
    ],
)
def test_unsafe_or_unknown_files_are_refused(client, draft, name, data):
    response = attach(client, draft, (name, data))
    assert response.status_code == 422 and response.json()["rejected"][0]["filename"] == name


def test_at_most_ten_attachments(client, draft):
    assert attach(client, draft, *[(f"f{i}.pdf", samples.pdf()) for i in range(10)]).status_code == 201
    assert attach(client, draft, ("extra.pdf", samples.pdf())).status_code == 422


def test_a_large_file_gets_through_the_size_limit(client, draft):
    big = b"%PDF-1.4\n" + b"0" * (4 * 1024 * 1024)
    assert attach(client, draft, ("big.pdf", big)).status_code == 201


def test_signed_out_clients_get_the_small_limit(client):
    huge = b"%PDF-" + b"0" * (3 * 1024 * 1024)
    for path in ["/api/v1/documents", "/api/v1/requisitions/00000000-0000-0000-0000-000000000000/attachments"]:
        client.cookies.clear()
        assert client.post(path, files=[("files", ("a.pdf", huge, "application/pdf"))]).status_code == 413


def test_documents_endpoint_still_refuses_spreadsheets(client, register, login):
    register("a@x.com", "Asha Traders")
    login("a@x.com")
    response = client.post("/api/v1/documents", files=[("files", ("sheet.xlsx", workbook(), XLSX))])
    assert response.status_code == 422 and response.json()["rejected"][0]["filename"] == "sheet.xlsx"


def test_only_people_who_can_see_it_open_the_file(client, team, draft):
    attach(client, draft, ("quote.pdf", samples.pdf()))
    attachment = client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json()[0]
    url = f"/api/v1/requisitions/{draft['id']}/attachments/{attachment['id']}/file"
    for who, expected in [("head", 200), ("buyer", 200), ("other", 404)]:
        team["as"](who)
        assert client.get(url).status_code == expected, who
        assert client.get(f"/api/v1/requisitions/{draft['id']}/attachments").status_code == expected, who


def test_another_organizations_attachment_id_is_not_found(client, team, draft, register, login):
    attach(client, draft, ("quote.pdf", samples.pdf()))
    attachment = client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json()[0]
    register("z@x.com", "Zed Co")
    login("z@x.com")
    assert client.get(f"/api/v1/requisitions/{draft['id']}/attachments/{attachment['id']}/file").status_code == 404


def test_only_the_requester_adds_or_removes_and_only_while_editable(client, team, draft):
    attach(client, draft, ("quote.pdf", samples.pdf()))
    attachment = client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json()[0]
    team["as"]("head")
    assert attach(client, draft, ("x.pdf", samples.pdf())).status_code == 403
    assert client.delete(f"/api/v1/requisitions/{draft['id']}/attachments/{attachment['id']}").status_code == 403
    team["as"]("req")
    client.post(f"/api/v1/requisitions/{draft['id']}/submit")
    assert attach(client, draft, ("late.pdf", samples.pdf())).status_code == 409
    assert client.delete(f"/api/v1/requisitions/{draft['id']}/attachments/{attachment['id']}").status_code == 409


def test_delete_while_editable_and_audit(client, team, draft):
    attach(client, draft, ("quote.pdf", samples.pdf()))
    attachment = client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json()[0]
    assert client.delete(f"/api/v1/requisitions/{draft['id']}/attachments/{attachment['id']}").status_code == 204
    assert client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json() == []
    team["as"]("owner")
    actions = [e["action"] for e in client.get("/api/v1/audit-logs").json() if e["action"].startswith("requisition.attachment")]
    assert sorted(actions) == ["requisition.attachment_added", "requisition.attachment_removed"]


def test_removing_an_attachment_deletes_the_stored_file(client, team, draft, owner_engine):
    from app.services.storage import get_storage

    attach(client, draft, ("secret.pdf", samples.pdf()))
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": team["tenant"]})
        key = c.scalar(text("select storage_key from requisition_attachments"))
    storage = get_storage()
    assert storage.get(team["tenant"], key)  # it is stored
    attachment = client.get(f"/api/v1/requisitions/{draft['id']}/attachments").json()[0]
    assert client.delete(f"/api/v1/requisitions/{draft['id']}/attachments/{attachment['id']}").status_code == 204
    with pytest.raises(Exception):
        storage.get(team["tenant"], key)


def test_a_failed_database_write_leaves_no_stored_attachment(client, draft, storage_spy, failing_commit):
    failing_commit()
    with pytest.raises(RuntimeError):
        attach(client, draft, ("quote.pdf", samples.pdf()))
    assert len(storage_spy["put"]) == 1 and storage_spy["delete"] == storage_spy["put"]
