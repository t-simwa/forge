from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import signing
from .artifacts import list_artifacts, specs_for
from .core import (
    ForgeError,
    digest,
    expires_at,
    file_digest,
    is_expired,
    new_id,
    now,
    read_json,
    write_json,
)
from .lifecycle import ensure_stage_state

HIGH_RISK_STAGES = {"build", "verification", "production", "release", "operate"}
IGNORED_DIRTY = (
    ".forge/",
    ".playwright-artifacts/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    "__pycache__/",
    "node_modules/",
    ".venv/",
)


def _git(root: Path, *args: str) -> str | None:
    if not shutil.which("git") or not (root / ".git").exists():
        return None
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


IGNORED_PARTS = {name.rstrip("/") for name in IGNORED_DIRTY}


def _ignored_dirty(path: str) -> bool:
    if path.startswith(IGNORED_DIRTY):
        return True
    return any(part in IGNORED_PARTS for part in path.split("/"))


def _meaningful_dirty(root: Path) -> bool:
    raw = _git(root, "status", "--porcelain")
    if raw is None:
        return False
    for line in raw.splitlines():
        raw_path = line[3:] if len(line) > 3 and line[2] == " " else line.split(maxsplit=1)[-1]
        path = raw_path.strip().replace("\\", "/")
        if not path or _ignored_dirty(path):
            continue
        return True
    return False


def artifact_snapshot(project: dict[str, Any], stage: str) -> list[dict[str, Any]]:
    rows = list_artifacts(project, stage)
    snapshot = []
    for spec in specs_for(stage, project["profile"]):
        entries = [row for row in rows if row["key"] == spec["key"]]
        latest = max(entries, key=lambda row: row["version"]) if entries else None
        if latest:
            path = Path(latest.get("path", ""))
            snapshot.append(
                {
                    "key": spec["key"],
                    "artifact_id": latest["id"],
                    "version": latest["version"],
                    "status": latest["status"],
                    "sha256": latest["sha256"],
                    "path": latest.get("path"),
                    "file_sha256": file_digest(path) if path.exists() else None,
                    "approved_at": (latest.get("approved") or {}).get("at"),
                    "approved_by": (latest.get("approved") or {}).get("by"),
                }
            )
    return snapshot


def candidate(project: dict[str, Any], stage: str) -> dict[str, Any]:
    root = Path(project["root"])
    artifacts = artifact_snapshot(project, stage)
    data = {
        "commit": _git(root, "rev-parse", "HEAD"),
        "tree_hash": _git(root, "rev-parse", "HEAD^{tree}"),
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": _meaningful_dirty(root),
        "artifacts": artifacts,
    }
    data["fingerprint"] = digest(data)
    return data


def environment() -> dict[str, Any]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "os": os.name,
    }


def checks_for(project: dict[str, Any], stage: str) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage)
    return [
        {
            "id": row["id"],
            "command": row.get("command"),
            "exit_code": int(row.get("exit_code", 1)),
            "kind": row.get("kind", "validation"),
            "timestamp": row.get("timestamp"),
        }
        for row in state.get("evidence", [])
    ]


def build_packet(project: dict[str, Any], stage: str) -> dict[str, Any]:
    packet = {
        "schema_version": 1,
        "packet_id": new_id("evp"),
        "project_id": project["id"],
        "stage": stage,
        "candidate": candidate(project, stage),
        "environment": environment(),
        "checks": checks_for(project, stage),
        "created_at": now(),
    }
    packet["sha256"] = digest(packet)
    return packet


def packet_path(project: dict[str, Any], packet_id: str) -> Path:
    return Path(project["root"]) / ".forge" / "evidence" / "packets" / f"{packet_id}.json"


def save_packet(project: dict[str, Any], packet: dict[str, Any]) -> Path:
    path = packet_path(project, packet["packet_id"])
    write_json(path, packet)
    return path


def _find_approval(project: dict[str, Any], approval_id: str) -> dict[str, Any]:
    row = next(
        (a for a in project.get("approvals", []) if a.get("id") == approval_id),
        None,
    )
    if not row:
        raise ForgeError(f"unknown approval: {approval_id}", "approval")
    return row


def issue_approval(
    project: dict[str, Any],
    stage: str,
    packet: dict[str, Any],
    reviewer: str,
    action: str,
    ttl_minutes: int = 30,
    scope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    approval = {
        "id": new_id("apr"),
        "project_id": project["id"],
        "stage": stage,
        "action": action,
        "packet_id": packet["packet_id"],
        "packet_hash": packet["sha256"],
        "candidate": packet["candidate"],
        "reviewer": reviewer,
        "scope": scope or {},
        "issued_at": now(),
        "expires_at": expires_at(minutes=ttl_minutes),
        "consumed_at": None,
    }
    signing.sign_record(approval)
    project.setdefault("approvals", []).append(approval)
    return approval


def validate_approval(
    project: dict[str, Any],
    approval_id: str,
    packet: dict[str, Any] | None = None,
    allow_consumed: bool = False,
) -> dict[str, Any]:
    approval = _find_approval(project, approval_id)
    errors = []
    if is_expired(approval.get("expires_at")):
        errors.append("approval expired")
    if approval.get("consumed_at") and not allow_consumed:
        errors.append("approval already consumed")
    if packet and approval.get("packet_hash") != packet.get("sha256"):
        errors.append("approval does not match evidence packet")
    signature = signing.verify_record(approval, label=f"approval {approval_id}")
    errors.extend(signature.get("errors") or [])
    return {
        "ok": not errors,
        "errors": errors,
        "approval": approval,
        "signed": signature["signed"],
    }


def consume_approval(project: dict[str, Any], approval_id: str) -> dict[str, Any]:
    result = validate_approval(project, approval_id, allow_consumed=False)
    if not result["ok"]:
        raise ForgeError("; ".join(result["errors"]), "approval")
    approval = result["approval"]
    approval["consumed_at"] = now()
    signing.sign_record(approval)
    return approval


def verify_packet(
    project: dict[str, Any],
    packet: dict[str, Any],
    require_commit: bool = False,
    require_clean: bool = False,
) -> dict[str, Any]:
    errors: list[str] = []
    claimed = packet.get("sha256")
    body = {key: value for key, value in packet.items() if key != "sha256"}
    if claimed != digest(body):
        errors.append("packet hash mismatch")
    current = candidate(project, packet["stage"])
    bound = packet.get("candidate") or {}
    for key in ("commit", "tree_hash"):
        if bound.get(key) != current.get(key):
            errors.append(f"{key} changed since evidence packet")
    if bound.get("artifacts") != current.get("artifacts"):
        errors.append("artifact set changed since evidence packet")
    if require_commit and not current.get("commit"):
        errors.append("a git commit is required for this gate")
    if require_clean and current.get("dirty"):
        errors.append("working tree has uncommitted changes")
    env = packet.get("environment") or {}
    live_env = environment()
    for key in ("system", "python"):
        if env.get(key) and env.get(key) != live_env.get(key):
            errors.append(f"{key} changed since evidence packet")
    checks = packet.get("checks") or []
    live_checks = {row["id"]: row for row in checks_for(project, packet["stage"])}
    recorded_ids = {str(row.get("id")) for row in checks if row.get("id")}
    for row in checks:
        check_id = row.get("id")
        live = live_checks.get(check_id)
        if not live:
            errors.append(f"evidence check missing: {check_id}")
            continue
        if row.get("command") != live.get("command"):
            errors.append(f"evidence check command changed: {check_id}")
        if row.get("kind") != live.get("kind"):
            errors.append(f"evidence check kind changed: {check_id}")
        if int(row.get("exit_code", 1)) != int(live.get("exit_code", 1)):
            errors.append(f"evidence check result changed: {check_id}")
        if int(live.get("exit_code", 1)) != 0 and live.get("kind") != "tdd-red":
            errors.append(f"evidence check failed: {check_id}")
    for check_id in sorted(set(live_checks) - recorded_ids):
        errors.append(f"evidence check added after packet: {check_id}")
    if any(
        int(row.get("exit_code", 1)) != 0 and row.get("kind") != "tdd-red"
        for row in live_checks.values()
    ):
        errors.append("a current evidence check failed")
    return {"ok": not errors, "errors": errors, "packet_id": packet.get("packet_id")}


def verify_gate(project: dict[str, Any], stage: str) -> dict[str, Any]:
    state = ensure_stage_state(project, stage)
    if state.get("gate_status") not in ("pass", "conditional", "waived"):
        return {"ok": False, "errors": ["gate is not passed"]}
    gate = state.get("gate") or {}
    path = gate.get("packet_path")
    if not path or not Path(path).exists():
        return {"ok": False, "errors": ["gate evidence packet is missing"]}
    packet = read_json(Path(path))
    if not isinstance(packet, dict):
        return {"ok": False, "errors": ["gate evidence packet is unreadable"]}
    result = verify_packet(
        project,
        packet,
        require_commit=(Path(project["root"]) / ".git").exists() and stage in HIGH_RISK_STAGES,
        require_clean=(Path(project["root"]) / ".git").exists() and stage in HIGH_RISK_STAGES,
    )
    approval = gate.get("approval_id")
    if not approval:
        result["errors"].append("gate approval is missing")
    else:
        approved = validate_approval(project, approval, packet=packet, allow_consumed=True)
        result["errors"].extend(approved["errors"])
    from . import wizard as wizard_engine

    wizard_report = wizard_engine.audit(project, stage)
    result["wizard"] = wizard_report
    if not wizard_report["ok"]:
        result["errors"].append(
            "human-only steps blocked: "
            + "; ".join(str(item.get("message")) for item in wizard_report["blockers"])
        )
    if stage == "operate":
        from . import incidents

        incident_report = incidents.audit(project, stage)
        result["incidents"] = incident_report
        if not incident_report["ok"]:
            result["errors"].append(
                "incident workflow blocked: "
                + "; ".join(str(item.get("message")) for item in incident_report["blockers"])
            )
    if stage == "release" and state.get("gate_status") in ("pass", "conditional"):
        from . import supply_chain

        supply = supply_chain.verify(project, stage)
        result["supply_chain"] = supply
        result["errors"].extend(supply["errors"])
    from . import trajectory as trajectory_engine

    trajectory_report = trajectory_engine.evaluate(project, stage=stage)
    result["trajectory"] = trajectory_engine.summary(trajectory_report)
    if trajectory_report.get("status") in ("recorded", "state_only") and not trajectory_report.get(
        "ok"
    ):
        details = "; ".join(
            str(row.get("name")) + ": " + str(row.get("detail"))
            for row in (trajectory_report.get("blocking_findings") or [])[:5]
            if isinstance(row, dict)
        )
        result["errors"].append(
            "trajectory evaluation failed: " + (details or "blocking trajectory findings")
        )
    if stage in HIGH_RISK_STAGES:
        from . import accessibility, context, contract, mutation, performance

        architecture = context.check(project)
        result["architecture"] = architecture
        if not architecture["ok"]:
            result["errors"].append(
                "architecture invariants failed: "
                + "; ".join(
                    f"{row.get('rule', 'invariant')} {row.get('from', '?')} -> {row.get('to', '?')}"
                    for row in (architecture.get("violations") or [])[:5]
                )
            )
        mutation_report = mutation.check(project, write=False)
        result["mutation"] = mutation_report
        if mutation_report["status"] in ("failed", "error"):
            details = "; ".join(str(row) for row in mutation_report.get("errors", [])[:5])
            result["errors"].append(f"mutation testing failed: {details or 'threshold not met'}")
        contract_report = contract.check(project, write=False)
        result["contract"] = contract_report
        if contract_report["status"] in ("failed", "error"):
            details = "; ".join(str(row) for row in contract_report.get("errors", [])[:5])
            result["errors"].append(f"contract testing failed: {details or 'runtime drift'}")
        accessibility_report = accessibility.latest(project, stage)
        result["accessibility"] = accessibility_report or {"status": "missing"}
        if not accessibility_report:
            result["errors"].append("accessibility evidence is missing")
        elif accessibility_report.get("status") in ("failed", "error"):
            details = "; ".join(str(row) for row in accessibility_report.get("errors", [])[:5])
            result["errors"].append(
                f"accessibility gate failed: {details or 'critical violations found'}"
            )
        performance_report = performance.latest(project, stage)
        result["performance"] = performance_report or {"status": "missing"}
        options = performance.options(project)
        configured = bool(options.get("configured") and options.get("enabled", True))
        if not performance_report and configured:
            result["errors"].append("performance evidence is missing")
        elif performance_report and performance_report.get("status") in ("failed", "error"):
            details = "; ".join(str(row) for row in performance_report.get("errors", [])[:5])
            result["errors"].append(f"performance gate failed: {details or 'budget exceeded'}")
    result["ok"] = not result["errors"]
    return result


def describe_packet(packet: dict[str, Any]) -> str:
    return json.dumps(
        {
            "packet_id": packet.get("packet_id"),
            "sha256": packet.get("sha256"),
            "stage": packet.get("stage"),
            "candidate": packet.get("candidate"),
            "created_at": packet.get("created_at"),
        },
        indent=2,
    )
