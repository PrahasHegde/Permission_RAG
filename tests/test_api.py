import pytest
from fastapi.testclient import TestClient

from prag.api import create_app


@pytest.fixture
def client(services):
    return TestClient(create_app(services))


def H(key):
    return {"X-API-Key": key}


def test_requires_api_key(client):
    assert client.post("/query", json={"question": "hi"}).status_code == 401
    assert client.post("/query", json={"question": "hi"}, headers=H("nope")).status_code == 401


def test_client_cannot_assert_roles_or_tenant(client):
    r = client.post("/query", headers=H("acme-dave-dev-key"),
                    json={"question": "salary bands", "roles": ["hr"], "tenant_id": "acme", "clearance": "restricted"})
    assert r.status_code == 422


def test_query_returns_only_authorized_sources(client):
    r = client.post("/query", headers=H("acme-dave-dev-key"), json={"question": "salary bands senior engineer"})
    assert r.status_code == 200
    assert all(s["classification"] == "public" for s in r.json()["sources"])


def test_audit_requires_auditor_and_is_tenant_scoped(client):
    client.post("/query", headers=H("acme-dave-dev-key"), json={"question": "pto"})
    client.post("/query", headers=H("globex-gina-dev-key"), json={"question": "pto"})
    assert client.get("/audit", headers=H("acme-dave-dev-key")).status_code == 403
    acme = client.get("/audit", headers=H("acme-frank-dev-key")).json()
    globex = client.get("/audit", headers=H("globex-gina-dev-key")).json()
    assert acme and {e["tenant_id"] for e in acme} == {"acme"}
    assert globex and {e["tenant_id"] for e in globex} == {"globex"}
    assert client.get("/audit/verify", headers=H("acme-frank-dev-key")).json()["ok"]


def test_document_upsert_is_scoped_to_callers_tenant(client, services):
    body = {"doc_id": "new-policy", "title": "New Policy", "text": "Bring your dog to work on Fridays.",
            "classification": "internal", "allowed_roles": ["*"]}
    assert client.post("/documents", headers=H("acme-bob-dev-key"), json=body).status_code == 403  # not admin
    r = client.post("/documents", headers=H("acme-frank-dev-key"), json=body)
    assert r.status_code == 201
    gina = services.directory.find("gina")
    assert "new-policy" not in {c.doc_id for c in services.store.search(gina, "dog", 1000)[0]}
    bob = services.directory.find("bob")
    assert "new-policy" in {c.doc_id for c in services.store.search(bob, "dog", 1000)[0]}


def test_cannot_inject_tenant_into_document(client):
    body = {"doc_id": "x", "title": "x", "text": "x", "classification": "public",
            "allowed_roles": ["*"], "tenant_id": "globex"}
    assert client.post("/documents", headers=H("acme-frank-dev-key"), json=body).status_code == 422


def test_cannot_create_doc_above_own_clearance(client):
    body = {"doc_id": "x", "title": "x", "text": "x", "classification": "restricted", "allowed_roles": ["*"]}
    assert client.post("/documents", headers=H("acme-frank-dev-key"), json=body).status_code == 403


def test_demo_endpoints_hidden_unless_demo_mode(client):
    assert client.get("/demo/users").status_code == 404
    assert client.get("/demo/matrix").status_code == 404


def test_demo_matrix_matches_policy(services):
    from dataclasses import replace
    services.settings = replace(services.settings, demo_mode=True)
    c = TestClient(create_app(services))
    users = c.get("/demo/users").json()
    assert {u["user_id"] for u in users} >= {"alice", "dave", "gina"}
    m = c.get("/demo/matrix").json()
    salary = next(d for d in m["documents"] if d["doc_id"] == "acme-salary-bands-2026")
    assert salary["access"]["acme/alice"] and not salary["access"]["acme/dave"] and not salary["access"]["globex/gina"]


def test_ui_and_health_served(client):
    r = client.get("/")
    assert r.status_code == 200 and ('id="root"' in r.text or "UI not built" in r.text)
    h = client.get("/health").json()
    assert h["llm"]["provider"] == "fake" and h["llm"]["ok"] and "embeddings" in h


def test_query_response_includes_trace(client):
    r = client.post("/query", headers=H("acme-bob-dev-key"), json={"question": "payments failover"}).json()
    assert r["blocked"] == 0 and r["filter"]["tenant_id"] == "acme" and "engineer" in r["filter"]["roles_any"]
    assert r["user"]["user_id"] == "bob"


def test_llm_error_message_reaches_client(client, llm, monkeypatch):
    from prag.llm import LLMError
    def limited(messages):
        raise LLMError("groq free-tier rate limit reached; try again in ~5s.")
    monkeypatch.setattr(llm, "generate", limited)
    r = client.post("/query", headers=H("acme-bob-dev-key"), json={"question": "payments failover"})
    assert r.status_code == 503 and "rate limit" in r.json()["detail"]
