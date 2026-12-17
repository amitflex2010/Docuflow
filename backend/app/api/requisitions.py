import uuid

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import TenantContext, require
from app.schemas import requisitions as s
from app.services import masters, requisitions

router = APIRouter(prefix="/api/v1/requisitions", tags=["requisitions"])
can_create = require("requisitions.create")
can_see = require("masters.read")  # everyone who can sign in to the organization may ask; scoping decides what they get


def guarded(call):
    try:
        return call()
    except masters.Missing:
        raise HTTPException(404, "Requisition not found.")
    except masters.BadReference:
        raise HTTPException(422, "It refers to something that is not in this organization.")
    except requisitions.Invalid as error:
        raise HTTPException(422, error.message)
    except requisitions.Forbidden:
        raise HTTPException(403, "Only the person who raised it can do that.")
    except requisitions.WrongState:
        raise HTTPException(409, "It cannot be changed in its current state.")
    except requisitions.Stale:
        raise HTTPException(409, "Someone changed it since you opened it. Reload and try again.")


@router.get("", response_model=list[s.RequisitionOut])
def list_requisitions(context: TenantContext = Depends(can_see)):
    return requisitions.list_visible(context)


@router.post("", status_code=201, response_model=s.RequisitionOut)
def create(body: s.RequisitionIn, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.create(context, body.model_dump()))


@router.get("/{requisition_id}", response_model=s.RequisitionOut)
def read(requisition_id: uuid.UUID, context: TenantContext = Depends(can_see)):
    return guarded(lambda: requisitions.get(context, requisition_id))


@router.put("/{requisition_id}", response_model=s.RequisitionOut)
def update(requisition_id: uuid.UUID, body: s.RequisitionUpdate, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.update(context, requisition_id, body.model_dump()))


@router.post("/{requisition_id}/submit", response_model=s.RequisitionOut)
def submit(requisition_id: uuid.UUID, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.submit(context, requisition_id))


@router.post("/{requisition_id}/cancel", response_model=s.RequisitionOut)
def cancel(requisition_id: uuid.UUID, context: TenantContext = Depends(can_create)):
    return guarded(lambda: requisitions.cancel(context, requisition_id))
