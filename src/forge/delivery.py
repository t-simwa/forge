from __future__ import annotations

from pathlib import Path
from typing import Any

from .core import ForgeError, digest, new_id, now, write_json
from .lifecycle import STAGES, ensure_stage_state


def plan(project: dict[str, Any]) -> dict[str, Any]:
    spec = project.get("spec") or {}
    requirements = [r["id"] for r in spec.get("requirements", [])]
    waves: list[dict[str, Any]] = [
        {
            "id": new_id("wav"),
            "number": 1,
            "name": "Walking skeleton",
            "outcome": "One end-to-end path with contracts, persistence and tests.",
            "requirements": requirements[: max(1, len(requirements) // 3)],
            "status": "planned",
        },
        {
            "id": new_id("wav"),
            "number": 2,
            "name": "Core capability",
            "outcome": "Primary user job complete with failure handling.",
            "requirements": requirements[
                max(1, len(requirements) // 3) : max(2, 2 * len(requirements) // 3)
            ],
            "status": "planned",
        },
        {
            "id": new_id("wav"),
            "number": 3,
            "name": "Production hardening",
            "outcome": "Security, observability, recovery and release evidence.",
            "requirements": requirements[max(2, 2 * len(requirements) // 3) :],
            "status": "planned",
        },
    ]
    tasks: list[dict[str, Any]] = []
    for wave in waves:
        tasks.append(
            {
                "id": new_id("tsk"),
                "wave": wave["number"],
                "title": f"Implement {wave['name'].lower()}",
                "requirements": wave["requirements"],
                "files": [],
                "validation": "pytest",
                "evidence": [],
                "status": "planned",
            }
        )
    data = {"project": project["id"], "waves": waves, "tasks": tasks, "created_at": now()}
    root = Path(project["root"]) / ".forge" / "plan"
    write_json(root / "waves.json", data)
    project["delivery"] = data
    return data


def task_action(
    project: dict[str, Any], task_id: str, action: str, evidence: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = project.get("delivery") or plan(project)
    task = next((t for t in data["tasks"] if t["id"] == task_id), None)
    if not task:
        raise ForgeError(f"unknown task: {task_id}", "task")
    if action not in ("start", "complete", "block"):
        raise ForgeError("task action must be start, complete or block", "task_action")
    task["status"] = {"start": "in_progress", "complete": "complete", "block": "blocked"}[action]
    if evidence:
        task.setdefault("evidence", []).append(evidence)
    if action == "complete" and not task.get("evidence"):
        raise ForgeError("a task cannot complete without evidence", "task_evidence")
    return task


def record_evidence(
    project: dict[str, Any], stage_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    if not payload.get("command"):
        raise ForgeError("evidence requires command", "evidence")
    entry = {
        "id": new_id("ev"),
        "command": payload["command"],
        "cwd": payload.get("cwd", project["root"]),
        "exit_code": int(payload.get("exit_code", 0)),
        "stdout_hash": digest(payload.get("stdout", "")),
        "stderr": payload.get("stderr", "")[:4000],
        "artifact_hashes": payload.get("artifact_hashes", []),
        "kind": payload.get("kind", "validation"),
        "duration_ms": int(payload.get("duration_ms", 0)),
        "stage": stage_id,
        "task": payload.get("task"),
        "timestamp": now(),
    }
    if payload.get("cache") is not None:
        entry["cache"] = payload["cache"]
    if payload.get("trajectory") is not None:
        entry["trajectory"] = payload["trajectory"]
    state = ensure_stage_state(project, stage_id)
    state.setdefault("evidence", []).append(entry)
    root = Path(project["root"]) / ".forge" / "evidence"
    write_json(root / f"{entry['id']}.json", entry)
    return entry


def gate(
    project: dict[str, Any],
    stage_id: str,
    action: str,
    reason: str = "",
    reviewer: str = "user",
    ttl_minutes: int = 10080,
) -> dict[str, Any]:
    stage = next((s for s in STAGES if s.id == stage_id), None)
    if not stage:
        raise ForgeError(f"unknown stage: {stage_id}", "stage")
    state = ensure_stage_state(project, stage_id)
    if action == "open":
        state["gate_status"] = "open"
        return {"gate": stage.gate, "status": "open", "stage": stage_id}
    if action not in ("pass", "conditional", "fail", "waive"):
        raise ForgeError(
            "gate action must be open, pass, conditional, fail or waive", "gate_action"
        )
    evidence = state.get("evidence") or []
    if action in ("pass", "conditional"):
        from .artifacts import gate_ready

        readiness = gate_ready(project, stage_id)
        if not readiness.get("ok"):
            missing = [
                f"{row['key']}:{row['status']}"
                for row in readiness.get("artifacts", [])
                if not row.get("ok")
            ]
            blockers = readiness.get("blockers", [])
            raise ForgeError(
                "gate blocked by stage artifacts: " + ", ".join(missing + blockers),
                "gate_artifacts",
            )
    if action in ("pass", "conditional") and not evidence:
        raise ForgeError("gate cannot pass without evidence", "gate_evidence")
    if action in ("pass", "conditional"):
        from . import accessibility, context, contract, mutation, performance

        context.require(project, stage_id)
        mutation.require(project, stage_id)
        contract.require(project, stage_id)
        accessibility.require(project, stage_id)
        performance.require(project, stage_id)
        from . import wizard as wizard_engine

        wizard_engine.require(project, stage_id)
    if stage_id == "operate" and action in ("pass", "conditional"):
        from . import incidents

        incidents.require(project, stage_id)
    if stage_id == "release" and action in ("pass", "conditional"):
        from . import supply_chain

        supply_chain.require(project, stage_id)
    if action in ("conditional", "waive") and not reason:
        raise ForgeError("conditional pass and waiver require a reason", "gate_reason")
    if action == "pass" and len(evidence) < 1:
        raise ForgeError("gate requires at least one evidence record", "gate_evidence")
    status = "waived" if action == "waive" else action
    gate_record: dict[str, Any] = {
        "id": stage.gate,
        "status": status,
        "reason": reason,
        "evidence": [e["id"] for e in evidence],
        "decided_at": now(),
        "reviewer": reviewer,
    }
    if action in ("pass", "conditional", "waive"):
        from . import evidence as evidence_store

        packet = evidence_store.build_packet(project, stage_id)
        has_git = (Path(project["root"]) / ".git").exists()
        verification = evidence_store.verify_packet(
            project,
            packet,
            require_commit=has_git and stage_id in evidence_store.HIGH_RISK_STAGES,
            require_clean=has_git and stage_id in evidence_store.HIGH_RISK_STAGES,
        )
        if not verification["ok"]:
            raise ForgeError(
                "gate evidence packet rejected: " + "; ".join(verification["errors"]),
                "gate_evidence",
            )
        approval = evidence_store.issue_approval(
            project,
            stage_id,
            packet,
            reviewer,
            f"gate.{status}",
            ttl_minutes=ttl_minutes,
            scope={"gate": stage.gate},
        )
        path = evidence_store.save_packet(project, packet)
        gate_record.update(
            {
                "packet_id": packet["packet_id"],
                "packet_hash": packet["sha256"],
                "packet_path": str(path),
                "approval_id": approval["id"],
                "approval_expires_at": approval["expires_at"],
                "candidate": packet["candidate"],
            }
        )
    state["gate_status"] = status
    state["gate"] = gate_record
    if action in ("pass", "conditional", "waive"):
        state["status"] = "complete"
    return {
        "gate": stage.gate,
        "status": status,
        "reason": reason,
        "stage": stage_id,
        "packet_id": gate_record.get("packet_id"),
        "approval_id": gate_record.get("approval_id"),
    }
