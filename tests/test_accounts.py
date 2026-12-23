"""Passwords, sessions, API keys, and what a tenant admin may and may not do."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from prag.api import create_app
from prag.security import hash_password, verify_password
from tests.helpers import ALICE, BOB, DAVE, FRANK, GINA, H

PW = "correct horse battery"


@pytest.fixture
def client(services):
    services.directory.set_password("acme", "frank", PW)
    services.directory.set_password("acme", "bob", PW)
    return TestClient(create_app(services))


def login(client, user="frank", password=PW, tenant="acme"):
    return client.post("/auth/login", json={"tenant_id": tenant, "user_id": user, "password": password})


def test_password_hashing():
    h = hash_password("secret")
    assert verify_password("secret", h) and not verify_password("Secret", h) and not verify_password("secret", None)
    assert h != hash_password("secret")  # salted


def test_login_session_logout(client):
    assert client.get("/me").status_code == 401
    r = login(client)
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    assert client.get("/me").json()["user_id"] == "frank"
    token = client.cookies["prag_session"]
    client.post("/auth/logout")
    client.cookies.set("prag_session", token)
    assert client.get("/me").status_code == 401  # ended on the server, not just in the browser


def test_failures_look_the_same_and_are_limited(client):
    wrong, missing = login(client, password="nope"), login(client, user="nobody", password="nope")
    assert (wrong.status_code, wrong.json()) == (missing.status_code, missing.json()) == (401, wrong.json())
    codes = [login(client, password="nope").status_code for _ in range(10)]
    assert codes[-1] == 429 and login(client).status_code == 429


def test_secrets_are_not_stored_in_the_clear(client, services):
    login(client)
    dump = "\n".join(str(services.db.all(f"SELECT * FROM {t}")) for t in ("users", "sessions", "api_keys")).encode()
    for secret in (PW, FRANK, client.cookies["prag_session"]):
        assert secret.encode() not in dump


def test_role_change_and_disable_apply_to_open_sessions(client, services):
    login(client, "bob")
    assert client.patch("/users/bob", headers=H(FRANK), json={"clearance": "public"}).status_code == 200
    assert client.get("/me").json()["clearance"] == "public"
    client.patch("/users/bob", headers=H(FRANK), json={"active": False})
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=H(BOB)).status_code == 401
    assert login(client, "bob").status_code == 401


def test_new_user_must_change_password(client):
    r = client.post("/users", headers=H(FRANK), json={"user_id": "henry", "roles": ["engineer"], "clearance": "internal"})
    temp = r.json()["temporary_password"]
    assert r.status_code == 201 and login(client, "henry", temp).json()["must_change_password"]
    assert client.get("/documents").status_code == 403
    assert client.post("/auth/api-keys", json={"name": "x"}).status_code == 403
    assert client.post("/auth/password", json={"current_password": temp, "new_password": "short"}).status_code == 422
    assert client.post("/auth/password", json={"current_password": "wrong", "new_password": PW}).status_code == 403
    assert client.post("/auth/password", json={"current_password": temp, "new_password": PW}).status_code == 204
    assert client.get("/documents").status_code == 200


def test_password_change_ends_other_sessions(client, services):
    other = services.directory.start_session(services.directory.get("acme", "frank"))
    login(client)
    client.post("/auth/password", json={"current_password": PW, "new_password": PW + "!"})
    assert client.get("/me").status_code == 200
    assert services.directory.session_user(other) is None


def test_api_key_lifecycle(client):
    assert client.post("/auth/api-keys", headers=H(FRANK), json={"name": "x"}).status_code == 403  # a key can't mint keys
    login(client)
    made = client.post("/auth/api-keys", json={"name": "ci"}).json()
    assert client.get("/me", headers=H(made["api_key"])).json()["user_id"] == "frank"
    assert made["api_key"] not in client.get("/auth/api-keys").text
    client.delete(f"/auth/api-keys/{made['id']}")
    assert client.get("/me", headers=H(made["api_key"])).status_code == 401


def test_admin_cannot_escalate(client):
    """frank is confidential; alice and carol are restricted."""
    f = H(FRANK)
    assert client.post("/users/alice/reset-password", headers=f).status_code == 403
    assert client.patch("/users/alice", headers=f, json={"active": False}).status_code == 403
    assert client.post("/users", headers=f, json={"user_id": "x", "roles": ["hr"], "clearance": "restricted"}).status_code == 403
    assert client.patch("/users/bob", headers=f, json={"clearance": "restricted"}).status_code == 403
    assert client.patch("/users/frank", headers=f, json={"roles": ["admin", "finance"]}).status_code == 403
    assert client.patch("/users/bob", headers=f, json={"roles": ["*"]}).status_code == 422


def test_user_admin_is_admin_only_and_tenant_scoped(client):
    assert client.get("/users", headers=H(ALICE)).status_code == 403
    assert {u["tenant_id"] for u in client.get("/users", headers=H(FRANK)).json()} == {"acme"}
    assert client.patch("/users/gina", headers=H(FRANK), json={"active": False}).status_code == 404
    assert client.get("/me", headers=H(GINA)).status_code == 200


def test_cross_site_writes_are_refused(client):
    login(client)
    body = {"title": "x"}
    assert client.patch("/conversations/x", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.patch("/conversations/x", json=body, headers={"Origin": "http://testserver"}).status_code == 404


def test_demo_login_only_in_demo_mode(client, services):
    body = {"tenant_id": "acme", "user_id": "dave"}
    assert client.post("/demo/login", json=body).status_code == 404
    services.settings = replace(services.settings, demo_mode=True)
    assert client.post("/demo/login", json=body).status_code == 200
    assert client.get("/me").json()["user_id"] == "dave"


def test_question_rate_limit(services):
    services.question_limiter.limit = 2
    c = TestClient(create_app(services))
    codes = [c.post("/query", headers=H(DAVE), json={"question": "pto"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert c.post("/query", headers=H(BOB), json={"question": "pto"}).status_code == 200


def test_published_demo_keys_only_exist_in_demo_mode(settings, llm):
    from prag.services import build_services
    from tests.conftest import FakeEmbedder
    prod = build_services(settings, embedder=FakeEmbedder(), llm=llm)
    assert prod.directory.get("acme", "frank") and prod.directory.authenticate(FRANK) is None
    demo = build_services(replace(settings, demo_mode=True), embedder=FakeEmbedder(), llm=llm)
    assert demo.directory.authenticate(FRANK)
    demo.directory.revoke_keys([FRANK])
    again = build_services(replace(settings, demo_mode=True), embedder=FakeEmbedder(), llm=llm)
    assert again.directory.authenticate(FRANK) is None and again.directory.authenticate(BOB)
