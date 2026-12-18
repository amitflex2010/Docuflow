"""What each role may do. Roles are fixed here; a person can hold several."""
from collections.abc import Iterable

PERMISSIONS = frozenset(
    {
        "members.read",
        "members.manage",
        "audit.read",
        "settings.manage",
        "documents.read",
        "documents.upload",
        "documents.retry",
        "invoices.review",
        "masters.read",
        "masters.manage",
        "suppliers.read",
        "suppliers.manage",
        "requisitions.create",
        "requisitions.read_all",
        "requisitions.approve",
        "approvals.read",
        "rfqs.read",
        "rfqs.manage",
        "awards.recommend",
        "awards.approve",
        "awards.approve_high",
        "purchase_orders.read",
        "purchase_orders.manage",
        "purchase_orders.approve",
        "receipts.read",
        "receipts.record",
        "receipts.override",
        "inspections.record",
        "exceptions.read",
        "exceptions.act",
        "exceptions.accept",
    }
)

_DOCUMENTS = {"documents.read", "documents.upload", "documents.retry", "invoices.review"}
_READ_MASTERS = {"masters.read", "suppliers.read"}
_PURCHASING = {
    "masters.manage", "suppliers.manage", "requisitions.create", "requisitions.read_all", "rfqs.read", "rfqs.manage",
    "purchase_orders.read", "purchase_orders.manage", "receipts.read",
} | _READ_MASTERS
_REQUESTER = {"requisitions.create"} | _READ_MASTERS
_EXCEPTIONS = {"exceptions.read", "exceptions.act"}

# Later sprints add permissions to these roles as their features arrive.
SYSTEM_ROLES: dict[str, set[str]] = {
    "owner": set(PERMISSIONS),
    "admin": set(PERMISSIONS),
    "requester": {"members.read"} | _REQUESTER,
    "department_head": {"members.read", "requisitions.approve", "approvals.read"} | _REQUESTER,
    "purchase_executive": {"members.read"} | _PURCHASING | _EXCEPTIONS,
    "purchase_manager": {"members.read", "requisitions.approve", "approvals.read", "awards.recommend", "awards.approve", "purchase_orders.approve", "receipts.override", "exceptions.accept"} | _PURCHASING | _EXCEPTIONS,
    "warehouse_executive": {"members.read", "receipts.read", "receipts.record"} | _EXCEPTIONS | _READ_MASTERS,
    "qc_executive": {"members.read", "receipts.read", "inspections.record"} | _EXCEPTIONS | _READ_MASTERS,
    "accounts_executive": {"members.read", "purchase_orders.read", "receipts.read"} | _DOCUMENTS | _EXCEPTIONS | _READ_MASTERS,
    "accounts_manager": {"members.read", "purchase_orders.read", "receipts.read", "exceptions.accept"} | _DOCUMENTS | _EXCEPTIONS | _READ_MASTERS,
    "finance_approver": {"members.read", "documents.read", "rfqs.read", "approvals.read", "awards.approve", "awards.approve_high",
                         "purchase_orders.read", "purchase_orders.approve", "exceptions.read"} | _READ_MASTERS,
    "authorized_payer": {"members.read"} | _READ_MASTERS,
    "auditor": {"members.read", "documents.read", "audit.read", "requisitions.read_all", "rfqs.read",
                "purchase_orders.read", "receipts.read", "exceptions.read"} | _READ_MASTERS,
}


def roles_granting(*permissions: str) -> list[str]:
    """The roles that carry every one of the permissions, for queries such as roles && ARRAY[...]."""
    return sorted(role for role, granted in SYSTEM_ROLES.items() if all(p in granted for p in permissions))


def permissions_for(roles: Iterable[str]) -> frozenset[str]:
    """Union of what the roles allow. Unknown roles allow nothing."""
    return frozenset().union(*(SYSTEM_ROLES.get(role, set()) for role in roles))
