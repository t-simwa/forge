from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .core import now, write_json
from .lifecycle import STAGES, ensure_stage_state

SCHEMA_VERSION = 2
CONTRACT_VERSION = 1


def migrate_project(project: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Idempotent, forward-only state migration. Never deletes answers or evidence."""
    current = int(project.get("schema_version", 1))
    if current >= SCHEMA_VERSION:
        project.setdefault("artifact_contract_version", CONTRACT_VERSION)
        project.setdefault("artifact_registry", ".forge/artifact-registry.json")
        return project, False
    root = Path(project["root"])
    backup = root / ".forge" / f"project.v{current}.backup.json"
    if not backup.exists():
        shutil.copy2(root / ".forge" / "project.json", backup)
    project["schema_version"] = SCHEMA_VERSION
    project["artifact_contract_version"] = CONTRACT_VERSION
    project["artifact_registry"] = ".forge/artifact-registry.json"
    project.setdefault("migrations", []).append(
        {"from": current, "to": SCHEMA_VERSION, "at": now(), "backup": str(backup)}
    )
    for stage in STAGES:
        state = ensure_stage_state(project, stage.id)
        state.setdefault("artifact_ids", [])
        state.setdefault("artifact_created", False)
    registry = root / ".forge" / "artifact-registry.json"
    if not registry.exists():
        write_json(registry, {"schema_version": 1, "artifacts": [], "created_at": now()})
    return project, True
