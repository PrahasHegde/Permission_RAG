"""Access requests: a user says what they need, an admin of their tenant decides.

A request is free text. The app never confirms to the requester that a matching restricted
document exists, not even when the request is approved or denied.
"""
from __future__ import annotations

import uuid
from typing import Any

from .db import Database, now
from .documents import DocumentService, can_manage
from .errors import Conflict, Invalid, NotFound
from .identity import Directory
from .models import User
from .policy import can_access, explain_access
from .visitor import current_visitor

_MAX_OPEN = 20


class AccessRequestService:
    def __init__(self, db: Database, directory: Directory, documents: DocumentService):
        self.db, self.directory, self.documents = db, directory, documents

    def create(self, user: User, topic: str, reason: str) -> dict[str, Any]:
        open_count = self.db.one("SELECT COUNT(*) AS n FROM access_requests WHERE tenant_id=? AND user_id=? AND visitor=? AND status='pending'",
                                 user.tenant_id, user.user_id, current_visitor())["n"]
        if open_count >= _MAX_OPEN:
            raise Conflict(f"you already have {open_count} open requests")
        request_id = uuid.uuid4().hex
        with self.db.tx() as c:
            c.execute("INSERT INTO access_requests (id, tenant_id, user_id, topic, reason, status, created_at, visitor)"
                      " VALUES (?,?,?,?,?,'pending',?,?)", (request_id, user.tenant_id, user.user_id, topic, reason, now(), current_visitor()))
        return {"id": request_id, "status": "pending"}

    def mine(self, user: User) -> list[dict[str, Any]]:
        """Without doc_id: an approval doesn't name the document it granted."""
        return self.db.all("SELECT id, user_id, topic, reason, status, note, created_at, resolved_at FROM access_requests"
                           " WHERE tenant_id=? AND user_id=? AND visitor=? ORDER BY created_at DESC LIMIT 200",
                           user.tenant_id, user.user_id, current_visitor())

    def for_tenant(self, tenant_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT id, user_id, topic, reason, status, doc_id, note, resolved_by, created_at, resolved_at"
                           " FROM access_requests WHERE tenant_id=? AND visitor=? ORDER BY status='pending' DESC, created_at DESC LIMIT 200",
                           tenant_id, current_visitor())

    def resolve(self, admin: User, request_id: str, approve: bool, doc_id: str | None, note: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM access_requests WHERE id=? AND tenant_id=?", request_id, admin.tenant_id)
        if row is None:
            raise NotFound("no such request")
        if row["status"] != "pending":
            raise Conflict(f"this request was already {row['status']}")
        if row["user_id"] == admin.user_id:
            raise Invalid("another admin has to decide your own request")
        if approve and doc_id:
            self._grant(admin, row["user_id"], doc_id)
        status = "approved" if approve else "denied"
        with self.db.tx() as c:
            c.execute("UPDATE access_requests SET status=?, doc_id=?, note=?, resolved_by=?, resolved_at=? WHERE id=?",
                      (status, doc_id if approve else None, note, admin.user_id, now(), request_id))
        return {"id": request_id, "status": status, "user_id": row["user_id"]}

    def _grant(self, admin: User, user_id: str, doc_id: str) -> None:
        grantee = self.directory.get(admin.tenant_id, user_id)
        if grantee is None:
            raise Invalid(f"{user_id} is disabled")
        acl = self.documents.acl(admin.tenant_id, doc_id)
        if acl is None or not can_manage(admin, acl):
            raise NotFound("document not found")
        if grantee.clearance < acl.classification:
            raise Invalid(f"naming {user_id} on this document wouldn't help: {explain_access(grantee, acl)}")
        if not can_access(grantee, acl):
            self.documents.grant_user(admin, doc_id, user_id)
