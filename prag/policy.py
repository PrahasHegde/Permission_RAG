"""The access policy, in one place.

Two representations of the same rule live here and are tested against each other:
  * can_access()              -- the authoritative Python check (used as a post-filter)
  * build_retrieval_filter()  -- the same rule as a backend-neutral filter spec that the
                                 vector store compiles into a native payload filter (used as
                                 a pre-filter, so unauthorized chunks are never even scored)
"""
from __future__ import annotations

from typing import Any

from .models import ANY_ROLE, AccessControl, Classification, User


def can_access(user: User, acl: AccessControl) -> bool:
    if user.tenant_id != acl.tenant_id:
        return False
    if user.clearance < acl.classification:
        return False
    if ANY_ROLE in acl.allowed_roles:
        return True
    if user.roles & acl.allowed_roles:
        return True
    return user.user_id in acl.allowed_users


def explain_access(user: User, acl: AccessControl) -> str:
    """Why can_access() says yes or no, for admins. Checks run in the same order."""
    if user.tenant_id != acl.tenant_id:
        return "different tenant"
    if user.clearance < acl.classification:
        return f"{user.clearance.label} clearance is below {acl.classification.label}"
    if ANY_ROLE in acl.allowed_roles:
        return "open to every role"
    if shared := user.roles & acl.allowed_roles:
        return f"has role {', '.join(sorted(shared))}"
    if user.user_id in acl.allowed_users:
        return "granted by name"
    return f"has none of the allowed roles ({', '.join(sorted(acl.allowed_roles)) or 'none'})"


# --- payload encoding --------------------------------------------------------
# Stored on every chunk. Lists are stored as real arrays; the vector store matches
# "any of" against them natively. Identifiers are validated (models.check_ident).

def acl_to_payload(acl: AccessControl) -> dict[str, Any]:
    return {
        "tenant_id": acl.tenant_id,
        "classification": acl.classification.label,
        "class_level": int(acl.classification),
        "allowed_roles": sorted(acl.allowed_roles),
        "allowed_users": sorted(acl.allowed_users),
    }


def acl_from_payload(p: dict[str, Any]) -> AccessControl:
    return AccessControl(
        tenant_id=p["tenant_id"],
        classification=Classification.parse(p["classification"]),
        allowed_roles=frozenset(p["allowed_roles"]),
        allowed_users=frozenset(p["allowed_users"]),
    )


def build_retrieval_filter(user: User) -> dict[str, Any]:
    """Pre-filter spec. A chunk matches iff
         tenant_id == tenant
     AND class_level <= max_class_level
     AND (allowed_roles contains any of roles_any  OR  allowed_users contains user_id)
    roles_any includes "*" so documents open to every role match."""
    return {
        "tenant_id": user.tenant_id,
        "max_class_level": int(user.clearance),
        "roles_any": sorted(user.roles | {ANY_ROLE}),
        "user_id": user.user_id,
    }
