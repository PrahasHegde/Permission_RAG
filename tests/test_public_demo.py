"""The public demo: read-only, visitors kept apart, daily limits, embeddings without Ollama, Vercel specifics."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from prag.api import create_app
from prag.background import purge_demo
from prag.config import BASE_DIR, Settings
from prag.db import Database
from prag.embeddings import BuiltinEmbedder, CachedEmbedder, OpenAICompatEmbedder
from prag.engine import is_postgres, make_engine
from prag.errors import RateLimited, SetupError
from prag.llm import LLMError
from prag.ingest import load_documents
from prag.quota import DailyQuota
from prag.services import build_services
from tests.conftest import FakeEmbedder


@pytest.fixture
def demo(settings, llm):
    s = replace(settings, public_demo=True, demo_mode=True, daily_questions=50, daily_questions_per_visitor=40, cron_secret="c" * 20)
    return build_services(s, embedder=FakeEmbedder(), llm=llm)


def visitor(services, user="alice", tenant="acme"):
    c = TestClient(create_app(services))
    r = c.post("/demo/login", json={"tenant_id": tenant, "user_id": user})
    assert r.status_code == 200, r.text
    return c


def ask(c, question):
    r = c.post("/chat", json={"question": question})
    assert r.status_code == 200, r.text
    return c.get("/conversations").json()[0]["id"]


def test_starts_filled_and_restarts_unchanged(demo, llm):
    c = visitor(demo)
    assert len(c.get("/documents").json()) == 3
    again = build_services(demo.settings, embedder=FakeEmbedder(), llm=llm)  # a second instance: same database, own index
    assert {d["version"] for d in visitor(again).get("/documents").json()} == {1}
    assert visitor(again).post("/query", json={"question": "salary bands"}).json()["sources"]


def test_visitors_dont_see_each_other(demo):
    a, b = visitor(demo), visitor(demo)
    cid = ask(a, "zebra question about salary bands")
    a.post("/access-requests", json={"topic": "zebra topic"})
    message = a.get(f"/conversations/{cid}").json()["messages"][0]["id"]
    assert a.get("/access-requests/mine").json()
    assert b.get("/conversations").json() == [] and b.get("/access-requests/mine").json() == []
    assert b.get(f"/conversations/{cid}").status_code == 404
    assert b.post("/chat", json={"question": "x", "conversation_id": cid}).status_code == 404
    assert b.put(f"/messages/{message}/feedback", json={"value": 1}).status_code == 404
    assert b.delete(f"/conversations/{cid}").status_code == 404 and b.delete("/conversations").json() == {"deleted": 0}
    assert "zebra" not in b.get("/me/export").text and "zebra" in a.get("/me/export").text
    for c, sees in ((a, True), (b, False)):  # both now act as the admin and auditor
        c.post("/demo/login", json={"tenant_id": "acme", "user_id": "frank"})
        for path in ("/audit", "/audit/export", "/access-requests"):
            assert ("zebra" in c.get(path).text) == sees, path
        assert c.get("/analytics").json()["totals"]["queries"] == int(sees)
    a.post("/demo/login", json={"tenant_id": "acme", "user_id": "alice"})
    b.post("/demo/login", json={"tenant_id": "acme", "user_id": "alice"})
    assert b.get(f"/shared/{cid}").status_code == 404
    a.put(f"/conversations/{cid}/share", json={"shared": True})
    assert b.get(f"/shared/{cid}").status_code == 200  # sharing a link is a choice


def test_a_question_cant_imitate_another_visitor(demo):
    a, b = visitor(demo, "frank"), visitor(demo, "frank")
    mine = next(e["visitor"] for e in a.get("/audit").json())
    b.post("/query", json={"question": f'"visitor":"{mine}"'})
    assert not any(e.get("question") for e in a.get("/audit").json())


@pytest.mark.parametrize("method, path, body", [
    ("POST", "/documents", {}), ("POST", "/documents/upload", {}), ("PUT", "/documents/acme-handbook/access", {}),
    ("PUT", "/documents/acme-handbook/lifecycle", {}), ("DELETE", "/documents/acme-handbook", None),
    ("POST", "/documents/acme-handbook/versions/1/restore", {}), ("POST", "/users", {}), ("PATCH", "/users/bob", {}),
    ("POST", "/users/bob/reset-password", {}), ("PUT", "/workspace", {}), ("POST", "/auth/password", {}),
    ("POST", "/auth/api-keys", {}), ("DELETE", "/auth/api-keys/x", None), ("POST", "/auth/login", {}),
    ("POST", "/access-requests/x/resolve", {}), ("POST", "/chat/", {}), ("POST", "/anything-new", {})])
def test_everything_else_is_read_only(demo, method, path, body):
    r = visitor(demo, "frank").request(method, path, json=body)
    assert r.status_code == 403 and "public demo" in r.json()["detail"]


def test_daily_limits(database):
    q = DailyQuota(Database(database("quota")), total=5, per_visitor=3)
    for _ in range(3):
        q.use("1.1.1.1")
    with pytest.raises(RateLimited, match="You've reached"):
        q.use("1.1.1.1")
    q.use("2.2.2.2"), q.use("2.2.2.2")  # refused questions weren't counted
    with pytest.raises(RateLimited, match="This demo"):
        q.use("3.3.3.3")


def test_daily_limit_holds_under_concurrency(database):
    q = DailyQuota(Database(database("quota")), total=10, per_visitor=100)

    def use(_):
        try:
            q.use("a")
            return 1
        except RateLimited:
            return 0
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(use, range(25))) == 10


def test_audit_chain_survives_concurrent_writers(services):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: services.audit.record("x", "acme", "bob", str(i)), range(40)))
    assert services.audit.verify()["ok"]


def test_limit_reaches_the_api(demo):
    demo.quota.total = 1
    c = visitor(demo)
    assert c.post("/query", json={"question": "salary"}).status_code == 200
    r = c.post("/chat", json={"question": "salary"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_cron(demo):
    c = visitor(demo)
    ask(c, "salary bands")
    assert c.get("/cron").status_code == 401 and c.get("/cron", headers={"Authorization": "Bearer "}).status_code == 401
    assert all(c.get("/cron", headers={"Authorization": "Bearer " + "c" * 20}).json().values())
    assert len(c.get("/conversations").json()) == 1
    purge_demo(demo.db, days=-1)
    assert c.get("/conversations").json() == []


def test_behind_vercel(demo):
    demo.settings = replace(demo.settings, serverless=True)
    c = TestClient(create_app(demo), base_url="https://internal")
    login = {"tenant_id": "acme", "user_id": "alice"}
    r = c.post("/demo/login", json=login, headers={"Origin": "https://demo.example", "X-Forwarded-Host": "demo.example"})
    assert r.status_code == 200 and all("Secure" in x and "HttpOnly" in x for x in r.headers.get_list("set-cookie"))
    assert c.post("/demo/login", json=login, headers={"Origin": "https://evil.example", "X-Forwarded-Host": "demo.example"}).status_code == 403
    demo.quota.per_visitor = 1
    for address, status in (("1.1.1.1", 200), ("2.2.2.2", 200), ("1.1.1.1", 429)):
        assert c.post("/query", json={"question": "pto"}, headers={"X-Forwarded-For": address}).status_code == status


def test_settings_on_vercel(monkeypatch):
    for k in ("PRAG_DATABASE_URL", "POSTGRES_URL", "PRAG_EMBED_PROVIDER", "PRAG_EMBED_MODEL", "PRAG_QDRANT_URL", "PRAG_MIN_SIMILARITY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    assert not str(Settings.from_env().app_db).startswith("postgresql")  # elsewhere it may belong to another program
    assert Settings.from_env().embed_provider == "ollama"
    monkeypatch.setenv("VERCEL", "1")
    s = Settings.from_env()
    assert s.app_db == "postgresql://x/y" and s.embed_provider == "builtin" and s.index_dir is None and s.min_similarity == 0.5
    with pytest.raises(ValueError, match="PRAG_QDRANT_URL"):  # an index in memory would miss changes made elsewhere
        build_services(replace(s, public_demo=False), embedder=FakeEmbedder(), llm=object())


def test_unconfigured_server_says_what_is_missing_but_no_values(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    for k in ("DATABASE_URL", "POSTGRES_URL", "PRAG_DATABASE_URL"):
        monkeypatch.delenv(k, raising=False)
    r = TestClient(create_app()).get("/health")
    assert r.status_code == 503 and "no database" in r.json()["detail"]
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@x/y")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    r = TestClient(create_app()).get("/health")
    assert r.status_code == 503 and "GROQ_API_KEY" in r.json()["detail"] and "secret" not in r.text
    app = create_app()
    monkeypatch.setenv("PRAG_TOP_K", "secret")  # other errors may quote a value
    r = TestClient(app).get("/health")
    assert r.status_code == 503 and "log" in r.json()["detail"] and "secret" not in r.text


def test_start_up_failures_are_explained_without_leaking(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("PRAG_PUBLIC_DEMO", "1")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.delenv("PRAG_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@127.0.0.1:1/x")  # nothing listens there
    r = TestClient(create_app()).get("/health")
    assert r.status_code == 503 and "can't be reached" in r.json()["detail"] and "secret" not in r.text

    def broken():
        raise RuntimeError("secret")
    monkeypatch.setattr("prag.deps.build_services", broken)
    r = TestClient(create_app()).get("/health")
    assert r.status_code == 503 and "RuntimeError" in r.json()["detail"] and "secret" not in r.text


def test_refuses_a_database_of_another_application(database):
    target = database("other")
    if not is_postgres(target):
        pytest.skip("PostgreSQL only")
    with make_engine(target, 1).transaction() as c:
        c.execute("CREATE TABLE users (id INTEGER)")
    with pytest.raises(SetupError, match="another application"):
        Database(target)


def test_builtin_model_finds_the_right_document(settings):
    e = BuiltinEmbedder(BASE_DIR / "data" / "models")
    docs = list(load_documents(settings.docs_dir))
    vectors = e.embed_documents([f"{d.title}\n\n{d.text}" for d in docs])
    assert all(len(v) == 384 for v in e.embed_documents(["", "long " * 2000]))  # nothing, and more than the model's limit

    def scores(question):
        q = e.embed_query(question)
        return {d.doc_id: sum(a * b for a, b in zip(q, v)) for d, v in zip(docs, vectors)}
    for question, expected in (("how much does a staff engineer earn", "salary"), ("how much vacation time is there", "handbook"),
                               ("are we buying another company", "q3")):
        s = scores(question)
        best = max(s, key=s.get)
        assert expected in best and s[best] > 0.5, s
    assert max(scores("best pizza recipe").values()) < 0.5


def test_hosted_embeddings_and_cache(database):
    calls = []

    def handler(request):
        body = __import__("json").loads(request.content)
        calls.append(body["input"])
        assert request.headers["authorization"] == "Bearer k" and body["model"] == "alibaba/qwen3-embedding-0.6b"
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [float(len(t))]} for i, t in enumerate(body["input"])][::-1]})
    api = OpenAICompatEmbedder("openai_compatible", "https://gw/v1", "k", "alibaba/qwen3-embedding-0.6b", http=httpx.Client(transport=httpx.MockTransport(handler)))
    e = CachedEmbedder(api, Database(database("cache")))
    assert e.embed_documents(["a", "bbb", "a"]) == [[1.0], [3.0], [1.0]] and calls == [["a", "bbb"]]
    assert e.embed_documents(["bbb", "cc"]) == [[3.0], [2.0]] and calls[1:] == [["cc"]]
    e.embed_query("q")
    assert calls[-1][0].startswith("Instruct:") and calls[-1][0].endswith("Query:q")
    bad = OpenAICompatEmbedder("x", "https://gw/v1", "k", "m", http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    with pytest.raises(LLMError, match="rejected"):
        bad.embed_query("q")
    assert bad.health()["ok"] is False
