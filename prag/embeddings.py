"""Embeddings without Ollama: a small model inside this process, or a hosted OpenAI-compatible API.

Only the hosted one sends document text to another machine."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import httpx

from .bge import BGE
from .db import Database
from .llm import Embedder, LLMError, _error_text, _retry_after

# Qwen3 embedding models expect an instruction in front of questions, but not of documents.
_QWEN_QUERY = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"


class BuiltinEmbedder:
    """bge-small-en-v1.5 on the CPU, from the files in data/models. No key, no other service. English only."""

    model = "bge-small-en-v1.5"
    _QUERY = "Represent this sentence for searching relevant passages: "

    def __init__(self, models_dir: Path):
        self._bge = BGE(models_dir / self.model)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._bge.embed(t).tolist() for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([self._QUERY + text])[0]

    def health(self) -> dict[str, Any]:
        return {"provider": "builtin", "model": self.model, "ok": True, "detail": None}


class OpenAICompatEmbedder:
    def __init__(self, provider: str, base_url: str, api_key: str, model: str, batch_size: int = 32, http: httpx.Client | None = None):
        self.provider, self.model, self.url, self.batch_size = provider, model, base_url.rstrip("/") + "/embeddings", batch_size
        self._http = http or httpx.Client(timeout=30)
        self._headers = {"Authorization": f"Bearer {api_key}"}
        name = model.lower()
        self._doc_prefix = "search_document: " if "nomic" in name else ""
        self._query_prefix = "search_query: " if "nomic" in name else _QWEN_QUERY if "qwen3" in name else ""
        self._error: str | None = None

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        try:
            for i in range(0, len(texts), self.batch_size):
                out.extend(self._post(texts[i : i + self.batch_size]))
        except LLMError as e:
            self._error = str(e)
            raise
        self._error = None
        return out

    def _post(self, batch: list[str]) -> list[list[float]]:
        for attempt in range(3):
            try:
                r = self._http.post(self.url, headers=self._headers, json={"model": self.model, "input": batch})
            except httpx.HTTPError as e:
                raise LLMError(f"Could not reach the embedding service ({type(e).__name__}).") from e
            if (r.status_code == 429 or r.status_code >= 500) and attempt < 2 and _retry_after(r) <= 10:
                time.sleep(_retry_after(r))
                continue
            if r.status_code in (401, 403):
                raise LLMError("The embedding service rejected the API key.")
            if r.status_code != 200:
                raise LLMError(f"Embedding service error {r.status_code}: {_error_text(r)}")
            data = sorted(r.json()["data"], key=lambda d: d["index"])
            if len(data) != len(batch):
                raise LLMError("The embedding service returned an incomplete answer.")
            return [d["embedding"] for d in data]
        raise AssertionError("unreachable")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([self._doc_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._query_prefix + text])[0]

    def health(self) -> dict[str, Any]:
        """Reports the last call instead of making a billed one."""
        return {"provider": self.provider, "model": self.model, "ok": self._error is None, "detail": self._error}


class CachedEmbedder:
    """Remembers document vectors in the database, so a new process can rebuild its index without the API."""

    def __init__(self, inner: Embedder, db: Database):
        self.inner, self.db = inner, db

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        keys = [hashlib.sha256(f"{self.inner.model}\n{t}".encode()).hexdigest() for t in texts]
        found = {}
        if keys:
            rows = self.db.all(f"SELECT key, vector FROM embeddings WHERE key IN ({','.join('?' * len(keys))})", *keys)
            found = {r["key"]: json.loads(r["vector"]) for r in rows}
        missing = {k: t for k, t in zip(keys, texts) if k not in found}
        if missing:
            found |= dict(zip(missing, self.inner.embed_documents(list(missing.values()))))
            with self.db.tx() as c:
                for k in missing:
                    c.execute("INSERT INTO embeddings (key, vector) VALUES (?,?) ON CONFLICT (key) DO NOTHING", (k, json.dumps(found[k])))
        return [found[k] for k in keys]

    def embed_query(self, text: str) -> list[float]:
        return self.inner.embed_query(text)

    def health(self) -> dict[str, Any]:
        return self.inner.health()
