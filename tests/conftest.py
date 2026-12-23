from __future__ import annotations

import hashlib
import math
import os
import re
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

# Results must not depend on the developer's .env. Empty values win over it and count as "not set".
for _name in ("LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY", "LLM_BASE_URL", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
    os.environ[_name] = ""

from prag.config import BASE_DIR, Settings
from prag.db import Database
from prag.identity import Directory
from prag.ingest import load_documents
from prag.services import build_services


class FakeEmbedder:
    """Deterministic hashed bag-of-words embeddings: no model download, still roughly semantic."""

    dim = 256

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        v[0] = 0.01  # avoid zero vectors
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v))
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


class RecordingLLM:
    """Records every prompt so tests can assert exactly what reached the model."""

    model = "fake-llm"
    provider = "fake"
    hosted = False

    def __init__(self):
        self.calls: list[list[dict[str, str]]] = []

    def generate(self, messages):
        self.calls.append(messages)
        return "fake answer"

    def stream(self, messages):
        self.calls.append(messages)
        yield from ["fake ", "answer"]

    def health(self):
        return {"provider": self.provider, "model": self.model, "hosted": False, "ok": True, "detail": None}

    def prompt_text(self) -> str:
        return "\n".join(m["content"] for call in self.calls for m in call)


@pytest.fixture
def database(tmp_path):
    """Where a test keeps its data: SQLite files, or a fresh PostgreSQL schema if PRAG_TEST_DATABASE_URL is set."""
    url = os.getenv("PRAG_TEST_DATABASE_URL")
    if not url:
        yield lambda name: tmp_path / f"{name}.db"
        return
    import psycopg
    schema = f"t_{uuid.uuid4().hex}"
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        yield lambda name: f"{url}?options=-csearch_path%3D{schema}"
        c.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def settings(database, monkeypatch) -> Settings:
    monkeypatch.setattr("prag.services._check", lambda s: None)  # PostgreSQL with an index in memory is fine for one process
    return replace(
        Settings.from_env(),
        users_file=BASE_DIR / "data" / "users.yaml",
        docs_dir=BASE_DIR / "data" / "docs",
        index_dir=None,  # in-memory Qdrant
        qdrant_url=None,
        serverless=False,
        public_demo=False,
        audit_db=database("audit"),
        app_db=database("app"),
        min_similarity=0.0,  # the fake embedder's scores aren't comparable to a real model's
        rate_limit_per_minute=0,
        top_k=5,
        demo_mode=False,
    )


@pytest.fixture
def llm() -> RecordingLLM:
    return RecordingLLM()


@pytest.fixture
def services(settings, llm):
    Directory(Database(settings.app_db)).seed_from_yaml(settings.users_file, with_keys=True)  # normally demo mode only
    s = build_services(settings, embedder=FakeEmbedder(), llm=llm)
    for doc in load_documents(settings.docs_dir):
        s.documents.import_file_document(doc)
    return s
