from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError

from app.api.deps import TenantContext, require
from app.schemas.awards import AwardPolicy
from app.schemas.comparison import CriteriaIn, Criterion
from app.schemas.purchase_orders import OrderPolicy
from app.schemas.settings import MatchPolicyIn, MatchPolicyOut, SettingsIn, SettingsOut
from app.services import awards, evaluations, match_policy, purchase_orders, rfqs, settings as org_settings

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


def saved(work):
    """Versioned settings: two people saving at the same moment collide on the number, and the second is told."""
    try:
        return work()
    except IntegrityError:
        raise HTTPException(409, "Someone else saved these settings. Reload and try again.")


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
    return saved(lambda: evaluations.replace_criteria(context, [c.model_dump() for c in body.criteria]))


@router.get("/award-policy", response_model=AwardPolicy)
def read_award_policy(context: TenantContext = Depends(require("settings.manage"))):
    return awards.read_policy(context)


@router.put("/award-policy", response_model=AwardPolicy)
def replace_award_policy(body: AwardPolicy, context: TenantContext = Depends(require("settings.manage"))):
    return saved(lambda: awards.replace_policy(context, body.model_dump()))


@router.get("/order-policy", response_model=OrderPolicy)
def read_order_policy(context: TenantContext = Depends(require("settings.manage"))):
    return purchase_orders.read_policy(context)


@router.put("/order-policy", response_model=OrderPolicy)
def replace_order_policy(body: OrderPolicy, context: TenantContext = Depends(require("settings.manage"))):
    return saved(lambda: purchase_orders.replace_policy(context, body.model_dump()))


@router.get("/match-policy", response_model=MatchPolicyOut)
def read_match_policy(context: TenantContext = Depends(require("members.read"))):
    return match_policy.read(context)


@router.put("/match-policy", response_model=MatchPolicyOut)
def replace_match_policy(body: MatchPolicyIn, context: TenantContext = Depends(require("settings.manage"))):
    try:
        return match_policy.update(context, body.model_dump())
    except rfqs.Invalid as error:
        raise HTTPException(422, error.message)
