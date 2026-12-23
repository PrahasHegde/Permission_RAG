"""User administration, the access matrix, audit log and analytics. All scoped to the caller's tenant."""
import csv
import io
import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from ..analytics import summarize
from ..deps import Admin, Auditor, CurrentUser, Svc, record, user_json
from ..documents import can_manage
from ..identity import authorize_admin
from ..models import User
from ..policy import can_access, explain_access
from ..workspace import WorkspaceSettings

router = APIRouter()


class NewUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str
    display_name: str = Field(default="", max_length=100)
    roles: list[str] = Field(min_length=1, max_length=20)
    clearance: str


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    roles: list[str] | None = Field(default=None, min_length=1, max_length=20)
    clearance: str | None = None
    active: bool | None = None


# --- users -----------------------------------------------------------------------
def _target(s: Svc, admin: User, user_id: str) -> None:
    """The account must exist in the admin's tenant and not outrank them (disabled accounts included)."""
    profile = s.directory.profile(admin.tenant_id, user_id)
    authorize_admin(admin, clearance=profile["clearance"])


@router.get("/users", tags=["admin"])
def list_users(admin: Admin, s: Svc):
    return s.directory.profiles(admin.tenant_id)


@router.post("/users", status_code=201, tags=["admin"])
def create_user(body: NewUser, admin: Admin, s: Svc):
    authorize_admin(admin, clearance=body.clearance)
    user, password = s.directory.create(admin.tenant_id, body.user_id, body.display_name, body.roles, body.clearance)
    record(s, "user.create", admin, target_user=user.user_id, target_roles=sorted(user.roles), target_clearance=user.clearance.label)
    return {**s.directory.profile(user.tenant_id, user.user_id), "temporary_password": password}


@router.patch("/users/{user_id}", tags=["admin"])
def update_user(user_id: str, body: UserUpdate, admin: Admin, s: Svc):
    _target(s, admin, user_id)
    authorize_admin(admin, clearance=body.clearance)
    changes = body.model_dump(exclude_none=True)
    if user_id == admin.user_id and changes.keys() - {"display_name"}:
        raise HTTPException(403, "another admin has to change your roles, clearance or status")
    profile = s.directory.update(admin.tenant_id, user_id, **changes)
    record(s, "user.update", admin, target_user=user_id, changes=changes)
    return profile


@router.post("/users/{user_id}/reset-password", tags=["admin"])
def reset_password(user_id: str, admin: Admin, s: Svc):
    _target(s, admin, user_id)
    if user_id == admin.user_id:
        raise HTTPException(403, "change your own password in Settings")
    password = s.directory.reset_password(admin.tenant_id, user_id)
    record(s, "user.reset_password", admin, target_user=user_id)
    return {"temporary_password": password}


# --- workspace -----------------------------------------------------------------------
@router.get("/workspace", tags=["admin"])
def workspace(user: CurrentUser, s: Svc):
    return s.workspaces.get(user.tenant_id)


@router.put("/workspace", tags=["admin"])
def save_workspace(body: WorkspaceSettings, admin: Admin, s: Svc):
    if changes := s.workspaces.save(admin.tenant_id, body):
        record(s, "workspace.update", admin, changes=changes)
    return body


@router.get("/exposure", tags=["admin"])
def exposure(admin: Admin, s: Svc):
    """Sensitive data and overly broad access, among the documents this admin manages."""
    return s.documents.exposure(admin, s.directory.all_users(admin.tenant_id))


@router.get("/access/matrix", tags=["admin"])
def access_matrix(admin: Admin, s: Svc):
    """Who can read what, for the documents this admin manages."""
    return build_matrix(s, s.directory.all_users(admin.tenant_id), admin)


def build_matrix(s: Svc, users: list[User], admin: User | None = None) -> dict:
    docs = []
    for tenant in sorted({u.tenant_id for u in users}):
        for doc_id, title, acl, chunks in s.store.list_documents(tenant):
            if admin is not None and not can_manage(admin, acl):
                continue
            docs.append({"doc_id": doc_id, "title": title, "tenant_id": tenant, "chunks": chunks,
                         "classification": acl.classification.label,
                         "allowed_roles": sorted(acl.allowed_roles), "allowed_users": sorted(acl.allowed_users),
                         "access": {f"{u.tenant_id}/{u.user_id}": can_access(u, acl) for u in users},
                         "reasons": {f"{u.tenant_id}/{u.user_id}": explain_access(u, acl) for u in users}})
    return {"users": [user_json(u) for u in users], "documents": docs}


# --- audit -------------------------------------------------------------------------
@router.get("/audit", tags=["audit"])
def audit(auditor: Auditor, s: Svc, user_id: str | None = None, event: str | None = None,
          before_seq: int | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 50):
    return s.audit.entries(auditor.tenant_id, user_id=user_id, event=event, before_seq=before_seq, limit=limit)


@router.get("/audit/verify", tags=["audit"])
def audit_verify(_: Auditor, s: Svc):
    if s.settings.public_demo:  # reads the whole log, so strangers can't trigger it at will
        return s.audit.verify_cached(300)
    return s.audit.verify()


_CSV = ("seq", "ts", "event", "user_id", "request_id", "question", "documents", "status", "model", "latency_ms", "hash", "details")


@router.get("/audit/export", tags=["audit"])
def audit_export(auditor: Auditor, s: Svc, user_id: str | None = None, event: str | None = None):
    record(s, "audit.export", auditor, filter_user=user_id, filter_event=event)
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(_CSV)
    for e in s.audit.entries(auditor.tenant_id, user_id=user_id, event=event, limit=None):
        docs = sorted({r["doc_id"] for r in e.get("retrieved") or []} | ({e["doc_id"]} if e.get("doc_id") else set()))
        row = {**e, "documents": " ".join(docs), "details": json.dumps(e, sort_keys=True, ensure_ascii=False)}
        out.writerow([_cell(row.get(c)) for c in _CSV])
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="audit-{auditor.tenant_id}.csv"'})


def _cell(value) -> str:
    """Questions are user input: keep spreadsheets from running them as formulas."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@router.get("/analytics", tags=["audit"])
def analytics(auditor: Auditor, s: Svc, days: Annotated[int, Query(ge=1, le=90)] = 30):
    return summarize(s.audit, s.db, auditor.tenant_id, days)
