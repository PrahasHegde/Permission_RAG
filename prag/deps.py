"""Request dependencies: services, the authenticated caller, and role checks.

This is the only place a request turns into a User."""
import logging
import threading
import uuid
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request

from .errors import SetupError
from .models import User
from .services import Services, build_services
from .store import StoreLockedError

SESSION_COOKIE = "prag_session"
_build_lock = threading.Lock()
log = logging.getLogger("prag.api")


def get_services(request: Request) -> Services:
    state = request.app.state
    if state.services is None:
        with _build_lock:  # the embedded index can only be opened once
            if state.services is None:
                try:
                    built = build_services()
                    if not built.settings.serverless:
                        built.worker.start()
                    state.services = built
                except StoreLockedError as e:
                    raise HTTPException(503, str(e)) from e
                except SetupError as e:
                    log.error("can't start: %s", e)
                    raise HTTPException(503, str(e)) from e
                except ValueError as e:
                    log.error("can't start: %s", e)
                    raise HTTPException(503, "The server isn't set up correctly. Its log says what is missing.") from e
                except Exception as e:  # e.g. from the database: its message may contain addresses, so it only goes to the log
                    log.exception("can't start")
                    raise HTTPException(503, f"The server couldn't start ({type(e).__name__}). Its log has the details.") from e
    return state.services


def is_https(request: Request, s: Services) -> bool:
    return s.settings.serverless or request.url.scheme == "https"


def client_address(request: Request, s: Services) -> str:
    if s.settings.serverless:  # Vercel sets this header itself and drops whatever the client sent
        return request.headers.get("x-forwarded-for", "?").split(",")[0].strip()
    return request.client.host if request.client else "?"


Svc = Annotated[Services, Depends(get_services)]


@dataclass(frozen=True)
class Caller:
    user: User
    session: str | None  # raw session token; None when an API key was used
    must_change_password: bool = False


def authenticate(request: Request, s: Svc, x_api_key: Annotated[str | None, Header()] = None) -> Caller:
    if x_api_key is not None:  # an explicit key wins over the browser's cookie
        user = s.directory.authenticate(x_api_key)
        if user is None:
            raise HTTPException(401, "invalid or missing API key")
        return Caller(user, None)
    token = request.cookies.get(SESSION_COOKIE)
    found = s.directory.session_user(token)
    if found is None:
        raise HTTPException(401, "not signed in")
    return Caller(found[0], token, found[1])


AnyCaller = Annotated[Caller, Depends(authenticate)]  # also lets in users who must still change their password


def current_user(caller: AnyCaller) -> User:
    if caller.must_change_password:
        raise HTTPException(403, "change your password first")
    return caller.user


CurrentUser = Annotated[User, Depends(current_user)]


def session_caller(caller: AnyCaller) -> Caller:
    """Credential changes need a real sign-in, so a leaked API key can't mint more keys."""
    if caller.session is None:
        raise HTTPException(403, "sign in with your password to do this")
    return caller


SessionCaller = Annotated[Caller, Depends(session_caller)]


def _require(role: str):
    def dep(user: CurrentUser) -> User:
        if role not in user.roles:
            raise HTTPException(403, f"requires the {role} role")
        return user
    return dep


Admin = Annotated[User, Depends(_require("admin"))]
Auditor = Annotated[User, Depends(_require("auditor"))]


def user_json(u: User) -> dict[str, Any]:
    return {"user_id": u.user_id, "tenant_id": u.tenant_id, "roles": sorted(u.roles), "clearance": u.clearance.label}


def record(s: Services, event: str, user: User, request_id: str | None = None, **fields: Any) -> None:
    s.audit.record(event, user.tenant_id, user.user_id, request_id or uuid.uuid4().hex, **fields)
