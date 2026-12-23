"""Sign-in, own password, own API keys."""
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from ..deps import SESSION_COOKIE, AnyCaller, CurrentUser, SessionCaller, Svc, client_address, is_https, record, user_json
from ..errors import AppError
from ..models import User
from ..services import Services

router = APIRouter(tags=["account"])


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(max_length=63)
    user_id: str = Field(max_length=63)
    password: str = Field(max_length=256)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class NewKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)


def open_session(s: Services, user: User, request: Request, response: Response) -> None:
    response.set_cookie(SESSION_COOKIE, s.directory.start_session(user), max_age=int(s.settings.session_hours * 3600),
                        httponly=True, samesite="strict", secure=is_https(request, s), path="/")


@router.get("/auth/methods")
def methods(tenant: str, s: Svc):
    """How people of an organization sign in. Unknown organizations look like password-only ones."""
    p = s.sso.providers.get(tenant)
    return {"sso": p.label if p else None, "password": not (p and p.sso_only) and not s.settings.public_demo}


SSO_COOKIE = "prag_sso"


@router.get("/auth/sso/start", include_in_schema=False)
def sso_start(tenant: str, request: Request, s: Svc):
    callback = f"{s.settings.public_url or str(request.base_url).rstrip('/')}/auth/sso/callback"
    try:
        url, state = s.sso.start(tenant, callback)
    except AppError as e:
        return _sso_failed(str(e))
    out = RedirectResponse(url, status_code=302)
    # Lax, unlike the session cookie: it has to survive the trip back from the provider's site.
    out.set_cookie(SSO_COOKIE, state, max_age=600, httponly=True, samesite="lax", secure=is_https(request, s),
                   path="/auth/sso")
    return out


@router.get("/auth/sso/callback", include_in_schema=False)
def sso_callback(request: Request, s: Svc, state: str = "", code: str = "", error: str = ""):
    if error or not code:
        return _sso_failed("the sign-in was cancelled or refused by the identity provider")
    try:
        user = s.sso.finish(state, request.cookies.get(SSO_COOKIE), code)
    except AppError as e:
        return _sso_failed(str(e))
    record(s, "auth.sso_login", user, ip=client_address(request, s))
    out = RedirectResponse("/", status_code=302)
    open_session(s, user, request, out)
    out.delete_cookie(SSO_COOKIE, path="/auth/sso")
    return out


def _sso_failed(message: str) -> RedirectResponse:
    out = RedirectResponse("/?" + urlencode({"sso_error": message}), status_code=302)
    out.delete_cookie(SSO_COOKIE, path="/auth/sso")
    return out


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, s: Svc):
    account = f"{body.tenant_id}/{body.user_id}"
    ip = client_address(request, s)
    s.login_limiter.check(f"{ip} {account}", "Too many sign-in attempts")
    if (p := s.sso.providers.get(body.tenant_id)) and p.sso_only:
        raise HTTPException(403, "this organization uses single sign-on")
    user = s.directory.check_password(body.tenant_id, body.user_id, body.password)
    if user is None:
        if known := s.directory.get(body.tenant_id, body.user_id):
            record(s, "auth.login_failed", known, ip=ip)
        raise HTTPException(401, "wrong organization, username or password")
    s.login_limiter.reset(f"{ip} {account}")
    record(s, "auth.login", user, ip=ip)
    open_session(s, user, request, response)
    return s.directory.profile(user.tenant_id, user.user_id)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, s: Svc):
    token = request.cookies.get(SESSION_COOKIE)
    if found := s.directory.session_user(token):
        record(s, "auth.logout", found[0])
        s.directory.end_session(token)
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
def me(caller: AnyCaller, s: Svc):
    return {**s.directory.profile(caller.user.tenant_id, caller.user.user_id), **user_json(caller.user)}


@router.get("/me/export")
def export_my_data(user: CurrentUser, s: Svc, response: Response):
    """Everything stored about the caller, except the audit log. Answers they may no longer read stay withheld."""
    record(s, "account.export", user)
    response.headers["Content-Disposition"] = f'attachment; filename="{user.tenant_id}-{user.user_id}.json"'
    return {"profile": s.directory.profile(user.tenant_id, user.user_id), "access_requests": s.access_requests.mine(user),
            "conversations": [s.conversations.get(user, c["id"]) for c in s.conversations.list(user, limit=1_000_000)]}


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, caller: SessionCaller, s: Svc):
    u = caller.user
    profile = s.directory.profile(u.tenant_id, u.user_id)
    if profile["sso"]:
        raise HTTPException(409, "you sign in with single sign-on; change your password there")
    has_password = profile["has_password"]
    s.login_limiter.check(f"password {u.tenant_id}/{u.user_id}", "Too many attempts")
    if has_password and s.directory.check_password(u.tenant_id, u.user_id, body.current_password) is None:
        raise HTTPException(403, "current password is wrong")
    if has_password and body.new_password == body.current_password:
        raise HTTPException(422, "choose a password different from the current one")
    s.directory.set_password(u.tenant_id, u.user_id, body.new_password, keep_session=caller.session)
    record(s, "auth.password_changed", u)


@router.get("/auth/api-keys")
def list_keys(caller: SessionCaller, s: Svc):
    return s.directory.api_keys(caller.user)


@router.post("/auth/api-keys", status_code=201)
def create_key(body: NewKey, caller: SessionCaller, s: Svc):
    if caller.must_change_password:
        raise HTTPException(403, "change your password first")
    key_id, key = s.directory.create_api_key(caller.user, body.name)
    record(s, "apikey.create", caller.user, key_id=key_id, name=body.name)
    return {"id": key_id, "api_key": key}


@router.delete("/auth/api-keys/{key_id}", status_code=204)
def revoke_key(key_id: str, caller: SessionCaller, s: Svc):
    s.directory.revoke_api_key(caller.user, key_id)
    record(s, "apikey.revoke", caller.user, key_id=key_id)
