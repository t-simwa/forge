from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import eval as eval_engine
from .artifacts import SPECS
from .core import ForgeError, now, read_json, write_json
from .lifecycle import STAGES

SKILL_NAME = "SKILL.md"
DEFAULT_ROOT = Path("skills")
MAX_LINES = 500
TOOLSET = "Read, Write, Edit, Bash"


def _report_path(root: Path | None) -> Path:
    base = (root or DEFAULT_ROOT).resolve()
    return base.parent / ".forge" / "skills" / "evaluation.json"


def _frontmatter(stage: Any) -> str:
    description = (
        f"Use when Forge is working in the {stage.name} stage ({stage.id}): "
        f"{stage.purpose} Gate {stage.gate} requires the declared artifacts."
    )
    return "\n".join(
        [
            "---",
            f"name: forge-{stage.id}",
            f"description: {json.dumps(description)}",
            f"allowed-tools: {TOOLSET}",
            "---",
            "",
        ]
    )


def _skill(stage: Any) -> str:
    specs = SPECS.get(stage.id, [])
    lines = [
        _frontmatter(stage),
        f"# Forge {stage.name}",
        "",
        "## When to use",
        "",
        stage.purpose,
        "Use this skill for the matching Forge stage only. Read the project spec, decisions,",
        "open questions and prior evidence before creating or changing artifacts.",
        "",
        "## Inputs",
        "",
        f"- Gate: `{stage.gate}`",
        f"- Research queries: {', '.join(stage.queries) if stage.queries else 'none'}",
        "- Current project state and approved evidence packets",
        "- Repository state, open review findings and working-tree diff",
        "",
        "## Required artifacts",
        "",
    ]
    if specs:
        for spec in specs:
            profiles = ", ".join(sorted(spec.get("profiles") or [])) or "all profiles"
            lines.append(
                f"- `{spec['key']}` ({spec['kind']}, {profiles}): {spec.get('title') or spec['key']}"
            )
    else:
        lines.append("- No artifact is declared for this stage.")
    lines.extend(
        [
            "",
            "## Process",
            "",
            "1. Confirm the current stage and gate with `forge status <project>` and `forge next <project>`.",
            "2. Read the canonical spec, prior artifacts, decisions and the relevant repository context.",
            "3. Ask every blocking question before implementation; do not invent approvals.",
            "4. Produce only the artifacts this stage declares. Use the scaffold when one exists.",
            "5. Record evidence, sources and review findings with the artifact.",
            "6. Run the stage checks, then request the gate through the normal approval flow.",
            "7. Stop on a failed gate, missing artifact, unresolved question or policy denial.",
            "",
            "## Gate rules",
            "",
            f"- Gate `{stage.gate}` is the only advance path for this stage.",
            "- Required artifacts must be complete, reviewed and approved; drafts do not pass.",
            "- Evidence must bind to the current commit, tree and artifact hashes.",
            "- Never weaken a test, gate, policy or approval to make the stage pass.",
            "- If required evidence cannot be produced, record the blocker and stop.",
            "",
            "## Commands",
            "",
            "```powershell",
            "forge status <project>",
            "forge next <project>",
            "forge artifact list <project> --stage " + stage.id,
            "forge review evidence <project>",
            "forge gate <project>",
            "```",
            "",
            "## Handoff",
            "",
            f"Hand off to the next stage only after gate `{stage.gate}` passes. Include the approved",
            "artifact IDs, evidence packet, decisions, open risks and the next-stage questions.",
            "",
            "## References",
            "",
            "- `references/stage.json`: machine-readable gate, artifacts, queries and profile data.",
            "",
        ]
    )
    return "\n".join(lines)


def build(output: Path | None = None, force: bool = False) -> dict[str, Any]:
    root = (output or DEFAULT_ROOT).resolve()
    if root.exists() and any(root.iterdir()) and not force:
        raise ForgeError(f"skills directory is not empty: {root}; pass --force", "skill_output")
    root.mkdir(parents=True, exist_ok=True)
    written = []
    for stage in STAGES:
        directory = root / stage.id
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / SKILL_NAME
        target.write_text(_skill(stage), encoding="utf-8")
        references = directory / "references"
        references.mkdir(exist_ok=True)
        write_json(
            references / "stage.json",
            {
                "schema_version": 1,
                "stage": stage.id,
                "name": stage.name,
                "purpose": stage.purpose,
                "gate": stage.gate,
                "queries": list(stage.queries),
                "artifacts": [
                    {**spec, "profiles": sorted(spec.get("profiles") or [])}
                    for spec in SPECS.get(stage.id, [])
                ],
                "mandatory": stage.mandatory,
            },
        )
        written.append(str(target))
    return {
        "ok": True,
        "root": str(root),
        "count": len(written),
        "skills": written,
        "generated_at": now(),
    }


def _parse_frontmatter(path: Path) -> tuple[dict[str, str], str, list[str]]:
    errors = []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, ["missing YAML frontmatter"]
    try:
        end = lines.index("---", 1)
    except ValueError:
        return {}, text, ["unterminated YAML frontmatter"]
    meta: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        if ":" not in line:
            errors.append(f"invalid frontmatter line: {line}")
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip()
    return meta, text, errors


def validate(root: Path | None = None) -> dict[str, Any]:
    base = (root or DEFAULT_ROOT).resolve()
    errors: list[str] = []
    skills: list[dict[str, Any]] = []
    expected = {stage.id for stage in STAGES}
    seen: set[str] = set()
    if not base.is_dir():
        return {
            "ok": False,
            "root": str(base),
            "skills": [],
            "errors": ["skills directory is missing"],
        }
    for directory in sorted(base.iterdir()):
        if not directory.is_dir():
            continue
        stage_id = directory.name
        seen.add(stage_id)
        skill_path = directory / SKILL_NAME
        if stage_id not in expected:
            errors.append(f"unknown stage skill: {stage_id}")
            continue
        if not skill_path.is_file():
            errors.append(f"missing {SKILL_NAME}: {stage_id}")
            continue
        meta, text, front_errors = _parse_frontmatter(skill_path)
        errors.extend(f"{stage_id}: {error}" for error in front_errors)
        reference_path = directory / "references" / "stage.json"
        if not reference_path.is_file():
            errors.append(f"{stage_id}: references/stage.json is missing")
        else:
            reference = read_json(reference_path, {})
            if not isinstance(reference, dict):
                errors.append(f"{stage_id}: references/stage.json is invalid")
            elif reference.get("stage") != stage_id:
                errors.append(f"{stage_id}: references/stage.json has the wrong stage")
        if meta.get("name") != f"forge-{stage_id}":
            errors.append(f"{stage_id}: name must be forge-{stage_id}")
        if not meta.get("description"):
            errors.append(f"{stage_id}: description is required")
        if not meta.get("allowed-tools"):
            errors.append(f"{stage_id}: allowed-tools is required")
        if len(text.splitlines()) > MAX_LINES:
            errors.append(f"{stage_id}: SKILL.md exceeds {MAX_LINES} lines")
        if "TODO" in text or "FIXME" in text or "<fill" in text.lower():
            errors.append(f"{stage_id}: unresolved placeholder")
        stage = next(row for row in STAGES if row.id == stage_id)
        if f"Gate `{stage.gate}`" not in text:
            errors.append(f"{stage_id}: gate {stage.gate} is not documented")
        for spec in SPECS.get(stage_id, []):
            if spec["key"] not in text:
                errors.append(f"{stage_id}: artifact {spec['key']} is not documented")
        skills.append(
            {
                "stage": stage_id,
                "name": meta.get("name"),
                "path": str(skill_path),
                "lines": len(text.splitlines()),
                "allowed_tools": meta.get("allowed-tools"),
            }
        )
    missing = sorted(expected - seen)
    errors.extend(f"missing stage skill: {stage}" for stage in missing)
    return {
        "ok": not errors,
        "root": str(base),
        "count": len(skills),
        "skills": skills,
        "missing": missing,
        "errors": errors,
    }


def evaluate(root: Path | None = None, golden_root: str | None = None) -> dict[str, Any]:
    validation = validate(root)
    try:
        suite = eval_engine.list_cases(golden_root)
    except ForgeError as exc:
        suite = {"ok": False, "count": 0, "cases": [], "error": str(exc), "root": None}
    stage_ids = {row["stage"] for row in validation.get("skills") or []}
    cases = []
    for case in suite.get("cases") or []:
        missing = sorted({stage.id for stage in STAGES} - stage_ids)
        requirements = int(case.get("requirements") or 0)
        cases.append(
            {
                "id": case.get("id"),
                "kind": case.get("kind"),
                "requirements": requirements,
                "stages_covered": len(stage_ids),
                "missing_stages": missing,
                "ok": not missing and requirements > 0,
            }
        )
    ok = bool(
        validation.get("ok") and suite.get("ok") and cases and all(row["ok"] for row in cases)
    )
    report = {
        "ok": ok,
        "generated_at": now(),
        "skills": validation,
        "golden_root": suite.get("root"),
        "cases": cases,
        "totals": {
            "skills": validation.get("count", 0),
            "stages": len(STAGES),
            "golden_cases": len(cases),
            "covered_stages": len(stage_ids & {stage.id for stage in STAGES}),
        },
        "errors": list(validation.get("errors") or [])
        + ([suite["error"]] if suite.get("error") else []),
    }
    path = _report_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, report)
    return report


def status(root: Path | None = None) -> dict[str, Any]:
    validation = validate(root)
    report = read_json(_report_path(root), {})
    return {
        **validation,
        "last_evaluation": report if isinstance(report, dict) else {},
    }
