"""Load markdown documents with YAML front matter. Tenant = parent folder name.

    data/docs/<tenant>/<file>.md
    ---
    doc_id: salary-bands-2026
    title: Salary Bands 2026
    classification: restricted        # public | internal | confidential | restricted
    allowed_roles: [hr, executive]    # ["*"] = any role in the tenant
    allowed_users: [alice]            # optional explicit grants
    ---
    body...

Missing or invalid access metadata is a hard error: documents are never
indexed with a default-open ACL.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .models import AccessControl, Classification, Document


def parse_markdown(path: Path, tenant_id: str) -> Document:
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"{path}: missing front matter with access metadata")
    _, fm, body = raw.split("---", 2)
    meta = yaml.safe_load(fm) or {}
    for required in ("doc_id", "classification", "allowed_roles"):
        if required not in meta:
            raise ValueError(f"{path}: front matter missing required field '{required}'")
    if "tenant_id" in meta and meta["tenant_id"] != tenant_id:
        raise ValueError(f"{path}: front matter tenant_id conflicts with folder tenant '{tenant_id}'")
    return Document(
        doc_id=meta["doc_id"],
        title=meta.get("title", meta["doc_id"]),
        text=body.strip(),
        acl=AccessControl(
            tenant_id=tenant_id,
            classification=Classification.parse(meta["classification"]),
            allowed_roles=frozenset(meta["allowed_roles"] or []),
            allowed_users=frozenset(meta.get("allowed_users") or []),
        ),
    )


def load_documents(root: Path | str) -> list[Document]:
    docs: list[Document] = []
    for tenant_dir in sorted(p for p in Path(root).iterdir() if p.is_dir()):
        for path in sorted(tenant_dir.glob("*.md")):
            docs.append(parse_markdown(path, tenant_dir.name))
    return docs
