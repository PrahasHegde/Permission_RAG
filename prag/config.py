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
    audit_db: Path
    ollama_host: str
    llm_provider: str  # "ollama" | "groq" | "openrouter" | "openai_compatible"
    llm_model: str
    llm_base_url: str | None
    llm_api_key: str | None
    llm_model_pinned: bool  # True when LLM_MODEL was set explicitly (never auto-substituted)
    embed_model: str
    top_k: int
    audit_store_answer: bool
    demo_mode: bool  # exposes demo user API keys + access matrix to the UI. Never enable in production.

    @classmethod
    def from_env(cls) -> "Settings":
        storage = Path(os.getenv("PRAG_STORAGE_DIR", BASE_DIR / "storage"))
        provider, model, base_url, key = _resolve_llm()
        return cls(
            users_file=Path(os.getenv("PRAG_USERS_FILE", BASE_DIR / "data" / "users.yaml")),
            docs_dir=Path(os.getenv("PRAG_DOCS_DIR", BASE_DIR / "data" / "docs")),
            index_dir=storage / "qdrant",
            qdrant_url=os.getenv("PRAG_QDRANT_URL") or None,
            audit_db=storage / "audit.db",
            ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434"),
            llm_provider=provider,
            llm_model=model,
            llm_base_url=base_url,
            llm_api_key=key,
            llm_model_pinned=bool(os.getenv("LLM_MODEL") or os.getenv("PRAG_LLM_MODEL")),
            embed_model=os.getenv("PRAG_EMBED_MODEL", "nomic-embed-text"),
            top_k=int(os.getenv("PRAG_TOP_K", "5")),
            audit_store_answer=_bool(os.getenv("PRAG_AUDIT_STORE_ANSWER")),
            demo_mode=_bool(os.getenv("PRAG_DEMO_MODE")),
        )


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
