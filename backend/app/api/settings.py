from fastapi import APIRouter, Depends

from app.api.deps import TenantContext, require
from app.schemas.comparison import CriteriaIn, Criterion
from app.schemas.settings import SettingsIn, SettingsOut
from app.services import evaluations, settings as org_settings

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def read(context: TenantContext = Depends(require("members.read"))):
    return org_settings.read(context)


@router.put("", response_model=SettingsOut)
def update(body: SettingsIn, context: TenantContext = Depends(require("settings.manage"))):
    return org_settings.update(context, body.model_dump())


@router.get("/evaluation-criteria", response_model=list[Criterion])
def read_criteria(context: TenantContext = Depends(require("rfqs.read"))):
    return evaluations.criteria(context)


@router.put("/evaluation-criteria", response_model=list[Criterion])
def replace_criteria(body: CriteriaIn, context: TenantContext = Depends(require("settings.manage"))):
    return evaluations.replace_criteria(context, [c.model_dump() for c in body.criteria])
