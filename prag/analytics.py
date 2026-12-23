"""Usage analytics for one tenant, computed from the audit log (so for auditors only)."""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from .audit import AuditLog
from .db import Database
from .visitor import current_visitor


def summarize(audit: AuditLog, db: Database, tenant_id: str, days: int) -> dict[str, Any]:
    today = datetime.now(timezone.utc).date()
    first = today - timedelta(days=days - 1)
    entries = audit.entries(tenant_id, limit=None, event="rag.query", since=first.isoformat())
    outcomes = [(e, _outcome(e)) for e in entries]
    totals = Counter(o for _, o in outcomes)
    daily = {(first + timedelta(days=i)).isoformat(): Counter() for i in range(days)}
    for e, outcome in outcomes:
        daily.setdefault(e["ts"][:10], Counter())[outcome] += 1
    latencies = sorted(e["latency_ms"] for e, o in outcomes if o == "answered")
    docs = Counter(d for e in entries for d in {r["doc_id"] for r in e.get("retrieved", [])})
    feedback = db.one("SELECT COALESCE(SUM(CASE WHEN m.feedback=1 THEN 1 END),0) AS up, COALESCE(SUM(CASE WHEN m.feedback=-1 THEN 1 END),0) AS down FROM messages m"
                      " JOIN conversations c ON c.id=m.conversation_id WHERE c.tenant_id=? AND m.created_at>=? AND c.visitor=?",
                      tenant_id, first.isoformat(), current_visitor())
    unanswered = [{"seq": e["seq"], "ts": e["ts"], "user_id": e["user_id"], "question": e.get("question", "")}
                  for e, o in outcomes if o == "unanswered"]
    return {
        "days": days,
        "totals": {"queries": len(entries), "users": len({e["user_id"] for e in entries}),
                   **{o: totals[o] for o in OUTCOMES},
                   "blocked_by_postcheck": sum(len(e.get("blocked_by_postcheck") or []) for e in entries)},
        "latency_ms": {"p50": _percentile(latencies, 50), "p95": _percentile(latencies, 95)},
        "feedback": feedback,
        "daily": [{"date": d, **{o: c[o] for o in OUTCOMES}} for d, c in sorted(daily.items())],
        "top_documents": [{"doc_id": d, "queries": n} for d, n in docs.most_common(8)],
        "top_users": [{"user_id": u, "queries": n} for u, n in Counter(e["user_id"] for e in entries).most_common(8)],
        "unanswered": unanswered[:20],
    }


OUTCOMES = ("answered", "unanswered", "failed")


def _outcome(e: dict[str, Any]) -> str:
    """Failed includes answers the user stopped. Entries from before `answered` existed count
    as answered whenever any context was found."""
    if e.get("status") != "ok":
        return "failed"
    return "answered" if e.get("answered", bool(e.get("retrieved"))) else "unanswered"


def _percentile(values: list[float], p: int) -> float | None:
    return values[max(0, math.ceil(len(values) * p / 100) - 1)] if values else None
