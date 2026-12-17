import uuid

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import TenantContext, require
from app.schemas import suppliers as s
from app.services import masters, suppliers

router = APIRouter(prefix="/api/v1/suppliers", tags=["suppliers"])
can_read = require("suppliers.read")
can_manage = require("suppliers.manage")

PROBLEMS = {
    masters.Conflict: (409, "That code or GSTIN is already used by another supplier."),
    masters.BadReference: (422, "It refers to something that is not in this organization."),
    masters.Missing: (404, "Supplier not found."),
    suppliers.BadTransition: (409, "A supplier cannot move from its current status to that one."),
    suppliers.ReasonRequired: (422, "Give a reason."),
    suppliers.Archived: (409, "An archived supplier can no longer be changed."),
    suppliers.TwoPrimaries: (422, "Only one contact can be the primary contact."),
}


def guarded(call):
    try:
        return call()
    except tuple(PROBLEMS) as error:
        status, message = PROBLEMS[type(error)]
        raise HTTPException(status, message)


@router.get("", response_model=list[s.SupplierOut])
def list_suppliers(context: TenantContext = Depends(can_read)):
    return suppliers.list_all(context)


@router.post("", status_code=201, response_model=s.SupplierOut)
def create(body: s.SupplierIn, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: suppliers.create(context, body.model_dump()))


@router.get("/{supplier_id}", response_model=s.SupplierOut)
def read(supplier_id: uuid.UUID, context: TenantContext = Depends(can_read)):
    return guarded(lambda: suppliers.get(context, supplier_id))


@router.put("/{supplier_id}", response_model=s.SupplierOut)
def update(supplier_id: uuid.UUID, body: s.SupplierIn, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: suppliers.update(context, supplier_id, body.model_dump()))


@router.post("/{supplier_id}/status", response_model=s.SupplierOut)
def change_status(supplier_id: uuid.UUID, body: s.StatusChange, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: suppliers.change_status(context, supplier_id, body.status, body.reason))


@router.put("/{supplier_id}/contacts", response_model=s.SupplierOut)
def set_contacts(supplier_id: uuid.UUID, body: s.Contacts, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: suppliers.set_contacts(context, supplier_id, [c.model_dump() for c in body.contacts]))


@router.put("/{supplier_id}/categories", response_model=s.SupplierOut)
def set_categories(supplier_id: uuid.UUID, body: s.Categories, context: TenantContext = Depends(can_manage)):
    return guarded(lambda: suppliers.set_categories(context, supplier_id, body.category_ids))
