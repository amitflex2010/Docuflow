"""Quality inspection of posted receipts: what was accepted, rejected or held."""
import pytest
from sqlalchemy.exc import DBAPIError

from helpers import tenant_sql
from test_awards import set_roles
from test_receipts import PDF, draft, post, received, warehouse


def ready(world, quantity=60):
    """A posted receipt entered by the warehouse ("other"), and "head" as quality."""
    view, line, _ = warehouse(world)
    receipt = received(world, view, quantity)
    set_roles(world, "head", "qc_executive")
    return view, line, receipt


def inspect(world, receipt, inspected, accepted, rejected=0, pending=0, reason=None, who="head", line=None):
    world.team["as"](who)
    row = {"rfq_line_no": line or receipt["lines"][0]["rfq_line_no"], "inspected": str(inspected), "accepted": str(accepted),
           "rejected": str(rejected), "pending": str(pending), "rejection_reason": reason}
    return world.client.post("/api/v1/inspections", json={"receipt_id": receipt["id"], "notes": "internal remark", "lines": [row]})


def state(world, receipt, who="head"):
    world.team["as"](who)
    found = world.client.get(f"/api/v1/receipts/{receipt['id']}").json()
    line = found["lines"][0]
    return found["inspection_status"], float(line["accepted"]), float(line["rejected"]), float(line["undecided"])


def test_quality_accepts_and_rejects_part_of_a_receipt(world):
    _, _, receipt = ready(world)
    assert state(world, receipt) == ("awaiting", 0, 0, 60)
    done = inspect(world, receipt, 50, 45, 5, reason="Rust on five")
    assert done.status_code == 201, done.text
    assert state(world, receipt) == ("partial", 45, 5, 10)
    assert inspect(world, receipt, 10, 10).status_code == 201
    assert state(world, receipt) == ("complete", 55, 5, 0)
    assert len(world.client.get(f"/api/v1/inspections?receipt_id={receipt['id']}").json()) == 2


@pytest.mark.parametrize("numbers", [(10, 5, 4, 0), (10, 11, 0, 0), (0, 0, 0, 0)])
def test_quantities_must_reconcile(world, numbers):
    _, _, receipt = ready(world)
    assert inspect(world, receipt, *numbers, reason="x").status_code == 422


def test_rejected_needs_a_reason(world):
    _, _, receipt = ready(world)
    assert inspect(world, receipt, 10, 9, 1, reason="  ").status_code == 422
    assert inspect(world, receipt, 10, 10, line=99).status_code == 422


def test_a_held_quantity_is_decided_later(world):
    _, _, receipt = ready(world)
    assert inspect(world, receipt, 60, 50, 0, 10).status_code == 201
    assert state(world, receipt) == ("partial", 50, 0, 10)
    assert inspect(world, receipt, 10, 8, 2, reason="Bent").status_code == 201
    assert state(world, receipt) == ("complete", 58, 2, 0)


def test_cannot_inspect_more_than_is_undecided(world):
    _, _, receipt = ready(world)
    assert inspect(world, receipt, 61, 61).status_code == 422
    inspect(world, receipt, 40, 40)
    assert inspect(world, receipt, 21, 21).status_code == 422


def test_whoever_entered_or_posted_the_receipt_cannot_inspect_it(world):
    view, _, _ = warehouse(world)
    made = draft(world, view, 10, who="other").json()
    assert post(world, made, who="owner").status_code == 200
    set_roles(world, "other", "warehouse_executive", "qc_executive")
    assert inspect(world, made, 10, 10, who="other").status_code == 403
    assert inspect(world, made, 10, 10, who="owner").status_code == 403


def test_whoever_changed_a_draft_counts_as_having_entered_it(world):
    view, line, _ = warehouse(world)
    made = draft(world, view, 10).json()
    over = float(line["quantity"]) + 5
    world.team["as"]("owner")
    changed = {"received_on": "2026-01-05", "challan_number": "DC-1", "notes": None,
               "lines": [{"rfq_line_no": line["rfq_line_no"], "quantity": str(over)}]}
    assert world.client.put(f"/api/v1/receipts/{made['id']}", json=changed).status_code == 200
    assert post(world, made, who="owner", reason="Mine now.").status_code == 403  # raised it, so cannot also approve it
    assert post(world, made, who="buyer", reason="Keep it.").status_code == 200
    assert inspect(world, made, 10, 10, who="owner").status_code == 403


def test_only_posted_receipts_are_inspected(world):
    view, _, _ = warehouse(world)
    set_roles(world, "head", "qc_executive")
    made = draft(world, view, 10).json()
    assert inspect(world, made, 10, 10).status_code == 409


def test_a_posted_inspection_cannot_be_changed(world):
    _, _, receipt = ready(world)
    inspect(world, receipt, 10, 10)
    for sql in ("update qc_inspections set notes = 'x'", "update qc_lines set accepted = 0", "delete from qc_lines",
                "delete from qc_inspections"):
        with pytest.raises(DBAPIError, match="permission denied"):
            tenant_sql(world.tenant, sql)


def test_inspection_moves_the_orders_accepted_and_rejected(world):
    view, _, receipt = ready(world)
    inspect(world, receipt, 20, 15, 5, reason="Cracked")
    world.team["as"]("buyer")
    [line] = world.client.get(f"/api/v1/purchase-orders/{view['id']}").json()["balances"]
    assert [float(line[k]) for k in ("received", "accepted", "rejected", "undecided")] == [60, 15, 5, 40]


def test_rejection_evidence_is_added_and_never_removed(world):
    _, _, receipt = ready(world)
    made = inspect(world, receipt, 10, 9, 1, reason="Dented").json()
    path = f"/api/v1/inspections/{made['id']}/attachments"
    done = world.client.post(path, files=[("files", ("dent.pdf", PDF, "application/pdf"))])
    assert done.status_code == 201, done.text
    [found] = world.client.get(path).json()
    assert world.client.get(f"{path}/{found['id']}/file").status_code == 200
    world.team["as"]("owner")
    assert world.client.delete(f"/api/v1/receipts/{receipt['id']}/attachments/{found['id']}").status_code == 409
    with pytest.raises(DBAPIError, match="receipt_immutable"):
        tenant_sql(world.tenant, "delete from receipt_attachments")


def test_the_supplier_sees_quantities_but_no_notes(world):
    view, _, receipt = ready(world)
    inspect(world, receipt, 20, 15, 5, reason="Secret reason")
    answer = world.a.get(f"/api/v1/portal/orders/{view['id']}")
    [line] = answer.json()["receipts"]
    assert (float(line["received"]), float(line["rejected"])) == (60, 5)
    assert "Secret reason" not in answer.text and "internal remark" not in answer.text


def test_inspections_stay_inside_their_organization(world, register, login):
    _, _, receipt = ready(world)
    made = inspect(world, receipt, 10, 10).json()
    register("other@elsewhere.com", organization="Elsewhere")
    login("other@elsewhere.com")
    assert world.client.get(f"/api/v1/inspections?receipt_id={receipt['id']}").status_code == 404
    assert world.client.get(f"/api/v1/inspections/{made['id']}/attachments").status_code == 404
