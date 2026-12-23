"""Demo-only helpers (PRAG_DEMO_MODE=1): sign in as anyone, without a password."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from ..deps import Svc, record, user_json
from ..identity import demo_credentials
from ..services import Services
from .admin import build_matrix
from .auth import open_session

router = APIRouter(prefix="/demo", tags=["demo"])


def require_demo(s: Svc) -> Services:
    if not s.settings.demo_mode:
        raise HTTPException(404, "demo mode disabled (set PRAG_DEMO_MODE=1)")
    return s


Demo = Annotated[Services, Depends(require_demo)]


class Persona(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str
    user_id: str


@router.get("/users")
def demo_users(s: Demo):
    return [{**user_json(u), "api_key": key} for u, key in demo_credentials(s.directory, s.settings.users_file)]


@router.post("/login")
def demo_login(body: Persona, request: Request, response: Response, s: Demo):
    user = next((u for u, _ in demo_credentials(s.directory, s.settings.users_file)
                 if (u.tenant_id, u.user_id) == (body.tenant_id, body.user_id)), None)
    if user is None:
        raise HTTPException(404, "not a demo user")
    record(s, "auth.demo_login", user)
    open_session(s, user, request, response)
    return s.directory.profile(user.tenant_id, user.user_id)


@router.get("/matrix")
def demo_matrix(s: Demo):
    return build_matrix(s, s.directory.all_users())
