"""Single sign-on with OpenID Connect (authorization code flow with PKCE).

Configured by the operator in a file, not by tenant admins: whoever controls the identity
provider controls who gets which role. See data/sso.example.yaml.

A person is recognised by the provider's stable subject ID, never by email or username,
because those can be reassigned to someone else.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
import yaml

from .db import Database, now
from .errors import AppError, Forbidden, NotFound
from .identity import Directory
from .models import Classification, User, check_ident
from .security import token_hash

log = logging.getLogger("prag.sso")
_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "ES256", "ES384"]  # never "none" or shared-secret algorithms


class SSOError(AppError):
    status = 502


@dataclass(frozen=True)
class Provider:
    tenant_id: str
    issuer: str
    client_id: str
    client_secret: str
    label: str = "Sign in with SSO"
    scopes: str = "openid profile email"
    username_claim: str = "preferred_username"
    groups_claim: str = "groups"
    group_roles: dict[str, str] = field(default_factory=dict)
    group_clearance: dict[str, str] = field(default_factory=dict)
    default_clearance: str = "public"
    link_existing: bool = False  # let a matching username take over an existing local account
    sso_only: bool = False  # refuse password sign-in for this tenant

    def access(self, claims: dict[str, Any]) -> tuple[list[str], str]:
        """(roles, clearance) for the groups in the token. The highest matching clearance wins."""
        groups = claims.get(self.groups_claim) or []
        groups = [groups] if isinstance(groups, str) else groups
        roles = sorted({self.group_roles[g] for g in groups if g in self.group_roles})
        levels = [Classification.parse(self.group_clearance[g]) for g in groups if g in self.group_clearance]
        return roles, max([Classification.parse(self.default_clearance), *levels]).label


def load_providers(path: Path) -> dict[str, Provider]:
    if not path.exists():
        return {}
    out = {}
    for tenant, cfg in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).items():
        cfg = dict(cfg)
        env = cfg.pop("client_secret_env")
        secret = os.getenv(env)
        if not secret:
            raise ValueError(f"{path}: {tenant} needs its client secret in the environment variable {env}")
        p = Provider(tenant_id=check_ident(tenant, "tenant"), client_secret=secret, **cfg)
        if not p.issuer.startswith("https://") and not re.match(r"http://(localhost|127\.0\.0\.1)[:/]", p.issuer):
            raise ValueError(f"{path}: {tenant}: issuer must use https")
        for role in p.group_roles.values():
            check_ident(role, "role")
        for level in (p.default_clearance, *p.group_clearance.values()):
            Classification.parse(level)
        out[tenant] = p
    return out


class SSOService:
    def __init__(self, db: Database, directory: Directory, providers: dict[str, Provider], http: httpx.Client | None = None):
        self.db, self.directory, self.providers = db, directory, providers
        self.http = http or httpx.Client(timeout=10)
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def provider(self, tenant_id: str) -> Provider:
        if tenant_id not in self.providers:
            raise NotFound("single sign-on isn't set up for this organization")
        return self.providers[tenant_id]

    def _get_json(self, url: str, max_age: float = 3600) -> Any:
        with self._lock:
            hit = self._cache.get(url)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        try:
            r = self.http.get(url)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise SSOError(f"couldn't reach the identity provider ({type(e).__name__})") from e
        with self._lock:
            self._cache[url] = (time.monotonic(), data)
        return data

    def _metadata(self, p: Provider) -> dict[str, Any]:
        meta = self._get_json(p.issuer.rstrip("/") + "/.well-known/openid-configuration")
        if meta.get("issuer") != p.issuer:
            raise SSOError("the identity provider reports a different issuer than configured")
        return meta

    def start(self, tenant_id: str, redirect_uri: str) -> tuple[str, str]:
        """(URL to send the browser to, state). The state must also be put in a cookie."""
        p = self.provider(tenant_id)
        endpoint = self._metadata(p)["authorization_endpoint"]
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        expired = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="milliseconds")
        with self.db.tx() as c:
            c.execute("DELETE FROM sso_logins WHERE created_at < ?", (expired,))
            c.execute("INSERT INTO sso_logins VALUES (?,?,?,?,?,?)", (token_hash(state), tenant_id, nonce, verifier, redirect_uri, now()))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        query = urlencode({"response_type": "code", "client_id": p.client_id, "redirect_uri": redirect_uri, "scope": p.scopes,
                           "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"})
        return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}", state

    def finish(self, state: str, cookie_state: str | None, code: str) -> User:
        if not cookie_state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
            raise Forbidden("this sign-in was started in another browser; please try again")
        expired = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="milliseconds")
        with self.db.tx() as c:  # single use
            row = c.execute("DELETE FROM sso_logins WHERE state_hash=? AND created_at>=? RETURNING *", (token_hash(state), expired)).fetchone()
        if row is None:
            raise Forbidden("this sign-in has expired; please try again")
        p = self.provider(row["tenant_id"])
        claims = self._claims(p, row["nonce"], self._exchange(p, code, row["verifier"], row["redirect_uri"]))
        roles, clearance = p.access(claims)
        if not roles:
            raise Forbidden("your account isn't in any group that has access to this application")
        username = _username(str(claims.get(p.username_claim) or claims.get("email") or ""))
        return self.directory.sso_sign_in(p.tenant_id, f"{p.issuer}|{claims['sub']}", username,
                                          str(claims.get("name") or username)[:100], roles, clearance, p.link_existing)

    def _exchange(self, p: Provider, code: str, verifier: str, redirect_uri: str) -> str:
        try:
            r = self.http.post(self._metadata(p)["token_endpoint"], data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri, "client_id": p.client_id,
                "client_secret": p.client_secret, "code_verifier": verifier})
            token = r.json().get("id_token") if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as e:
            raise SSOError(f"couldn't reach the identity provider ({type(e).__name__})") from e
        if not token:
            log.warning("SSO code exchange for %s failed with HTTP %s", p.tenant_id, r.status_code)
            raise SSOError("the identity provider refused the sign-in")
        return token

    def _claims(self, p: Provider, nonce: str, token: str) -> dict[str, Any]:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
            url = self._metadata(p)["jwks_uri"]
            key = _find_key(self._get_json(url), kid) or _find_key(self._get_json(url, max_age=0), kid)  # keys may have rotated
            if key is None:
                raise SSOError("the identity provider's signing key is unknown")
            claims = jwt.decode(token, key.key, algorithms=_ALGORITHMS, audience=p.client_id, issuer=p.issuer, leeway=60,
                                options={"require": ["exp", "iat", "sub", "aud", "iss"]})
        except jwt.PyJWTError as e:
            log.warning("SSO token for %s rejected: %s", p.tenant_id, e)
            raise Forbidden("the identity provider's response could not be verified") from e
        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
            raise Forbidden("the identity provider's response could not be verified")
        return claims


def _find_key(jwks: dict[str, Any], kid: str | None) -> jwt.PyJWK | None:
    keys = [k for k in jwks.get("keys", []) if k.get("use", "sig") == "sig" and (kid is None or k.get("kid") == kid)]
    return jwt.PyJWK(keys[0]) if len(keys) == 1 or (keys and kid) else None


def _username(raw: str) -> str:
    name = re.sub(r"[^a-z0-9_-]+", "-", raw.split("@")[0].lower()).strip("-_")[:63]
    if not name:
        raise Forbidden("the identity provider didn't send a username")
    return name
