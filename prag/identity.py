"""Identity: who is calling, and what roles/clearance they hold.

Roles always come from the server-side directory, never from the request.
This file-backed directory is a demo stand-in; in production, replace
`authenticate` with OIDC/JWT validation and map IdP groups -> roles.
"""
from __future__ import annotations

import hmac
from pathlib import Path

import yaml

from .models import Classification, User


class Directory:
    def __init__(self, users: dict[tuple[str, str], User], api_keys: dict[str, tuple[str, str]]):
        self._users = users
        self._api_keys = api_keys  # api_key -> (tenant_id, user_id)

    @classmethod
    def from_yaml(cls, path: Path | str) -> "Directory":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        users: dict[tuple[str, str], User] = {}
        keys: dict[str, tuple[str, str]] = {}
        for tenant_id, tenant in data["tenants"].items():
            for user_id, spec in tenant["users"].items():
                user = User(
                    user_id=user_id,
                    tenant_id=tenant_id,
                    roles=frozenset(spec["roles"]),
                    clearance=Classification.parse(spec["clearance"]),
                )
                users[(tenant_id, user_id)] = user
                key = spec.get("api_key")
                if key:
                    if key in keys:
                        raise ValueError(f"duplicate api_key for {tenant_id}/{user_id}")
                    keys[key] = (tenant_id, user_id)
        return cls(users, keys)

    def authenticate(self, api_key: str | None) -> User | None:
        if not api_key:
            return None
        match = None
        for known, ident in self._api_keys.items():  # constant-time compare against every key
            if hmac.compare_digest(known.encode(), api_key.encode()):
                match = ident
        return self._users.get(match) if match else None

    def get(self, tenant_id: str, user_id: str) -> User | None:
        return self._users.get((tenant_id, user_id))

    def find(self, user_id: str) -> User | None:
        hits = [u for (t, uid), u in self._users.items() if uid == user_id]
        if len(hits) > 1:
            raise ValueError(f"user id {user_id!r} exists in several tenants; use tenant/user")
        return hits[0] if hits else None

    def all_users(self) -> list[User]:
        return list(self._users.values())

    def demo_credentials(self) -> list[tuple[User, str]]:
        """(user, api_key) pairs for the demo UI's user switcher. Demo mode only."""
        return [(self._users[ident], key) for key, ident in self._api_keys.items()]
