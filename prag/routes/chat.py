"""Questions, conversations, feedback and access requests."""
import json
import logging
from typing import Annotated, Any, Iterator, Literal

import anyio
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..conversations import public_answer
from ..deps import Admin, CurrentUser, Svc, client_address, record, user_json
from ..llm import LLMError

log = logging.getLogger("prag.api")
router = APIRouter(tags=["chat"])


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")  # roles, tenant or clearance in the body are rejected
    question: str = Field(min_length=1, max_length=2000)


class ChatQuestion(Question):
    conversation_id: str | None = None


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)


class Share(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shared: bool


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Literal[-1, 1] | None
    comment: str = Field(default="", max_length=1000)


class NewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=3, max_length=500)
    reason: str = Field(default="", max_length=1000)


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool
    doc_id: str | None = None
    note: str = Field(default="", max_length=1000)


def _limit(s, user, request: Request) -> None:
    address = client_address(request, s)  # in a public demo, strangers share the accounts
    s.question_limiter.check(address if s.quota else f"{user.tenant_id}/{user.user_id}", "You're asking questions too quickly")
    if s.quota:
        s.quota.use(address)


@router.post("/query")
def query(body: Question, request: Request, user: CurrentUser, s: Svc):
    """One question, one JSON answer. Nothing is saved except the audit entry."""
    _limit(s, user, request)
    try:
        ans = s.pipeline.ask(user, body.question)
    except LLMError as e:  # audit entry with status=error was already written
        raise HTTPException(503, str(e)) from e
    except Exception as e:
        log.exception("query failed")
        raise HTTPException(500, f"internal error ({type(e).__name__}); see server log") from e
    return {**public_answer(ans), "user": user_json(user)}


@router.post("/chat")
def chat(body: ChatQuestion, request: Request, user: CurrentUser, s: Svc):
    """Server-sent events: start (sources), token..., then done or error."""
    _limit(s, user, request)
    return StreamingResponse(_sse(s.conversations.ask(user, body.question, body.conversation_id)),
                             media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


async def _sse(events: Iterator[tuple[str, Any]]):
    """Runs the blocking generator in worker threads and always closes it, so that a dropped
    connection stops generation and still writes the audit entry."""
    try:
        while True:
            item = await run_in_threadpool(next, events, None)
            if item is None:
                return
            yield _event(*item)
    except LLMError as e:
        yield _event("error", str(e))
    except Exception as e:  # noqa: BLE001 - the response has started, so report it in the stream
        log.exception("chat failed")
        yield _event("error", f"internal error ({type(e).__name__}); see server log")
    finally:
        with anyio.CancelScope(shield=True):
            await run_in_threadpool(events.close)


def _event(kind: str, data: Any) -> str:
    return f"event: {kind}\ndata: {json.dumps(data)}\n\n"


@router.get("/conversations")
def conversations(user: CurrentUser, s: Svc, q: Annotated[str, Query(max_length=200)] = ""):
    return s.conversations.list(user, q)


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: str, user: CurrentUser, s: Svc):
    return s.conversations.get(user, conversation_id)


@router.patch("/conversations/{conversation_id}", status_code=204)
def rename_conversation(conversation_id: str, body: Rename, user: CurrentUser, s: Svc):
    s.conversations.rename(user, conversation_id, body.title)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, user: CurrentUser, s: Svc):
    s.conversations.delete(user, conversation_id)


@router.delete("/conversations")
def delete_all_conversations(user: CurrentUser, s: Svc):
    n = s.conversations.delete_all(user)
    record(s, "conversation.delete_all", user, conversations=n)
    return {"deleted": n}


@router.put("/conversations/{conversation_id}/share", status_code=204)
def share_conversation(conversation_id: str, body: Share, user: CurrentUser, s: Svc):
    s.conversations.share(user, conversation_id, body.shared)
    record(s, "conversation.share" if body.shared else "conversation.unshare", user, conversation_id=conversation_id)


@router.get("/shared/{conversation_id}")
def shared_conversation(conversation_id: str, user: CurrentUser, s: Svc):
    conv = s.conversations.get_shared(user, conversation_id)
    if conv["user_id"] != user.user_id:
        docs = {src["doc_id"] for m in conv["messages"] if m["response"] for src in m["response"]["sources"]}
        record(s, "conversation.view_shared", user, conversation_id=conversation_id, owner=conv["user_id"], docs=sorted(docs))
    return conv


@router.put("/messages/{message_id}/feedback", status_code=204)
def feedback(message_id: str, body: Feedback, user: CurrentUser, s: Svc):
    request_id = s.conversations.set_feedback(user, message_id, body.value, body.comment)
    record(s, "rag.feedback", user, request_id, value=body.value, comment=body.comment)


@router.post("/access-requests", status_code=201)
def request_access(body: NewRequest, user: CurrentUser, s: Svc):
    out = s.access_requests.create(user, body.topic, body.reason)
    record(s, "access.request", user, out["id"], topic=body.topic)
    return out


@router.get("/access-requests/mine")
def my_requests(user: CurrentUser, s: Svc):
    return s.access_requests.mine(user)


@router.get("/access-requests")
def tenant_requests(admin: Admin, s: Svc):
    return s.access_requests.for_tenant(admin.tenant_id)


@router.post("/access-requests/{request_id}/resolve")
def resolve_request(request_id: str, body: Resolution, admin: Admin, s: Svc):
    out = s.access_requests.resolve(admin, request_id, body.approve, body.doc_id, body.note)
    record(s, "access.resolve", admin, request_id, status=out["status"], doc_id=body.doc_id if body.approve else None,
           target_user=out["user_id"])
    return out
