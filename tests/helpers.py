import json

ALICE, BOB, CAROL, DAVE, ERIN, FRANK = (f"acme-{n}-dev-key" for n in ("alice", "bob", "carol", "dave", "erin", "frank"))
GINA = "globex-gina-dev-key"


def H(key):
    return {"X-API-Key": key}


def ask(client, key, question, conversation_id=None):
    """POST /chat and return the events as [(kind, data)]."""
    r = client.post("/chat", headers=H(key), json={"question": question, "conversation_id": conversation_id})
    assert r.status_code == 200, r.text
    events = []
    for block in r.text.strip().split("\n\n"):
        kind, data = block.split("\n", 1)
        events.append((kind.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events
