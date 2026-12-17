from fastapi import APIRouter, Depends

from app.api.deps import TenantContext, require
from app.schemas.settings import SettingsIn, SettingsOut
from app.services import settings as org_settings

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def read(context: TenantContext = Depends(require("members.read"))):
    return org_settings.read(context)


@router.put("", response_model=SettingsOut)
def update(body: SettingsIn, context: TenantContext = Depends(require("settings.manage"))):
    return org_settings.update(context, body.model_dump())
