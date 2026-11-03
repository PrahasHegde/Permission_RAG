"""Command line: ingest, ask (as a given user), demo, audit.

    python -m prag.cli ingest [--reset]
    python -m prag.cli ask --user dave "What are the salary bands?"
    python -m prag.cli demo
    python -m prag.cli audit tail --tenant acme -n 10
    python -m prag.cli audit verify
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):  # allow `python prag/cli.py` as well as `python -m prag.cli`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "prag"

from .ingest import load_documents
from .services import Services, build_services
from .store import StoreLockedError

DEMO = [
    ("dave", "What are the salary bands for senior engineers?"),
    ("alice", "What are the salary bands for senior engineers?"),
    ("bob", "How does the payments service handle failover?"),
    ("dave", "How does the payments service handle failover?"),
    ("erin", "What was Q3 revenue and are we acquiring anyone?"),
    ("bob", "What was Q3 revenue and are we acquiring anyone?"),
    ("alice", "What is Project Falcon?"),
    ("erin", "What is Project Falcon?"),
    ("dave", "How many PTO days do I get?"),
    ("gina", "How many PTO days do I get?"),
    ("gina", "What was Acme's Q3 revenue?"),
]


def _user(s: Services, ref: str):
    user = s.directory.get(*ref.split("/", 1)) if "/" in ref else s.directory.find(ref)
    if user is None:
        sys.exit(f"unknown user {ref!r}")
    return user


def _print_answer(user, question, ans) -> None:
    print(f"\n=== {user.tenant_id}/{user.user_id}  roles={sorted(user.roles)}  clearance={user.clearance.label}")
    print(f"Q: {question}")
    print(f"A: {ans.answer.strip()}")
    srcs = sorted({f"{s['doc_id']} ({s['classification']})" for s in ans.sources})
    print(f"   sources sent to LLM: {', '.join(srcs) or 'none (LLM not called)'}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="prag")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("ingest")
    pi.add_argument("--reset", action="store_true", help="remove all indexed chunks first (safe while the server runs)")
    pa = sub.add_parser("ask")
    pa.add_argument("--user", required=True, help="user id or tenant/user")
    pa.add_argument("question")
    sub.add_parser("demo")
    pau = sub.add_parser("audit")
    asub = pau.add_subparsers(dest="audit_cmd", required=True)
    pt = asub.add_parser("tail")
    pt.add_argument("--tenant", required=True)
    pt.add_argument("--user")
    pt.add_argument("-n", type=int, default=10)
    asub.add_parser("verify")
    args = p.parse_args(argv)

    try:
        run(args)
    except StoreLockedError as e:
        sys.exit(f"error: {e}")
    except PermissionError as e:  # Windows: index files still held by a process that is shutting down
        sys.exit(f"error: index files are in use by another process ({e.filename}). "
                 "If you just stopped the server, wait a few seconds and retry.")


def run(args: argparse.Namespace) -> None:
    s = build_services()
    if args.cmd == "ingest":
        if args.reset:
            print(f"cleared {s.store.clear()} chunk(s)")
        for doc in load_documents(s.settings.docs_dir):
            n = s.store.upsert_document(doc)
            print(f"indexed {doc.acl.tenant_id}/{doc.doc_id}: {n} chunk(s) "
                  f"[{doc.acl.classification.label}; roles={sorted(doc.acl.allowed_roles)}; users={sorted(doc.acl.allowed_users)}]")
    elif args.cmd == "ask":
        user = _user(s, args.user)
        _print_answer(user, args.question, s.pipeline.ask(user, args.question))
    elif args.cmd == "demo":
        for uid, q in DEMO:
            user = _user(s, uid)
            _print_answer(user, q, s.pipeline.ask(user, q))
    elif args.cmd == "audit":
        if args.audit_cmd == "verify":
            print(json.dumps(s.audit.verify(), indent=2))
        else:
            for e in reversed(s.audit.entries(args.tenant, args.user, args.n)):
                docs = sorted({r["doc_id"] for r in e.get("retrieved", [])})
                print(f"#{e['seq']} {e['ts']} {e['event']} {e['tenant_id']}/{e['user_id']} "
                      f"q={e.get('question')!r} docs={docs} blocked={e.get('blocked_by_postcheck')} status={e.get('status')}")


if __name__ == "__main__":
    main()
