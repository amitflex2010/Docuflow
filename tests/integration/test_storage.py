import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from app.services.storage import ForeignKeyError, get_storage

WHEN = datetime(2026, 3, 5, tzinfo=timezone.utc)
TENANT_A, TENANT_B = uuid.uuid4(), uuid.uuid4()


@pytest.fixture(scope="module")
def storage():
    s = get_storage()
    s.ensure_bucket()
    s.ensure_bucket()  # safe to repeat
    return s


def put(storage, tenant=TENANT_A, extension="pdf"):
    return storage.put(tenant, uuid.uuid4(), b"%PDF-1.7 test", "application/pdf", extension, WHEN)


def test_key_layout(storage):
    document = uuid.uuid4()
    key = storage.put(TENANT_A, document, b"x", "application/pdf", "pdf", WHEN)
    assert key == f"documents/{TENANT_A}/2026/03/{document}.pdf"


def test_signed_url_downloads_the_file(storage):
    url = storage.signed_url(TENANT_A, put(storage))
    response = httpx2.get(url)
    assert response.status_code == 200
    assert response.content == b"%PDF-1.7 test"


def test_unsigned_url_is_refused(storage):
    url = storage.signed_url(TENANT_A, put(storage))
    assert httpx2.get(url.split("?")[0]).status_code == 403


def test_signed_url_expires_in_300_seconds(storage):
    query = parse_qs(urlsplit(storage.signed_url(TENANT_A, put(storage))).query)
    assert query["X-Amz-Expires"] == ["300"]


def test_signing_another_tenants_key_raises(storage):
    other = put(storage, tenant=TENANT_B)
    for key in (other, f"documents/{TENANT_A}/../{TENANT_B}/2026/03/x.pdf", f"documents/{TENANT_A}/x.pdf"):
        with pytest.raises(ForeignKeyError):
            storage.signed_url(TENANT_A, key)


def test_extension_outside_allow_list_raises(storage):
    with pytest.raises(ValueError):
        put(storage, extension="html")


def test_healthy(storage):
    assert storage.healthy() is True
