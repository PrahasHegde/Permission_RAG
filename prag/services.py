from __future__ import annotations

import logging
from dataclasses import dataclass

from .background import AuditForwarder, Worker, purge_conversations, purge_demo
from .access_requests import AccessRequestService
from .audit import AuditLog
from .config import BASE_DIR, MODEL_CANDIDATES, Settings
from .conversations import ConversationService
from .db import Database
from .documents import DocumentService
from .embeddings import BuiltinEmbedder, CachedEmbedder, OpenAICompatEmbedder
from .engine import is_postgres
from .errors import SetupError
from .identity import Directory
from .ingest import load_documents
from .llm import LLM, Embedder, OllamaEmbedder, OllamaLLM, OpenAICompatLLM
from .pipeline import RAGPipeline
from .quota import DailyQuota
from .security import RateLimiter
from .sso import SSOService, load_providers
from .store import VectorStore
from .workspace import WorkspaceService

log = logging.getLogger("prag.services")


@dataclass
class Services:
    settings: Settings
    directory: Directory
    store: VectorStore
    audit: AuditLog
    pipeline: RAGPipeline
    embedder: Embedder
    llm: LLM
    db: Database
    documents: DocumentService
    conversations: ConversationService
    access_requests: AccessRequestService
    question_limiter: RateLimiter
    login_limiter: RateLimiter
    workspaces: WorkspaceService
    sso: SSOService
    worker: Worker
    quota: DailyQuota | None  # public demo only


def build_llm(s: Settings) -> LLM:
    if s.llm_provider == "ollama":
        return OllamaLLM(s.llm_model, s.ollama_host)
    missing = [n for n, v in (("API key", s.llm_api_key), ("LLM_MODEL", s.llm_model), ("LLM_BASE_URL", s.llm_base_url)) if not v]
    if missing:
        raise SetupError(f"LLM_PROVIDER={s.llm_provider} needs {', '.join(missing)} in .env (see .env.example)")
    candidates = [] if s.llm_model_pinned else MODEL_CANDIDATES.get(s.llm_provider, [])
    return OpenAICompatLLM(s.llm_provider, s.llm_base_url, s.llm_api_key, s.llm_model,  # type: ignore[arg-type]
                           fallback_models=candidates)


def build_embedder(s: Settings, db: Database) -> Embedder:
    if s.embed_provider == "ollama":
        return OllamaEmbedder(s.embed_model, s.ollama_host)
    if s.embed_provider == "builtin":
        return BuiltinEmbedder(BASE_DIR / "data" / "models")
    if not (s.embed_api_key and s.embed_model and s.embed_base_url):
        raise SetupError(f"PRAG_EMBED_PROVIDER={s.embed_provider} needs PRAG_EMBED_BASE_URL, PRAG_EMBED_API_KEY and PRAG_EMBED_MODEL")
    return CachedEmbedder(OpenAICompatEmbedder(s.embed_provider, s.embed_base_url, s.embed_api_key, s.embed_model), db)


def _check(s: Settings) -> None:
    if s.serverless and not is_postgres(s.app_db):
        raise SetupError("There is no database yet. In the Vercel project, open Storage, create a Neon database, connect it to this project "
                         "so that DATABASE_URL is set, then redeploy.")
    if s.serverless and s.llm_provider == "ollama":
        raise SetupError("There is no language model yet. In the Vercel project, add the environment variable GROQ_API_KEY, then redeploy.")
    if is_postgres(s.app_db) and not s.qdrant_url and not s.public_demo:
        # Other processes wouldn't notice a revoked permission in an index that lives in this one's memory.
        raise SetupError("PostgreSQL needs PRAG_QDRANT_URL as well, unless PRAG_PUBLIC_DEMO=1")


def build_services(settings: Settings | None = None, embedder: Embedder | None = None, llm: LLM | None = None,
                   namespace: str = "") -> Services:
    s = settings or Settings.from_env()
    _check(s)
    llm = llm or build_llm(s)
    db = Database(s.app_db)
    embedder = embedder or build_embedder(s, db)
    store = VectorStore(s.index_dir, embedder, url=s.qdrant_url, namespace=namespace, api_key=s.qdrant_api_key)
    audit = AuditLog(s.audit_db)
    directory = Directory(db, s.session_hours)
    with db.startup_lock():
        if s.demo_mode or directory.is_empty():
            directory.seed_from_yaml(s.users_file, with_keys=s.demo_mode)
    if not s.demo_mode and any(directory.authenticate(k) for k in Directory.seed_keys(s.users_file)):
        log.warning("the demo API keys from %s still work here because demo mode was used on this database; "
                    "disable them with `python -m prag.cli users revoke-seed-keys`", s.users_file)
    documents = DocumentService(db, store, audit)
    if adopted := documents.adopt_indexed():
        log.info("registered %d document(s) found in the index", adopted)
    documents.scan_missing()
    if s.public_demo:  # its documents are the sample files, and its index may live in memory only
        with db.startup_lock():
            for doc in load_documents(s.docs_dir):
                documents.import_file_document(doc)
        documents.reindex(missing_only=True)
    workspaces = WorkspaceService(db)
    jobs = [("retention", 3600, lambda: purge_conversations(db, workspaces, audit))]
    if s.public_demo:
        jobs.append(("demo clean-up", 3600, lambda: purge_demo(db)))
    if s.audit_webhook_url:
        if len(s.audit_webhook_secret) < 16:
            raise SetupError("PRAG_AUDIT_WEBHOOK_URL needs PRAG_AUDIT_WEBHOOK_SECRET (16 characters or more)")
        jobs.append(("audit forwarding", 15, AuditForwarder(audit, db, s.audit_webhook_url, s.audit_webhook_secret).run))
    pipeline = RAGPipeline(store, llm, audit, top_k=s.top_k, audit_store_answer=s.audit_store_answer,
                           min_similarity=s.min_similarity, lexical_max_chunks=s.lexical_max_chunks,
                           should_mask=workspaces.should_mask)
    return Services(
        settings=s,
        directory=directory,
        store=store,
        audit=audit,
        pipeline=pipeline,
        embedder=embedder,
        llm=llm,
        db=db,
        documents=documents,
        conversations=ConversationService(db, documents, pipeline),
        access_requests=AccessRequestService(db, directory, documents),
        question_limiter=RateLimiter(s.rate_limit_per_minute, 60),
        login_limiter=RateLimiter(8, 300),
        workspaces=workspaces,
        sso=SSOService(db, directory, load_providers(s.sso_file)),
        worker=Worker(jobs),  # started by the web server only; on Vercel, GET /cron runs the jobs
        quota=DailyQuota(db, s.daily_questions, s.daily_questions_per_visitor) if s.public_demo else None,
    )
