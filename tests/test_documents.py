"""Document lifecycle: upload, versions, access changes, deletion, and who may see what."""
import io

import pytest
from fastapi.testclient import TestClient

from prag.api import create_app
from prag.documents import SYSTEM
from prag.ingest import load_documents
from tests.helpers import ALICE, BOB, DAVE, ERIN, FRANK, GINA, H


@pytest.fixture
def client(services):
    return TestClient(create_app(services))


def save(client, doc_id="dogs", text="Dogs are welcome on Fridays.", classification="internal", roles=("*",), **extra):
    return client.post("/documents", headers=H(FRANK), json={
        "doc_id": doc_id, "title": "Dogs", "text": text, "classification": classification, "allowed_roles": list(roles), **extra})


def upload(client, name, data, key=FRANK, **form):
    return client.post("/documents/upload", headers=H(key), files={"file": (name, data)},
                       data={"classification": "internal", "allowed_roles": "*", **form})


def ids(client, key):
    return {d["doc_id"] for d in client.get("/documents", headers=H(key)).json()}


def test_library_lists_only_what_the_user_may_see(client):
    assert ids(client, DAVE) == {"acme-handbook"}
    assert ids(client, BOB) == {"acme-handbook", "acme-eng-architecture"}
    assert ids(client, GINA) == {"globex-handbook", "globex-roadmap"}
    frank = {d["doc_id"]: d for d in client.get("/documents", headers=H(FRANK)).json()}
    assert "acme-salary-bands-2026" not in frank  # above his clearance: not even the title
    assert frank["acme-q3-financials"]["can_manage"] and not frank["acme-q3-financials"]["can_read"]
    assert "allowed_roles" not in client.get("/documents", headers=H(DAVE)).json()[0]


def test_reading(client, services):
    assert "PTO" in client.get("/documents/acme-handbook", headers=H(DAVE)).json()["text"]
    assert services.audit.entries("acme", "dave", 1)[0]["event"] == "doc.read"
    hidden, missing = (client.get(f"/documents/{d}", headers=H(DAVE)) for d in ("acme-salary-bands-2026", "no-such-doc"))
    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json()) and hidden.status_code == 404
    managed = client.get("/documents/acme-q3-financials", headers=H(FRANK))
    assert managed.json()["text"] is None and "48.2" not in managed.text  # managing isn't reading


def test_admin_cannot_touch_documents_above_clearance(client):
    assert save(client, "acme-salary-bands-2026").status_code == 403
    assert client.delete("/documents/acme-salary-bands-2026", headers=H(FRANK)).status_code == 404
    assert "acme-salary-bands-2026" in ids(client, ALICE)


def test_versions_and_restore(client, services):
    save(client)
    assert save(client, text="No dogs.").json()["version"] == 2
    assert [v["version"] for v in client.get("/documents/dogs/versions", headers=H(FRANK)).json()] == [2, 1]
    client.post("/documents/dogs/versions/1/restore", headers=H(FRANK))
    doc = client.get("/documents/dogs", headers=H(BOB)).json()
    assert doc["version"] == 3 and "welcome" in doc["text"]
    hits = services.store.search(services.directory.find("bob"), "dogs", 100)[0]
    assert [c.text for c in hits if c.doc_id == "dogs"] == ["Dogs are welcome on Fridays."]


def test_old_sensitive_version_stays_protected(client):
    """A document is redacted and declassified: the earlier text keeps its earlier ACL."""
    save(client, text="Secret codename Osprey", classification="confidential", roles=["finance"])
    save(client, text="Redacted", classification="public")
    assert client.get("/documents/dogs/versions/1", headers=H(FRANK)).status_code == 403
    assert client.post("/documents/dogs/versions/1/restore", headers=H(FRANK)).status_code == 422
    assert client.get("/documents/dogs/versions/1", headers=H(DAVE)).status_code == 403


def test_access_change_applies_everywhere(client, services):
    save(client)
    assert "dogs" in ids(client, BOB)
    r = client.put("/documents/dogs/access", headers=H(FRANK), json={"classification": "internal", "allowed_roles": ["finance"]})
    assert r.status_code == 200 and "dogs" not in ids(client, BOB) and "dogs" in ids(client, ERIN)
    assert "dogs" not in {c.doc_id for c in services.store.search(services.directory.find("bob"), "dogs", 100)[0]}


def test_delete_removes_it_from_retrieval(client, services):
    save(client)
    assert client.delete("/documents/dogs", headers=H(BOB)).status_code == 403
    assert client.delete("/documents/dogs", headers=H(FRANK)).status_code == 204
    assert "dogs" not in ids(client, FRANK)
    assert "dogs" not in {d[0] for d in services.store.list_documents("acme")}


def test_failed_indexing_rolls_back(client, services, monkeypatch):
    save(client)
    monkeypatch.setattr(services.store, "write", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        save(client, text="changed")
    assert client.get("/documents/dogs", headers=H(BOB)).json()["version"] == 1


def _docx():
    from docx import Document
    d, buf = Document(), io.BytesIO()
    d.add_heading("Travel", 1)
    d.add_paragraph("Book flights early.")
    t = d.add_table(1, 2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Paris", "400 EUR"
    d.save(buf)
    return buf.getvalue()


def _pdf(text="Quarterly offsite in Lisbon"):
    """The smallest PDF that contains text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (i, o)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


@pytest.mark.parametrize("name, data, expected", [
    ("Travel Policy.docx", _docx(), ["# Travel", "Book flights early.", "Paris | 400 EUR"]),
    ("offsite.pdf", _pdf(), ["Quarterly offsite in Lisbon"]),
    ("notes.txt", "café".encode("cp1252"), ["café"]),
    ("page.html", b"<h1>Menu</h1><script>evil()</script><p>Soup &amp; bread</p>", ["Menu", "Soup & bread"]),
])
def test_upload_formats(client, name, data, expected):
    r = upload(client, name, data)
    assert r.status_code == 201, r.text
    text = client.get(f"/documents/{r.json()['doc_id']}", headers=H(BOB)).json()["text"]
    assert all(e in text for e in expected) and "evil" not in text


@pytest.mark.parametrize("name, data", [("x.exe", b"MZ"), ("x.pdf", b"not a pdf"), ("x.docx", b"PK nope"), ("x.txt", b"  "),
                                        ("x.txt", b"\x00\x01binary")])
def test_bad_uploads_are_rejected(client, name, data):
    assert upload(client, name, data).status_code == 422


def test_upload_rules(client, services):
    assert upload(client, "a.txt", b"hello", key=BOB).status_code == 403
    assert upload(client, "a.txt", b"hello", classification="restricted").status_code == 403
    assert upload(client, "a.txt", b"hello").status_code == 201
    assert upload(client, "a.txt", b"again").status_code == 409
    assert upload(client, "a.txt", b"again", replace="true").json()["version"] == 2


def test_file_import_keeps_edits_made_in_the_app(client, services, settings):
    doc = next(d for d in load_documents(settings.docs_dir) if d.doc_id == "acme-q3-financials")
    assert services.documents.import_file_document(doc) == "unchanged"
    client.put("/documents/acme-q3-financials/access", headers=H(FRANK), json={"classification": "confidential", "allowed_roles": ["executive"]})
    assert services.documents.import_file_document(doc) == "kept"
    assert "acme-q3-financials" not in ids(client, ERIN)


def test_existing_index_is_adopted_and_can_be_rebuilt(services):
    """Upgrading: an index built before the registry existed."""
    before = services.documents.db.all("SELECT doc_id, title, classification, allowed_roles FROM documents ORDER BY doc_id")
    text = services.documents._version("acme", "acme-handbook", 1)["text"]
    with services.db.tx() as c:
        c.execute("DELETE FROM documents")
    assert services.documents.adopt_indexed() == len(before) and services.documents.adopt_indexed() == 0
    assert services.documents.db.all("SELECT doc_id, title, classification, allowed_roles FROM documents ORDER BY doc_id") == before
    assert services.documents._version("acme", "acme-handbook", 1)["text"] == text
    assert services.documents.reindex(missing_only=True) == 0
    services.store.clear()
    assert services.documents.reindex(missing_only=True) == len(before)
    assert services.db.one("SELECT updated_by FROM documents LIMIT 1")["updated_by"] == SYSTEM
