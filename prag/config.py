from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)  # real environment variables win over .env

# OpenAI-compatible hosts of open-weight models. Free tiers change; check provider docs.
PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    # Free tier, no credit card: https://console.groq.com/keys
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "qwen/qwen3.8-27b"},
    # Free models carry a ":free" suffix; the lineup changes often, so LLM_MODEL must be set.
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": ""},
    "openai_compatible": {"base_url": "", "model": ""},  # vLLM, Together, LM Studio, etc.
}


# Open-weight models tried in order when LLM_MODEL isn't set. Hosts retire models over time
# (Groq dropped the Llama 3.x chat models), so the first one the account offers is used.
MODEL_CANDIDATES: dict[str, list[str]] = {
    "groq": ["qwen/qwen3.8-27b", "openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b"],
}


def _bool(v: str | None) -> bool:
    return (v or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    users_file: Path
    docs_dir: Path
    index_dir: Path | None  # embedded Qdrant folder; None = in-memory
    qdrant_url: str | None  # use a Qdrant server instead of the embedded store
    qdrant_api_key: str | None
    audit_db: Path | str  # a file, or a postgresql:// URL
    app_db: Path | str  # accounts, documents, conversations; same choice
    ollama_host: str
    llm_provider: str  # "ollama" | "groq" | "openrouter" | "openai_compatible"
    llm_model: str
    llm_base_url: str | None
    llm_api_key: str | None
    llm_model_pinned: bool  # True when LLM_MODEL was set explicitly (never auto-substituted)
    embed_provider: str  # "ollama" | "builtin" | "openai_compatible"
    embed_model: str
    embed_base_url: str
    embed_api_key: str
    top_k: int
    audit_store_answer: bool
    demo_mode: bool  # exposes demo user API keys + access matrix to the UI. Never enable in production.
    public_demo: bool  # demo mode made safe for strangers: read-only, visitors kept apart, daily limits
    daily_questions: int  # public demo only: for everyone together
    daily_questions_per_visitor: int  # public demo only: per network address
    serverless: bool  # on Vercel: no background thread, HTTPS and client address come from the platform
    cron_secret: str
    min_similarity: float  # chunks less similar than this never reach the prompt
    lexical_max_chunks: int  # keyword search is skipped for users who can read more chunks than this
    session_hours: float
    rate_limit_per_minute: int  # questions per user; 0 disables
    max_upload_mb: int
    sso_file: Path
    public_url: str | None  # e.g. https://rag.example.com; needed for SSO behind a proxy that changes Host
    audit_webhook_url: str | None
    audit_webhook_secret: str
    allowed_origins: tuple[str, ...]  # extra origins allowed to send writes, e.g. behind a proxy

    @classmethod
    def from_env(cls) -> "Settings":
        storage = Path(os.getenv("PRAG_STORAGE_DIR", BASE_DIR / "storage"))
        provider, model, base_url, key = _resolve_llm()
        serverless = bool(os.getenv("VERCEL"))
        embed_provider, embed_model, embed_url, embed_key = _resolve_embedder(serverless)
        # DATABASE_URL is what Vercel's Postgres integrations set. Elsewhere it could belong to another program.
        database = os.getenv("PRAG_DATABASE_URL") or (serverless and (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL"))) or None
        public_demo = _bool(os.getenv("PRAG_PUBLIC_DEMO"))
        return cls(
            users_file=Path(os.getenv("PRAG_USERS_FILE", BASE_DIR / "data" / "users.yaml")),
            docs_dir=Path(os.getenv("PRAG_DOCS_DIR", BASE_DIR / "data" / "docs")),
            index_dir=None if database or serverless else storage / "qdrant",
            qdrant_url=os.getenv("PRAG_QDRANT_URL") or None,
            qdrant_api_key=os.getenv("PRAG_QDRANT_API_KEY") or None,
            audit_db=database or storage / "audit.db",
            app_db=database or storage / "app.db",
            ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434"),
            llm_provider=provider,
            llm_model=model,
            llm_base_url=base_url,
            llm_api_key=key,
            llm_model_pinned=bool(os.getenv("LLM_MODEL") or os.getenv("PRAG_LLM_MODEL")),
            embed_provider=embed_provider,
            embed_model=embed_model,
            embed_base_url=embed_url,
            embed_api_key=embed_key,
            top_k=int(os.getenv("PRAG_TOP_K", "5")),
            audit_store_answer=_bool(os.getenv("PRAG_AUDIT_STORE_ANSWER")),
            demo_mode=public_demo or _bool(os.getenv("PRAG_DEMO_MODE")),
            public_demo=public_demo,
            daily_questions=int(os.getenv("PRAG_DAILY_QUESTIONS", "300")),
            daily_questions_per_visitor=int(os.getenv("PRAG_DAILY_QUESTIONS_PER_VISITOR", "40")),
            serverless=serverless,
            cron_secret=os.getenv("CRON_SECRET", ""),
            min_similarity=float(os.getenv("PRAG_MIN_SIMILARITY") or _default_cutoff(embed_model)),
            lexical_max_chunks=int(os.getenv("PRAG_LEXICAL_MAX_CHUNKS", "5000")),
            session_hours=float(os.getenv("PRAG_SESSION_HOURS", "12")),
            rate_limit_per_minute=int(os.getenv("PRAG_RATE_LIMIT_PER_MINUTE", "30")),
            max_upload_mb=int(os.getenv("PRAG_MAX_UPLOAD_MB", "20")),
            sso_file=Path(os.getenv("PRAG_SSO_FILE", BASE_DIR / "data" / "sso.yaml")),
            public_url=(os.getenv("PRAG_PUBLIC_URL") or "").rstrip("/") or None,
            audit_webhook_url=os.getenv("PRAG_AUDIT_WEBHOOK_URL") or None,
            audit_webhook_secret=os.getenv("PRAG_AUDIT_WEBHOOK_SECRET", ""),
            allowed_origins=tuple(o.strip().rstrip("/") for o in os.getenv("PRAG_ALLOWED_ORIGINS", "").split(",") if o.strip()),
        )


def _resolve_embedder(serverless: bool) -> tuple[str, str, str, str]:
    """(provider, model, base URL, key). Local Ollama unless told otherwise, or on Vercel, where it can't run."""
    provider = (os.getenv("PRAG_EMBED_PROVIDER") or ("builtin" if serverless else "ollama")).strip().lower()
    model = os.getenv("PRAG_EMBED_MODEL")
    if provider == "ollama":
        return provider, model or "nomic-embed-text", "", ""
    if provider == "builtin":
        return provider, "bge-small-en-v1.5", "", ""
    if provider == "openai_compatible":
        return provider, model or "", os.getenv("PRAG_EMBED_BASE_URL", ""), os.getenv("PRAG_EMBED_API_KEY", "")
    raise ValueError(f"unknown PRAG_EMBED_PROVIDER {provider!r}; use ollama, builtin or openai_compatible")


def _default_cutoff(embed_model: str) -> float:
    """Similarity scales differ per model. For nomic-embed-text, right answers on the sample
    documents scored 0.45-0.80 and unrelated questions 0.43-0.55. The ranges overlap, so the
    default only drops clear misses: losing a right answer is worse than an extra passage."""
    if "qwen3-embedding" in embed_model:  # right answers 0.40-0.71, unrelated questions below 0.19, wrong documents up to 0.36
        return 0.35
    if "bge-small-en" in embed_model:  # right answers 0.56-0.79, unrelated questions below 0.50, wrong documents up to 0.64
        return 0.5
    return 0.44 if "nomic-embed-text" in embed_model else 0.0


def _resolve_llm() -> tuple[str, str, str | None, str | None]:
    """LLM_PROVIDER=auto (default): use Groq when GROQ_API_KEY/LLM_API_KEY is set, else local Ollama."""
    provider = (os.getenv("LLM_PROVIDER") or "auto").strip().lower()
    key = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY") or os.getenv("OPENROUTER_API_KEY") or None
    if provider == "auto":
        if os.getenv("GROQ_API_KEY") or (key and not os.getenv("OPENROUTER_API_KEY")):
            provider = "groq"
        elif os.getenv("OPENROUTER_API_KEY"):
            provider = "openrouter"
        else:
            provider = "ollama"
    if provider == "ollama":
        return "ollama", os.getenv("LLM_MODEL") or os.getenv("PRAG_LLM_MODEL") or "qwen2.5:7b", None, None
    if provider not in PROVIDER_PRESETS:
        raise ValueError(f"unknown LLM_PROVIDER {provider!r}; use ollama, groq, openrouter or openai_compatible")
    if provider == "groq":
        key = os.getenv("GROQ_API_KEY") or os.getenv("LLM_API_KEY")
    elif provider == "openrouter":
        key = os.getenv("OPENROUTER_API_KEY") or os.getenv("LLM_API_KEY")
    preset = PROVIDER_PRESETS[provider]
    return (provider, os.getenv("LLM_MODEL") or preset["model"],
            os.getenv("LLM_BASE_URL") or preset["base_url"], key)
