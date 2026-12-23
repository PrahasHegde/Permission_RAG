"""Periodic work: audit forwarding and conversation retention."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx

from .audit import AuditLog
from .db import Database
from .workspace import WorkspaceService

log = logging.getLogger("prag.background")


class AuditForwarder:
    """Sends every audit entry, in order, to an HTTP endpoint such as a SIEM collector.

    At-least-once: the position only advances after a 2xx reply, so receivers should
    de-duplicate on `seq`. Because entries leave with their hashes, the receiver can also
    prove later tampering with the local file."""

    def __init__(self, audit: AuditLog, db: Database, url: str, secret: str, http: httpx.Client | None = None):
        self.audit, self.db, self.url, self.secret = audit, db, url, secret
        self.http = http or httpx.Client(timeout=15)

    def run(self) -> int:
        """Forward everything new. Raises httpx.HTTPError if the endpoint fails."""
        sent = 0
        while batch := self.audit.rows_after(self._position(), 200):
            body = json.dumps({"entries": batch}, separators=(",", ":")).encode()
            stamp = str(int(time.time()))
            signature = hmac.new(self.secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
            self.http.post(self.url, content=body, headers={
                "Content-Type": "application/json", "X-Prag-Timestamp": stamp, "X-Prag-Signature": f"sha256={signature}",
            }).raise_for_status()
            with self.db.tx() as c:
                c.execute("INSERT INTO state VALUES ('audit_forwarded', ?) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (str(batch[-1]["seq"]),))
            sent += len(batch)
        return sent

    def _position(self) -> int:
        row = self.db.one("SELECT value FROM state WHERE key='audit_forwarded'")
        return int(row["value"]) if row else 0


def purge_conversations(db: Database, workspaces: WorkspaceService, audit: AuditLog) -> int:
    """Delete conversations that have been idle longer than their tenant's retention period."""
    total = 0
    for row in db.all("SELECT tenant_id FROM workspaces"):
        tenant = row["tenant_id"]
        days = workspaces.get(tenant).retention_days
        if not days:
            continue
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")
        with db.tx() as c:
            n = c.execute("DELETE FROM conversations WHERE tenant_id=? AND updated_at<?", (tenant, cutoff)).rowcount
        if n:
            audit.record("retention.purge", tenant, "system", uuid.uuid4().hex, conversations=n, retention_days=days)
        total += n
    return total


def purge_demo(db: Database, days: int = 7) -> None:
    """Forget what visitors of a public demo left behind."""
    t = datetime.now(timezone.utc)
    cutoff = (t - timedelta(days=days)).isoformat(timespec="milliseconds")
    with db.tx() as c:
        c.execute("DELETE FROM conversations WHERE visitor<>'' AND updated_at<?", (cutoff,))
        c.execute("DELETE FROM access_requests WHERE visitor<>'' AND created_at<?", (cutoff,))
        c.execute("DELETE FROM usage WHERE day<?", (t.date().isoformat(),))


class Worker:
    def __init__(self, jobs: list[tuple[str, float, object]]):
        self.jobs = jobs  # (name, seconds between runs, callable)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="prag-background", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.ident:
            self._thread.join(timeout=5)

    def run_once(self) -> dict[str, bool]:
        """Every job now, for platforms without background threads. False = failed, retried next time."""
        return {name: self._run(name, job) for name, _, job in self.jobs}

    @staticmethod
    def _run(name: str, job) -> bool:
        try:
            job()
            return True
        except Exception as e:  # noqa: BLE001 - retried on the next round
            log.warning("%s failed, will retry: %s", name, e)
            return False

    def _loop(self) -> None:
        due = {name: 0.0 for name, _, _ in self.jobs}
        while not self._stop.is_set():
            for name, every, job in self.jobs:
                if time.monotonic() >= due[name]:
                    due[name] = time.monotonic() + every
                    self._run(name, job)
            self._stop.wait(5)
