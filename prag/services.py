from __future__ import annotations

from dataclasses import dataclass

from .audit import AuditLog
from .config import MODEL_CANDIDATES, Settings
from .identity import Directory
from .llm import LLM, Embedder, OllamaEmbedder, OllamaLLM, OpenAICompatLLM
from .pipeline import RAGPipeline
from .store import VectorStore


@dataclass
class Services:
    settings: Settings
    directory: Directory
    store: VectorStore
    audit: AuditLog
    pipeline: RAGPipeline
    embedder: Embedder
    llm: LLM


def build_llm(s: Settings) -> LLM:
    if s.llm_provider == "ollama":
        return OllamaLLM(s.llm_model, s.ollama_host)
    missing = [n for n, v in (("API key", s.llm_api_key), ("LLM_MODEL", s.llm_model), ("LLM_BASE_URL", s.llm_base_url)) if not v]
    if missing:
        raise ValueError(f"LLM_PROVIDER={s.llm_provider} needs {', '.join(missing)} in .env (see .env.example)")
    candidates = [] if s.llm_model_pinned else MODEL_CANDIDATES.get(s.llm_provider, [])
    return OpenAICompatLLM(s.llm_provider, s.llm_base_url, s.llm_api_key, s.llm_model,  # type: ignore[arg-type]
                           fallback_models=candidates)


def build_services(settings: Settings | None = None, embedder: Embedder | None = None, llm: LLM | None = None,
                   namespace: str = "") -> Services:
    s = settings or Settings.from_env()
    embedder = embedder or OllamaEmbedder(s.embed_model, s.ollama_host)
    llm = llm or build_llm(s)
    store = VectorStore(s.index_dir, embedder, url=s.qdrant_url, namespace=namespace)
    audit = AuditLog(s.audit_db)
    return Services(
        settings=s,
        directory=Directory.from_yaml(s.users_file),
        store=store,
        audit=audit,
        pipeline=RAGPipeline(store, llm, audit, top_k=s.top_k, audit_store_answer=s.audit_store_answer),
        embedder=embedder,
        llm=llm,
    )
