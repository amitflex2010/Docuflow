"""The organization's matching policy. Every saved change gets a new version number, which each match records."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import TenantContext
from app.models.tables import AuditLog, ItemCategory, MatchPolicy
from app.services import rfqs

DEFAULT = {"mode": "receipt", "quantity_pct": Decimal(0), "price_pct": Decimal(0), "amount": Decimal(1), "categories": []}


def read(context: TenantContext) -> dict:
    row = context.db.scalar(select(MatchPolicy).where(MatchPolicy.tenant_id == context.tenant_id))
    if row is None:
        return {"version": 0, **DEFAULT}
    return {name: getattr(row, name) for name in ("version", *DEFAULT)}


def _plain(values: dict) -> dict:
    """Ready for a JSON column."""
    return {k: [_plain(x) for x in v] if isinstance(v, list) else v if isinstance(v, (str, int)) else str(v) for k, v in values.items()}


def update(context: TenantContext, values: dict) -> dict:
    wanted = [entry["category_id"] for entry in values["categories"]]
    ours = set(context.db.scalars(
        select(ItemCategory.id).where(ItemCategory.tenant_id == context.tenant_id, ItemCategory.id.in_(wanted))
    ))
    if len(wanted) != len(set(wanted)) or set(wanted) - ours:
        raise rfqs.Invalid("List each of your own item categories at most once.")
    before = read(context)
    stored = values | {"categories": [_plain(entry) for entry in values["categories"]]}
    context.db.execute(
        insert(MatchPolicy).values(tenant_id=context.tenant_id, version=1, **stored)
        .on_conflict_do_update(index_elements=["tenant_id"], set_={**stored, "version": MatchPolicy.version + 1})
    )
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="settings.match_policy_changed",
                            detail={"before": _plain(before), "after": _plain(values)}))
    context.db.commit()
    return read(context)
