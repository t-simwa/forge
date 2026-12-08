from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .core import ForgeError, now, read_json, write_json
from .lifecycle import STAGES


def default_spec(project: dict[str, Any]) -> dict[str, Any]:
    return {
        "spec_version": 1,
        "project_id": project["id"],
        "constitution": {
            "principles": [
                "Research precedes judgement.",
                "Every requirement is testable.",
                "Every gate requires evidence.",
                "No secret enters state or documentation.",
            ],
            "quality_attributes": [],
        },
        "intent": {
            "problem": project.get("brief", {}).get("problem", ""),
            "users": [],
            "outcomes": [],
            "non_goals": [],
        },
        "requirements": [],
        "properties": [],
        "decisions": [],
        "tasks": [],
        "trace": {},
        "created_at": now(),
    }


def derive_spec(project: dict[str, Any]) -> dict[str, Any]:
    spec = project.get("spec") or default_spec(project)
    answers = {
        stage: data.get("answers", {}) for stage, data in (project.get("stages") or {}).items()
    }
    brief = project.get("brief", {})
    spec["intent"]["problem"] = brief.get("idea") or brief.get("problem") or brief.get("name", "")
    spec["intent"]["non_goals"] = _values(answers, "intake", "scope")
    success = _values(answers, "intake", "success") + _values(answers, "business-case", "metric")
    spec["intent"]["outcomes"] = sorted(set(success))
    spec["constitution"]["quality_attributes"] = _values(answers, "constitution", "quality")

    requirements = spec.setdefault("requirements", [])
    if not requirements:
        for stage in STAGES:
            if stage.id not in answers:
                continue
            for qid, value in answers[stage.id].items():
                values = value.get("values", [])
                if not values:
                    continue
                req_id = f"REQ-{len(requirements) + 1:03d}"
                requirements.append(
                    {
                        "id": req_id,
                        "type": "functional",
                        "ears": f"The system shall support {qid.replace('-', ' ')}: {', '.join(values)}.",
                        "rationale": f"Captured during {stage.name}.",
                        "acceptance": [f"AC-{len(requirements) + 1:03d}"],
                        "priority": "must",
                        "stage": stage.id,
                        "source": qid,
                    }
                )
    properties = spec.setdefault("properties", [])
    known = {p["id"] for p in properties}
    for value in _values(answers, "requirements", "critical"):
        mapping = {
            "idempotency": "Replaying an accepted request produces exactly one logical outcome.",
            "tenancy": "No tenant can read or mutate another tenant's data.",
            "money": "All financial entries balance and reconcile.",
            "availability": "A failure never reports false success.",
        }
        if value in mapping:
            pid = f"PROP-{len(properties) + 1:03d}"
            if pid not in known:
                properties.append(
                    {
                        "id": pid,
                        "statement": mapping[value],
                        "verification": "property-based and adversarial tests",
                        "source": "requirements/critical",
                    }
                )
    spec["trace"] = {
        r["id"]: {"tasks": r.get("tasks", []), "evidence": r.get("evidence", [])}
        for r in requirements
    }
    spec["updated_at"] = now()
    return spec


def _values(answers: dict[str, Any], stage: str, question: str) -> list[str]:
    entry = answers.get(stage, {}).get(question, {})
    return list(entry.get("values") or [])


def validate(spec: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if not spec.get("intent", {}).get("problem"):
        errors.append("intent.problem is required")
    if not spec.get("requirements"):
        errors.append("at least one requirement is required")
    ids = [r.get("id") for r in spec.get("requirements", [])]
    if len(ids) != len(set(ids)):
        errors.append("requirement IDs must be unique")
    for req in spec.get("requirements", []):
        if not req.get("ears") or "shall" not in req["ears"]:
            errors.append(f"{req.get('id')}: EARS statement must include 'shall'")
        if not req.get("acceptance"):
            errors.append(f"{req.get('id')}: acceptance criteria required")
    for prop in spec.get("properties", []):
        if not prop.get("statement") or not prop.get("verification"):
            errors.append(f"{prop.get('id')}: property and verification required")
    return {"ok": not errors, "errors": errors, "requirements": len(ids)}


def save(project: dict[str, Any], spec: dict[str, Any]) -> None:
    root = Path(project["root"]) / ".forge" / "spec"
    write_json(root / "spec.json", spec)
    lines = ["# Requirements", ""]
    for req in spec.get("requirements", []):
        lines += [
            f"## {req['id']} — {req.get('priority', 'must')}",
            "",
            req["ears"],
            "",
            f"Acceptance: {', '.join(req.get('acceptance', []))}",
            "",
        ]
    (root / "requirements.md").parent.mkdir(parents=True, exist_ok=True)
    (root / "requirements.md").write_text("\n".join(lines), encoding="utf-8")
    props = ["# Properties", ""]
    for prop in spec.get("properties", []):
        props += [
            f"## {prop['id']}",
            "",
            prop["statement"],
            "",
            f"Verification: {prop['verification']}",
            "",
        ]
    (root / "properties.md").write_text("\n".join(props), encoding="utf-8")
    project["spec"] = spec


def export(project: dict[str, Any], target: Path) -> dict[str, Any]:
    spec = project.get("spec") or derive_spec(project)
    target.mkdir(parents=True, exist_ok=True)
    save(project, spec)
    spec_root = Path(project["root"]) / ".forge" / "spec"
    for name in ("spec.json", "requirements.md", "properties.md"):
        shutil.copy2(spec_root / name, target / name)
    (target / "constitution.md").write_text(
        "# Constitution\n\n"
        + "\n".join(f"- {p}" for p in spec["constitution"]["principles"])
        + "\n",
        encoding="utf-8",
    )
    (target / "plan.md").write_text("# Plan\n\nGenerated by Forge.\n", encoding="utf-8")
    (target / "tasks.md").write_text("# Tasks\n\nGenerated by Forge.\n", encoding="utf-8")
    (target / "openspec").mkdir(exist_ok=True)
    (target / "openspec" / "changes").mkdir(exist_ok=True)
    return {"path": str(target), "format": "forge/spec-kit/openspec"}


def import_(project: dict[str, Any], source: Path) -> dict[str, Any]:
    spec_file = source / "spec.json" if source.is_dir() else source
    data = read_json(spec_file, None)
    if not data:
        raise ForgeError(f"no spec.json in {source}", "spec_import")
    if not data.get("requirements"):
        raise ForgeError("imported spec has no requirements", "spec_import")
    project["spec"] = data
    save(project, data)
    return data
