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
    }
)

_DOCUMENTS = {"documents.read", "documents.upload", "documents.retry"}

# Later sprints add permissions to these roles as their features arrive.
SYSTEM_ROLES: dict[str, set[str]] = {
    "owner": set(PERMISSIONS),
    "admin": set(PERMISSIONS),
    "requester": {"members.read"},
    "department_head": {"members.read"},
    "purchase_executive": {"members.read"},
    "purchase_manager": {"members.read"},
    "warehouse_executive": {"members.read"},
    "qc_executive": {"members.read"},
    "accounts_executive": {"members.read"} | _DOCUMENTS,
    "accounts_manager": {"members.read"} | _DOCUMENTS,
    "finance_approver": {"members.read", "documents.read"},
    "authorized_payer": {"members.read"},
    "auditor": {"members.read", "documents.read", "audit.read"},
}


def permissions_for(roles: Iterable[str]) -> frozenset[str]:
    """Union of what the roles allow. Unknown roles allow nothing."""
    return frozenset().union(*(SYSTEM_ROLES.get(role, set()) for role in roles))
