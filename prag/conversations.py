"""Saved conversations.

Saved answers contain document text, so permissions are re-checked every time one is used.
Each message remembers every document it was derived from; if the user can no longer read
one of them, the answer is withheld from the screen and never fed back to the model.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from typing import Any, Iterator

from .db import Database, now
from .documents import DocumentService
from .errors import NotFound
from .models import AccessControl, User
from .pipeline import Answer, RAGPipeline, Turn
from .policy import can_access
from .visitor import current_visitor

HISTORY_TURNS = 4


class ConversationService:
    def __init__(self, db: Database, documents: DocumentService, pipeline: RAGPipeline):
        self.db, self.documents, self.pipeline = db, documents, pipeline

    def list(self, user: User, search: str = "", limit: int = 200) -> list[dict[str, Any]]:
        pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return self.db.all(  # searches the user's own words only: matching answers could reveal withheld text
            "SELECT id, title, shared, created_at, updated_at FROM conversations c WHERE tenant_id=? AND user_id=? AND visitor=?"
            " AND (LOWER(title) LIKE LOWER(?) ESCAPE '\\' OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id"
            " AND LOWER(m.question) LIKE LOWER(?) ESCAPE '\\')) ORDER BY updated_at DESC LIMIT ?",
            user.tenant_id, user.user_id, current_visitor(), pattern, pattern, limit)

    def _own(self, user: User, conversation_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT id, title, shared, created_at, updated_at FROM conversations WHERE id=? AND tenant_id=? AND user_id=? AND visitor=?",
                          conversation_id, user.tenant_id, user.user_id, current_visitor())
        if row is None:
            raise NotFound("conversation not found")
        return row

    def _messages(self, conversation_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM messages WHERE conversation_id=? ORDER BY seq", conversation_id)

    @staticmethod
    def _still_allowed(user: User, message: dict[str, Any], acls: dict[str, AccessControl]) -> bool:
        return all(d in acls and can_access(user, acls[d]) for d in json.loads(message["context_docs"]))

    def get(self, user: User, conversation_id: str) -> dict[str, Any]:
        conv = self._own(user, conversation_id)
        acls = self.documents.acls(user.tenant_id)
        out = []
        for m in self._messages(conversation_id):
            withheld = not self._still_allowed(user, m, acls)
            out.append({"id": m["id"], "question": m["question"], "status": m["status"], "error": m["error"],
                        "feedback": m["feedback"], "created_at": m["created_at"], "withheld": withheld,
                        "response": None if withheld else json.loads(m["response"])})
        return {**conv, "messages": out}

    def share(self, user: User, conversation_id: str, shared: bool) -> None:
        self._own(user, conversation_id)
        with self.db.tx() as c:
            c.execute("UPDATE conversations SET shared=? WHERE id=?", (int(shared), conversation_id))

    def get_shared(self, viewer: User, conversation_id: str) -> dict[str, Any]:
        """A colleague's shared conversation, cut down to what the *viewer* may read. Where an answer
        is withheld the question is too, since it can give away what the answer is about."""
        conv = self.db.one("SELECT id, user_id, title, updated_at FROM conversations WHERE id=? AND tenant_id=? AND shared=1",
                           conversation_id, viewer.tenant_id)
        if conv is None:
            raise NotFound("conversation not found, or no longer shared")
        acls = self.documents.acls(viewer.tenant_id)
        out = []
        for m in self._messages(conversation_id):
            withheld = not self._still_allowed(viewer, m, acls)
            response = None if withheld else json.loads(m["response"])
            if response:
                response["filter"] = response["retrieval"] = None  # describe the owner's access, not the viewer's
            out.append({"id": m["id"], "question": None if withheld else m["question"], "status": m["status"], "error": None,
                        "feedback": None, "created_at": m["created_at"], "withheld": withheld, "response": response})
        if any(m["withheld"] for m in out):
            conv["title"] = "Shared conversation"  # the title is the first question
        return {**conv, "messages": out}

    def delete_all(self, user: User) -> int:
        with self.db.tx() as c:
            return c.execute("DELETE FROM conversations WHERE tenant_id=? AND user_id=? AND visitor=?",
                             (user.tenant_id, user.user_id, current_visitor())).rowcount

    def rename(self, user: User, conversation_id: str, title: str) -> None:
        self._own(user, conversation_id)
        with self.db.tx() as c:
            c.execute("UPDATE conversations SET title=? WHERE id=?", (title, conversation_id))

    def delete(self, user: User, conversation_id: str) -> None:
        self._own(user, conversation_id)
        with self.db.tx() as c:
            c.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))

    def set_feedback(self, user: User, message_id: str, value: int | None, comment: str) -> str:
        """Returns the audit request_id of the rated answer."""
        row = self.db.one("SELECT m.id, m.response FROM messages m JOIN conversations c ON c.id=m.conversation_id"
                          " WHERE m.id=? AND c.tenant_id=? AND c.user_id=? AND c.visitor=?", message_id, user.tenant_id, user.user_id, current_visitor())
        if row is None:
            raise NotFound("message not found")
        with self.db.tx() as c:
            c.execute("UPDATE messages SET feedback=?, feedback_comment=? WHERE id=?", (value, comment or None, message_id))
        return json.loads(row["response"])["request_id"]

    def history(self, user: User, conversation_id: str) -> list[Turn]:
        acls = self.documents.acls(user.tenant_id)
        turns = []
        for m in self._messages(conversation_id):
            if m["status"] == "ok" and self._still_allowed(user, m, acls):
                turns.append(Turn(m["question"], json.loads(m["response"])["answer"], frozenset(json.loads(m["context_docs"]))))
        return turns[-HISTORY_TURNS:]

    def ask(self, user: User, question: str, conversation_id: str | None) -> Iterator[tuple[str, Any]]:
        """Stream an answer and save the exchange, whatever way it ends."""
        if conversation_id:
            self._own(user, conversation_id)
            history = self.history(user, conversation_id)
        else:
            conversation_id, history = uuid.uuid4().hex, []
        return self._run(user, question, conversation_id, history)

    def _run(self, user: User, question: str, conversation_id: str, history: list[Turn]) -> Iterator[tuple[str, Any]]:
        message_id = uuid.uuid4().hex
        answer: Answer | None = None
        text, status, error = "", "cancelled", None
        events = self.pipeline.stream(user, question, history)
        try:
            for kind, value in events:
                if kind == "token":
                    text += value
                    yield kind, value
                    continue
                answer = value
                if kind == "done":
                    status = "ok"
                    break
                yield "start", {"conversation_id": conversation_id, "message_id": message_id, **public_answer(answer)}
        except GeneratorExit:
            events.close()  # writes the "cancelled" audit entry
            raise
        except Exception as e:
            status, error = "error", str(e)
            raise
        finally:
            if answer is not None:
                if status != "ok":
                    answer.answer = text
                self._save(user, question, conversation_id, message_id, answer, status, error)
        yield "done", public_answer(answer)

    def _save(self, user: User, question: str, conversation_id: str, message_id: str, answer: Answer,
              status: str, error: str | None) -> None:
        ts = now()
        with self.db.tx() as c:
            c.execute("INSERT INTO conversations (id, tenant_id, user_id, title, created_at, updated_at, visitor) VALUES (?,?,?,?,?,?,?)"
                      " ON CONFLICT (id) DO UPDATE SET updated_at=excluded.updated_at",
                      (conversation_id, user.tenant_id, user.user_id, _title(question), ts, ts, current_visitor()))
            c.execute("INSERT INTO messages (id, conversation_id, seq, question, status, response, context_docs, error, created_at)"
                      " VALUES (?,?,(SELECT COALESCE(MAX(seq),0)+1 FROM messages WHERE conversation_id=?),?,?,?,?,?,?)",
                      (message_id, conversation_id, conversation_id, question, status, json.dumps(public_answer(answer)),
                       json.dumps(answer.context_docs), error, ts))


def public_answer(a: Answer) -> dict[str, Any]:
    out = asdict(a)
    del out["context_docs"]
    return out


def _title(question: str) -> str:
    line = " ".join(question.split())
    return line if len(line) <= 60 else line[:57].rsplit(" ", 1)[0] + "…"
