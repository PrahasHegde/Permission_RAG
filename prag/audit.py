"""Append-only, hash-chained audit log (SQLite or PostgreSQL).

Every entry stores sha256(prev_hash + canonical_json(entry)). Editing, deleting
or reordering any row breaks the chain and is detected by verify(). Database
triggers additionally reject UPDATE/DELETE through normal connections.

Limitation: someone with raw write access to the file could rewrite the whole
chain. To detect that, periodically ship head_hash() somewhere they can't write
(SIEM, WORM bucket, signed ticket) and compare.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .engine import AUDIT, make_engine
from .visitor import current_visitor

GENESIS = "0" * 64

# Numbers are never reused, so cutting off the newest entries leaves a gap once new ones arrive.
_SQLITE_SEQ, _POSTGRES_SEQ = "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
_TABLE = [
    """CREATE TABLE IF NOT EXISTS audit_log (
        seq        {seq},
        ts         TEXT NOT NULL,
        event      TEXT NOT NULL,
        tenant_id  TEXT NOT NULL,
        user_id    TEXT NOT NULL,
        request_id TEXT NOT NULL,
        payload    TEXT NOT NULL,
        prev_hash  TEXT NOT NULL,
        hash       TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_audit_tenant_user ON audit_log(tenant_id, user_id, seq)",
]
_SQLITE_TRIGGERS = [
    f"CREATE TRIGGER IF NOT EXISTS audit_no_{op.lower()} BEFORE {op} ON audit_log BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END"
    for op in ("UPDATE", "DELETE")]
_POSTGRES_TRIGGERS = [
    "CREATE OR REPLACE FUNCTION audit_append_only() RETURNS trigger LANGUAGE plpgsql AS"
    " $$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$",
    "CREATE OR REPLACE TRIGGER audit_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log"
    " FOR EACH STATEMENT EXECUTE FUNCTION audit_append_only()",
]

_INDEXED = ("ts", "event", "tenant_id", "user_id", "request_id")


def _canonical(entry: dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _chain(prev_hash: str, payload: str) -> str:
    return hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, target: Path | str):
        self.engine = make_engine(target, AUDIT)
        self._lock = threading.Lock()
        self._lock_verify = threading.Lock()
        self._verified: tuple[float, dict[str, Any]] | None = None
        pg = self.engine.postgres
        with self.engine.transaction() as conn:
            for statement in _TABLE:
                conn.execute(statement.replace("{seq}", _POSTGRES_SEQ if pg else _SQLITE_SEQ))
            for statement in _POSTGRES_TRIGGERS if pg else _SQLITE_TRIGGERS:
                conn.execute(statement)

    def record(self, event: str, tenant_id: str, user_id: str, request_id: str, **fields: Any) -> str:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "event": event,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "request_id": request_id,
            **fields,
        }
        if visitor := current_visitor():
            entry["visitor"] = visitor
        payload = _canonical(entry)
        with self._lock, self.engine.transaction() as conn:  # one writer at a time, across processes too
            row = conn.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row["hash"] if row else GENESIS
            h = _chain(prev, payload)
            conn.execute("INSERT INTO audit_log (ts, event, tenant_id, user_id, request_id, payload, prev_hash, hash)"
                         " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*(entry[k] for k in _INDEXED), payload, prev, h))
        return h

    def entries(self, tenant_id: str, user_id: str | None = None, limit: int | None = 50, event: str | None = None,
                since: str | None = None, before_seq: int | None = None) -> list[dict[str, Any]]:
        """Newest first. `before_seq` pages backwards; `since` is an ISO timestamp; limit=None returns all."""
        sql = "SELECT seq, hash, payload FROM audit_log WHERE tenant_id = ?"
        args: list[Any] = [tenant_id]
        for clause, value in (("user_id = ?", user_id), ("event = ?", event), ("ts >= ?", since), ("seq < ?", before_seq)):
            if value is not None and value != "":
                sql += f" AND {clause}"
                args.append(value)
        if visitor := current_visitor():  # quotes inside values are escaped, so user text can't imitate this
            sql += " AND payload LIKE ?"
            args.append(f'%"visitor":"{visitor}"%')
        sql += " ORDER BY seq DESC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
        with self.engine.connection() as conn:
            return [{"seq": r["seq"], "hash": r["hash"], **json.loads(r["payload"])} for r in conn.execute(sql, args)]

    def rows_after(self, seq: int, limit: int) -> list[dict[str, Any]]:
        """Raw entries of all tenants in order, for forwarding. `payload` is the exact text that was hashed."""
        with self.engine.connection() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT seq, payload, prev_hash, hash FROM audit_log WHERE seq > ? ORDER BY seq LIMIT ?", (seq, limit))]

    def verify(self) -> dict[str, Any]:
        prev = GENESIS
        count = 0
        with self.engine.connection() as conn:
            for r in conn.execute("SELECT * FROM audit_log ORDER BY seq"):
                count += 1
                entry = json.loads(r["payload"])
                problem = None
                if r["prev_hash"] != prev:
                    problem = "prev_hash does not match previous entry (row deleted/reordered?)"
                elif _chain(prev, r["payload"]) != r["hash"]:
                    problem = "hash mismatch (payload modified?)"
                elif any(entry.get(k) != r[k] for k in _INDEXED):
                    problem = "indexed columns disagree with hashed payload"
                if problem:
                    return {"ok": False, "entries_checked": count, "bad_seq": r["seq"], "problem": problem}
                prev = r["hash"]
        return {"ok": True, "entries_checked": count, "head_hash": prev}

    def verify_cached(self, max_age: float) -> dict[str, Any]:
        with self._lock_verify:
            if self._verified is None or time.monotonic() - self._verified[0] > max_age:
                self._verified = (time.monotonic(), self.verify())
            return self._verified[1]

    def head_hash(self) -> str:
        with self.engine.connection() as conn:
            row = conn.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        return row["hash"] if row else GENESIS
