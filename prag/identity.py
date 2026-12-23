"""Identity: who is calling, and what roles/clearance they hold.

Roles always come from this server-side directory, never from the request, and they
are read fresh on every request: disabling a user or changing a role takes effect at
once, even for sessions that are already open.

Accounts live in the application database. `data/users.yaml` only seeds it on first
run. Single sign-on (sso.py) creates and refreshes accounts from the identity provider.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from .db import Database, now
from .errors import Conflict, Forbidden, Invalid, NotFound
from .models import Classification, User
from .security import MIN_PASSWORD_LENGTH, hash_password, new_token, token_hash, verify_password


def _user(row: dict[str, Any]) -> User:
    return User(row["user_id"], row["tenant_id"], frozenset(json.loads(row["roles"])),
                Classification.parse(row["clearance"]))


def _make_user(tenant_id: str, user_id: str, roles: Any, clearance: str) -> User:
    try:
        return User(user_id, tenant_id, frozenset(roles), Classification.parse(clearance))
    except ValueError as e:
        raise Invalid(str(e)) from e


class Directory:
    def __init__(self, db: Database, session_hours: float = 12):
        self.db = db
        self.session_hours = session_hours

    # --- seeding ---------------------------------------------------------------
    def seed_from_yaml(self, path: Path | str, with_keys: bool) -> int:
        """Add users that don't exist yet; existing accounts are never modified. The file's API
        keys are public knowledge, so only demo mode asks for them. Revoked keys stay revoked."""
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        added, seen = 0, set()
        with self.db.tx() as c:
            for tenant_id, tenant in data["tenants"].items():
                for user_id, spec in tenant["users"].items():
                    user = User(user_id, tenant_id, frozenset(spec["roles"]), Classification.parse(spec["clearance"]))
                    if not c.execute("SELECT 1 FROM users WHERE tenant_id=? AND user_id=?", (tenant_id, user_id)).fetchone():
                        self._insert(c, user, spec.get("name", user_id.capitalize()), None)
                        added += 1
                    key = spec.get("api_key")
                    if not (key and with_keys):
                        continue
                    if key in seen:
                        raise ValueError(f"duplicate api_key for {tenant_id}/{user_id}")
                    seen.add(key)
                    if not c.execute("SELECT 1 FROM api_keys WHERE key_hash=?", (token_hash(key),)).fetchone():
                        self._insert_key(c, user, "demo key (users.yaml)", key)
        return added

    @staticmethod
    def seed_keys(path: Path | str) -> list[str]:
        if not Path(path).exists():
            return []
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return [u["api_key"] for t in data["tenants"].values() for u in t["users"].values() if u.get("api_key")]

    def revoke_keys(self, keys: list[str]) -> int:
        with self.db.tx() as c:
            return sum(c.execute("UPDATE api_keys SET revoked_at=? WHERE key_hash=? AND revoked_at IS NULL",
                                 (now(), token_hash(k))).rowcount for k in keys)

    def is_empty(self) -> bool:
        return self.db.one("SELECT 1 AS x FROM users LIMIT 1") is None

    # --- lookup ----------------------------------------------------------------
    def get(self, tenant_id: str, user_id: str) -> User | None:
        row = self.db.one("SELECT * FROM users WHERE tenant_id=? AND user_id=? AND active=1", tenant_id, user_id)
        return _user(row) if row else None

    def find(self, user_id: str) -> User | None:
        rows = self.db.all("SELECT * FROM users WHERE user_id=? AND active=1", user_id)
        if len(rows) > 1:
            raise ValueError(f"user id {user_id!r} exists in several tenants; use tenant/user")
        return _user(rows[0]) if rows else None

    def all_users(self, tenant_id: str | None = None) -> list[User]:
        """Active users, in creation order."""
        rows = self.db.all("SELECT * FROM users WHERE active=1 AND (? IS NULL OR tenant_id=?) ORDER BY created_at, tenant_id, user_id",
                           tenant_id, tenant_id)
        return [_user(r) for r in rows]

    def profile(self, tenant_id: str, user_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM users WHERE tenant_id=? AND user_id=?", tenant_id, user_id)
        if row is None:
            raise NotFound("no such user")
        return self._public(row)

    def profiles(self, tenant_id: str) -> list[dict[str, Any]]:
        return [self._public(r) for r in self.db.all("SELECT * FROM users WHERE tenant_id=? ORDER BY user_id", tenant_id)]

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {"user_id": row["user_id"], "tenant_id": row["tenant_id"], "display_name": row["display_name"],
                "roles": sorted(json.loads(row["roles"])), "clearance": row["clearance"], "active": bool(row["active"]),
                "has_password": row["password_hash"] is not None, "sso": row["external_id"] is not None,
                "must_change_password": bool(row["must_change_password"]), "created_at": row["created_at"]}

    # --- administration (callers enforce who may do this; see authorize_admin) --
    @staticmethod
    def _insert(c, user: User, display_name: str, password: str | None, must_change: bool = False) -> None:
        c.execute("INSERT INTO users (tenant_id, user_id, display_name, roles, clearance, password_hash,"
                  " must_change_password, created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (user.tenant_id, user.user_id, display_name, json.dumps(sorted(user.roles)), user.clearance.label,
                   hash_password(password) if password else None, int(must_change), now()))

    def create(self, tenant_id: str, user_id: str, display_name: str, roles: list[str], clearance: str) -> tuple[User, str]:
        """Returns the user and a one-time password that must be changed at first sign-in."""
        user = _make_user(tenant_id, user_id, roles, clearance)
        password = secrets.token_urlsafe(12)
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM users WHERE tenant_id=? AND user_id=?", (tenant_id, user_id)).fetchone():
                raise Conflict(f"user {user_id!r} already exists")
            self._insert(c, user, display_name or user_id, password, must_change=True)
        return user, password

    def update(self, tenant_id: str, user_id: str, *, display_name: str | None = None, roles: list[str] | None = None,
               clearance: str | None = None, active: bool | None = None) -> dict[str, Any]:
        cur = self.profile(tenant_id, user_id)
        user = _make_user(tenant_id, user_id, cur["roles"] if roles is None else roles, clearance or cur["clearance"])
        active = cur["active"] if active is None else active
        with self.db.tx() as c:
            c.execute("UPDATE users SET display_name=?, roles=?, clearance=?, active=? WHERE tenant_id=? AND user_id=?",
                      (display_name or cur["display_name"], json.dumps(sorted(user.roles)), user.clearance.label,
                       int(active), tenant_id, user_id))
            if not active:
                c.execute("DELETE FROM sessions WHERE tenant_id=? AND user_id=?", (tenant_id, user_id))
        return self.profile(tenant_id, user_id)

    def set_password(self, tenant_id: str, user_id: str, password: str, *, must_change: bool = False,
                     keep_session: str | None = None) -> None:
        """Set a password and sign the user out everywhere (except keep_session, a raw token)."""
        if len(password) < MIN_PASSWORD_LENGTH:
            raise Invalid(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
        with self.db.tx() as c:
            n = c.execute("UPDATE users SET password_hash=?, must_change_password=? WHERE tenant_id=? AND user_id=?",
                          (hash_password(password), int(must_change), tenant_id, user_id)).rowcount
            if not n:
                raise NotFound("no such user")
            c.execute("DELETE FROM sessions WHERE tenant_id=? AND user_id=? AND token_hash<>?",
                      (tenant_id, user_id, token_hash(keep_session) if keep_session else ""))

    def reset_password(self, tenant_id: str, user_id: str) -> str:
        if self.profile(tenant_id, user_id)["sso"]:
            raise Conflict("this person signs in with single sign-on and has no password here")
        password = secrets.token_urlsafe(12)
        self.set_password(tenant_id, user_id, password, must_change=True)
        return password

    def sso_sign_in(self, tenant_id: str, external_id: str, user_id: str, display_name: str, roles: list[str],
                    clearance: str, link_existing: bool) -> User:
        """Create or refresh the account behind a verified identity-provider login."""
        with self.db.tx() as c:
            row = c.execute("SELECT * FROM users WHERE tenant_id=? AND external_id=?", (tenant_id, external_id)).fetchone()
            if row is None:
                row = c.execute("SELECT * FROM users WHERE tenant_id=? AND user_id=?", (tenant_id, user_id)).fetchone()
                if row is not None and (row["external_id"] or not link_existing):
                    raise Conflict(f"the username {user_id!r} is already taken by another account; please contact an admin")
            user = _make_user(tenant_id, row["user_id"] if row else user_id, roles, clearance)
            if row is None:
                self._insert(c, user, display_name, None)
            elif not row["active"]:
                raise Forbidden("this account is disabled")
            c.execute("UPDATE users SET external_id=?, display_name=?, roles=?, clearance=?, password_hash=NULL, must_change_password=0"
                      " WHERE tenant_id=? AND user_id=?", (external_id, display_name, json.dumps(sorted(user.roles)),
                                                          user.clearance.label, tenant_id, user.user_id))
        return user

    # --- passwords and sessions --------------------------------------------------
    def check_password(self, tenant_id: str, user_id: str, password: str) -> User | None:
        row = self.db.one("SELECT * FROM users WHERE tenant_id=? AND user_id=? AND active=1", tenant_id, user_id)
        ok = verify_password(password, row["password_hash"] if row else None)
        return _user(row) if row and ok else None

    def start_session(self, user: User) -> str:
        token = new_token()
        expires = datetime.now(timezone.utc) + timedelta(hours=self.session_hours)
        with self.db.tx() as c:
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
            c.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (token_hash(token), user.tenant_id, user.user_id, now(),
                                                               expires.isoformat(timespec="milliseconds")))
        return token

    def session_user(self, token: str | None) -> tuple[User, bool] | None:
        """(user, must_change_password) for a live session."""
        if not token:
            return None
        row = self.db.one("SELECT u.* FROM sessions s JOIN users u USING (tenant_id, user_id)"
                          " WHERE s.token_hash=? AND s.expires_at > ? AND u.active=1", token_hash(token), now())
        return (_user(row), bool(row["must_change_password"])) if row else None

    def end_session(self, token: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))

    # --- API keys ----------------------------------------------------------------
    @staticmethod
    def _insert_key(c, user: User, name: str, key: str) -> str:
        key_id = secrets.token_hex(8)
        c.execute("INSERT INTO api_keys (id, tenant_id, user_id, name, prefix, key_hash, created_at) VALUES (?,?,?,?,?,?,?)",
                  (key_id, user.tenant_id, user.user_id, name, key[:10], token_hash(key), now()))
        return key_id

    def create_api_key(self, user: User, name: str) -> tuple[str, str]:
        """(id, key). Only a hash is stored, so the key can be shown exactly once."""
        key = new_token("prag_")
        with self.db.tx() as c:
            return self._insert_key(c, user, name, key), key

    def api_keys(self, user: User) -> list[dict[str, Any]]:
        return self.db.all("SELECT id, name, prefix, created_at, last_used_at FROM api_keys WHERE tenant_id=? AND user_id=?"
                           " AND revoked_at IS NULL ORDER BY created_at DESC", user.tenant_id, user.user_id)

    def revoke_api_key(self, user: User, key_id: str) -> None:
        with self.db.tx() as c:
            n = c.execute("UPDATE api_keys SET revoked_at=? WHERE id=? AND tenant_id=? AND user_id=? AND revoked_at IS NULL",
                          (now(), key_id, user.tenant_id, user.user_id)).rowcount
        if not n:
            raise NotFound("no such API key")

    def authenticate(self, api_key: str | None) -> User | None:
        if not api_key:
            return None
        row = self.db.one("SELECT u.*, k.id AS key_id, k.last_used_at FROM api_keys k JOIN users u USING (tenant_id, user_id)"
                          " WHERE k.key_hash=? AND k.revoked_at IS NULL AND u.active=1", token_hash(api_key))
        if row is None:
            return None
        t = now()
        if (row["last_used_at"] or "")[:16] != t[:16]:  # at most one write per key per minute
            with self.db.tx() as c:
                c.execute("UPDATE api_keys SET last_used_at=? WHERE id=?", (t, row["key_id"]))
        return _user(row)


def authorize_admin(admin: User, target: User | None = None, *, clearance: str | None = None) -> None:
    """Limits on what a tenant admin may do to accounts. Without these, an admin could read
    documents above their own clearance by taking over, or minting, a more privileged account."""
    if target is not None and target.clearance > admin.clearance:
        raise Forbidden("this account's clearance is above your own")
    if clearance is not None:
        try:
            level = Classification.parse(clearance)
        except ValueError as e:
            raise Invalid(str(e)) from e
        if level > admin.clearance:
            raise Forbidden("cannot grant a clearance above your own")


def demo_credentials(directory: Directory, path: Path | str) -> list[tuple[User, str]]:
    """(user, api_key) pairs for the demo UI, read from the seed file. Demo mode only."""
    pairs = ((directory.authenticate(key), key) for key in Directory.seed_keys(path))
    return [(user, key) for user, key in pairs if user]
