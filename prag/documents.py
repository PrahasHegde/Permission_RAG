"""Document registry: source text, versions and ACLs, kept in step with the vector index.

The registry (SQLite) is the catalogue; the index holds chunks for retrieval. A change
writes both inside one registry transaction, so if indexing fails the registry rolls back.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .audit import AuditLog
from .db import Database, now
from .errors import Forbidden, Invalid, NotFound
from .models import AccessControl, Classification, Document, User
from .policy import can_access
from .sensitive import GROUPS, IDENTITY, SECRET, scan
from .store import VectorStore

SYSTEM = "system"


def _acl(row: dict[str, Any]) -> AccessControl:
    return AccessControl(row["tenant_id"], Classification.parse(row["classification"]),
                         frozenset(json.loads(row["allowed_roles"])), frozenset(json.loads(row["allowed_users"])))


def _acl_columns(acl: AccessControl) -> tuple[str, str, str]:
    return acl.classification.label, json.dumps(sorted(acl.allowed_roles)), json.dumps(sorted(acl.allowed_users))


def can_manage(user: User, acl: AccessControl) -> bool:
    """Admins manage documents of their own tenant, up to their own clearance."""
    return "admin" in user.roles and user.tenant_id == acl.tenant_id and acl.classification <= user.clearance


def _assess(acl: AccessControl, findings: dict[str, int]) -> tuple[str | None, list[str]]:
    groups = {GROUPS.get(kind) for kind in findings}
    broad = "*" in acl.allowed_roles
    high, medium = [], []
    if SECRET in groups:
        high.append("Contains credentials. Remove them and change the password or key.")
    if IDENTITY in groups:
        (high if acl.classification <= Classification.INTERNAL else medium).append(
            f"Contains financial or identity numbers but is only {acl.classification.label}."
            if acl.classification <= Classification.INTERNAL else "Contains financial or identity numbers.")
    if groups - {SECRET, IDENTITY} and broad:
        medium.append("Contains contact details and is open to every role.")
    if broad and acl.classification >= Classification.CONFIDENTIAL:
        medium.append(f"Is {acl.classification.label} but open to every role with that clearance.")
    return ("high" if high else "medium" if medium else None), high + medium


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or f"doc-{uuid.uuid4().hex[:8]}"


class DocumentService:
    def __init__(self, db: Database, store: VectorStore, audit: AuditLog):
        self.db, self.store, self.audit = db, store, audit

    # --- reading -----------------------------------------------------------------
    def acl(self, tenant_id: str, doc_id: str) -> AccessControl | None:
        row = self.db.one("SELECT * FROM documents WHERE tenant_id=? AND doc_id=?", tenant_id, doc_id)
        return _acl(row) if row else None

    def acls(self, tenant_id: str) -> dict[str, AccessControl]:
        return {r["doc_id"]: _acl(r) for r in self.db.all("SELECT * FROM documents WHERE tenant_id=?", tenant_id)}

    def list_for(self, user: User) -> list[dict[str, Any]]:
        rows = self.db.all("SELECT * FROM documents WHERE tenant_id=? ORDER BY LOWER(title)", user.tenant_id)
        return [self._describe(user, r) for r in rows if self._visible(user, _acl(r))]

    @staticmethod
    def _visible(user: User, acl: AccessControl) -> bool:
        return can_access(user, acl) or can_manage(user, acl)

    @staticmethod
    def _describe(user: User, row: dict[str, Any]) -> dict[str, Any]:
        acl = _acl(row)
        manage = can_manage(user, acl)
        out = {k: row[k] for k in ("doc_id", "tenant_id", "title", "classification", "version", "chunks", "source", "updated_at",
                                   "owner", "review_by")}
        out |= {"can_read": can_access(user, acl), "can_manage": manage}
        if manage:  # who else has access is only the admin's business
            out |= {"allowed_roles": sorted(acl.allowed_roles), "allowed_users": sorted(acl.allowed_users),
                    "updated_by": row["updated_by"], "findings": json.loads(row["findings"] or "{}")}
        return out

    def _row(self, user: User, doc_id: str) -> dict[str, Any]:
        """The document's row, or NotFound. Same answer for "doesn't exist" and "not yours to see"."""
        row = self.db.one("SELECT * FROM documents WHERE tenant_id=? AND doc_id=?", user.tenant_id, doc_id)
        if row is None or not self._visible(user, _acl(row)):
            raise NotFound("document not found")
        return row

    def _managed_row(self, user: User, doc_id: str) -> dict[str, Any]:
        row = self._row(user, doc_id)
        if not can_manage(user, _acl(row)):
            raise Forbidden("you can't manage this document")
        return row

    def read(self, user: User, doc_id: str) -> dict[str, Any]:
        row = self._row(user, doc_id)
        out = self._describe(user, row)
        out["text"] = None
        if out["can_read"]:
            self._audit("doc.read", user, doc_id=doc_id, version=row["version"])  # committed before text is returned
            out["text"] = self._version(user.tenant_id, doc_id, row["version"])["text"]
        return out

    def _version(self, tenant_id: str, doc_id: str, version: int) -> dict[str, Any]:
        v = self.db.one("SELECT * FROM document_versions WHERE tenant_id=? AND doc_id=? AND version=?",
                        tenant_id, doc_id, version)
        if v is None:
            raise NotFound("no such version")
        return v

    def versions(self, user: User, doc_id: str) -> list[dict[str, Any]]:
        self._managed_row(user, doc_id)
        rows = self.db.all("SELECT * FROM document_versions WHERE tenant_id=? AND doc_id=? ORDER BY version DESC",
                           user.tenant_id, doc_id)
        return [{**{k: r[k] for k in ("version", "title", "classification", "note", "created_by", "created_at")},
                 "can_read": can_access(user, _acl(r))}
                for r in rows if can_manage(user, _acl(r))]

    def read_version(self, user: User, doc_id: str, version: int) -> dict[str, Any]:
        """An old version may have been more sensitive than the current one (say, before a
        redaction), so the reader must pass both the current ACL and that version's own."""
        row = self._managed_row(user, doc_id)
        v = self._version(user.tenant_id, doc_id, version)
        if not (can_access(user, _acl(row)) and can_access(user, _acl(v))):
            raise Forbidden("you don't have read access to this version")
        self._audit("doc.read", user, doc_id=doc_id, version=version)
        return {k: v[k] for k in ("version", "title", "text", "classification", "note", "created_by", "created_at")}

    # --- writing -----------------------------------------------------------------
    def save(self, user: User, doc: Document, note: str = "", source: str = "editor") -> dict[str, Any]:
        """Create or replace a document as an admin."""
        if "admin" not in user.roles or doc.acl.tenant_id != user.tenant_id:
            raise Forbidden("requires the admin role")
        if doc.acl.classification > user.clearance:
            raise Forbidden("cannot create a document above your own clearance")
        current = self.acl(user.tenant_id, doc.doc_id)
        if current is not None and not can_manage(user, current):
            raise Forbidden("this document ID is taken by a document you can't manage")
        return self._write(doc, user.user_id, note, source)

    def set_access(self, user: User, doc_id: str, acl: AccessControl) -> dict[str, Any]:
        row = self._managed_row(user, doc_id)
        text = self._version(user.tenant_id, doc_id, row["version"])["text"]
        return self.save(user, Document(doc_id, row["title"], text, acl), "Access changed", row["source"])

    def set_lifecycle(self, user: User, doc_id: str, owner: str, review_by: str | None) -> None:
        self._managed_row(user, doc_id)
        with self.db.tx() as c:
            c.execute("UPDATE documents SET owner=?, review_by=? WHERE tenant_id=? AND doc_id=?",
                      (owner, review_by, user.tenant_id, doc_id))
            self._audit("doc.lifecycle", user, doc_id=doc_id, owner=owner, review_by=review_by)

    def exposure(self, admin: User, people: list[User]) -> list[dict[str, Any]]:
        """Documents that contain sensitive data or are open too widely, worst first."""
        out = []
        for row in self.db.all("SELECT * FROM documents WHERE tenant_id=?", admin.tenant_id):
            acl = _acl(row)
            if not can_manage(admin, acl):
                continue
            readers = sum(can_access(p, acl) for p in people)
            findings = json.loads(row["findings"] or "{}")
            severity, reasons = _assess(acl, findings)
            if severity:
                out.append({"doc_id": row["doc_id"], "title": row["title"], "classification": row["classification"],
                            "findings": findings, "readers": readers, "people": len(people), "owner": row["owner"],
                            "severity": severity, "reasons": reasons})
        return sorted(out, key=lambda d: (d["severity"] != "high", -d["readers"], d["title"]))

    def scan_missing(self) -> int:
        """Scan documents stored before scanning existed."""
        rows = self.db.all("SELECT d.tenant_id, d.doc_id, d.version, v.title, v.text FROM documents d"
                           " JOIN document_versions v USING (tenant_id, doc_id, version) WHERE d.findings IS NULL")
        for r in rows:
            with self.db.tx() as c:
                c.execute("UPDATE documents SET findings=? WHERE tenant_id=? AND doc_id=? AND version=?",
                          (json.dumps(scan(f"{r['title']}\n{r['text']}")), r["tenant_id"], r["doc_id"], r["version"]))
        return len(rows)

    def grant_user(self, user: User, doc_id: str, grantee: str) -> None:
        acl = _acl(self._managed_row(user, doc_id))
        if grantee not in acl.allowed_users:
            self.set_access(user, doc_id, AccessControl(acl.tenant_id, acl.classification, acl.allowed_roles,
                                                        acl.allowed_users | {grantee}))

    def restore(self, user: User, doc_id: str, version: int) -> dict[str, Any]:
        """Bring back an old version's text under the *current* ACL, which old ACLs never override."""
        row = self._managed_row(user, doc_id)
        v = self._version(user.tenant_id, doc_id, version)
        acl = _acl(row)
        if not can_manage(user, _acl(v)):
            raise Forbidden("that version is classified above your clearance")
        if _acl(v).classification > acl.classification:
            raise Invalid(f"version {version} was {v['classification']}, but the document is now {row['classification']}. "
                          "Raise its classification first.")
        return self.save(user, Document(doc_id, v["title"], v["text"], acl), f"Restored version {version}", row["source"])

    def delete(self, user: User, doc_id: str) -> None:
        self._managed_row(user, doc_id)
        with self.db.tx() as c:
            c.execute("DELETE FROM documents WHERE tenant_id=? AND doc_id=?", (user.tenant_id, doc_id))
            self._audit("doc.delete", user, doc_id=doc_id)
            self.store.delete_document(user.tenant_id, doc_id)

    def _write(self, doc: Document, actor: str, note: str, source: str) -> dict[str, Any]:
        prepared = self.store.prepare(doc)  # slow (embeddings), so done before taking the write lock
        if not prepared:
            raise Invalid("the document has no text to index")
        findings = json.dumps(scan(f"{doc.title}\n{doc.text}"))
        tenant, ts, cols = doc.acl.tenant_id, now(), _acl_columns(doc.acl)
        with self.db.tx() as c:
            last = c.execute("SELECT version FROM documents WHERE tenant_id=? AND doc_id=?", (tenant, doc.doc_id)).fetchone()
            version = last["version"] + 1 if last else 1
            c.execute("INSERT INTO documents (tenant_id, doc_id, title, classification, allowed_roles, allowed_users, version,"
                      " chunks, source, updated_by, created_at, updated_at, owner, findings) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                      " ON CONFLICT (tenant_id, doc_id) DO UPDATE SET title=excluded.title, classification=excluded.classification,"
                      " allowed_roles=excluded.allowed_roles, allowed_users=excluded.allowed_users, version=excluded.version,"
                      " chunks=excluded.chunks, source=excluded.source, updated_by=excluded.updated_by, updated_at=excluded.updated_at,"
                      " findings=excluded.findings",
                      (tenant, doc.doc_id, doc.title, *cols, version, len(prepared), source, actor, ts, ts, actor, findings))
            c.execute("INSERT INTO document_versions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (tenant, doc.doc_id, version, doc.title, doc.text, *cols, note, actor, ts))
            self.audit.record("doc.upsert", tenant, actor, uuid.uuid4().hex, doc_id=doc.doc_id, version=version,
                              classification=doc.acl.classification.label, allowed_roles=sorted(doc.acl.allowed_roles),
                              allowed_users=sorted(doc.acl.allowed_users), chunks=len(prepared), note=note)
            self.store.write(doc, prepared)
        return {"doc_id": doc.doc_id, "chunks": len(prepared), "version": version}

    def _audit(self, event: str, user: User, **fields: Any) -> None:
        self.audit.record(event, user.tenant_id, user.user_id, uuid.uuid4().hex, **fields)

    # --- operator tasks (CLI / startup) --------------------------------------------
    def import_file_document(self, doc: Document, force: bool = False) -> str:
        """Import a document from data/docs. Returns "indexed", "unchanged" or "kept" (edited in the app)."""
        row = self.db.one("SELECT * FROM documents WHERE tenant_id=? AND doc_id=?", doc.acl.tenant_id, doc.doc_id)
        if row:
            v = self._version(doc.acl.tenant_id, doc.doc_id, row["version"])
            if (v["text"], row["title"], _acl(row)) == (doc.text, doc.title, doc.acl):
                return "unchanged"
            if row["updated_by"] != SYSTEM and not force:
                return "kept"
        self._write(doc, SYSTEM, "Imported from file", "file")
        return "indexed"

    def adopt_indexed(self) -> int:
        """Register documents that are in the index but not the registry (indexes built before it existed)."""
        added = 0
        for tenant in self.store.tenants():
            known = self.acls(tenant)
            for doc_id, title, acl, chunks in self.store.list_documents(tenant):
                if doc_id in known:
                    continue
                text, ts, cols = self.store.document_text(tenant, doc_id), now(), _acl_columns(acl)
                with self.db.tx() as c:
                    c.execute("INSERT INTO documents (tenant_id, doc_id, title, classification, allowed_roles, allowed_users,"
                              " version, chunks, source, updated_by, created_at, updated_at) VALUES (?,?,?,?,?,?,1,?,?,?,?,?)",
                              (tenant, doc_id, title, *cols, chunks, "file", SYSTEM, ts, ts))
                    c.execute("INSERT INTO document_versions VALUES (?,?,1,?,?,?,?,?,?,?,?)",
                              (tenant, doc_id, title, text, *cols, "Adopted from existing index", SYSTEM, ts))
                added += 1
        return added

    def reindex(self, missing_only: bool = False) -> int:
        """Rebuild index entries from the registry."""
        n = 0
        indexed = {(t, d[0]) for t in self.store.tenants() for d in self.store.list_documents(t)} if missing_only else set()
        for r in self.db.all("SELECT d.*, v.text FROM documents d JOIN document_versions v USING (tenant_id, doc_id, version)"):
            if (r["tenant_id"], r["doc_id"]) not in indexed:
                self.store.upsert_document(Document(r["doc_id"], r["title"], r["text"], _acl(r)))
                n += 1
        return n
