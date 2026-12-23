"""HTTP API + web UI. Identity comes from the session cookie or the X-API-Key header only;
request bodies cannot carry roles, tenant or clearance (extra fields are rejected)."""
import sys
from pathlib import Path

if __package__ in (None, ""):  # allow `python prag/api.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "prag"
import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .deps import Svc
from .errors import AppError, RateLimited
from .llm import LLMError
from .middleware import SecurityMiddleware
from .routes import admin, auth, chat, demo, documents
from .services import Services
from .visitor import VisitorMiddleware

DIST_DIR = Path(__file__).parent / "static" / "dist"


def create_app(services: Services | None = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if services is None and app.state.services is not None:  # only close what we opened
            app.state.services.worker.stop()
            app.state.services.store.close()

    app = FastAPI(title="Permission-aware multi-tenant RAG", version="1.0.0", lifespan=lifespan)
    app.state.services = services  # built on the first request when None
    settings = services.settings if services else Settings.from_env()
    if settings.public_demo:
        app.add_middleware(VisitorMiddleware, secure=settings.serverless)
    app.add_middleware(SecurityMiddleware, get_settings=lambda: settings)

    @app.exception_handler(AppError)
    def app_error(_: Request, e: AppError):
        headers = {"Retry-After": str(e.retry_after)} if isinstance(e, RateLimited) else None
        return JSONResponse({"detail": str(e)}, status_code=e.status, headers=headers)

    @app.exception_handler(LLMError)  # e.g. the embedding model is down while indexing
    def llm_error(_: Request, e: LLMError):
        return JSONResponse({"detail": str(e)}, status_code=503)

    for module in (auth, chat, documents, admin, demo):
        app.include_router(module.router)

    # React build (web/ -> prag/static/dist). Build with: cd web && npm install && npm run build
    if (DIST_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")

    @app.get("/theme.js", include_in_schema=False)
    def theme():
        return FileResponse(DIST_DIR / "theme.js", media_type="text/javascript")

    @app.get("/", include_in_schema=False)
    def ui():
        index = DIST_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        return HTMLResponse("<h2>UI not built</h2><p>Run <code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code>, "
                            "or start with <code>start.bat</code>. The API is up: see <a href='/docs'>/docs</a>.</p>")

    @app.get("/live", tags=["ops"])
    def live():
        """Is the process up? Doesn't touch models or the index."""
        return {"ok": True}

    @app.get("/health", tags=["ops"])
    def health(s: Svc):
        def probe(obj) -> dict:
            try:
                return obj.health()
            except Exception as e:  # noqa: BLE001 - surfaced to the UI, not raised
                return {"ok": False, "detail": f"{type(e).__name__}: {e}"}
        return {"llm": probe(s.llm), "embeddings": probe(s.embedder), "demo_mode": s.settings.demo_mode, "public_demo": s.settings.public_demo,
                "top_k": s.settings.top_k, "max_upload_mb": s.settings.max_upload_mb}

    @app.get("/cron", include_in_schema=False)
    def cron(request: Request, s: Svc):
        """Vercel calls this once a day (vercel.json) in place of the background thread."""
        expected = f"Bearer {s.settings.cron_secret}"
        if not s.settings.cron_secret or not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected.encode()):
            raise HTTPException(401, "not allowed")
        return s.worker.run_once()

    return app


app = create_app()


if __name__ == "__main__":  # `python prag/api.py` -> UI on http://127.0.0.1:8000 in demo mode
    import os

    import uvicorn

    os.environ.setdefault("PRAG_DEMO_MODE", "1")
    uvicorn.run("prag.api:app", host="127.0.0.1", port=int(os.getenv("PRAG_PORT", "8000")))
