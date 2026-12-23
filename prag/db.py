"""Application database (SQLite, or PostgreSQL when given a URL): accounts, sessions, documents, conversations, requests.

The audit log deliberately lives in its own file (audit.py): it is append-only and
hash-chained, while everything here is ordinary mutable state.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .engine import APP, make_engine
from .errors import SetupError

# One entry per schema version; the database records how many have been applied.
# Never edit a released entry: append a new one.
MIGRATIONS = [
    """
    CREATE TABLE users (
        tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
        display_name TEXT NOT NULL, roles TEXT NOT NULL, clearance TEXT NOT NULL,
        password_hash TEXT, must_change_password INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, user_id)
    );
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
        created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        FOREIGN KEY (tenant_id, user_id) REFERENCES users ON DELETE CASCADE
    );
    CREATE INDEX ix_sessions_user ON sessions(tenant_id, user_id);
    CREATE TABLE api_keys (
        id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
        name TEXT NOT NULL, prefix TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT,
        FOREIGN KEY (tenant_id, user_id) REFERENCES users ON DELETE CASCADE
    );
    CREATE TABLE documents (
        tenant_id TEXT NOT NULL, doc_id TEXT NOT NULL, title TEXT NOT NULL,
        classification TEXT NOT NULL, allowed_roles TEXT NOT NULL, allowed_users TEXT NOT NULL,
        version INTEGER NOT NULL, chunks INTEGER NOT NULL, source TEXT NOT NULL,
        updated_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, doc_id)
    );
    CREATE TABLE document_versions (
        tenant_id TEXT NOT NULL, doc_id TEXT NOT NULL, version INTEGER NOT NULL,
        title TEXT NOT NULL, text TEXT NOT NULL,
        classification TEXT NOT NULL, allowed_roles TEXT NOT NULL, allowed_users TEXT NOT NULL,
        note TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (tenant_id, doc_id, version),
        FOREIGN KEY (tenant_id, doc_id) REFERENCES documents ON DELETE CASCADE
    );
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
        title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        FOREIGN KEY (tenant_id, user_id) REFERENCES users ON DELETE CASCADE
    );
    CREATE INDEX ix_conversations_user ON conversations(tenant_id, user_id, updated_at);
    CREATE TABLE messages (
        id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations ON DELETE CASCADE,
        seq INTEGER NOT NULL, question TEXT NOT NULL, status TEXT NOT NULL,
        response TEXT NOT NULL,      -- JSON: answer, sources, trace
        context_docs TEXT NOT NULL,  -- JSON: every doc the answer was derived from, directly or via history
        error TEXT, feedback INTEGER, feedback_comment TEXT, created_at TEXT NOT NULL
    );
    CREATE INDEX ix_messages_conversation ON messages(conversation_id, seq);
    CREATE TABLE access_requests (
        id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
        topic TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL,
        doc_id TEXT, note TEXT, resolved_by TEXT, created_at TEXT NOT NULL, resolved_at TEXT,
        FOREIGN KEY (tenant_id, user_id) REFERENCES users ON DELETE CASCADE
    );
    CREATE INDEX ix_requests_tenant ON access_requests(tenant_id, status, created_at);
    """,
    """
    CREATE TABLE workspaces (tenant_id TEXT PRIMARY KEY, settings TEXT NOT NULL);
    CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sso_logins (
        state_hash TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, nonce TEXT NOT NULL,
        verifier TEXT NOT NULL, redirect_uri TEXT NOT NULL, created_at TEXT NOT NULL
    );
    ALTER TABLE users ADD COLUMN external_id TEXT;
    CREATE UNIQUE INDEX ix_users_external ON users(tenant_id, external_id) WHERE external_id IS NOT NULL;
    ALTER TABLE documents ADD COLUMN owner TEXT;
    ALTER TABLE documents ADD COLUMN review_by TEXT;
    ALTER TABLE documents ADD COLUMN findings TEXT;  -- JSON: sensitive data found, NULL = not scanned yet
    ALTER TABLE conversations ADD COLUMN shared INTEGER NOT NULL DEFAULT 0;
    """,
    """
    ALTER TABLE conversations ADD COLUMN visitor TEXT NOT NULL DEFAULT '';
    ALTER TABLE access_requests ADD COLUMN visitor TEXT NOT NULL DEFAULT '';
    CREATE TABLE usage (day TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (day, key));
    CREATE TABLE embeddings (key TEXT PRIMARY KEY, vector TEXT NOT NULL);
    """,
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Database:
    def __init__(self, target: Path | str):
        self.engine = make_engine(target, APP)
        if self.engine.postgres:
            self.engine.check()
        with self.tx() as c:  # two processes starting together must not both migrate
            done = self._version(c)
            if done > len(MIGRATIONS):
                raise RuntimeError(f"the database was written by a newer version of this app (schema {done})")
            if done == 0 and self.engine.postgres and c.execute("SELECT to_regclass('users') AS t").fetchone()["t"]:
                raise SetupError("The connected database already holds another application's tables. Create a new, empty database, "
                                 "connect that one to this project, then redeploy.")
            for script in MIGRATIONS[done:]:
                for statement in _statements(script):
                    c.execute(statement)
            if done < len(MIGRATIONS):
                self._set_version(c, len(MIGRATIONS))

    def _version(self, c: Any) -> int:
        if not self.engine.postgres:
            return c.execute("PRAGMA user_version").fetchone()[0]
        c.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = c.execute("SELECT version FROM schema_version").fetchone()
        return row["version"] if row else 0

    def _set_version(self, c: Any, version: int) -> None:
        if not self.engine.postgres:
            c.execute(f"PRAGMA user_version = {version}")
        else:
            c.execute("DELETE FROM schema_version")
            c.execute("INSERT INTO schema_version VALUES (?)", (version,))

    def tx(self):
        """A write transaction: commits on success, rolls back on any exception. Don't nest."""
        return self.engine.transaction()

    def startup_lock(self):
        return self.engine.startup_lock()

    def all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self.engine.connection() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        with self.engine.connection() as conn:
            row = conn.execute(sql, args).fetchone()
        return dict(row) if row else None


def _statements(script: str) -> Iterator[str]:
    """Split a script so it can run inside our transaction (executescript would commit it)."""
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""
