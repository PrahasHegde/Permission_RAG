"""SSO, sharing, masking, exposure, retention, audit forwarding, workspace settings."""
import hashlib
import hmac
import json
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from prag.api import create_app
from prag.background import AuditForwarder, purge_conversations
from prag.sensitive import mask, scan
from prag.sso import Provider, SSOService, load_providers
from prag.workspace import WorkspaceSettings
from tests.helpers import ALICE, BOB, CAROL, DAVE, ERIN, FRANK, GINA, H, ask

ISSUER = "https://idp.example"


@pytest.fixture
def client(services):
    return TestClient(create_app(services))


# --- sensitive data ---------------------------------------------------------------------
@pytest.mark.parametrize("text, kind", [
    ("card 4111 1111 1111 1111 ok", "card number"), ("IBAN DE89 3704 0044 0532 0130 00.", "bank account"),
    ("ssn 123-45-6789", "US social security number"), ("mail jo.doe+x@example.co.uk", "email address"),
    ("call +44 20 7946 0958", "phone number"), ("key AKIAIOSFODNN7EXAMPLE", "access token"), ("Password: hunter22!", "password"),
    ("-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----", "private key"),
])
def test_detects(text, kind):
    assert scan(text) == {kind: 1} and f"[{kind} removed]" in mask(text)[0]


@pytest.mark.parametrize("text", ["order 4111 1111 1111 1112", "DE89 3704 0044 0532 0130 01", "Q3 revenue was $48.2M, up 22%",
                                  "$185,000 to $215,000", "RPO 5 s; RTO 15 minutes; 2026-12-23", "password reset policy", "000-12-3456"])
def test_ignores(text):
    assert scan(text) == {}


def add(client, doc_id, text, classification="internal", roles=("*",)):
    r = client.post("/documents", headers=H(FRANK), json={"doc_id": doc_id, "title": doc_id, "text": text,
                                                          "classification": classification, "allowed_roles": list(roles)})
    assert r.status_code == 201, r.text


def workspace(client, **changes):
    r = client.put("/workspace", headers=H(FRANK), json=WorkspaceSettings(**changes).model_dump())
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("mode, hosted, masked", [("off", True, False), ("hosted", True, True), ("hosted", False, False), ("always", False, True)])
def test_masking_covers_the_whole_prompt(client, services, llm, monkeypatch, mode, hosted, masked):
    monkeypatch.setattr(llm, "hosted", hosted, raising=False)
    add(client, "helpdesk", "Helpdesk contact is help@acme.example")
    workspace(client, masking=mode)
    cid = ask(client, BOB, "helpdesk contact for me@acme.example")[0][1]["conversation_id"]
    start = ask(client, BOB, "helpdesk contact again", cid)[0][1]
    assert ("@acme.example" not in llm.prompt_text()) == masked and bool(start["masked"]) == masked
    assert "help@acme.example" in json.dumps(start["sources"])  # the reader is authorized and still sees it
    assert bool(services.audit.entries("acme", "bob", 1)[0]["masked"]) == masked


def test_exposure_report(client):
    add(client, "wifi", "Password: hunter22!")
    add(client, "payout", "IBAN DE89 3704 0044 0532 0130 00")
    add(client, "payout-locked", "IBAN DE89 3704 0044 0532 0130 00", "confidential", ["finance"])
    add(client, "team", "mail a@b.example")
    add(client, "team-eng", "mail a@b.example", roles=["engineer"])
    report = {d["doc_id"]: d for d in client.get("/exposure", headers=H(FRANK)).json()}
    assert {k: v["severity"] for k, v in report.items()} == {"wifi": "high", "payout": "high", "payout-locked": "medium", "team": "medium"}
    assert "hunter22" not in json.dumps(report) and report["wifi"]["readers"] == 5
    assert client.get("/exposure", headers=H(BOB)).status_code == 403


def test_documents_from_before_scanning_get_scanned(client, services):
    add(client, "wifi", "Password: hunter22!")
    with services.db.tx() as c:
        c.execute("UPDATE documents SET findings=NULL")
    assert services.documents.scan_missing() == 8 and services.documents.scan_missing() == 0
    assert client.get("/exposure", headers=H(FRANK)).json()[0]["doc_id"] == "wifi"


# --- sharing ------------------------------------------------------------------------------
def test_sharing_respects_the_viewers_access(client, services):
    cid = ask(client, CAROL, "What was Q3 revenue?")[0][1]["conversation_id"]
    assert client.get(f"/shared/{cid}", headers=H(ERIN)).status_code == 404
    assert client.put(f"/conversations/{cid}/share", headers=H(ERIN), json={"shared": True}).status_code == 404
    client.put(f"/conversations/{cid}/share", headers=H(CAROL), json={"shared": True})
    mine = client.get(f"/shared/{cid}", headers=H(CAROL)).json()
    assert mine["messages"][0]["response"]["answer"] == "fake answer"
    seen = client.get(f"/shared/{cid}", headers=H(DAVE))
    assert seen.json()["messages"][0]["withheld"] and "Q3" not in seen.text and "revenue" not in seen.text.lower()
    assert client.get(f"/shared/{cid}", headers=H(GINA)).status_code == 404
    assert client.get(f"/conversations/{cid}", headers=H(DAVE)).status_code == 404
    assert services.audit.entries("acme", "dave", 1)[0]["event"] == "conversation.view_shared"
    client.put(f"/conversations/{cid}/share", headers=H(CAROL), json={"shared": False})
    assert client.get(f"/shared/{cid}", headers=H(DAVE)).status_code == 404


def test_shared_answer_is_visible_to_someone_with_access(client):
    cid = ask(client, DAVE, "How many PTO days?")[0][1]["conversation_id"]
    client.put(f"/conversations/{cid}/share", headers=H(DAVE), json={"shared": True})
    m = client.get(f"/shared/{cid}", headers=H(BOB)).json()["messages"][0]
    assert m["question"] == "How many PTO days?" and m["response"]["sources"] and m["response"]["filter"] is None


# --- workspace, lifecycle, retention, personal data ---------------------------------------------
def test_workspace_settings(client):
    assert client.get("/workspace", headers=H(DAVE)).json()["masking"] == "off"
    workspace(client, name="Acme Answers", accent="teal", suggestions=["PTO?"])
    assert client.get("/workspace", headers=H(DAVE)).json()["name"] == "Acme Answers"
    assert client.get("/workspace", headers=H(GINA)).json()["name"] == ""
    assert client.put("/workspace", headers=H(BOB), json={}).status_code == 403
    assert client.put("/workspace", headers=H(FRANK), json={"accent": "url(x)"}).status_code == 422


def test_lifecycle_survives_new_versions(client):
    add(client, "guide", "one")
    url, f = "/documents/guide/lifecycle", H(FRANK)
    assert client.put(url, headers=f, json={"owner": "nobody"}).status_code == 422
    assert client.put(url, headers=H(BOB), json={"owner": "bob"}).status_code == 403
    assert client.put(url, headers=f, json={"owner": "bob", "review_by": "2027-01-31"}).status_code == 204
    add(client, "guide", "two")
    doc = client.get("/documents/guide", headers=H(BOB)).json()
    assert (doc["owner"], doc["review_by"], doc["version"]) == ("bob", "2027-01-31", 2)


def test_retention(client, services):
    old, new = (ask(client, BOB, q)[0][1]["conversation_id"] for q in ("old", "new"))
    gina = ask(client, GINA, "old")[0][1]["conversation_id"]
    with services.db.tx() as c:
        c.execute("UPDATE conversations SET updated_at='2020-01-01' WHERE id IN (?,?)", (old, gina))
    run = lambda: purge_conversations(services.db, services.workspaces, services.audit)  # noqa: E731
    assert run() == 0
    workspace(client, retention_days=30)
    assert run() == 1 and [c["id"] for c in client.get("/conversations", headers=H(BOB)).json()] == [new]
    assert client.get(f"/conversations/{gina}", headers=H(GINA)).status_code == 200


def test_personal_data_export_and_deletion(client):
    ask(client, BOB, "payments failover")
    ask(client, ALICE, "salary bands")
    data = client.get("/me/export", headers=H(BOB))
    assert "payments failover" in data.text and "salary" not in data.text.lower() and "password_hash" not in data.text
    assert client.delete("/conversations", headers=H(BOB)).json() == {"deleted": 1}
    assert len(client.get("/conversations", headers=H(ALICE)).json()) == 1


# --- audit forwarding ----------------------------------------------------------------------------
def test_audit_forwarding_is_signed_ordered_and_retried(client, services):
    got, fail = [], [True]

    def receiver(req: httpx.Request):
        if fail:
            fail.pop()
            return httpx.Response(500)
        body, stamp = req.read(), req.headers["x-prag-timestamp"]
        expected = hmac.new(b"s" * 16, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        assert req.headers["x-prag-signature"] == f"sha256={expected}"
        got.extend(json.loads(body)["entries"])
        return httpx.Response(200)

    fwd = AuditForwarder(services.audit, services.db, "https://siem.example", "s" * 16, httpx.Client(transport=httpx.MockTransport(receiver)))
    with pytest.raises(httpx.HTTPError):
        fwd.run()
    n = fwd.run()
    assert n == len(got) > 0 and fwd.run() == 0
    ask(client, BOB, "payments failover")
    assert fwd.run() == 2
    prev = "0" * 64
    for e in got:  # the receiver can check the chain on its own
        assert e["prev_hash"] == prev and hashlib.sha256((prev + e["payload"]).encode()).hexdigest() == e["hash"]
        prev = e["hash"]


# --- single sign-on --------------------------------------------------------------------------------
class IdP:
    """A minimal OpenID provider. `claims` and `key` can be changed to simulate attacks."""

    def __init__(self):
        self.key = self.published = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.claims = {"sub": "u-1", "preferred_username": "Nia.Ross@acme.example", "name": "Nia Ross", "groups": ["Eng", "Other"]}
        self.override, self.alg = {}, "RS256"

    def handle(self, req: httpx.Request):
        if req.url.path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/auth",
                                             "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"})
        if req.url.path == "/jwks":
            return httpx.Response(200, json={"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.published.public_key())), "kid": "k1"}]})
        form = parse_qs(req.read().decode())
        assert form["client_secret"] == ["shh"] and form["code_verifier"]
        claims = {"iss": ISSUER, "aud": "client", "iat": int(time.time()), "exp": int(time.time()) + 300, "nonce": self.nonce, **self.claims, **self.override}
        return httpx.Response(200, json={"id_token": jwt.encode(claims, self.key if self.alg == "RS256" else "x" * 32, self.alg, headers={"kid": "k1"})})


@pytest.fixture
def idp(services):
    idp = IdP()
    provider = Provider("acme", ISSUER, "client", "shh", label="Sign in with Example", group_roles={"Eng": "engineer", "Boss": "executive"},
                        group_clearance={"Boss": "restricted"}, default_clearance="internal")
    services.sso = SSOService(services.db, services.directory, {"acme": provider}, httpx.Client(transport=httpx.MockTransport(idp.handle)))
    return idp


def sso(client, idp):
    r = client.get("/auth/sso/start?tenant=acme", follow_redirects=False)
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == ["http://testserver/auth/sso/callback"]
    idp.nonce = q["nonce"][0]
    return client.get(f"/auth/sso/callback?state={q['state'][0]}&code=c", follow_redirects=False)


def test_sso_creates_and_updates_the_account(client, idp):
    assert client.get("/auth/methods?tenant=acme").json() == {"sso": "Sign in with Example", "password": True}
    assert client.get("/auth/methods?tenant=nope").json() == {"sso": None, "password": True}
    assert sso(client, idp).headers["location"] == "/"
    me = client.get("/me").json()
    assert (me["user_id"], me["roles"], me["clearance"], me["sso"]) == ("nia-ross", ["engineer"], "internal", True)
    idp.claims |= {"groups": ["Boss"], "preferred_username": "nia.married@acme.example"}
    sso(client, idp)
    me = client.get("/me").json()
    assert (me["user_id"], me["roles"], me["clearance"]) == ("nia-ross", ["executive"], "restricted")  # same person, new groups


def test_sso_refusals(client, idp, services):
    def refused():
        client.cookies.clear()
        loc = sso(client, idp).headers["location"]
        return "sso_error" in loc and client.get("/me").status_code == 401
    idp.claims["groups"] = ["Other"]
    assert refused()  # no mapped group
    idp.claims |= {"groups": ["Boss"], "preferred_username": "bob"}
    assert refused()  # would take over a local account
    assert services.directory.find("bob").roles == {"engineer"}
    idp.claims["preferred_username"] = "eve"
    for override in ({"aud": "other"}, {"iss": "https://evil.example"}, {"exp": 1}, {"nonce": "replayed"}):
        idp.override = override
        assert refused(), override
    idp.override = {}
    idp.alg = "HS256"
    assert refused()
    idp.alg, idp.key = "RS256", rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert refused()  # signed by someone else
    idp.key = idp.published
    assert not refused()
    services.directory.update("acme", "eve", active=False)
    assert refused()


def test_sso_state_is_single_use_and_bound_to_the_browser(client, idp, services):
    r = client.get("/auth/sso/start?tenant=acme", follow_redirects=False)
    q = parse_qs(urlsplit(r.headers["location"]).query)
    idp.nonce, url = q["nonce"][0], f"/auth/sso/callback?state={q['state'][0]}&code=c"
    other = TestClient(client.app)
    assert "sso_error" in other.get(url, follow_redirects=False).headers["location"]
    cookie = client.cookies["prag_sso"]
    assert client.get(url, follow_redirects=False).headers["location"] == "/"
    client.cookies.set("prag_sso", cookie)
    assert "sso_error" in client.get(url, follow_redirects=False).headers["location"]


def test_sso_only_blocks_passwords(client, idp, services):
    services.directory.set_password("acme", "bob", "long enough pw")
    body = {"tenant_id": "acme", "user_id": "bob", "password": "long enough pw"}
    assert client.post("/auth/login", json=body).status_code == 200
    services.sso.providers["acme"] = replace(services.sso.providers["acme"], sso_only=True)
    assert client.post("/auth/login", json=body).status_code == 403


def test_sso_config_file(tmp_path, monkeypatch):
    f = tmp_path / "sso.yaml"
    assert load_providers(f) == {}
    f.write_text("acme: {issuer: 'https://x', client_id: a, client_secret_env: T_SECRET}")
    with pytest.raises(ValueError, match="T_SECRET"):
        load_providers(f)
    monkeypatch.setenv("T_SECRET", "s")
    assert load_providers(f)["acme"].client_secret == "s"
    f.write_text("acme: {issuer: 'http://x', client_id: a, client_secret_env: T_SECRET}")
    with pytest.raises(ValueError, match="https"):
        load_providers(f)
