"""Vector store (Qdrant) with permission-filtered retrieval.

Tenant isolation is physical (one Qdrant collection per tenant) AND logical
(tenant_id is part of every query filter). Row-level access is enforced by a
payload filter compiled from the user's identity, so unauthorized chunks are
excluded inside the index, before similarity ranking.

Runs Qdrant in-process (embedded, persisted to a folder) by default. Set
PRAG_QDRANT_URL to use a Qdrant server instead: same code, and multiple
processes (API workers, ingestion jobs) can then share the index.
"""
from __future__ import annotations

import threading
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client import models as qm

from .chunking import chunk_text
from .llm import Embedder
from .models import AccessControl, Document, RetrievedChunk, User, check_ident
from .policy import acl_from_payload, acl_to_payload, build_retrieval_filter

_ID_NS = uuid.UUID("6f1c2a52-6d8e-4c39-9a51-7b3f0c2d9e10")


class StoreLockedError(RuntimeError):
    pass


def compile_filter(spec: dict[str, Any]) -> qm.Filter:
    """Translate policy.build_retrieval_filter() into a Qdrant payload filter."""
    return qm.Filter(
        must=[
            qm.FieldCondition(key="tenant_id", match=qm.MatchValue(value=spec["tenant_id"])),
            qm.FieldCondition(key="class_level", range=qm.Range(lte=spec["max_class_level"])),
            qm.Filter(should=[
                qm.FieldCondition(key="allowed_roles", match=qm.MatchAny(any=spec["roles_any"])),
                qm.FieldCondition(key="allowed_users", match=qm.MatchValue(value=spec["user_id"])),
            ]),
        ]
    )


def _chunk(p: dict[str, Any], distance: float) -> RetrievedChunk:
    return RetrievedChunk(chunk_id=p["chunk_id"], doc_id=p["doc_id"], title=p["title"], text=p["text"],
                          acl=acl_from_payload(p), distance=distance)  # cosine distance


class VectorStore:
    def __init__(self, path: Path | str | None, embedder: Embedder, url: str | None = None, namespace: str = "", api_key: str | None = None):
        self.remote = bool(url)
        if url:
            self.client = QdrantClient(url=url, api_key=api_key)
        elif path is None:
            self.client = QdrantClient(location=":memory:")
        else:
            Path(path).mkdir(parents=True, exist_ok=True)
            try:
                self.client = QdrantClient(path=str(path))
            except RuntimeError as e:  # embedded Qdrant allows one process per folder
                raise StoreLockedError(
                    f"The vector index at {path} is in use by another process (probably the running web server). "
                    "Stop the server first, add documents through the UI/API instead, "
                    "or run a Qdrant server and set PRAG_QDRANT_URL."
                ) from e
        self.embedder = embedder
        self.namespace = namespace
        self._embed_query = lru_cache(maxsize=256)(embedder.embed_query)  # a question is embedded once, not per search
        self._lock = threading.RLock()  # embedded Qdrant is not safe for concurrent writers

    def _name(self, tenant_id: str) -> str:
        return f"{self.namespace}tenant_{check_ident(tenant_id, 'tenant')}"

    def _ensure_collection(self, tenant_id: str, dim: int) -> str:
        name = self._name(tenant_id)
        if not self.client.collection_exists(name):
            self.client.create_collection(name, vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE))
            if self.remote:  # payload indexes speed up filtering on a Qdrant server; embedded mode ignores them
                for field, schema in (("tenant_id", qm.PayloadSchemaType.KEYWORD), ("doc_id", qm.PayloadSchemaType.KEYWORD),
                                      ("allowed_roles", qm.PayloadSchemaType.KEYWORD),
                                      ("allowed_users", qm.PayloadSchemaType.KEYWORD),
                                      ("class_level", qm.PayloadSchemaType.INTEGER)):
                    self.client.create_payload_index(name, field, schema)
        return name

    @staticmethod
    def _doc_filter(doc_id: str) -> qm.Filter:
        return qm.Filter(must=[qm.FieldCondition(key="doc_id", match=qm.MatchValue(value=doc_id))])

    def prepare(self, doc: Document) -> list[tuple[str, list[float]]]:
        """Chunk and embed a document without touching the index."""
        chunks = chunk_text(doc.text)
        vectors = self.embedder.embed_documents([f"{doc.title}\n\n{c}" for c in chunks]) if chunks else []
        return list(zip(chunks, vectors))

    def write(self, doc: Document, prepared: list[tuple[str, list[float]]]) -> int:
        """Replace a document's chunks. Old ones are deleted first so ACL changes take effect."""
        with self._lock:
            self.delete_document(doc.acl.tenant_id, doc.doc_id)
            if not prepared:
                return 0
            name = self._ensure_collection(doc.acl.tenant_id, len(prepared[0][1]))
            base = acl_to_payload(doc.acl)
            rev = uuid.uuid4().hex[:8]
            points = []
            for i, (text, vec) in enumerate(prepared):
                chunk_id = f"{doc.doc_id}::{i}"
                points.append(qm.PointStruct(
                    id=str(uuid.uuid5(_ID_NS, f"{doc.acl.tenant_id}/{chunk_id}/{rev}")),
                    vector=vec,
                    payload={**base, "doc_id": doc.doc_id, "title": doc.title, "chunk_id": chunk_id,
                             "chunk_index": i, "text": text},
                ))
            self.client.upsert(name, points=points, wait=True)
        return len(prepared)

    def upsert_document(self, doc: Document) -> int:
        """(Re)index a document directly. The app goes through DocumentService, which also keeps versions."""
        return self.write(doc, self.prepare(doc))

    def delete_document(self, tenant_id: str, doc_id: str) -> None:
        with self._lock:
            name = self._name(tenant_id)
            if self.client.collection_exists(name):
                self.client.delete(name, points_selector=qm.FilterSelector(filter=self._doc_filter(doc_id)), wait=True)

    def search(self, user: User, query: str, k: int) -> tuple[list[RetrievedChunk], dict[str, Any]]:
        """The k authorized chunks nearest to the query, best first."""
        return self._query(user, query, k)

    def score(self, user: User, query: str, chunk_ids: list[str]) -> list[RetrievedChunk]:
        """Similarity of specific chunks to the query. The access filter still applies."""
        only = qm.FieldCondition(key="chunk_id", match=qm.MatchAny(any=chunk_ids))
        return self._query(user, query, len(chunk_ids), only)[0] if chunk_ids else []

    def _query(self, user: User, query: str, k: int, extra: qm.FieldCondition | None = None):
        spec = build_retrieval_filter(user)
        flt = compile_filter(spec)
        if extra is not None:
            flt.must.append(extra)
        qvec = self._embed_query(query)
        with self._lock:
            name = self._name(user.tenant_id)
            if not self.client.collection_exists(name):
                return [], spec
            hits = self.client.query_points(name, query=qvec, query_filter=flt, limit=k, with_payload=True).points
        return [_chunk(h.payload, round(1.0 - float(h.score), 6)) for h in hits], spec

    def authorized_chunks(self, user: User, limit: int) -> list[RetrievedChunk] | None:
        """Every chunk this user may read, for keyword scoring; None if there are more than `limit`."""
        flt = compile_filter(build_retrieval_filter(user))
        out: list[RetrievedChunk] = []
        with self._lock:
            name = self._name(user.tenant_id)
            if not self.client.collection_exists(name):
                return []
            if self.client.count(name, count_filter=flt, exact=True).count > limit:
                return None
            offset = None
            while True:
                pts, offset = self.client.scroll(name, scroll_filter=flt, limit=512, offset=offset,
                                                 with_payload=True, with_vectors=False)
                out.extend(_chunk(p.payload, 1.0) for p in pts)
                if offset is None:
                    return out

    def tenants(self) -> list[str]:
        prefix = f"{self.namespace}tenant_"
        with self._lock:
            return sorted(c.name[len(prefix):] for c in self.client.get_collections().collections if c.name.startswith(prefix))

    def document_text(self, tenant_id: str, doc_id: str) -> str:
        """Rebuild a document's text from its chunks. Operator use (no access filter)."""
        parts: list[tuple[int, str]] = []
        with self._lock:
            offset = None
            while True:
                pts, offset = self.client.scroll(self._name(tenant_id), scroll_filter=self._doc_filter(doc_id), limit=256,
                                                 offset=offset, with_payload=True, with_vectors=False)
                parts.extend((p.payload["chunk_index"], p.payload["text"]) for p in pts)
                if offset is None:
                    return "\n\n".join(text for _, text in sorted(parts))

    def list_documents(self, tenant_id: str) -> list[tuple[str, str, AccessControl, int]]:
        """(doc_id, title, AccessControl, chunk_count) for every document in a tenant. Admin/demo use."""
        docs: dict[str, list] = {}
        with self._lock:
            name = self._name(tenant_id)
            if not self.client.collection_exists(name):
                return []
            offset = None
            while True:
                pts, offset = self.client.scroll(name, limit=256, offset=offset, with_payload=True, with_vectors=False)
                for p in pts:
                    e = docs.setdefault(p.payload["doc_id"], [p.payload["doc_id"], p.payload["title"], acl_from_payload(p.payload), 0])
                    e[3] += 1
                if offset is None:
                    break
        return [tuple(v) for v in sorted(docs.values(), key=lambda d: (int(d[2].classification), d[0]))]

    def clear(self) -> int:
        """Delete every chunk in this store's tenant collections. Returns chunks removed.

        Deletes points rather than dropping collections: on Windows, embedded Qdrant can fail to
        remove a dropped collection's folder, and recreating a collection with the same name then
        reloads the old data -- i.e. "deleted" documents silently come back. Deleting points goes
        through the storage engine and is verified below.
        """
        removed = 0
        with self._lock:
            for c in self.client.get_collections().collections:
                if not c.name.startswith(f"{self.namespace}tenant_"):
                    continue
                offset = None
                while True:
                    pts, offset = self.client.scroll(c.name, limit=1000, offset=offset, with_payload=False, with_vectors=False)
                    if pts:
                        self.client.delete(c.name, points_selector=qm.PointIdsList(points=[p.id for p in pts]), wait=True)
                        removed += len(pts)
                    if offset is None:
                        break
                left = self.client.count(c.name, exact=True).count
                if left:
                    raise RuntimeError(f"clear(): {left} chunk(s) still present in {c.name}")
        return removed

    def close(self) -> None:
        self.client.close()
