from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from . import policy, signing
from .config import Config
from .core import (
    FileLock,
    ForgeError,
    append_jsonl,
    digest,
    file_digest,
    new_id,
    now,
    read_json,
    read_jsonl,
    slugify,
    utc_stamp,
    write_json,
)
from .lifecycle import PROFILES, STAGES, ensure_stage_state
from .registry import get as registry_get
from .registry import register
from .registry import update as registry_update


def forge_dir(root: Path) -> Path:
    return root / ".forge"


def project_file(root: Path) -> Path:
    return forge_dir(root) / "project.json"


def event_file(root: Path) -> Path:
    return forge_dir(root) / "events.jsonl"


def lock_file(root: Path) -> Path:
    return forge_dir(root) / "lock"


def stage_dir(root: Path, stage_id: str) -> Path:
    return forge_dir(root) / "stages" / stage_id


def create_project(
    config: Config, name: str, root: Path | None = None, profile: str = "product"
) -> dict[str, Any]:
    if profile not in PROFILES:
        raise ForgeError(f"unknown profile: {profile}", "profile")
    if signing.require_signatures() and signing.signing_key() is None:
        raise ForgeError(
            f"{signing.KEY_ENV} is required when signatures are required",
            "signing_key",
        )
    config.ensure()
    config.save()
    root = (root or config.projects_root / slugify(name)).resolve()
    if project_file(root).exists():
        raise ForgeError(f"project already exists at {root}", "exists")
    stages = [s.id for s in STAGES]
    project = {
        "schema_version": 4,
        "id": new_id("prj"),
        "slug": slugify(name),
        "name": name.strip(),
        "root": str(root),
        "profile": profile,
        "status": "active",
        "current_stage": PROFILES[profile][0],
        "created_at": now(),
        "updated_at": now(),
        "last_checkpoint": None,
        "stage_order": stages,
        "stages": {
            s.id: {
                "status": "current" if s.id == PROFILES[profile][0] else "pending",
                "gate_status": "open",
                "answers": {},
                "research": {},
                "recommendations": {},
            }
            for s in STAGES
        },
        "brief": {"name": name, "profile": profile, "sources": []},
        "decisions": [],
        "warnings": [],
        "autonomy": {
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
        },
        "policy": policy.defaults(),
        "runs": [],
        "attempts": [],
        "approvals": [],
        "evidence_packets": [],
        "releases": [],
        "deployments": [],
        "deployment_approvals": [],
        "extensions": {"installed": [], "requirements": {}, "settings": {}, "history": []},
        "brownfield": {},
    }
    root.mkdir(parents=True, exist_ok=True)
    for directory in (
        "inputs",
        "state/checkpoints",
        "stages",
        "spec",
        "delivery",
        "docs/decisions",
        "artifacts",
        "manifests",
        "exports",
    ):
        (forge_dir(root) / directory).mkdir(parents=True, exist_ok=True)
    write_json(project_file(root), project)
    with FileLock(lock_file(root)):
        append_event(root, project, "project.created", {"name": name, "profile": profile})
        save_project(project)
        checkpoint(project)
    register(config, project)
    return project


def load_project(root: Path) -> dict[str, Any]:
    root = root.resolve()
    project = read_json(project_file(root), None)
    if not project:
        raise ForgeError(f"not a Forge project: {root}", "not_project")
    project["root"] = str(root)
    from .migrations import migrate_project

    project, changed = migrate_project(project)
    if changed:
        write_json(project_file(root), project)
    return project


def resolve_project(
    config: Config, ref: str | None = None, root: Path | None = None
) -> tuple[dict[str, Any], Path]:
    if root:
        path = root.resolve()
        return load_project(path), path
    if not ref:
        current = Path.cwd()
        if project_file(current).exists():
            return load_project(current), current
        raise ForgeError("project reference required", "project_required")
    candidate = Path(ref).expanduser()
    if candidate.is_dir() and project_file(candidate).exists():
        return load_project(candidate), candidate.resolve()
    project = registry_get(config, ref)
    path = Path(project["root"]).resolve()
    return load_project(path), path


def save_project(project: dict[str, Any]) -> None:
    project["updated_at"] = now()
    write_json(project_file(Path(project["root"])), project)


def append_event(
    root: Path,
    project: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
    actor: str = "engine",
    signing_key: str | None = None,
) -> dict[str, Any]:
    events = read_jsonl(event_file(root))
    previous = events[-1]["hash"] if events else "0" * 64
    seq = (events[-1]["seq"] + 1) if events else 1
    event = {
        "seq": seq,
        "id": new_id("evt"),
        "type": event_type,
        "project_id": project["id"],
        "stage_id": project.get("current_stage"),
        "timestamp": now(),
        "actor": actor,
        "payload": payload,
        "prev_hash": previous,
    }
    event["hash"] = digest(
        {key: value for key, value in event.items() if key not in ("hash", "signature")}
    )
    signing.sign_record(event, key=signing_key)
    append_jsonl(event_file(root), event)
    return event


def checkpoint(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    events = read_jsonl(event_file(root))
    last = events[-1] if events else None
    cp = {
        "id": new_id("cp"),
        "project_id": project["id"],
        "event_seq": last["seq"] if last else 0,
        "event_hash": last["hash"] if last else "0" * 64,
        "stage": project.get("current_stage"),
        "status": project.get("status"),
        "pending": {},
        "next_action": next_action(project),
        "created_at": now(),
    }
    write_json(forge_dir(root) / "state" / "checkpoints" / f"{cp['event_seq']:06d}.json", cp)
    project["last_checkpoint"] = cp["id"]
    write_json(forge_dir(root) / "state" / "current.json", cp)
    save_project(project)
    return cp


def verify_chain(
    root: Path,
    key: str | None = None,
    require: bool | None = None,
) -> dict[str, Any]:
    events = read_jsonl(event_file(root))
    required = signing.require_signatures(require)
    summary: dict[str, Any] = {
        "ok": True,
        "events": len(events),
        "head": "0" * 64,
        "signed": 0,
        "unsigned": 0,
        "required": required,
        "key_id": signing.key_id(key),
    }
    previous = "0" * 64

    def fail(message: str) -> dict[str, Any]:
        summary["ok"] = False
        summary["error"] = message
        return summary

    for index, event in enumerate(events, 1):
        if event.get("seq") != index:
            return fail(f"sequence mismatch at {index}")
        expected = digest({k: v for k, v in event.items() if k not in ("hash", "signature")})
        if event.get("hash") != expected:
            return fail(f"hash mismatch at {index}")
        if event.get("prev_hash") != previous:
            return fail(f"previous hash mismatch at {index}")
        signature = signing.verify_record(event, key=key, required=required, label=f"event {index}")
        if signature["signed"]:
            summary["signed"] += 1
        else:
            summary["unsigned"] += 1
        if not signature["ok"]:
            return fail("; ".join(signature["errors"]))
        previous = expected
    summary["head"] = previous
    return summary


def pending_work(project: dict[str, Any]) -> dict[str, Any]:
    stage = project["current_stage"]
    state = ensure_stage_state(project, stage)
    return {
        "stage": stage,
        "gate": next((s.gate for s in STAGES if s.id == stage), None),
        "unanswered": [
            q["id"]
            for q in __import__("forge.questions", fromlist=["for_stage"]).for_stage(stage)
            if q["id"] not in state.get("answers", {})
        ],
        "research": state.get("research", {}).get("status", "not_started"),
        "gate_status": state.get("gate_status", "open"),
    }


def next_action(project: dict[str, Any]) -> str:
    work = pending_work(project)
    if work["research"] != "complete":
        return f"research {work['stage']}"
    if work["unanswered"]:
        return f"answer {work['unanswered'][0]} in {work['stage']}"
    if work["gate_status"] not in ("pass", "conditional", "waived"):
        return f"open gate {work['gate']} for {work['stage']}"
    return "advance to the next stage"


def status(project: dict[str, Any]) -> dict[str, Any]:
    from . import incidents, wizard

    return {
        "project": project["id"],
        "name": project["name"],
        "status": project["status"],
        "profile": project["profile"],
        "current_stage": project["current_stage"],
        "pending": pending_work(project),
        "next_action": next_action(project),
        "last_checkpoint": project.get("last_checkpoint"),
        "warnings": project.get("warnings", []),
        "incidents": incidents.summary(project),
        "wizard": wizard.summary(project),
    }


def pause(project: dict[str, Any], reason: str) -> dict[str, Any]:
    project["status"] = "paused"
    project["pause_reason"] = reason
    append_event(Path(project["root"]), project, "stage.paused", {"reason": reason})
    cp = checkpoint(project)
    save_project(project)
    return cp


def resume(project: dict[str, Any]) -> dict[str, Any]:
    project["status"] = "active"
    project.pop("pause_reason", None)
    append_event(Path(project["root"]), project, "stage.resumed", {})
    checkpoint(project)
    return status(project)


def export_project(project: dict[str, Any], output: Path | None = None) -> Path:
    root = Path(project["root"])
    output = output or (forge_dir(root) / "exports" / f"{project['slug']}-{utc_stamp()}.forge.zip")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(project_file(root), ".forge/project.json")
        zf.write(event_file(root), ".forge/events.jsonl")
        for path in (forge_dir(root) / "stages").rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(root))
        for path in (forge_dir(root) / "docs").rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(root))
        for path in (forge_dir(root) / "spec").rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(root))
        for dirname in ("incidents", "wizard"):
            extra_dir = forge_dir(root) / dirname
            if extra_dir.is_dir():
                for path in extra_dir.rglob("*"):
                    if path.is_file():
                        zf.write(path, path.relative_to(root))
    return output


def import_project(config: Config, archive: Path, destination: Path) -> dict[str, Any]:
    config.ensure()
    if destination.exists() and any(destination.iterdir()):
        raise ForgeError(f"destination is not empty: {destination}", "import_destination")
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(destination)
    project = load_project(destination)
    project["root"] = str(destination.resolve())
    save_project(project)
    register(config, project)
    return project


def manifest(root: Path) -> dict[str, Any]:
    files = []
    for path in sorted(forge_dir(root).rglob("*")):
        if path.is_file() and path.name not in ("lock",):
            files.append(
                {
                    "path": str(path.relative_to(root)).replace("\\", "/"),
                    "bytes": path.stat().st_size,
                    "sha256": file_digest(path),
                }
            )
    data = {"generated_at": now(), "files": files}
    write_json(forge_dir(root) / "manifests" / "files.json", data)
    return data


def update_registry_row(config: Config, project: dict[str, Any]) -> None:
    registry_update(config, project)
