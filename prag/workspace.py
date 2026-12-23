"""Per-tenant settings, chosen by the tenant's admins."""
from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .db import Database


class WorkspaceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=60)
    accent: Literal["indigo", "blue", "teal", "emerald", "rose", "orange"] = "indigo"
    welcome: str = Field(default="", max_length=300)
    notice: str = Field(default="", max_length=300)  # shown under the question box, e.g. a usage policy
    suggestions: list[str] = Field(default_factory=list, max_length=6)
    masking: Literal["off", "hosted", "always"] = "off"  # mask sensitive data in prompts
    retention_days: int = Field(default=0, ge=0, le=3650)  # delete idle conversations; 0 = keep


class WorkspaceService:
    def __init__(self, db: Database):
        self.db = db

    def get(self, tenant_id: str) -> WorkspaceSettings:
        row = self.db.one("SELECT settings FROM workspaces WHERE tenant_id=?", tenant_id)
        return WorkspaceSettings(**json.loads(row["settings"])) if row else WorkspaceSettings()

    def save(self, tenant_id: str, settings: WorkspaceSettings) -> dict[str, Any]:
        """Returns what changed, for the audit log."""
        before, after = self.get(tenant_id).model_dump(), settings.model_dump()
        with self.db.tx() as c:
            c.execute("INSERT INTO workspaces VALUES (?,?) ON CONFLICT (tenant_id) DO UPDATE SET settings=excluded.settings",
                      (tenant_id, json.dumps(after)))
        return {k: v for k, v in after.items() if v != before[k]}

    def should_mask(self, tenant_id: str, hosted: bool) -> bool:
        mode = self.get(tenant_id).masking
        return mode == "always" or (mode == "hosted" and hosted)
