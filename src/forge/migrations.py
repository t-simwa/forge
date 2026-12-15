from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import policy
from .core import now, write_json
from .lifecycle import STAGES, ensure_stage_state

SCHEMA_VERSION = 4
CONTRACT_VERSION = 1
TELEMETRY_KEYS = ("runs", "attempts", "approvals", "evidence_packets", "releases", "deployments")


def _autonomy_defaults() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "settings": {
            "approval": "every_step",
            "executor": "kilo",
            "repair_attempts": 3,
            "workers": 3,
            "deploy": "local_docker",
            "github": "private",
            "spend": "free_first",
            "artifact_authoring": "auto_validate",
        },
        "steps": [],
        "history": [],
    }


def _telemetry_defaults(project: dict[str, Any]) -> None:
    project.setdefault("runs", [])
    project.setdefault("attempts", [])
    project.setdefault("approvals", [])
    project.setdefault("evidence_packets", [])
    project.setdefault("releases", [])
    project.setdefault("deployments", [])
    project.setdefault("deployment_approvals", [])
    project.setdefault(
        "extensions", {"installed": [], "requirements": {}, "settings": {}, "history": []}
    )
    project.setdefault("brownfield", {})


def _missing_stage_ids(project: dict[str, Any]) -> list[str]:
    stages = project.get("stages") or {}
    return [stage.id for stage in STAGES if stage.id not in stages]


def _stage_defaults(project: dict[str, Any]) -> None:
    for stage in STAGES:
        state = ensure_stage_state(project, stage.id)
        state.setdefault("artifact_ids", [])
        state.setdefault("artifact_created", False)


def migration_plan(project: dict[str, Any]) -> dict[str, Any]:
    current = int(project.get("schema_version", 1))
    missing = [key for key in TELEMETRY_KEYS if key not in project]
    missing_stages = _missing_stage_ids(project)
    return {
        "from": current,
        "to": SCHEMA_VERSION,
        "would_change": current < SCHEMA_VERSION or bool(missing) or bool(missing_stages),
        "missing": missing,
        "missing_stages": missing_stages,
        "backup": str(Path(project["root"]) / ".forge" / f"project.v{current}.backup.json"),
    }


def migrate_project(project: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Idempotent, forward-only state migration. Never deletes answers or evidence."""
    current = int(project.get("schema_version", 1))
    missing = [key for key in TELEMETRY_KEYS if key not in project]
    missing_stages = _missing_stage_ids(project)
    if current >= SCHEMA_VERSION and not missing and not missing_stages:
        project.setdefault("artifact_contract_version", CONTRACT_VERSION)
        project.setdefault("artifact_registry", ".forge/artifact-registry.json")
        project.setdefault("autonomy", _autonomy_defaults())
        project.setdefault("policy", policy.defaults())
        return project, False
    root = Path(project["root"])
    backup = root / ".forge" / f"project.v{current}.backup.json"
    if not backup.exists():
        shutil.copy2(root / ".forge" / "project.json", backup)
    if current >= SCHEMA_VERSION:
        _telemetry_defaults(project)
        project.setdefault("artifact_contract_version", CONTRACT_VERSION)
        project.setdefault("artifact_registry", ".forge/artifact-registry.json")
        project.setdefault("autonomy", _autonomy_defaults())
        project.setdefault("policy", policy.defaults())
        _stage_defaults(project)
        project.setdefault("migrations", []).append(
            {"from": current, "to": SCHEMA_VERSION, "at": now(), "backup": str(backup)}
        )
        return project, True
    project["schema_version"] = SCHEMA_VERSION
    project["artifact_contract_version"] = CONTRACT_VERSION
    project["artifact_registry"] = ".forge/artifact-registry.json"
    project.setdefault("autonomy", _autonomy_defaults())
    project.setdefault("policy", policy.defaults())
    _telemetry_defaults(project)
    legacy = project.setdefault("approvals", [])
    for step in (project.get("autonomy") or {}).get("steps", []):
        approval = step.get("approval")
        if not isinstance(approval, dict):
            continue
        if any(row.get("step_id") == step.get("id") for row in legacy):
            continue
        scope_value = approval.get("scope")
        scope: dict[str, Any] = scope_value if isinstance(scope_value, dict) else {}
        legacy.append(
            {
                "id": approval.get("id"),
                "step_id": step.get("id"),
                "stage": step.get("stage"),
                "kind": step.get("kind"),
                "reviewer": step.get("approved_by"),
                "approved_at": step.get("approved_at"),
                "legacy": True,
                "commit": scope.get("commit"),
                "artifact_hashes": scope.get("artifacts"),
                "packet_id": approval.get("packet_id"),
                "packet_hash": approval.get("packet_hash"),
                "card_hash": approval.get("card_hash"),
            }
        )
    project.setdefault("migrations", []).append(
        {"from": current, "to": SCHEMA_VERSION, "at": now(), "backup": str(backup)}
    )
    _stage_defaults(project)
    registry = root / ".forge" / "artifact-registry.json"
    if not registry.exists():
        write_json(registry, {"schema_version": 1, "artifacts": [], "created_at": now()})
    return project, True
