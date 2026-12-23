"""Daily question limits for a public demo, so that strangers can't use up the model's quota.
Counted in the database, because a serverless app runs as several short-lived processes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .db import Database
from .errors import RateLimited
from .security import token_hash


class DailyQuota:
    def __init__(self, db: Database, total: int, per_visitor: int):
        self.db, self.total, self.per_visitor = db, total, per_visitor

    def use(self, address: str) -> None:
        """Count one question from a network address, or raise RateLimited."""
        t = datetime.now(timezone.utc)
        day = t.date().isoformat()
        midnight = datetime.combine(t.date() + timedelta(days=1), datetime.min.time(), timezone.utc)
        limits = ((token_hash(f"{day} {address}")[:32], self.per_visitor, "You've reached today's limit for this demo"),
                  ("all", self.total, "This demo has reached its limit for today"))
        with self.db.tx() as c:
            for key, limit, message in limits:
                row = c.execute("SELECT n FROM usage WHERE day=? AND key=?", (day, key)).fetchone()
                if row and row["n"] >= limit:
                    raise RateLimited(f"{message}. It starts again at midnight UTC.", int((midnight - t).total_seconds()) + 1)
            for key, _, _ in limits:
                c.execute("INSERT INTO usage (day, key, n) VALUES (?,?,1) ON CONFLICT (day, key) DO UPDATE SET n=usage.n+1", (day, key))
