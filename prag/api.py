"""HTTP API + web UI. Identity comes from the X-API-Key header only; request
bodies cannot carry roles, tenant or clearance (extra fields are rejected).

No `from __future__ import annotations` here: FastAPI must resolve the
closure-local dependencies in the Annotated[...] hints at definition time."""
import sys
from pathlib import Path

if __package__ in (None, ""):  # allow `python prag/cli.py` as well as `python -m prag.cli`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "prag"
import logging
import time
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .models import AccessControl, Classification, Document, User
from .policy import can_access
from .services import Services, build_services
from .llm import LLMError
from .store import StoreLockedError

log = logging.getLogger("prag.api")
DIST_DIR = Path(__file__).parent / "static" / "dist"


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)


class DocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # note: no tenant_id field; it comes from the caller
    doc_id: str
    title: str
    text: str = Field(min_length=1)
    classification: str
    allowed_roles: list[str] = Field(default_factory=list)
    allowed_users: list[str] = Field(default_factory=list)


def _user_json(u: User) -> dict:
    return {"user_id": u.user_id, "tenant_id": u.tenant_id, "roles": sorted(u.roles), "clearance": u.clearance.label}


def create_app(services: Services | None = None) -> FastAPI:
    app = FastAPI(title="Permission-aware multi-tenant RAG")
    app.state.services = services

    def svc(request: Request) -> Services:
        if request.app.state.services is None:
            try:
                request.app.state.services = build_services()
            except StoreLockedError as e:
                raise HTTPException(503, str(e)) from e
        return request.app.state.services

    def current_user(s: Annotated[Services, Depends(svc)], x_api_key: Annotated[str | None, Header()] = None) -> User:
        user = s.directory.authenticate(x_api_key)
        if user is None:
            raise HTTPException(401, "invalid or missing API key")
        return user

    def require_role(*roles: str):
        def dep(user: Annotated[User, Depends(current_user)]) -> User:
            if not user.roles & set(roles):
                raise HTTPException(403, f"requires one of roles {sorted(roles)}")
            return user
        return dep

    def require_demo(s: Annotated[Services, Depends(svc)]) -> Services:
        if not s.settings.demo_mode:
            raise HTTPException(404, "demo mode disabled (set PRAG_DEMO_MODE=1)")
        return s

    # --- UI ------------------------------------------------------------------
    # React build (web/ -> prag/static/dist). Build with: cd web && npm install && npm run build
    if (DIST_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def ui():
        index = DIST_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        return HTMLResponse("<h2>UI not built</h2><p>Run <code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code>, "
                            "or start with <code>start.bat</code>. The API is up: see <a href='/docs'>/docs</a>.</p>")

    @app.get("/health")
    def health(s: Annotated[Services, Depends(svc)]):
        def probe(obj) -> dict:
            try:
                return obj.health()
            except Exception as e:  # noqa: BLE001 - surfaced to the UI, not raised
                return {"ok": False, "detail": f"{type(e).__name__}: {e}"}
        return {"llm": probe(s.llm), "embeddings": probe(s.embedder), "demo_mode": s.settings.demo_mode,
                "top_k": s.settings.top_k}

    # --- RAG -----------------------------------------------------------------
    @app.get("/me")
    def me(user: Annotated[User, Depends(current_user)]):
        return _user_json(user)

    @app.post("/query")
    def query(body: QueryRequest, user: Annotated[User, Depends(current_user)], s: Annotated[Services, Depends(svc)]):
        t0 = time.perf_counter()
        try:
            ans = s.pipeline.ask(user, body.question)
        except LLMError as e:  # audit entry with status=error was already written
            raise HTTPException(503, str(e)) from e
        except Exception as e:
            log.exception("query failed")
            raise HTTPException(500, f"internal error ({type(e).__name__}); see server log") from e
        return {"request_id": ans.request_id, "answer": ans.answer, "sources": ans.sources, "model": ans.model,
                "provider": s.llm.provider if ans.model else None,
                "filter": ans.filter, "blocked": ans.blocked,
                "latency_ms": round((time.perf_counter() - t0) * 1000), "user": _user_json(user)}

    @app.post("/documents", status_code=201)
    def upsert_document(body: DocumentRequest, user: Annotated[User, Depends(require_role("admin"))],
                        s: Annotated[Services, Depends(svc)]):
        try:
            acl = AccessControl(
                tenant_id=user.tenant_id,  # always the caller's tenant
                classification=Classification.parse(body.classification),
                allowed_roles=frozenset(body.allowed_roles),
                allowed_users=frozenset(body.allowed_users),
            )
            doc = Document(doc_id=body.doc_id, title=body.title, text=body.text, acl=acl)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if acl.classification > user.clearance:
            raise HTTPException(403, "cannot create a document above your own clearance")
        n = s.store.upsert_document(doc)
        s.audit.record("doc.upsert", user.tenant_id, user.user_id, uuid.uuid4().hex,
                       doc_id=doc.doc_id, classification=acl.classification.label,
                       allowed_roles=sorted(acl.allowed_roles), allowed_users=sorted(acl.allowed_users), chunks=n)
        return {"doc_id": doc.doc_id, "chunks": n}

    @app.get("/audit")
    def audit(user: Annotated[User, Depends(require_role("auditor"))], s: Annotated[Services, Depends(svc)],
              user_id: str | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 50):
        return s.audit.entries(user.tenant_id, user_id=user_id, limit=limit)  # own tenant only

    @app.get("/audit/verify")
    def audit_verify(_: Annotated[User, Depends(require_role("auditor"))], s: Annotated[Services, Depends(svc)]):
        return s.audit.verify()

    # --- demo-only helpers (PRAG_DEMO_MODE=1) --------------------------------
    @app.get("/demo/users")
    def demo_users(s: Annotated[Services, Depends(require_demo)]):
        return [{**_user_json(u), "api_key": key} for u, key in s.directory.demo_credentials()]

    @app.get("/demo/matrix")
    def demo_matrix(s: Annotated[Services, Depends(require_demo)]):
        users = s.directory.all_users()
        docs = []
        for tenant in sorted({u.tenant_id for u in users}):
            for doc_id, title, acl, chunks in s.store.list_documents(tenant):
                docs.append({"doc_id": doc_id, "title": title, "tenant_id": tenant, "chunks": chunks,
                             "classification": acl.classification.label,
                             "allowed_roles": sorted(acl.allowed_roles), "allowed_users": sorted(acl.allowed_users),
                             "access": {f"{u.tenant_id}/{u.user_id}": can_access(u, acl) for u in users}})
        return {"users": [_user_json(u) for u in users], "documents": docs}

    return app


app = create_app()


if __name__ == "__main__":  # `python prag/api.py` -> UI on http://127.0.0.1:8000 in demo mode
    import os

    import uvicorn

    os.environ.setdefault("PRAG_DEMO_MODE", "1")
    uvicorn.run("prag.api:app", host="127.0.0.1", port=int(os.getenv("PRAG_PORT", "8000")))
