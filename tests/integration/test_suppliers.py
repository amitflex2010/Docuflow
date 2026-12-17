import pytest

GSTIN = "27ABCDE1234F1Z5"


@pytest.fixture
def org(register, login):
    owner = register("a@x.com", "Asha Traders")
    login("a@x.com")
    return owner


def new_supplier(client, **extra):
    body = {"name": "Shree Steel", **extra}
    response = client.post("/api/v1/suppliers", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def set_status(client, supplier, status, reason=None):
    return client.post(f"/api/v1/suppliers/{supplier['id']}/status", json={"status": status, "reason": reason})


def test_new_supplier_starts_pending_and_is_listed(client, org):
    supplier = new_supplier(client, gstin=GSTIN, payment_terms="30 days")
    assert supplier["status"] == "pending" and supplier["contacts"] == [] and supplier["category_ids"] == []
    assert client.get("/api/v1/suppliers").json()[0]["id"] == supplier["id"]
    assert client.get(f"/api/v1/suppliers/{supplier['id']}").json()["payment_terms"] == "30 days"


@pytest.mark.parametrize("bad", [{"gstin": "BAD"}, {"gstin": "27abcde1234f1z5"}, {"pan": "123"}, {"name": ""}])
def test_invalid_values_are_refused(client, org, bad):
    assert client.post("/api/v1/suppliers", json={"name": "Shree Steel", **bad}).status_code == 422


def test_same_gstin_or_code_twice_is_refused(client, org):
    new_supplier(client, gstin=GSTIN, code="S1")
    assert client.post("/api/v1/suppliers", json={"name": "Other", "gstin": GSTIN}).status_code == 409
    assert client.post("/api/v1/suppliers", json={"name": "Other", "code": "S1"}).status_code == 409
    # Two suppliers with no GSTIN are fine.
    assert client.post("/api/v1/suppliers", json={"name": "A"}).status_code == 201
    assert client.post("/api/v1/suppliers", json={"name": "B"}).status_code == 201


def test_update_changes_details_but_not_status(client, org):
    supplier = new_supplier(client)
    changed = client.put(f"/api/v1/suppliers/{supplier['id']}", json={"name": "Shree Steel Ltd", "status": "blocked"})
    assert changed.status_code == 200
    assert changed.json()["name"] == "Shree Steel Ltd" and changed.json()["status"] == "pending"


ALLOWED = [
    ("pending", "active", None),
    ("active", "on_hold", "audit"),
    ("on_hold", "active", None),
    ("active", "blocked", "fraud check"),
    ("blocked", "active", None),
    ("active", "archived", "closed"),
]


def reach(client, supplier, target):
    paths = {
        "pending": [],
        "active": [("active", None)],
        "on_hold": [("active", None), ("on_hold", "r")],
        "blocked": [("active", None), ("blocked", "r")],
        "archived": [("archived", "r")],
    }
    for status, reason in paths[target]:
        assert set_status(client, supplier, status, reason).status_code == 200


@pytest.mark.parametrize("start,target,reason", ALLOWED)
def test_allowed_transitions(client, org, start, target, reason):
    supplier = new_supplier(client)
    reach(client, supplier, start)
    response = set_status(client, supplier, target, reason)
    assert response.status_code == 200 and response.json()["status"] == target
    assert response.json()["status_reason"] == reason


REFUSED = [("pending", "on_hold"), ("pending", "blocked"), ("on_hold", "pending"), ("active", "pending"), ("archived", "active"), ("active", "active")]


@pytest.mark.parametrize("start,target", REFUSED)
def test_refused_transitions(client, org, start, target):
    supplier = new_supplier(client)
    reach(client, supplier, start)
    assert set_status(client, supplier, target, "because").status_code == 409


@pytest.mark.parametrize("target", ["on_hold", "blocked", "archived"])
def test_a_reason_is_required_to_hold_block_or_archive(client, org, target):
    supplier = new_supplier(client)
    set_status(client, supplier, "active")
    assert set_status(client, supplier, target).status_code == 422
    assert set_status(client, supplier, target, "  ").status_code == 422


def test_archived_supplier_cannot_be_edited(client, org):
    supplier = new_supplier(client)
    set_status(client, supplier, "archived", "closed")
    assert client.put(f"/api/v1/suppliers/{supplier['id']}", json={"name": "New"}).status_code == 409


def test_contacts_with_one_primary(client, org):
    supplier = new_supplier(client)
    contacts = [
        {"name": "Ravi", "email": "ravi@steel.example.com", "phone": "98765", "is_primary": True},
        {"name": "Mina", "email": "mina@steel.example.com", "is_primary": False},
    ]
    saved = client.put(f"/api/v1/suppliers/{supplier['id']}/contacts", json={"contacts": contacts})
    assert saved.status_code == 200 and [c["name"] for c in saved.json()["contacts"]] == ["Ravi", "Mina"]
    two_primaries = [{**c, "is_primary": True} for c in contacts]
    assert client.put(f"/api/v1/suppliers/{supplier['id']}/contacts", json={"contacts": two_primaries}).status_code == 422
    assert client.get(f"/api/v1/suppliers/{supplier['id']}").json()["contacts"][0]["name"] == "Ravi"
    assert client.put(f"/api/v1/suppliers/{supplier['id']}/contacts", json={"contacts": []}).json()["contacts"] == []


def test_category_mapping(client, org):
    supplier = new_supplier(client)
    category = client.post("/api/v1/item-categories", json={"name": "Raw material"}).json()
    mapped = client.put(f"/api/v1/suppliers/{supplier['id']}/categories", json={"category_ids": [category["id"]]})
    assert mapped.status_code == 200 and mapped.json()["category_ids"] == [category["id"]]
    missing = "00000000-0000-0000-0000-000000000001"
    assert client.put(f"/api/v1/suppliers/{supplier['id']}/categories", json={"category_ids": [missing]}).status_code == 422


def test_another_organization_sees_and_changes_nothing(client, org, register, login):
    supplier = new_supplier(client, gstin=GSTIN)
    category = client.post("/api/v1/item-categories", json={"name": "Raw"}).json()
    register("b@x.com", "Bala Mills")
    login("b@x.com")
    assert client.get("/api/v1/suppliers").json() == []
    assert client.get(f"/api/v1/suppliers/{supplier['id']}").status_code == 404
    assert client.put(f"/api/v1/suppliers/{supplier['id']}", json={"name": "Hacked"}).status_code == 404
    assert set_status(client, supplier, "active").status_code == 404
    assert client.put(f"/api/v1/suppliers/{supplier['id']}/contacts", json={"contacts": []}).status_code == 404
    # The same GSTIN may exist in another organization.
    assert client.post("/api/v1/suppliers", json={"name": "Mine", "gstin": GSTIN}).status_code == 201
    # Another organization's category cannot be mapped.
    mine = client.get("/api/v1/suppliers").json()[0]
    assert client.put(f"/api/v1/suppliers/{mine['id']}/categories", json={"category_ids": [category["id"]]}).status_code == 422


@pytest.mark.parametrize("role,can_write", [("auditor", False), ("requester", False), ("purchase_executive", True)])
def test_permissions(client, org, register, add_member, login, role, can_write):
    supplier = new_supplier(client)
    b = register("b@x.com", "Bala Mills")
    add_member(org["tenant_id"], b["user_id"], role)
    login("b@x.com")
    client.put("/api/v1/session/tenant", json={"tenant_id": org["tenant_id"]})
    assert client.get("/api/v1/suppliers").status_code == 200
    assert client.post("/api/v1/suppliers", json={"name": "New"}).status_code == (201 if can_write else 403)
    assert set_status(client, supplier, "active").status_code == (200 if can_write else 403)


def test_changes_are_audited(client, org):
    supplier = new_supplier(client)
    set_status(client, supplier, "active")
    set_status(client, supplier, "on_hold", "audit")
    entries = [e for e in client.get("/api/v1/audit-logs").json() if e["action"].startswith("supplier.")]
    actions = [e["action"] for e in entries]
    assert actions.count("supplier.created") == 1 and actions.count("supplier.status_changed") == 2
    last = next(e for e in entries if e["detail"].get("to") == "on_hold")
    assert last["detail"]["from"] == "active" and last["detail"]["reason"] == "audit"
