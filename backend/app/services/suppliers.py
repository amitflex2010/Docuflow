"""The supplier master and its status lifecycle."""
import uuid

from sqlalchemy import delete, select

from app.api.deps import TenantContext
from app.models.tables import Supplier, SupplierCategory, SupplierContact
from app.services.masters import BadReference, Conflict, Missing, _audit, _jsonable, _save

# From each status, where a supplier may go next.
TRANSITIONS = {
    "pending": {"active", "archived"},
    "active": {"on_hold", "blocked", "archived"},
    "on_hold": {"active", "blocked", "archived"},
    "blocked": {"active", "archived"},
    "archived": set(),
}
NEEDS_REASON = {"on_hold", "blocked", "archived"}


class BadTransition(Exception):
    pass


class ReasonRequired(Exception):
    pass


class Archived(Exception):
    pass


class TwoPrimaries(Exception):
    pass


def _find(context: TenantContext, supplier_id: uuid.UUID, lock: bool = False) -> Supplier:
    query = select(Supplier).where(Supplier.tenant_id == context.tenant_id, Supplier.id == supplier_id)
    supplier = context.db.scalar(query.with_for_update() if lock else query)
    if supplier is None:
        raise Missing
    return supplier


def view(context: TenantContext, supplier: Supplier) -> dict:
    db, tenant = context.db, context.tenant_id
    contacts = db.scalars(
        select(SupplierContact)
        .where(SupplierContact.tenant_id == tenant, SupplierContact.supplier_id == supplier.id)
        .order_by(SupplierContact.is_primary.desc(), SupplierContact.name)
    )
    categories = db.scalars(
        select(SupplierCategory.category_id).where(
            SupplierCategory.tenant_id == tenant, SupplierCategory.supplier_id == supplier.id
        )
    )
    data = {c.name: getattr(supplier, c.name) for c in Supplier.__table__.columns}
    return {**data, "contacts": list(contacts), "category_ids": sorted(categories)}


def list_all(context: TenantContext) -> list[dict]:
    rows = context.db.scalars(
        select(Supplier).where(Supplier.tenant_id == context.tenant_id).order_by(Supplier.created_at)
    )
    return [view(context, s) for s in rows]


def get(context: TenantContext, supplier_id: uuid.UUID) -> dict:
    return view(context, _find(context, supplier_id))


def create(context: TenantContext, values: dict) -> dict:
    supplier = Supplier(tenant_id=context.tenant_id, status="pending", **values)
    context.db.add(supplier)
    _save(context)
    _audit(context, "supplier.created", {"id": str(supplier.id), **_jsonable(values)})
    context.db.commit()
    return view(context, supplier)


def update(context: TenantContext, supplier_id: uuid.UUID, values: dict) -> dict:
    supplier = _find(context, supplier_id)
    if supplier.status == "archived":
        raise Archived
    before = {key: getattr(supplier, key) for key in values}
    for key, value in values.items():
        setattr(supplier, key, value)
    _save(context)
    _audit(context, "supplier.updated", {"id": str(supplier_id), "before": _jsonable(before), "after": _jsonable(values)})
    context.db.commit()
    return view(context, supplier)


def change_status(context: TenantContext, supplier_id: uuid.UUID, status: str, reason: str | None) -> dict:
    supplier = _find(context, supplier_id, lock=True)
    if status not in TRANSITIONS[supplier.status]:
        raise BadTransition
    reason = (reason or "").strip() or None
    if status in NEEDS_REASON and reason is None:
        raise ReasonRequired
    previous = supplier.status
    supplier.status, supplier.status_reason = status, reason
    _audit(
        context,
        "supplier.status_changed",
        {"id": str(supplier_id), "from": previous, "to": status, "reason": reason},
    )
    context.db.commit()
    return view(context, supplier)


def set_contacts(context: TenantContext, supplier_id: uuid.UUID, contacts: list[dict]) -> dict:
    supplier = _find(context, supplier_id)
    if sum(1 for c in contacts if c["is_primary"]) > 1:
        raise TwoPrimaries
    context.db.execute(
        delete(SupplierContact).where(
            SupplierContact.tenant_id == context.tenant_id, SupplierContact.supplier_id == supplier_id
        )
    )
    for contact in contacts:
        context.db.add(SupplierContact(tenant_id=context.tenant_id, supplier_id=supplier_id, **contact))
    _save(context)
    _audit(context, "supplier.contacts_changed", {"id": str(supplier_id), "count": len(contacts)})
    context.db.commit()
    return view(context, supplier)


def set_categories(context: TenantContext, supplier_id: uuid.UUID, category_ids: list[uuid.UUID]) -> dict:
    supplier = _find(context, supplier_id)
    context.db.execute(
        delete(SupplierCategory).where(
            SupplierCategory.tenant_id == context.tenant_id, SupplierCategory.supplier_id == supplier_id
        )
    )
    for category_id in dict.fromkeys(category_ids):
        context.db.add(SupplierCategory(tenant_id=context.tenant_id, supplier_id=supplier_id, category_id=category_id))
    _save(context)
    _audit(context, "supplier.categories_changed", {"id": str(supplier_id), "categories": [str(c) for c in dict.fromkeys(category_ids)]})
    context.db.commit()
    return view(context, supplier)
