"""Core domain types: users, access-control lists, documents, retrieved chunks."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import IntEnum

ANY_ROLE = "*"
_IDENT = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


def check_ident(value: str, kind: str) -> str:
    """Validate tenant/user/role/doc identifiers.

    Identifiers end up inside vector-store metadata keys and collection names,
    so they are restricted to a small, safe alphabet. Anything else is rejected
    rather than escaped: failing closed beats a clever encoding bug.
    """
    if not isinstance(value, str) or not _IDENT.match(value):
        raise ValueError(f"invalid {kind} identifier {value!r} (allowed: lowercase a-z, 0-9, '_', '-')")
    return value


class Classification(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3

    @classmethod
    def parse(cls, value: str | "Classification") -> "Classification":
        if isinstance(value, Classification):
            return value
        try:
            return cls[str(value).strip().upper()]
        except KeyError:
            names = [c.name.lower() for c in cls]
            raise ValueError(f"unknown classification {value!r}; expected one of {names}") from None

    @property
    def label(self) -> str:
        return self.name.lower()


@dataclass(frozen=True)
class User:
    user_id: str
    tenant_id: str
    roles: frozenset[str]
    clearance: Classification

    def __post_init__(self) -> None:
        check_ident(self.user_id, "user")
        check_ident(self.tenant_id, "tenant")
        for r in self.roles:
            check_ident(r, "role")  # also rejects "*": users can't hold the wildcard


@dataclass(frozen=True)
class AccessControl:
    """Access metadata attached to a document and inherited by every chunk.

    A user may read a chunk iff ALL of:
      * same tenant
      * user clearance >= classification
      * allowed_roles contains "*", OR shares a role with the user,
        OR the user is listed in allowed_users
    """

    tenant_id: str
    classification: Classification
    allowed_roles: frozenset[str]
    allowed_users: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        check_ident(self.tenant_id, "tenant")
        for r in self.allowed_roles:
            if r != ANY_ROLE:
                check_ident(r, "role")
        for u in self.allowed_users:
            check_ident(u, "user")
        if not self.allowed_roles and not self.allowed_users:
            raise ValueError("ACL grants access to nobody: set allowed_roles (use ['*'] for everyone) or allowed_users")


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    text: str
    acl: AccessControl

    def __post_init__(self) -> None:
        check_ident(self.doc_id, "doc")


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    title: str
    text: str
    acl: AccessControl
    distance: float
