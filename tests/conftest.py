from __future__ import annotations

import hashlib
import math
import re
from dataclasses import replace
from pathlib import Path

import pytest

from prag.config import BASE_DIR, Settings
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

    def health(self):
        return {"provider": self.provider, "model": self.model, "hosted": False, "ok": True, "detail": None}

    def prompt_text(self) -> str:
        return "\n".join(m["content"] for call in self.calls for m in call)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return replace(
        Settings.from_env(),
        users_file=BASE_DIR / "data" / "users.yaml",
        docs_dir=BASE_DIR / "data" / "docs",
        index_dir=None,  # in-memory Qdrant
        qdrant_url=None,
        audit_db=tmp_path / "audit.db",
        top_k=5,
        demo_mode=False,
    )


@pytest.fixture
def llm() -> RecordingLLM:
    return RecordingLLM()


@pytest.fixture
def services(settings, llm):
    s = build_services(settings, embedder=FakeEmbedder(), llm=llm)
    for doc in load_documents(settings.docs_dir):
        s.store.upsert_document(doc)
    return s
