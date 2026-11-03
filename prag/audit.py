"""Append-only, hash-chained audit log (SQLite).

Every entry stores sha256(prev_hash + canonical_json(entry)). Editing, deleting
or reordering any row breaks the chain and is detected by verify(). SQLite
triggers additionally reject UPDATE/DELETE through normal connections.

Limitation: someone with raw write access to the file could rewrite the whole
chain. To detect that, periodically ship head_hash() somewhere they can't write
(SIEM, WORM bucket, signed ticket) and compare.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    event      TEXT NOT NULL,
    tenant_id  TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    request_id TEXT NOT NULL,
    payload    TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    hash       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_tenant_user ON audit_log(tenant_id, user_id, seq);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""

_INDEXED = ("ts", "event", "tenant_id", "user_id", "request_id")


def _canonical(entry: dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _chain(prev_hash: str, payload: str) -> str:
    return hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with closing(self._connect()) as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, event: str, tenant_id: str, user_id: str, request_id: str, **fields: Any) -> str:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "event": event,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "request_id": request_id,
            **fields,
        }
        payload = _canonical(entry)
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")  # serialize writers across processes too
            try:
                row = conn.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
                prev = row["hash"] if row else GENESIS
                h = _chain(prev, payload)
                conn.execute(
                    "INSERT INTO audit_log (ts, event, tenant_id, user_id, request_id, payload, prev_hash, hash)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (*(entry[k] for k in _INDEXED), payload, prev, h),
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return h

    def entries(self, tenant_id: str, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        sql = "SELECT seq, hash, payload FROM audit_log WHERE tenant_id = ?"
        args: list[Any] = [tenant_id]
        if user_id:
            sql += " AND user_id = ?"
            args.append(user_id)
        sql += " ORDER BY seq DESC LIMIT ?"
        args.append(limit)
        with closing(self._connect()) as conn:
            return [{"seq": r["seq"], "hash": r["hash"], **json.loads(r["payload"])} for r in conn.execute(sql, args)]

    def verify(self) -> dict[str, Any]:
        prev = GENESIS
        count = 0
        with closing(self._connect()) as conn:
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

    def head_hash(self) -> str:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        return row["hash"] if row else GENESIS
