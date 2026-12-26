from __future__ import annotations

import copy
import json
import os
import shlex
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from . import (
    accessibility,
    agent,
    brownfield,
    browser,
    cache,
    card,
    context,
    github,
    incidents,
    journal,
    stacks,
    telemetry,
    toolchain,
    verification,
    wizard,
)
from . import evidence as evidence_store
from . import security as security_engine
from . import tasks as task_engine
from .artifacts import add_artifact, gate_ready, specs_for
from .artifacts import approve as approve_artifact
from .artifacts import audit as artifact_audit
from .core import ForgeError, digest, new_id, now, read_json
from .delivery import gate as gate_action
from .delivery import plan as plan_delivery
from .delivery import record_evidence
from .lifecycle import Stage, advance, ensure_stage_state, stage_def
from .migrations import migration_plan
from .questioning import batches
from .state import append_event, checkpoint, save_project

APPROVAL_MODES = {"every_step"}
STEP_KINDS = {
    "research",
    "questions",
    "implementation",
    "artifacts",
    "verification",
    "repository",
    "ci",
    "supply-chain",
    "publish",
    "deploy",
    "incidents",
    "human",
    "evidence",
    "gate",
    "advance",
}
AGENT_KINDS = {"research", "implementation", "artifacts"}
REPAIRABLE_KINDS = {"implementation", "artifacts"}
DONE = {"complete", "skipped"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def settings() -> dict[str, Any]:
    return {
        "approval": "every_step",
        "executor": os.environ.get("FORGE_EXECUTOR", "kilo"),
        "repair_attempts": _env_int("FORGE_REPAIR_ATTEMPTS", 3),
        "workers": _env_int("FORGE_WORKERS", 1),
        "execution": "serial",
        "deploy": "local_docker",
        "github": "private",
        "spend": "free_first",
        "artifact_authoring": "auto_validate",
        "created_at": now(),
    }


def ensure(project: dict[str, Any]) -> dict[str, Any]:
    auto = project.setdefault("autonomy", {})
    auto.setdefault("schema_version", 1)
    defaults = settings()
    current = auto.setdefault("settings", {})
    for key, value in defaults.items():
        current.setdefault(key, value)
    if "FORGE_EXECUTOR" in os.environ:
        current["executor"] = os.environ["FORGE_EXECUTOR"]
    auto.setdefault("steps", [])
    auto.setdefault("history", [])
    return auto


def _step(
    project: dict[str, Any],
    stage: str,
    key: str,
    kind: str,
    title: str,
    detail: str,
) -> dict[str, Any]:
    step_id = f"stp_{digest({'project': project['id'], 'stage': stage, 'key': key})[:12]}"
    workspace = Path(project["root"]) / ".forge" / "autonomy" / step_id
    return {
        "id": step_id,
        "stage": stage,
        "key": key,
        "kind": kind,
        "title": title,
        "detail": detail,
        "status": "pending",
        "approval_required": True,
        "attempts": 0,
        "created_at": now(),
        "approved_at": None,
        "approved_by": None,
        "completed_at": None,
        "result": None,
        "error": None,
        "workspace": str(workspace),
    }


def _ensure_workspace(step: dict[str, Any]) -> None:
    root = Path(step["workspace"])
    (root / "artifacts").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)


def _candidates(project: dict[str, Any], stage: Stage) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage.id)
    rows: list[dict[str, Any]] = []
    if state.get("research", {}).get("status") != "complete":
        rows.append(
            _step(
                project,
                stage.id,
                "research",
                "research",
                f"Research {stage.name}",
                "Gather current, cited evidence with Parallel search and fetch before any decision.",
            )
        )
    if _unanswered(project, stage.id):
        rows.append(
            _step(
                project,
                stage.id,
                "questions",
                "questions",
                f"Answer {stage.name} decisions",
                "Present the research-backed question batch and record the user's choices.",
            )
        )
    human_audit = wizard.audit(project, stage.id)
    if not human_audit.get("ok"):
        pending_steps = [
            str(row.get("id"))
            for row in human_audit.get("steps") or []
            if row.get("status") in ("pending", "in_progress", "blocked")
            or (
                row.get("status") == "completed"
                and not (row.get("checks") or {}).get("presence_ok", True)
            )
        ]
        detail = "Human must run `forge wizard` for: " + (
            ", ".join(pending_steps) if pending_steps else "manifest errors"
        )
        rows.append(
            _step(
                project,
                stage.id,
                "human",
                "human",
                "Complete human-only credential and infrastructure steps",
                detail,
            )
        )
    if stage.id == "build":
        rows.append(
            _step(
                project,
                stage.id,
                "implementation",
                "implementation",
                "Implement the delivery plan",
                "Create the real product code and tests, then prove the task evidence.",
            )
        )
    if not artifact_audit(project, stage.id)["stages"][0]["ok"]:
        rows.append(
            _step(
                project,
                stage.id,
                "artifacts",
                "artifacts",
                f"Author {stage.name} artifacts",
                "Write every required artifact to its standard, validate it and attach provenance.",
            )
        )
    if stage.id == "build":
        rows.append(
            _step(
                project,
                stage.id,
                "verification",
                "verification",
                "Run independent verification",
                "A separate reviewer checks the implementation against the specification, evidence and trust boundary in a read-only copy.",
            )
        )
    if stage.id == "plan":
        rows.append(
            _step(
                project,
                stage.id,
                "repository",
                "repository",
                "Create the private GitHub repository",
                "Initialise git, create the private repository, push the baseline and apply protections.",
            )
        )
    if stage.id == "build":
        rows.append(
            _step(
                project,
                stage.id,
                "ci",
                "ci",
                "Publish the CI and security baseline",
                "Create the stack-aware CI workflow, push it and verify repository security settings.",
            )
        )
    if stage.id == "release":
        rows.append(
            _step(
                project,
                stage.id,
                "supply-chain",
                "supply-chain",
                "Generate supply-chain evidence",
                "Create the CycloneDX SBOM, JUnit report, coverage and in-toto provenance for the current commit.",
            )
        )
    if stage.id == "operate":
        rows.append(
            _step(
                project,
                stage.id,
                "deploy",
                "deploy",
                "Deploy the local production baseline",
                "Build and start the Docker baseline when Docker is available.",
            )
        )
        if not incidents.audit(project, stage.id).get("ok"):
            rows.append(
                _step(
                    project,
                    stage.id,
                    "incidents",
                    "incidents",
                    "Resolve active incidents and postmortems",
                    "Close unresolved incidents, finalize high-severity postmortems and complete or waive corrective actions.",
                )
            )
    if not _has_validation_evidence(project, stage.id) or (
        stage.id in evidence_store.HIGH_RISK_STAGES
        and not _has_security_evidence(project, stage.id)
    ):
        rows.append(
            _step(
                project,
                stage.id,
                "evidence",
                "evidence",
                f"Produce {stage.name} evidence",
                "Run the real validation and security commands and record exit codes and artifact hashes.",
            )
        )
    gate_ok = evidence_store.verify_gate(project, stage.id).get("ok")
    if not gate_ok:
        rows.append(
            _step(
                project,
                stage.id,
                "gate",
                "gate",
                f"Pass gate {stage.gate}",
                "Evaluate the gate against approved artifacts and recorded evidence.",
            )
        )
    if stage.id == "release" and gate_ok:
        rows.append(
            _step(
                project,
                stage.id,
                "publish",
                "publish",
                "Publish the gated release",
                "After the release gate passes, tag the verified release and attach the supply-chain evidence.",
            )
        )
    rows.append(
        _step(
            project,
            stage.id,
            "advance",
            "advance",
            f"Advance beyond {stage.name}",
            "Complete the stage and checkpoint the exact next action.",
        )
    )
    return rows


def _unanswered(project: dict[str, Any], stage_id: str) -> list[dict[str, Any]]:
    from .questions import for_stage

    state = ensure_stage_state(project, stage_id)
    answers = state.get("answers", {})
    return [q for q in for_stage(stage_id) if q["id"] not in answers]


def _has_validation_evidence(project: dict[str, Any], stage_id: str) -> bool:
    state = ensure_stage_state(project, stage_id)
    rows = [e for e in state.get("evidence", []) if e.get("kind") == "validation"]
    return bool(rows) and all(int(e.get("exit_code", 1)) == 0 for e in rows)


def _has_security_evidence(project: dict[str, Any], stage_id: str) -> bool:
    state = ensure_stage_state(project, stage_id)
    required = {f"forge security --control {control}" for control in security_engine.CONTROLS}
    latest: dict[str, dict[str, Any]] = {}
    for row in state.get("evidence", []):
        if row.get("kind") == "security":
            latest[str(row.get("command"))] = row
    return required <= set(latest) and all(
        int(latest[command].get("exit_code", 1)) == 0 for command in required
    )


def _security_evidence(
    project: dict[str, Any], stage: Stage
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = toolchain.security_scan(project, stage.id)
    entries = toolchain.record_security(project, stage.id, report)
    return report, entries


def _mutation_evidence(
    project: dict[str, Any], stage: Stage
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = toolchain.mutation_scan(project, stage.id)
    entries = toolchain.record_mutation(project, stage.id, report)
    return report, entries


def _contract_evidence(
    project: dict[str, Any], stage: Stage
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = toolchain.contract_scan(project, stage.id)
    entries = toolchain.record_contract(project, stage.id, report)
    return report, entries


def _accessibility_evidence(
    project: dict[str, Any], stage: Stage, browser_report: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = accessibility.check(project, stage.id, report=browser_report)
    entries = toolchain.record_accessibility(project, stage.id, report)
    return report, entries


def _performance_evidence(
    project: dict[str, Any], stage: Stage
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = toolchain.performance_scan(project, stage.id)
    entries = toolchain.record_performance(project, stage.id, report)
    return report, entries


def _condition_done(project: dict[str, Any], step: dict[str, Any]) -> bool:
    stage = step["stage"]
    state = ensure_stage_state(project, stage)
    key = step["key"]
    if key == "research":
        return state.get("research", {}).get("status") == "complete"
    if key == "questions":
        return not _unanswered(project, stage)
    if key == "implementation":
        delivery = project.get("delivery") or {}
        tasks = delivery.get("tasks") or []
        return bool(tasks) and all(t.get("status") == "complete" for t in tasks)
    if key == "artifacts":
        row = artifact_audit(project, stage)["stages"][0]
        return bool(row["ok"])
    if key == "verification":
        result = state.get("verification") or {}
        return result.get("verdict") == "pass" and int(result.get("critical", 0)) == 0
    if key == "repository":
        repository = project.get("repository", {})
        return repository.get("status") == "ready" and bool(repository.get("pushed_at"))
    if key == "ci":
        return bool(project.get("repository", {}).get("ci", {}).get("ok"))
    if key == "supply-chain":
        from . import supply_chain

        return supply_chain.verify(project, stage).get("ok", False)
    if key == "publish":
        return bool(project.get("release", {}).get("published"))
    if key == "deploy":
        return bool(project.get("operations", {}).get("deployed")) or bool(
            project.get("operations", {}).get("skipped")
        )
    if key == "evidence":
        if stage in evidence_store.HIGH_RISK_STAGES:
            return _has_validation_evidence(project, stage) and _has_security_evidence(
                project, stage
            )
        if _has_validation_evidence(project, stage):
            return True
        if stage not in ("build", "verification"):
            return any(e.get("kind") == "artifact-audit" for e in state.get("evidence", []))
        return False
    if key == "incidents":
        return incidents.audit(project, stage).get("ok", False)
    if key == "human":
        return wizard.audit(project, stage).get("ok", False)
    if key == "gate":
        return evidence_store.verify_gate(project, stage)["ok"]
    if key == "advance":
        return project.get("current_stage") != stage
    return False


def _sync_in_place(project: dict[str, Any], *, persist: bool) -> tuple[dict[str, Any], bool]:
    auto = ensure(project)
    changed = False
    stage = stage_def(project["current_stage"])
    stage_steps = [s for s in auto["steps"] if s["stage"] == stage.id]
    for step in stage_steps:
        if step["status"] in DONE:
            continue
        if _condition_done(project, step):
            step["status"] = "complete"
            step["completed_at"] = step.get("completed_at") or now()
            changed = True
    existing = {s["key"] for s in stage_steps}
    candidates = _candidates(project, stage)
    for candidate in candidates:
        if candidate["key"] not in existing:
            if persist:
                _ensure_workspace(candidate)
            auto["steps"].append(candidate)
            changed = True
    stage_steps = [s for s in auto["steps"] if s["stage"] == stage.id]
    order = [s["key"] for s in candidates]
    stage_steps.sort(key=lambda s: order.index(s["key"]) if s["key"] in order else 999)
    current = next((s for s in stage_steps if s["status"] not in DONE), None)
    if current and persist:
        _ensure_workspace(current)
    if current and current["status"] == "pending":
        current["status"] = "awaiting_approval"
        changed = True
    auto["current_step"] = current["id"] if current else None
    auto["stage"] = stage.id
    auto["updated_at"] = now()
    return auto, changed


def sync(project: dict[str, Any], *, persist: bool = True) -> dict[str, Any]:
    if not persist:
        shadow = copy.deepcopy(project)
        auto, _changed = _sync_in_place(shadow, persist=False)
        return auto
    auto, changed = _sync_in_place(project, persist=True)
    if changed:
        save_project(project)
    return auto


def current(project: dict[str, Any]) -> dict[str, Any] | None:
    auto = sync(project, persist=False)
    return next((s for s in auto["steps"] if s["id"] == auto.get("current_step")), None)


def _commands(step: dict[str, Any], project: dict[str, Any]) -> list[str]:
    base = f'forge --json run "{project["id"]}"'
    if step["kind"] == "questions":
        return [
            f'forge --json next "{project["id"]}" --stage {step["stage"]}',
            f'forge --json answer "{project["id"]}" --stage {step["stage"]} --question <id> --value <value>',
            f"{base} --action approve --step {step['id']}",
        ]
    return [f"{base} --action approve --step {step['id']}"]


def _prepare_retry(project: dict[str, Any], auto: dict[str, Any], step: dict[str, Any]) -> None:
    if step.get("status") not in ("failed", "rejected") or project.get("status") == "paused":
        return
    previous_status = step["status"]
    previous_error = step.get("error")
    step["status"] = "awaiting_approval"
    step["error"] = None
    auto["history"].append(
        {
            "step": step["id"],
            "kind": step["kind"],
            "status": "awaiting_approval",
            "previous_status": previous_status,
            "previous_error": previous_error,
            "at": now(),
        }
    )
    append_event(
        Path(project["root"]),
        project,
        "autonomy.step.retry_prepared",
        {
            "step": step["id"],
            "kind": step["kind"],
            "stage": step["stage"],
            "previous_status": previous_status,
            "attempts": step.get("attempts", 0),
        },
    )
    save_project(project)
    checkpoint(project)


def present(project: dict[str, Any]) -> dict[str, Any]:
    auto = sync(project)
    step = next((s for s in auto["steps"] if s["id"] == auto.get("current_step")), None)
    if not step:
        return {
            "ok": True,
            "project": project["id"],
            "stage": project["current_stage"],
            "step": None,
            "message": "Every step for this stage is complete.",
            "steps": _public_steps(auto),
        }
    _prepare_retry(project, auto, step)
    payload: dict[str, Any] = {
        "ok": True,
        "project": project["id"],
        "stage": project["current_stage"],
        "step": step,
        "commands": _commands(step, project),
        "card": card.build(project, step, auto["steps"], auto["settings"]),
        "steps": _public_steps(auto),
        "settings": auto["settings"],
        "message": f"Step ready for approval: {step['title']}",
    }
    if step["kind"] == "questions":
        payload["question_batches"] = [
            batch for batch in batches(project, step["stage"]) if batch["question_count"] > 0
        ]
    return payload


def _public_steps(auto: dict[str, Any]) -> list[dict[str, Any]]:
    keys = ("id", "stage", "key", "kind", "title", "status", "attempts", "error", "approved_by")
    return [{k: step.get(k) for k in keys} for step in auto["steps"]]


def _context_text(
    project: dict[str, Any], step: dict[str, Any], stage: Stage, limit: int = 12
) -> str:
    try:
        brief = context.brief(project, stage=stage.id, step_id=step.get("id"), limit=limit)
        return context.render_brief(brief, max_chars=14000)
    except ForgeError:
        return "### Context plane\n\n_Context index unavailable for this project._"


def _artifact_prompt(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> str:
    root = agent.sandbox_root(project, step["id"])
    workspace = agent.workspace(project, step["id"])
    specs = specs_for(stage.id, project["profile"])
    lines = [
        f"# Forge artifact step: {stage.name}",
        "",
        f"Project: {project['name']} ({project['id']})",
        f"Project root: {root}",
        f"Stage: {stage.id}",
        f"Stage purpose: {stage.purpose}",
        f"Workspace: {workspace}",
        "",
        "## Authority",
        "",
        "You are the senior engineer authoring the required stage artifacts for a real product.",
        "Use the project brief, recorded research, answers, spec, architecture and evidence.",
        "Do not invent sources. Do not copy generic filler. Do not weaken a gate.",
        "",
        "## Required outputs",
        "",
    ]
    for spec in specs:
        ext = {
            "markdown": "md",
            "json": "json",
            "csv": "csv",
            "openapi": "json",
            "asyncapi": "json",
            "junit": "xml",
            "sarif": "json",
            "cyclonedx": "json",
        }[spec["kind"]]
        lines += [
            f"- `{spec['key']}.{ext}` — {spec['title']} ({spec['kind']})",
        ]
        if spec.get("sections"):
            lines.append(f"  - Required Markdown sections: {', '.join(spec['sections'])}")
    lines += [
        "",
        "Write every file into the workspace `artifacts/` directory using exactly `<key>.<ext>`.",
        "Markdown artifacts must start with `# <title>` and include every required `## Section`.",
        "JSON artifacts must be valid JSON objects. CSV artifacts need a header and at least one row.",
        "OpenAPI must contain a valid `openapi` field. CycloneDX must contain `bomFormat: CycloneDX`.",
        "Do not write `.forge/project.json`, `.forge/events.jsonl` or the artifact registry.",
        "",
        "## Project brief",
        "",
        json.dumps(project.get("brief", {}), indent=2)[:12000],
        "",
        "## Research",
        "",
        json.dumps(ensure_stage_state(project, stage.id).get("research", {}), indent=2)[:16000],
        "",
        "## Answers",
        "",
        json.dumps(ensure_stage_state(project, stage.id).get("answers", {}), indent=2)[:12000],
        "",
        _context_text(project, step, stage),
        "",
    ]
    return "\n".join(lines)


def _research_prompt(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> str:
    workspace = agent.workspace(project, step["id"])
    return "\n".join(
        [
            f"# Forge research step: {stage.name}",
            "",
            f"Project: {project['name']} ({project['id']})",
            f"Stage: {stage.id}",
            f"Objective: {stage.purpose}",
            f"Sandbox: {agent.sandbox_root(project, step['id'])}",
            f"Workspace: {workspace}",
            "",
            "## Rules",
            "",
            "1. Use ONLY the Parallel research tools: `parallel_web_search` and `parallel_web_fetch`. "
            "Use `parallel_web_research` only if essential gaps remain and it is permitted.",
            "2. NEVER use Playwright, browser automation, screenshots, UI clicks, shell/bash commands, "
            "code edits or webmcp tools for this step. Kilo's browser tools are denied.",
            "3. Do not answer external facts from memory or guess URLs. If Parallel tools are unavailable "
            "or fail, stop and report that clearly instead of substituting another tool.",
            "4. Run at most 3 distinct `parallel_web_search` calls and 4-5 `parallel_web_fetch` calls. "
            "Do not repeat searches or loop. Finish quickly and write the output file.",
            "5. Record source URL, title, publish date when available, excerpt, retrieved time and confidence. "
            "Cross-check critical claims against a second source and state contradictions or gaps honestly.",
            "6. Every item in `claims` should include at least one URL from `sources`. If a claim cannot "
            "be sourced, keep it with an empty `sources` array and low confidence; Forge records it with "
            "an unsupported warning for user review instead of failing the step. Put gaps in `synthesis`.",
            "",
            _context_text(project, step, stage, limit=8),
            "",
            "## Required output",
            "",
            f"Write valid JSON to `{workspace / 'research.json'}` with this exact shape:",
            json.dumps(
                {
                    "status": "complete",
                    "synthesis": "evidence synthesis",
                    "sources": [
                        {
                            "url": "https://...",
                            "title": "source title",
                            "publish_date": "YYYY-MM-DD or null",
                            "excerpt": "relevant excerpt",
                            "confidence": "high|medium|low",
                        }
                    ],
                    "claims": [
                        {
                            "claim": "claim text",
                            "sources": ["https://..."],
                            "confidence": "high|medium|low",
                        }
                    ],
                    "contradictions": [],
                    "budget_units": 0,
                },
                indent=2,
            ),
            "",
            "Unsupported claims are allowed and will be flagged for user review. "
            "Do not write `.forge/project.json` or mutate state directly.",
        ]
    )


def _implementation_prompt(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> str:
    workspace = agent.workspace(project, step["id"])
    delivery = project.get("delivery")
    tasks = (delivery or {}).get("tasks", [])
    return "\n".join(
        [
            "# Forge implementation step",
            "",
            f"Project: {project['name']} ({project['id']})",
            f"Root: {project['root']}",
            f"Workspace: {workspace}",
            "",
            "Implement the product in the project root. This is not a plan-only exercise.",
            "Create the actual application code, configuration and automated tests.",
            "Follow the specification, architecture, security and data artifacts in `.forge/artifacts`.",
            "Use the detected stack unless a recorded decision says otherwise.",
            "Keep secrets out of the repository. Use environment variable examples, never real values.",
            "",
            "## Delivery tasks",
            "",
            json.dumps(tasks, indent=2)[:16000],
            "",
            "## Requirements",
            "",
            json.dumps(project.get("spec", {}), indent=2)[:16000],
            "",
            _context_text(project, step, stage),
            "",
            "## Definition of done",
            "",
            "- The app starts and exposes the primary end-to-end path.",
            "- Automated tests cover the primary path, failure handling and security boundary.",
            "- Lint, type checks and tests pass with the generated commands.",
            "- No placeholder implementation remains.",
            "",
            f"Write `{workspace / 'implementation.json'}` with:",
            '{"tasks": ["<task-id>"], "files": ["<path>"], "commands": ["<validation command>"], "notes": "..."}',
            "",
            "Do not write `.forge/project.json` or mutate state directly.",
        ]
    )


def _repair_prompt(project: dict[str, Any], step: dict[str, Any], stage: Stage, error: str) -> str:
    workspace = agent.workspace(project, step["id"])
    return "\n".join(
        [
            f"# Forge repair step: {stage.name}/{step['title']}",
            "",
            f"Project root: {agent.sandbox_root(project, step['id'])}",
            f"Workspace: {workspace}",
            "",
            "The previous attempt failed. Diagnose the root cause and repair the real work.",
            "Do not hide the failure, weaken tests or remove required behavior.",
            "",
            "## Failure",
            "",
            error[:12000],
            "",
            "## Required result",
            "",
            f"{_artifact_prompt(project, step, stage) if step['kind'] == 'artifacts' else _implementation_prompt(project, step, stage) if step['kind'] == 'implementation' else _research_prompt(project, step, stage)}",
        ]
    )


def _run_agent(
    project: dict[str, Any],
    step: dict[str, Any],
    stage: Stage,
    prompt: str,
    cwd: Path | None = None,
    *,
    resume: bool = False,
) -> dict[str, Any]:
    result = agent.run_prompt(
        project,
        step["id"],
        prompt,
        step["title"],
        cwd=cwd,
        kind=step["kind"],
        run_id=step.get("run_id"),
        trace_step_id=step["id"],
        resume=resume,
    )
    step["result"] = {
        k: v for k, v in result.items() if k not in ("stdout_excerpt", "stderr_excerpt")
    }
    if result.get("status") == "manual":
        step["status"] = "awaiting_execution"
        step["error"] = None
        return result
    if not result.get("ok"):
        raise ForgeError(
            f"agent step failed: {result.get('stderr_excerpt') or result.get('status')}",
            "agent_failed",
        )
    return result


def _artifact_from_workspace(
    project: dict[str, Any], step: dict[str, Any], stage: Stage, key: str
) -> Path:
    path_root = Path(project["root"]) / ".forge" / "autonomy" / step["id"] / "artifacts"
    candidates = (
        [
            path
            for path in path_root.iterdir()
            if path.is_file() and (path.stem == key or path.name.startswith(key + "."))
        ]
        if path_root.exists()
        else []
    )
    if not candidates:
        raise ForgeError(
            f"agent did not write artifact `{key}` in {path_root}",
            "artifact_output",
        )
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _register_artifacts(
    project: dict[str, Any], step: dict[str, Any], stage: Stage
) -> list[dict[str, Any]]:
    entries = []
    for spec in specs_for(stage.id, project["profile"]):
        path = _artifact_from_workspace(project, step, stage, spec["key"])
        entry = add_artifact(project, stage.id, spec["key"], path)
        entry = approve_artifact(project, entry["id"], step.get("approved_by") or "forge")
        entries.append(entry)
    audit = artifact_audit(project, stage.id)
    if not audit["stages"][0]["ok"]:
        raise ForgeError("artifact audit did not pass after authoring", "artifact_audit")
    return entries


def _validate_artifacts(project: dict[str, Any], stage: Stage) -> dict[str, Any]:
    report = {
        "command": f"forge artifact audit --stage {stage.id}",
        "exit_code": 0,
        "stdout": json.dumps(artifact_audit(project, stage.id), indent=2),
        "stderr": "",
        "kind": "artifact-audit",
    }
    return record_evidence(project, stage.id, report)


def _mark_tasks_complete(project: dict[str, Any], evidence: dict[str, Any]) -> list[str]:
    data = project.get("delivery") or plan_delivery(project)
    completed = []
    for task in data.get("tasks", []):
        if task.get("status") == "complete":
            completed.append(task["id"])
            continue
        task["status"] = "complete"
        task.setdefault("evidence", []).append(evidence)
        completed.append(task["id"])
    return completed


def _gate_pass(project: dict[str, Any], stage: Stage, reviewer: str = "user") -> dict[str, Any]:
    readiness = gate_ready(project, stage.id)
    if not readiness.get("ok"):
        raise ForgeError(
            f"gate {stage.gate} is blocked: {readiness.get('blockers') or 'missing artifacts'}",
            "gate_artifacts",
        )
    return gate_action(
        project,
        stage.id,
        "pass",
        "approved through Forge autonomous runbook",
        reviewer=reviewer,
    )


def _run_validations(project: dict[str, Any], stage: Stage) -> dict[str, Any]:
    report = toolchain.validate(project, stage.id)
    entries = toolchain.record_validation(project, stage.id, report)
    security_report, security_entries = _security_evidence(project, stage)
    if not report["ok"]:
        raise ForgeError(
            f"validation failed: {', '.join(report.get('failed', [])) or 'no runnable commands'}",
            "validation",
        )
    if not security_report["ok"]:
        raise ForgeError(
            "security gate failed: "
            + ", ".join(
                control["id"]
                for control in security_report.get("controls", [])
                if control.get("blocking")
            ),
            "security",
        )
    return {
        "report": report,
        "evidence": entries,
        "security": security_report,
        "security_evidence": security_entries,
    }


def _execute_research(
    project: dict[str, Any], step: dict[str, Any], stage: Stage, *, resume: bool = False
) -> dict[str, Any]:
    from .research import record_research

    output = Path(project["root"]) / ".forge" / "autonomy" / step["id"] / "research.json"
    cfg = cache.active_config(project)
    cache_key = cache.research_key(project, stage) if cfg is not None else ""
    if not output.exists() and cfg is not None:
        hit = cache.get_entry(project, "research", cache_key)
        if hit is not None:
            raw = hit["files"].get("data")
            payload: Any = None
            if raw is not None:
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    payload = None
            if isinstance(payload, dict):
                try:
                    data = record_research(project, stage.id, {**payload, "budget_units": 0})
                except ForgeError:
                    cache.delete_entry(project, cache_key)
                else:
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_text(
                        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
                    info = {
                        "hit": True,
                        "key": cache_key,
                        "namespace": "research",
                        "source": hit["source"],
                        "stored_at": hit["entry"].get("created_at"),
                        "budget_units_charged": 0,
                    }
                    return {
                        "ok": True,
                        "research": data,
                        "agent": {"status": "cache", "ok": True},
                        "cache": info,
                    }
            else:
                cache.delete_entry(project, cache_key)
    if output.exists():
        result = {"status": "existing", "ok": True, "prompt": str(output)}
    else:
        prompt = _research_prompt(project, step, stage)
        result = (
            _run_agent(project, step, stage, prompt, resume=True)
            if resume
            else _run_agent(project, step, stage, prompt)
        )
    if result.get("status") == "manual":
        return result
    payload = agent.read_output(project, step["id"], "research.json")
    data = record_research(project, stage.id, payload)
    cache_info: dict[str, Any] | None = None
    if cfg is not None:
        raw_payload = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        try:
            stored = cache.put_entry(
                project,
                "research",
                cache_key,
                {"data": raw_payload},
                {
                    "kind": "research",
                    "stage": stage.id,
                    "budget_units": int(payload.get("budget_units", 0) or 0),
                },
                ttl_seconds=int(cfg["ttl_seconds"]),
            )
            cache_info = {
                "hit": False,
                "stored": True,
                "key": cache_key,
                "namespace": "research",
                "source": "store",
                "remote": stored.get("remote"),
            }
        except ForgeError as exc:
            cache_info = {
                "hit": False,
                "stored": False,
                "key": cache_key,
                "namespace": "research",
                "reason": str(exc),
            }
    response: dict[str, Any] = {"ok": True, "research": data, "agent": result}
    if cache_info is not None:
        response["cache"] = cache_info
    return response


def _execute_implementation(
    project: dict[str, Any], step: dict[str, Any], stage: Stage, *, resume: bool = False
) -> dict[str, Any]:
    result = (
        task_engine.execute(project, step, stage.id, resume=True)
        if resume
        else task_engine.execute(project, step, stage.id)
    )
    if result.get("status") == "manual":
        return result
    if not result.get("ok"):
        raise ForgeError("task graph did not complete", "task_graph")
    return result


def _execute_artifacts(
    project: dict[str, Any], step: dict[str, Any], stage: Stage, *, resume: bool = False
) -> dict[str, Any]:
    expected = []
    for spec in specs_for(stage.id, project["profile"]):
        try:
            expected.append(_artifact_from_workspace(project, step, stage, spec["key"]))
        except ForgeError:
            expected = []
            break
    if expected:
        result = {"status": "existing", "ok": True}
    else:
        prompt = _artifact_prompt(project, step, stage)
        result = (
            _run_agent(project, step, stage, prompt, resume=True)
            if resume
            else _run_agent(project, step, stage, prompt)
        )
    if result.get("status") == "manual":
        return result
    entries = _register_artifacts(project, step, stage)
    evidence = _validate_artifacts(project, stage)
    return {"ok": True, "artifacts": entries, "evidence": evidence, "agent": result}


def _execute_verification(
    project: dict[str, Any], step: dict[str, Any], stage: Stage, *, resume: bool = False
) -> dict[str, Any]:
    state = ensure_stage_state(project, stage.id)
    tasks = (project.get("delivery") or {}).get("tasks", [])
    if not tasks or not all(task.get("status") == "complete" for task in tasks):
        raise ForgeError(
            "independent verification requires all delivery tasks to be complete",
            "verification_tasks",
        )
    result_path = Path(step["workspace"]) / "verification.json"
    if not result_path.exists():
        prepared = verification.prepare(project, step, stage.id)
        step["review_root"] = str(prepared["root"])
        step["review_hash"] = prepared["before"]
        agent_result = (
            _run_agent(project, step, stage, prepared["prompt"], cwd=prepared["root"], resume=True)
            if resume
            else _run_agent(project, step, stage, prepared["prompt"], cwd=prepared["root"])
        )
        if agent_result.get("status") == "manual":
            return agent_result
        after = verification.hash_tree(prepared["root"])
        if after != prepared["before"]:
            raise ForgeError(
                "verifier modified the read-only review copy; verification rejected",
                "verification_readonly",
            )
    elif step.get("review_root") and Path(step["review_root"]).exists():
        after = verification.hash_tree(Path(step["review_root"]))
        if step.get("review_hash") and after != step["review_hash"]:
            raise ForgeError(
                "verifier modified the read-only review copy; verification rejected",
                "verification_readonly",
            )
    result = verification.read_result(project, step)
    security_report, security_entries = _security_evidence(project, stage)
    try:
        browser_report = browser.generate(project, stage.id)
    except ForgeError as exc:
        browser_report = {
            "status": "failed",
            "ok": False,
            "errors": [str(exc)],
            "artifacts": {},
        }
    browser_entries: list[dict[str, Any]] = []
    if browser_report.get("status") != "skipped":
        browser_entries.append(browser.record(project, stage.id, browser_report))
    try:
        accessibility_report, accessibility_entries = _accessibility_evidence(
            project, stage, browser_report
        )
    except ForgeError as exc:
        accessibility_report = {
            "status": "error",
            "ok": False,
            "blocking": 0,
            "counts": {},
            "fail_on": [],
            "errors": [str(exc)],
        }
        accessibility_entries = []
    architecture_report = context.check(project)
    architecture_entries: list[dict[str, Any]] = []
    if architecture_report.get("status") != "skipped":
        architecture_entries.append(context.record(project, stage.id, architecture_report))
    mutation_report, mutation_entries = _mutation_evidence(project, stage)
    contract_report, contract_entries = _contract_evidence(project, stage)
    try:
        performance_report, performance_entries = _performance_evidence(project, stage)
    except ForgeError as exc:
        performance_report = {
            "status": "error",
            "ok": False,
            "metrics": {},
            "thresholds": {},
            "errors": [str(exc)],
        }
        performance_entries = []
    brownfield_report = brownfield.audit(project, stage.id)
    from . import trajectory as trajectory_engine

    trajectory_report = trajectory_engine.evaluate(project, stage=stage.id)
    checked = verification.validate_result(
        result,
        security_report,
        browser_report,
        architecture_report,
        mutation_report,
        contract_report,
        accessibility_report,
        performance_report,
        brownfield_report,
        trajectory_report,
    )
    state["verification"] = {
        "verdict": checked["verdict"],
        "critical": checked["critical"],
        "findings": checked["findings"],
        "security": checked["security"],
        "architecture": checked["architecture"],
        "mutation": checked["mutation"],
        "contract": checked["contract"],
        "accessibility": checked["accessibility"],
        "performance": checked["performance"],
        "brownfield": checked["brownfield"],
        "browser": browser_report,
        "reviewer": result.get("reviewer", "independent-verifier"),
        "reviewed_at": result.get("reviewed_at", now()),
        "reviewed_commit": result.get("reviewed_commit"),
        "review_packet": str(Path(step["workspace"]) / "review-packet.json"),
        "review_root_hash": step.get("review_hash"),
        "trajectory": trajectory_engine.summary(trajectory_report),
        "trajectory_digest": trajectory_report.get("trajectory_digest"),
        "ok": checked["ok"],
        "errors": checked["errors"],
    }
    if not checked["ok"]:
        raise ForgeError(
            "independent verification failed: " + "; ".join(checked["errors"]),
            "verification_failed",
        )
    evidence_entry = record_evidence(
        project,
        stage.id,
        {
            "command": "forge verify --independent",
            "cwd": project["root"],
            "exit_code": 0,
            "stdout": json.dumps(result, indent=2)[:8000],
            "stderr": "",
            "kind": "verification",
            "trajectory": trajectory_engine.summary(trajectory_report),
        },
    )
    return {
        "ok": True,
        "verification": result,
        "trajectory": trajectory_report,
        "security": security_report,
        "architecture": architecture_report,
        "mutation": mutation_report,
        "contract": contract_report,
        "accessibility": accessibility_report,
        "performance": performance_report,
        "browser": browser_report,
        "evidence": [
            evidence_entry,
            *security_entries,
            *browser_entries,
            *architecture_entries,
            *mutation_entries,
            *contract_entries,
            *accessibility_entries,
            *performance_entries,
        ],
    }


def _execute_questions(
    project: dict[str, Any], step: dict[str, Any], stage: Stage
) -> dict[str, Any]:
    pending = _unanswered(project, stage.id)
    if pending:
        return {
            "ok": False,
            "status": "awaiting_answers",
            "pending": [q["id"] for q in pending],
            "batches": batches(project, stage.id),
            "message": "Answer the pending questions, then approve this step again.",
        }
    return {"ok": True, "answered": len(ensure_stage_state(project, stage.id).get("answers", {}))}


def _execute_repository(
    project: dict[str, Any], step: dict[str, Any], stage: Stage
) -> dict[str, Any]:
    result = github.prepare_repository(project, private=True)
    if not result.get("ok"):
        error = (
            (result.get("pushed") or {}).get("stderr")
            or ((result.get("ruleset") or {}).get("result") or {}).get("stderr")
            or "repository setup or protection failed"
        )
        raise ForgeError(str(error)[:2000], "github_push")
    return result


def _execute_ci(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> dict[str, Any]:
    baseline = stacks.ensure_baseline(project)
    if not project.get("repository", {}).get("url"):
        created = github.prepare_repository(project, private=True)
        if not created.get("ok"):
            raise ForgeError("GitHub repository setup failed before CI", "github_push")
    sync = github.sync(project, "ci: forge stack-aware verification baseline", wait=True)
    project["repository"]["ci"] = {
        "ok": bool(sync.get("ok")),
        "baseline": baseline,
        "pull_request": sync.get("pull_request"),
        "at": now(),
    }
    if not sync.get("ok"):
        raise ForgeError("CI pull request is not approved and green", "github_pr_gate")
    return {"ok": True, "baseline": baseline, "pull_request": sync}


def _execute_supply_chain(
    project: dict[str, Any], step: dict[str, Any], stage: Stage
) -> dict[str, Any]:
    from . import supply_chain

    report = supply_chain.generate(project, stage.id)
    entry = supply_chain.record(project, stage.id, report)
    if not report.get("ok"):
        raise ForgeError(
            "supply-chain evidence failed: " + "; ".join(report.get("blockers", [])),
            "supply_chain",
        )
    return {
        "ok": True,
        "stack": report.get("stack"),
        "commit": report.get("commit"),
        "artifacts": report.get("artifacts"),
        "tests": report.get("tests"),
        "evidence": entry,
    }


def _execute_publish(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> dict[str, Any]:
    from . import supply_chain

    state = ensure_stage_state(project, stage.id)
    if state.get("gate_status") not in ("pass", "conditional", "waived"):
        raise ForgeError(
            "release gate has not passed; publication is blocked until the gate is approved",
            "release_gate",
        )
    binding = evidence_store.verify_gate(project, stage.id)
    if not binding.get("ok"):
        raise ForgeError(
            "release gate evidence is not current; publication is blocked: "
            + "; ".join(binding.get("errors", [])),
            "release_gate",
        )
    supply = supply_chain.require(project, stage.id)
    version = str(project.get("release", {}).get("version") or "0.1.0")
    notes_path = (
        Path(project["root"])
        / ".forge"
        / "artifacts"
        / "release"
        / "release-notes"
        / "v1"
        / "artifact.md"
    )
    notes = (
        notes_path.read_text(encoding="utf-8")
        if notes_path.exists()
        else f"# {project['name']} {version}"
    )
    result = github.publish(project, version, notes, assets=supply.get("assets") or [])
    project["release"] = {
        **(project.get("release") or {}),
        "version": version,
        "published": bool(result.get("ok")),
        "published_at": now() if result.get("ok") else None,
        "tag": result.get("tag"),
        "url": result.get("url"),
    }
    if not result.get("ok"):
        raise ForgeError("GitHub release failed", "github_release")
    return result


def _deploy_settings(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    data: dict[str, Any] = {}
    for relative in (".forge/deploy.json", "deploy.json"):
        path = root / relative
        if path.exists():
            loaded = read_json(path, {})
            if not isinstance(loaded, dict):
                raise ForgeError(f"{relative} must contain a JSON object", "deploy_config")
            data = loaded
            break
    operations = project.get("operations") or {}
    config: dict[str, Any] = {
        "rehearsal": data.get("rehearsal", operations.get("rehearsal", True)) is not False,
        "port": data.get("port", operations.get("port", 8000)),
        "health_path": data.get("health_path") or operations.get("health_path") or "/",
        "startup_timeout": data.get("startup_timeout", operations.get("startup_timeout", 45)),
        "smoke_paths": data.get("smoke_paths") or ["/"],
        "migrate_command": data.get("migrate_command") or operations.get("migrate_command"),
    }
    try:
        config["port"] = int(config["port"])
        config["startup_timeout"] = int(config["startup_timeout"])
    except (TypeError, ValueError) as exc:
        raise ForgeError(
            "deploy port and startup_timeout must be integers", "deploy_config"
        ) from exc
    if not 1 <= config["port"] <= 65535:
        raise ForgeError("deploy port must be between 1 and 65535", "deploy_config")
    if config["startup_timeout"] <= 0:
        raise ForgeError("deploy startup_timeout must be positive", "deploy_config")
    if not isinstance(config["smoke_paths"], list):
        config["smoke_paths"] = [config["smoke_paths"]]
    config["smoke_paths"] = [str(value) for value in config["smoke_paths"]]
    config["health_path"] = str(config["health_path"])
    command = config.get("migrate_command")
    if command is not None:
        if isinstance(command, str):
            config["migrate_command"] = shlex.split(command, posix=(os.name != "nt"))
        elif isinstance(command, list) and all(isinstance(value, str) for value in command):
            config["migrate_command"] = command
        else:
            raise ForgeError("migrate_command must be a string or list", "deploy_config")
    return config


def _image_exists(project: dict[str, Any], image: str, root: Path) -> bool:
    result = toolchain.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image],
        root,
        timeout=60,
        project=project,
    )
    return bool(result["ok"] and result["stdout"].strip())


def _image_id(project: dict[str, Any], image: str, root: Path) -> str | None:
    result = toolchain.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image],
        root,
        timeout=60,
        project=project,
    )
    return result["stdout"].strip() if result["ok"] else None


def _probe(url: str, timeout: int = 5) -> dict[str, Any]:
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return {"code": response.status, "url": url}
    except urllib.error.HTTPError as exc:
        return {"code": exc.code, "url": url}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"code": None, "url": url, "error": str(exc)}


def _wait_for_health(url: str, timeout: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {"code": None, "url": url}
    while time.monotonic() < deadline:
        last = _probe(url)
        if last.get("code") is not None and 200 <= int(last["code"]) < 300:
            return {"ok": True, **last}
        time.sleep(1)
    return {"ok": False, **last}


def _container_url(project: dict[str, Any], name: str, port: int, root: Path) -> str | None:
    result = toolchain.run(
        ["docker", "port", name, f"{port}/tcp"], root, timeout=60, project=project
    )
    if not result["ok"]:
        return None
    line = next((row.strip() for row in result["stdout"].splitlines() if row.strip()), "")
    if ":" not in line:
        return None
    _host, _, host_port = line.rpartition(":")
    if not host_port.isdigit():
        return None
    return f"http://127.0.0.1:{host_port}"


def _start_container(project: dict[str, Any], image: str, label: str, port: int, root: Path) -> str:
    name = f"forge-{project['slug']}-{label}-{new_id('dep')[-8:].lower()}"
    result = toolchain.run(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "-p",
            f"127.0.0.1::{port}",
            image,
        ],
        root,
        timeout=300,
        project=project,
    )
    if not result["ok"]:
        raise ForgeError(
            f"container start failed for {image}: {result['stderr'][:1000]}", "docker_run"
        )
    return name


def _stop_container(project: dict[str, Any], name: str, root: Path) -> None:
    toolchain.run(["docker", "stop", name], root, timeout=120, project=project)
    toolchain.run(["docker", "rm", name], root, timeout=60, project=project)


def _smoke(project: dict[str, Any], base: str, paths: list[str]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        url = urljoin(base.rstrip("/") + "/", path.lstrip("/"))
        probe = _probe(url)
        ok = probe.get("code") is not None and 200 <= int(probe["code"]) < 300
        rows.append({"ok": ok, **probe})
        if not ok:
            return {"ok": False, "checks": rows}
    return {"ok": True, "checks": rows}


def _rehearse_container(
    project: dict[str, Any], image: str, label: str, config: dict[str, Any], root: Path
) -> dict[str, Any]:
    name = _start_container(project, image, label, config["port"], root)
    try:
        base = _container_url(project, name, config["port"], root)
        if not base:
            raise ForgeError(f"container {name} did not expose port {config['port']}", "docker_run")
        health = _wait_for_health(
            urljoin(base.rstrip("/") + "/", config["health_path"].lstrip("/")),
            config["startup_timeout"],
        )
        if not health.get("ok"):
            raise ForgeError(f"health check failed for {image}: {health}", "deploy_health")
        smoke = _smoke(project, base, config["smoke_paths"])
        if not smoke.get("ok"):
            raise ForgeError(f"smoke test failed for {image}: {smoke}", "deploy_smoke")
        return {"image": image, "url": base, "health": health, "smoke": smoke}
    finally:
        _stop_container(project, name, root)


def _run_migration(
    project: dict[str, Any], image: str, config: dict[str, Any], root: Path
) -> dict[str, Any]:
    command = config.get("migrate_command")
    if not command:
        return {"status": "not_configured", "ok": None}
    result = toolchain.run(
        ["docker", "run", "--rm", image, *command],
        root,
        timeout=900,
        project=project,
    )
    entry = {
        "status": "passed" if result["ok"] else "failed",
        "ok": bool(result["ok"]),
        "command": result["command"],
        "exit_code": result["exit_code"],
    }
    if not result["ok"]:
        raise ForgeError(
            f"migration failed: {result['stderr'][:1000] or result['stdout'][:1000]}",
            "deploy_migration",
        )
    return entry


def _previous_deployment(project: dict[str, Any], version: str) -> dict[str, Any] | None:
    for row in reversed(project.get("deployments") or []):
        if not isinstance(row, dict):
            continue
        if row.get("status") != "deployed":
            continue
        if row.get("version") == version or not row.get("image"):
            continue
        return row
    return None


def _execute_deploy(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> dict[str, Any]:
    if not toolchain.docker_available():
        project["operations"] = {
            **(project.get("operations") or {}),
            "deploy_target": "local_docker",
            "deployed": False,
            "skipped": True,
            "reason": "Docker is not installed; build and run evidence must be produced on a Docker host.",
            "at": now(),
        }
        project.setdefault("warnings", []).append(
            "Local Docker deployment skipped because Docker is not installed."
        )
        return {"ok": True, "skipped": True, "reason": project["operations"]["reason"]}
    root = Path(project["root"])
    config = _deploy_settings(project)
    dockerfile = root / "Dockerfile"
    if not dockerfile.exists():
        stacks.ensure_baseline(project)
    version = str(project.get("release", {}).get("version") or "0.1.0")
    tag = f"{project['slug']}:{version}"
    build = toolchain.run(["docker", "build", "-t", tag, "."], root, timeout=1800, project=project)
    if not build["ok"]:
        raise ForgeError(f"docker build failed: {build['stderr'][:1000]}", "docker_build")
    image_id = _image_id(project, tag, root)
    state_migration = migration_plan(project)
    migration = {"status": "not_configured", "ok": None}
    candidate: dict[str, Any] | None = None
    rollback: dict[str, Any] = {
        "status": "disabled",
        "reason": "deployment rehearsal is disabled",
    }
    if config["rehearsal"]:
        migration = _run_migration(project, tag, config, root)
        candidate = _rehearse_container(project, tag, "candidate", config, root)
        previous = _previous_deployment(project, version)
        previous_release = github.previous_release(project, version)
        if not previous:
            if previous_release:
                raise ForgeError(
                    "rollback rehearsal requires a local image for the previous release",
                    "rollback_rehearsal",
                )
            rollback = {
                "status": "skipped",
                "reason": "first deployment; no previous local image is recorded",
                "previous_release": previous_release,
            }
        else:
            image = str(previous["image"])
            if not _image_exists(project, image, root):
                raise ForgeError(
                    f"rollback rehearsal cannot find previous image {image}",
                    "rollback_rehearsal",
                )
            rehearsed = _rehearse_container(project, image, "rollback", config, root)
            rollback = {
                "status": "passed",
                "ok": True,
                "deployment": previous.get("id"),
                "image": image,
                "previous_release": previous_release,
                "health": rehearsed.get("health"),
                "smoke": rehearsed.get("smoke"),
            }
    deployment = {
        "id": new_id("dep"),
        "environment": "local_docker",
        "version": version,
        "image": tag,
        "image_id": image_id,
        "status": "deployed" if candidate else "built",
        "migration": migration,
        "state_migration": state_migration,
        "health": (candidate or {}).get("health"),
        "smoke": (candidate or {}).get("smoke"),
        "rollback": rollback,
        "at": now(),
    }
    project.setdefault("deployments", []).append(deployment)
    project["operations"] = {
        **(project.get("operations") or {}),
        "deploy_target": "local_docker",
        "deployment_id": deployment["id"],
        "image": tag,
        "image_id": image_id,
        "deployed": True,
        "rehearsed": bool(candidate),
        "rollback": rollback.get("status"),
        "build": {"ok": True, "command": build["command"]},
        "at": now(),
    }
    return {
        "ok": True,
        "image": tag,
        "image_id": image_id,
        "deployment": deployment,
        "build": build,
    }


def _execute_evidence(
    project: dict[str, Any], step: dict[str, Any], stage: Stage
) -> dict[str, Any]:
    if stage.id not in evidence_store.HIGH_RISK_STAGES:
        entry = _validate_artifacts(project, stage)
        return {"ok": True, "evidence": [entry], "note": "Artifact audit recorded for this stage."}
    report = toolchain.validate(project, stage.id)
    entries = toolchain.record_validation(project, stage.id, report)
    if not report["ok"]:
        if not report.get("ran"):
            security_report, security_entries = _security_evidence(project, stage)
            if not security_report["ok"]:
                raise ForgeError(
                    "security gate failed: "
                    + ", ".join(
                        control["id"]
                        for control in security_report.get("controls", [])
                        if control.get("blocking")
                    ),
                    "security",
                )
            mutation_report, mutation_entries = _mutation_evidence(project, stage)
            if not mutation_report.get("ok"):
                raise ForgeError(
                    "mutation gate failed: "
                    + "; ".join(str(row) for row in (mutation_report.get("errors") or [])[:5]),
                    "mutation",
                )
            contract_report, contract_entries = _contract_evidence(project, stage)
            if not contract_report.get("ok"):
                raise ForgeError(
                    "contract gate failed: "
                    + "; ".join(str(row) for row in (contract_report.get("errors") or [])[:5]),
                    "contract",
                )
            performance_report, performance_entries = _performance_evidence(project, stage)
            if not performance_report.get("ok"):
                raise ForgeError(
                    "performance gate failed: "
                    + "; ".join(str(row) for row in (performance_report.get("errors") or [])[:5]),
                    "performance",
                )
            entry = _validate_artifacts(project, stage)
            return {
                "ok": True,
                "evidence": [
                    entry,
                    *security_entries,
                    *mutation_entries,
                    *contract_entries,
                    *performance_entries,
                ],
                "security": security_report,
                "mutation": mutation_report,
                "contract": contract_report,
                "performance": performance_report,
                "note": "No runnable validation commands; artifact audit, security scan, mutation report, contract report and performance smoke test recorded.",
            }
        raise ForgeError(
            f"evidence validation failed: {', '.join(report.get('failed', []))}",
            "validation",
        )
    security_report, security_entries = _security_evidence(project, stage)
    if not security_report["ok"]:
        raise ForgeError(
            "security gate failed: "
            + ", ".join(
                control["id"]
                for control in security_report.get("controls", [])
                if control.get("blocking")
            ),
            "security",
        )
    mutation_report, mutation_entries = _mutation_evidence(project, stage)
    if not mutation_report.get("ok"):
        raise ForgeError(
            "mutation gate failed: "
            + "; ".join(str(row) for row in (mutation_report.get("errors") or [])[:5]),
            "mutation",
        )
    contract_report, contract_entries = _contract_evidence(project, stage)
    if not contract_report.get("ok"):
        raise ForgeError(
            "contract gate failed: "
            + "; ".join(str(row) for row in (contract_report.get("errors") or [])[:5]),
            "contract",
        )
    performance_report, performance_entries = _performance_evidence(project, stage)
    if not performance_report.get("ok"):
        raise ForgeError(
            "performance gate failed: "
            + "; ".join(str(row) for row in (performance_report.get("errors") or [])[:5]),
            "performance",
        )
    return {
        "ok": True,
        "validation": report,
        "security": security_report,
        "mutation": mutation_report,
        "contract": contract_report,
        "performance": performance_report,
        "evidence": [
            *entries,
            *security_entries,
            *mutation_entries,
            *contract_entries,
            *performance_entries,
        ],
    }


def _execute_gate(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> dict[str, Any]:
    if stage.id in evidence_store.HIGH_RISK_STAGES:
        security_report, _entries = _security_evidence(project, stage)
        if not security_report["ok"]:
            raise ForgeError(
                "security gate failed: "
                + ", ".join(
                    control["id"]
                    for control in security_report.get("controls", [])
                    if control.get("blocking")
                ),
                "security",
            )
    return _gate_pass(project, stage, step.get("approved_by") or "user")


def _execute_human(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> dict[str, Any]:
    report = wizard.audit(project, stage.id)
    blockers = report.get("blockers") or []
    message = "Human-only steps must be completed by a person: " + "; ".join(
        str(item.get("message")) for item in blockers
    )
    return {
        "status": "awaiting_human",
        "ok": False,
        "message": message,
        "steps": [
            {
                "id": row.get("id"),
                "title": row.get("title"),
                "status": row.get("status"),
                "stages": row.get("stages"),
            }
            for row in report.get("steps") or []
        ],
        "blockers": blockers,
    }


def _execute_incidents(
    project: dict[str, Any], step: dict[str, Any], stage: Stage
) -> dict[str, Any]:
    report = incidents.audit(project, stage.id)
    if not report.get("ok"):
        raise ForgeError(
            "incident workflow blocked: "
            + "; ".join(str(item.get("message")) for item in report.get("blockers", [])),
            "incidents",
        )
    return {"ok": True, "incidents": report}


def _execute_advance(project: dict[str, Any], step: dict[str, Any], stage: Stage) -> dict[str, Any]:
    state = ensure_stage_state(project, stage.id)
    binding = evidence_store.verify_gate(project, stage.id)
    if not binding.get("ok"):
        raise ForgeError(
            "gate must pass with a current evidence packet before advancing: "
            + "; ".join(binding.get("errors", [])),
            "gate",
        )
    state["status"] = "complete"
    new_stage = advance(project)
    return {"ok": True, "from": stage.id, "to": new_stage}


def _dispatch(
    project: dict[str, Any], step: dict[str, Any], *, resume: bool = False
) -> dict[str, Any]:
    stage = stage_def(step["stage"])
    handlers: dict[str, Callable[..., dict[str, Any]]] = {
        "research": _execute_research,
        "questions": _execute_questions,
        "implementation": _execute_implementation,
        "artifacts": _execute_artifacts,
        "verification": _execute_verification,
        "repository": _execute_repository,
        "ci": _execute_ci,
        "supply-chain": _execute_supply_chain,
        "publish": _execute_publish,
        "deploy": _execute_deploy,
        "human": _execute_human,
        "incidents": _execute_incidents,
        "evidence": _execute_evidence,
        "gate": _execute_gate,
        "advance": _execute_advance,
    }
    resumable = {"research", "implementation", "artifacts", "verification"}

    def action() -> dict[str, Any]:
        handler = handlers[step["kind"]]
        if step["kind"] in resumable and resume:
            result = handler(project, step, stage, resume=True)
        else:
            result = handler(project, step, stage)
        save_project(project)
        return result

    run_id = step.get("run_id") or f"step:{step['id']}"
    activity = journal.run_activity(
        project,
        run_id=run_id,
        activity_key=f"step:{step['id']}",
        kind="step",
        name=f"step.{step['kind']}",
        action=action,
        args={
            "step_id": step["id"],
            "stage": step["stage"],
            "kind": step["kind"],
            "run_id": run_id,
        },
        idempotent=True,
        owner=run_id,
        step_id=step["id"],
        metadata={"stage": step["stage"], "kind": step["kind"]},
        summary=f"step {step['id']} ({step['kind']})",
    )
    value = activity.get("value")
    if isinstance(value, dict) and value.get("status") in (
        "manual",
        "awaiting_human",
        "awaiting_answers",
    ):
        journal.reopen_activity(
            project,
            run_id=run_id,
            activity_key=f"step:{step['id']}",
            reason=f"step is awaiting {value.get('status')}",
        )
    return value if isinstance(value, dict) else {"ok": bool(activity.get("ok", True))}


def _repair(project: dict[str, Any], step: dict[str, Any], error: str) -> None:
    stage = stage_def(step["stage"])
    auto = ensure(project)
    attempts = int(auto["settings"].get("repair_attempts", 3))
    if step["kind"] not in REPAIRABLE_KINDS or attempts <= 0:
        return
    if step["kind"] == "implementation":
        task_engine.repair(project, step, error)
        return
    prompt = _repair_prompt(project, step, stage, error)
    result = agent.run_prompt(
        project,
        step["id"],
        prompt,
        f"Repair {step['title']}",
        kind="artifacts" if step["kind"] == "artifacts" else "repair",
        run_id=step.get("run_id"),
        trace_step_id=step["id"],
    )
    step["result"] = {
        k: v for k, v in result.items() if k not in ("stdout_excerpt", "stderr_excerpt")
    }
    if result.get("status") != "manual" and not result.get("ok"):
        raise ForgeError("repair agent step failed", "agent_failed")


def _finalize_step_result(
    project: dict[str, Any],
    auto: dict[str, Any],
    step: dict[str, Any],
    run: dict[str, Any] | None,
    result: dict[str, Any],
) -> dict[str, Any]:
    if isinstance(result, dict) and result.get("status") == "awaiting_human":
        step["status"] = "awaiting_human"
        auto["history"].append(
            {"step": step["id"], "kind": step["kind"], "status": "awaiting_human", "at": now()}
        )
        if run is not None:
            telemetry.finish_run(project, run, status="awaiting_human", outcome="human")
        save_project(project)
        checkpoint(project)
        return {
            "ok": True,
            "step": step,
            "execution": "human",
            "message": result.get("message"),
            "steps": result.get("steps", []),
            "blockers": result.get("blockers", []),
            "run": telemetry.run_summary(run) if run is not None else None,
        }
    if isinstance(result, dict) and result.get("status") == "manual":
        step["status"] = "awaiting_execution"
        auto["history"].append(
            {"step": step["id"], "kind": step["kind"], "status": "awaiting_execution", "at": now()}
        )
        if run is not None:
            telemetry.finish_run(project, run, status="awaiting_execution", outcome="manual")
        save_project(project)
        checkpoint(project)
        return {
            "ok": True,
            "step": step,
            "execution": "manual",
            "prompt": result.get("prompt"),
            "run": telemetry.run_summary(run) if run is not None else None,
            "message": "Approve the step again after running the prompt with an agent.",
        }
    if isinstance(result, dict) and result.get("status") == "awaiting_answers":
        step["status"] = "awaiting_approval"
        if run is not None:
            telemetry.finish_run(
                project, run, status="awaiting_answers", outcome="awaiting_answers"
            )
        save_project(project)
        return {"ok": True, "step": step, "execution": "awaiting_answers", **result}
    step["status"] = "complete"
    step["completed_at"] = now()
    step["result"] = result
    if run is not None:
        telemetry.finish_run(project, run, status="complete", outcome="complete")
    auto["history"].append(
        {"step": step["id"], "kind": step["kind"], "status": "complete", "at": now()}
    )
    append_event(
        Path(project["root"]),
        project,
        "autonomy.step.completed",
        {"step": step["id"], "kind": step["kind"], "stage": step["stage"]},
    )
    save_project(project)
    checkpoint(project)
    return {
        "ok": True,
        "step": step,
        "result": result,
        "run": telemetry.run_summary(run) if run is not None else None,
        "next": present(project)["step"],
    }


def approve(
    project: dict[str, Any],
    step_id: str,
    reviewer: str = "user",
    execute: bool = True,
    card_hash: str | None = None,
) -> dict[str, Any]:
    auto = sync(project)
    step = next((s for s in auto["steps"] if s["id"] == step_id), None)
    if not step:
        raise ForgeError(f"unknown step: {step_id}", "step")
    current_step = current(project)
    if (
        current_step
        and current_step["id"] != step_id
        and step["status"] not in ("failed", "rejected")
    ):
        raise ForgeError("steps must be approved in order", "step_order")
    if step["status"] in DONE:
        return {"ok": True, "step": step, "message": "Step is already complete."}
    card_data = card.build(project, step, auto["steps"], auto["settings"])
    displayed = card_data["hash"]
    if card_hash and card_hash != displayed:
        raise ForgeError(
            "the step card changed since it was shown; review it again before approving",
            "stale_card",
        )
    scope = {
        "step_id": step_id,
        "step_kind": step["kind"],
        "stage": step["stage"],
        "commit": card_data["approval"]["scope"]["commit"],
        "tree_hash": card_data["approval"]["scope"]["tree_hash"],
        "card_hash": displayed,
        "artifacts": card_data["approval"]["scope"]["artifacts"],
    }
    packet = evidence_store.build_packet(project, step["stage"])
    packet_path = evidence_store.save_packet(project, packet)
    approval = evidence_store.issue_approval(
        project,
        step["stage"],
        packet,
        reviewer,
        f"step.{step['kind']}",
        ttl_minutes=30,
        scope=scope,
    )
    evidence_store.consume_approval(project, approval["id"])
    step["approved_at"] = now()
    step["approved_by"] = reviewer
    step["approval"] = {
        "id": approval["id"],
        "packet_id": packet["packet_id"],
        "packet_hash": packet["sha256"],
        "packet_path": str(packet_path),
        "expires_at": approval["expires_at"],
        "consumed_at": approval["consumed_at"],
        "card_hash": scope["card_hash"],
        "scope": scope,
        "signature": approval.get("signature"),
    }
    previous_status = step["status"]
    step["status"] = "running"
    step["error"] = None
    run = None
    if execute:
        existing = None
        if previous_status == "awaiting_execution" and step.get("run_id"):
            existing = next(
                (row for row in project.get("runs", []) if row.get("id") == step.get("run_id")),
                None,
            )
        if existing is not None and existing.get("status") == "awaiting_execution":
            run = telemetry.resume_run(project, existing)
        else:
            run = telemetry.start_run(
                project,
                step,
                approval={
                    "id": approval["id"],
                    "reviewer": reviewer,
                    "card_hash": scope["card_hash"],
                    "packet_hash": packet["sha256"],
                    "commit": scope["commit"],
                    "tree_hash": scope["tree_hash"],
                    "artifacts": scope["artifacts"],
                },
            )
    save_project(project)
    errors: list[str] = []
    try:
        result = _dispatch(project, step) if execute else {"ok": True, "approved": True}
    except ForgeError as exc:
        errors.append(str(exc))
        step["error"] = str(exc)
        step["attempts"] = int(step.get("attempts", 0)) + 1
        if (
            execute
            and step["kind"] in REPAIRABLE_KINDS
            and step["attempts"] < int(auto["settings"].get("repair_attempts", 3))
        ):
            try:
                _repair(project, step, str(exc))
                result = _dispatch(project, step)
                errors = []
            except ForgeError as repair_error:
                errors.append(str(repair_error))
        if errors:
            step["status"] = "failed"
            step["error"] = " | ".join(errors)[-4000:]
            if run is not None:
                telemetry.finish_run(
                    project,
                    run,
                    status="failed",
                    outcome="error",
                    error=step["error"],
                )
            auto["history"].append(
                {
                    "step": step["id"],
                    "kind": step["kind"],
                    "status": "failed",
                    "error": step["error"],
                    "at": now(),
                }
            )
            append_event(
                Path(project["root"]),
                project,
                "autonomy.step.failed",
                {"step": step["id"], "kind": step["kind"], "error": step["error"]},
            )
            save_project(project)
            checkpoint(project)
            raise ForgeError(step["error"], "step_failed") from None
    except Exception as exc:
        if run is not None and run.get("status") != "failed":
            telemetry.finish_run(
                project,
                run,
                status="failed",
                outcome="exception",
                error=str(exc),
            )
        raise
    return _finalize_step_result(project, auto, step, run, result)


def _attempt_ms(attempt: dict[str, Any]) -> int:
    started = attempt.get("started_at")
    if not isinstance(started, str):
        return 0
    try:
        from datetime import UTC, datetime

        began = datetime.fromisoformat(started.replace("Z", "+00:00"))
        if began.tzinfo is None:
            began = began.replace(tzinfo=UTC)
        return max(0, int((datetime.now(UTC) - began.astimezone(UTC)).total_seconds() * 1000))
    except ValueError:
        return 0


def resume_interrupted(
    project: dict[str, Any], step_id: str | None = None, *, execute: bool = True
) -> dict[str, Any]:
    auto = sync(project)
    target: dict[str, Any] | None = None
    if step_id:
        target = next((s for s in auto["steps"] if s["id"] == step_id), None)
        if target is None:
            raise ForgeError(f"unknown step: {step_id}", "step")
    else:
        for row in auto["steps"]:
            if row.get("status") in ("running", "interrupted") and row.get("run_id"):
                target = row
                break
        if target is None:
            raise ForgeError(
                "no interrupted step to resume; use --step to select one",
                "journal_resume",
            )
    step = target
    run = next(
        (row for row in project.get("runs", []) if row.get("id") == step.get("run_id")),
        None,
    )
    if step["status"] in DONE:
        if run is not None and run.get("status") in ("running", "interrupted"):
            telemetry.finish_run(
                project,
                run,
                status="complete",
                outcome="complete",
                error=None,
            )
            append_event(
                Path(project["root"]),
                project,
                "autonomy.run.recovered",
                {"step": step["id"], "run_id": run["id"], "stage": step["stage"]},
            )
            save_project(project)
            checkpoint(project)
            return {
                "ok": True,
                "resumed": True,
                "reconciled": True,
                "step": step,
                "run": telemetry.run_summary(run),
                "recovery": {
                    "reconciled_activities": [],
                    "interrupted_attempts": [],
                    "approval_id": (step.get("approval") or {}).get("id"),
                },
            }
        return {
            "ok": True,
            "resumed": False,
            "step": step,
            "message": "Step is already complete.",
        }
    if run is None:
        raise ForgeError("interrupted step has no run to resume", "journal_resume")
    approval_info = step.get("approval") or {}
    approval_id = approval_info.get("id") or (run.get("approval") or {}).get("id")
    if not approval_id:
        raise ForgeError(
            "resume requires the original step approval; re-approval is required",
            "approval_resume",
        )
    validation = evidence_store.validate_approval(project, approval_id, allow_consumed=True)
    if not validation["ok"]:
        errors = validation.get("errors") or ["approval is invalid"]
        code = (
            "approval_expired"
            if any("expired" in str(row) for row in errors)
            else "approval_resume"
        )
        raise ForgeError(
            "approval cannot be used for resume: " + "; ".join(str(row) for row in errors),
            code,
        )
    approval_row = validation["approval"]
    scope = approval_row.get("scope") or approval_info.get("scope") or {}
    binding_errors: list[str] = []
    if scope.get("step_id") and scope["step_id"] != step["id"]:
        binding_errors.append("step scope mismatch")
    if scope.get("step_kind") and scope["step_kind"] != step["kind"]:
        binding_errors.append("step kind scope mismatch")
    if scope.get("stage") and scope["stage"] != step["stage"]:
        binding_errors.append("stage scope mismatch")
    if (
        approval_info.get("card_hash")
        and scope.get("card_hash")
        and approval_info.get("card_hash") != scope.get("card_hash")
    ):
        binding_errors.append("card hash mismatch")
    candidate = evidence_store.candidate(project, step["stage"])
    for key in ("commit", "tree_hash", "artifacts"):
        if key in scope and scope.get(key) != candidate.get(key):
            binding_errors.append(f"{key} changed since approval")
    approved_candidate = approval_row.get("candidate")
    if (
        isinstance(approved_candidate, dict)
        and approved_candidate.get("fingerprint")
        and approved_candidate.get("fingerprint") != candidate.get("fingerprint")
    ):
        binding_errors.append("working tree state changed since approval")
    packet_id = approval_info.get("packet_id") or approval_row.get("packet_id")
    packet_path_text = approval_info.get("packet_path")
    if not packet_path_text and packet_id:
        packet_path_text = str(evidence_store.packet_path(project, str(packet_id)))
    if not packet_id or not packet_path_text or not Path(str(packet_path_text)).is_file():
        binding_errors.append("approval evidence packet is missing")
    else:
        packet = read_json(Path(str(packet_path_text)), None)
        if not isinstance(packet, dict):
            binding_errors.append("approval evidence packet is unreadable")
        else:
            if packet.get("sha256") != approval_row.get("packet_hash"):
                binding_errors.append("approval packet hash mismatch")
            verification_report = evidence_store.verify_packet(project, packet)
            if not verification_report.get("ok"):
                binding_errors.extend(
                    verification_report.get("errors") or ["evidence packet is stale"]
                )
    if binding_errors:
        raise ForgeError(
            "approval scope changed; re-approval is required: "
            + "; ".join(str(row) for row in binding_errors),
            "approval_resume",
        )
    if not execute:
        return {
            "ok": True,
            "resumed": False,
            "step": step,
            "run": telemetry.run_summary(run),
            "resume_context": journal.resume_context(project, run["id"]),
        }
    recovered = journal.recover_stale(project, run_id=run["id"], force=True)
    interrupted_attempts: list[str] = []
    for attempt in project.get("attempts", []):
        if attempt.get("run_id") != run["id"] or attempt.get("status") != "running":
            continue
        telemetry.finish_attempt(
            project,
            run,
            attempt,
            status="failed",
            outcome="interrupted",
            duration_ms=_attempt_ms(attempt),
            error="process interrupted; resumed from durable journal",
        )
        attempt_key = f"attempt:{attempt['id']}"
        activity = journal.get_activity(project, run_id=run["id"], activity_key=attempt_key)
        if activity is not None and activity.get("status") in ("running", "uncertain"):
            journal.fail_activity(
                project,
                run_id=run["id"],
                activity_key=attempt_key,
                error="process interrupted; resumed from durable journal",
                status="failed",
                summary="attempt interrupted before completion",
            )
        interrupted_attempts.append(str(attempt["id"]))
    telemetry.resume_run(project, run, reason="durable journal resume")
    step["status"] = "running"
    step["error"] = None
    append_event(
        Path(project["root"]),
        project,
        "autonomy.step.resumed",
        {
            "step": step["id"],
            "kind": step["kind"],
            "stage": step["stage"],
            "run_id": run["id"],
            "approval_id": approval_id,
            "recovered_activities": len(recovered.get("recovered") or []),
        },
    )
    save_project(project)
    try:
        result = _dispatch(project, step, resume=True)
    except ForgeError as exc:
        step["status"] = "failed"
        step["error"] = str(exc)
        step["attempts"] = int(step.get("attempts", 0)) + 1
        if run.get("status") != "failed":
            telemetry.finish_run(project, run, status="failed", outcome="error", error=str(exc))
        auto["history"].append(
            {
                "step": step["id"],
                "kind": step["kind"],
                "status": "failed",
                "error": step["error"],
                "at": now(),
            }
        )
        append_event(
            Path(project["root"]),
            project,
            "autonomy.step.failed",
            {"step": step["id"], "kind": step["kind"], "error": step["error"]},
        )
        save_project(project)
        checkpoint(project)
        raise ForgeError(step["error"], "step_failed") from None
    except Exception as exc:
        if run.get("status") != "failed":
            telemetry.finish_run(project, run, status="failed", outcome="exception", error=str(exc))
            save_project(project)
        raise
    response = _finalize_step_result(project, auto, step, run, result)
    response["resumed"] = True
    response["recovery"] = {
        "recovered_activities": len(recovered.get("recovered") or []),
        "interrupted_attempts": interrupted_attempts,
        "approval_id": approval_id,
    }
    return response


def reject(project: dict[str, Any], step_id: str, reason: str) -> dict[str, Any]:
    auto = sync(project)
    step = next((s for s in auto["steps"] if s["id"] == step_id), None)
    if not step:
        raise ForgeError(f"unknown step: {step_id}", "step")
    step["status"] = "rejected"
    step["error"] = reason
    auto["history"].append(
        {
            "step": step["id"],
            "kind": step["kind"],
            "status": "rejected",
            "reason": reason,
            "at": now(),
        }
    )
    project["status"] = "paused"
    project["pause_reason"] = reason
    append_event(
        Path(project["root"]),
        project,
        "autonomy.step.rejected",
        {"step": step["id"], "reason": reason},
    )
    save_project(project)
    checkpoint(project)
    return {"ok": True, "step": step, "project_status": "paused"}


def update_settings(project: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    auto = ensure(project)
    approval = (
        values.get("approval")
        if values.get("approval") is not None
        else auto["settings"].get("approval")
    )
    if approval not in APPROVAL_MODES:
        allowed = ", ".join(sorted(APPROVAL_MODES))
        raise ForgeError(f"approval must be one of: {allowed}", "settings")
    for key in ("approval", "executor", "deploy", "github", "spend", "artifact_authoring"):
        if key in values and values[key] is not None:
            auto["settings"][key] = values[key]
    for key in ("workers", "repair_attempts"):
        if key in values and values[key] is not None:
            value = int(values[key])
            if key == "workers" and value < 1:
                raise ForgeError("workers must be at least 1", "settings")
            if key == "repair_attempts" and value < 0:
                raise ForgeError("repair_attempts must not be negative", "settings")
            auto["settings"][key] = value
    auto["settings"]["execution"] = "serial"
    return auto["settings"]


def view(project: dict[str, Any]) -> dict[str, Any]:
    shadow = copy.deepcopy(project)
    auto, _changed = _sync_in_place(shadow, persist=False)
    step = next((s for s in auto["steps"] if s["id"] == auto.get("current_step")), None)
    counts: dict[str, int] = {}
    for row in auto["steps"]:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "settings": auto["settings"],
        "current_step": step,
        "card": card.build(shadow, step, auto["steps"], auto["settings"]) if step else None,
        "steps": _public_steps(auto),
        "counts": counts,
        "stage": shadow["current_stage"],
    }
