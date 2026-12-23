"""The document library: read, upload, versions, access."""
from datetime import date
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from ..deps import Admin, CurrentUser, Svc
from ..documents import slugify
from ..errors import Conflict, Forbidden, Invalid
from ..extract import check_length, extract_text
from ..models import AccessControl, Classification, Document, User

router = APIRouter(prefix="/documents", tags=["documents"])


class AccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # note: no tenant_id field; it comes from the caller
    classification: str
    allowed_roles: list[str] = Field(default_factory=list, max_length=100)
    allowed_users: list[str] = Field(default_factory=list, max_length=500)


class DocumentRequest(AccessRequest):
    doc_id: str
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1)
    note: str = Field(default="", max_length=300)


class Lifecycle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str
    review_by: date | None = None


def _acl(user: User, body: AccessRequest) -> AccessControl:
    try:
        return AccessControl(
            tenant_id=user.tenant_id,  # always the caller's tenant
            classification=Classification.parse(body.classification),
            allowed_roles=frozenset(body.allowed_roles),
            allowed_users=frozenset(body.allowed_users),
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def _document(doc_id: str, title: str, text: str, acl: AccessControl) -> Document:
    try:
        return Document(doc_id=doc_id, title=title, text=text, acl=acl)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("")
def list_documents(user: CurrentUser, s: Svc):
    return s.documents.list_for(user)


@router.post("", status_code=201)
def save_document(body: DocumentRequest, user: Admin, s: Svc):
    """Create a document, or save a new version of an existing one."""
    check_length(body.text)
    return s.documents.save(user, _document(body.doc_id, body.title, body.text, _acl(user, body)), body.note)


@router.post("/upload", status_code=201)
def upload_document(
    user: Admin, s: Svc,
    file: Annotated[UploadFile, File()],
    classification: Annotated[str, Form()],
    allowed_roles: Annotated[str, Form(description="comma-separated")] = "",
    allowed_users: Annotated[str, Form(description="comma-separated")] = "",
    title: Annotated[str, Form(max_length=200)] = "",
    doc_id: Annotated[str, Form()] = "",
    replace: Annotated[bool, Form(description="save as a new version if the ID already exists")] = False,
):
    acl = _acl(user, AccessRequest(classification=classification, allowed_roles=_split(allowed_roles),
                                   allowed_users=_split(allowed_users)))
    if acl.classification > user.clearance:  # before spending time on the file
        raise Forbidden("cannot create a document above your own clearance")
    name = file.filename or "upload"
    stem = PurePath(name).stem
    doc_id = doc_id or slugify(stem)
    if not replace and s.documents.acl(user.tenant_id, doc_id) is not None:
        raise Conflict(f"a document with ID {doc_id!r} already exists")
    limit = s.settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise Invalid(f"file is larger than {s.settings.max_upload_mb} MB")
    doc = _document(doc_id, title.strip() or stem, extract_text(name, data), acl)
    return s.documents.save(user, doc, f"Uploaded {name}", f"upload:{PurePath(name).suffix.lower().lstrip('.')}")


def _split(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


@router.get("/{doc_id}")
def read_document(doc_id: str, user: CurrentUser, s: Svc):
    return s.documents.read(user, doc_id)


@router.put("/{doc_id}/access")
def set_access(doc_id: str, body: AccessRequest, user: Admin, s: Svc):
    return s.documents.set_access(user, doc_id, _acl(user, body))


@router.put("/{doc_id}/lifecycle", status_code=204)
def set_lifecycle(doc_id: str, body: Lifecycle, user: Admin, s: Svc):
    if s.directory.get(user.tenant_id, body.owner) is None:
        raise Invalid(f"{body.owner!r} is not an active user")
    s.documents.set_lifecycle(user, doc_id, body.owner, body.review_by.isoformat() if body.review_by else None)


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: str, user: Admin, s: Svc):
    s.documents.delete(user, doc_id)


@router.get("/{doc_id}/versions")
def versions(doc_id: str, user: Admin, s: Svc):
    return s.documents.versions(user, doc_id)


@router.get("/{doc_id}/versions/{version}")
def read_version(doc_id: str, version: int, user: Admin, s: Svc):
    return s.documents.read_version(user, doc_id, version)


@router.post("/{doc_id}/versions/{version}/restore")
def restore_version(doc_id: str, version: int, user: Admin, s: Svc):
    return s.documents.restore(user, doc_id, version)
