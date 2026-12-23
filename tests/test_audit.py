import pytest

from prag.audit import AuditLog


@pytest.fixture
def log(database):
    a = AuditLog(database("audit"))
    for i in range(5):
        a.record("rag.query", "acme", f"u{i}", f"r{i}", question=f"q{i}")
    a.record("rag.query", "globex", "g", "rg", question="other tenant")
    return a


def test_chain_verifies(log):
    res = log.verify()
    assert res["ok"] and res["entries_checked"] == 6 and res["head_hash"] == log.head_hash()


def test_entries_are_tenant_scoped(log):
    assert {e["tenant_id"] for e in log.entries("acme", limit=100)} == {"acme"}
    assert [e["question"] for e in log.entries("globex")] == ["other tenant"]


def test_update_and_delete_blocked(log):
    for sql in ("UPDATE audit_log SET user_id='x' WHERE seq=1", "DELETE FROM audit_log WHERE seq=1"):
        with pytest.raises(Exception, match="append-only"), log.engine.connection() as conn:
            conn.execute(sql)


def _tamper(log, sql):
    with log.engine.connection() as conn:
        for trigger in ["audit_no_change ON audit_log"] if log.engine.postgres else ["audit_no_update", "audit_no_delete"]:
            conn.execute(f"DROP TRIGGER {trigger}")
        conn.execute(sql)


def test_payload_tampering_detected(log):
    _tamper(log, "UPDATE audit_log SET payload=replace(payload,'q2','harmless') WHERE seq=3")
    res = log.verify()
    assert not res["ok"] and res["bad_seq"] == 3


def test_row_deletion_detected(log):
    _tamper(log, "DELETE FROM audit_log WHERE seq=2")
    res = log.verify()
    assert not res["ok"] and res["bad_seq"] == 3


def test_indexed_column_tampering_detected(log):
    _tamper(log, "UPDATE audit_log SET user_id='someone-else' WHERE seq=4")
    res = log.verify()
    assert not res["ok"] and res["bad_seq"] == 4
