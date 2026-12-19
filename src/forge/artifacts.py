from __future__ import annotations

import csv
import json
import re
import shutil
from pathlib import Path
from typing import Any

from . import cache, signing
from .core import (
    ForgeError,
    expires_at,
    file_digest,
    is_expired,
    new_id,
    now,
    read_json,
    write_json,
)
from .lifecycle import STAGES, ensure_stage_state

CONTRACT_VERSION = 1
PROFILES = {"prototype", "product", "regulated", "brownfield"}
GENERATED_KINDS = {"junit", "cyclonedx", "sarif"}
GENERATED_ARTIFACTS = {
    ("verification", "junit"): ("junit", "forge supply-chain --stage release --record"),
    ("release", "sbom"): ("cyclonedx", "forge supply-chain --stage release --record"),
}

# Required artifacts are a contract, not a suggestion.
SPECS: dict[str, list[dict[str, Any]]] = {
    "intake": [
        {
            "key": "project-brief",
            "title": "Project Brief",
            "kind": "markdown",
            "sections": ["Problem", "Scope", "Non-goals", "Sources"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "opportunity": [
        {
            "key": "market-research",
            "title": "Market and Opportunity Research",
            "kind": "markdown",
            "sections": ["Market", "Competitors", "Evidence", "Recommendation", "Sources"],
            "profiles": {"product", "regulated", "brownfield"},
        },
        {
            "key": "competitor-matrix",
            "title": "Competitor Matrix",
            "kind": "csv",
            "profiles": {"product", "regulated"},
        },
    ],
    "users": [
        {
            "key": "user-research",
            "title": "Users, Jobs and Domain Evidence",
            "kind": "markdown",
            "sections": ["Personas", "Jobs to be Done", "Journey", "Assumptions", "Sources"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "experience": [
        {
            "key": "experience-design",
            "title": "Experience and Service Design",
            "kind": "ux",
            "sections": [
                "Primary Journey",
                "Information Architecture",
                "Interface States",
                "Accessibility",
                "Usability Evidence",
                "Service Blueprint",
                "Sources",
            ],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "feasibility": [
        {
            "key": "feasibility-report",
            "title": "Feasibility and Constraints",
            "kind": "markdown",
            "sections": ["Technical", "Legal", "Economic", "Risks", "Recommendation"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "business-case": [
        {
            "key": "business-case",
            "title": "Business Case",
            "kind": "markdown",
            "sections": ["Value", "Costs", "Metrics", "Kill Criteria", "Assumptions"],
            "profiles": {"product", "regulated"},
        }
    ],
    "constitution": [
        {
            "key": "constitution",
            "title": "Product Constitution",
            "kind": "markdown",
            "sections": ["Principles", "Quality Attributes", "Security", "Definition of Done"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "requirements": [
        {
            "key": "requirements-spec",
            "title": "Requirements Specification",
            "kind": "markdown",
            "sections": ["Scope", "EARS Requirements", "Properties", "Acceptance", "Traceability"],
            "profiles": {"product", "regulated", "brownfield"},
        },
        {
            "key": "spec",
            "title": "Machine-readable Spec",
            "kind": "json",
            "profiles": {"product", "regulated", "brownfield"},
        },
    ],
    "architecture": [
        {
            "key": "architecture-doc",
            "title": "Architecture Document",
            "kind": "markdown",
            "sections": ["Context", "Containers", "Components", "Decisions", "Quality Attributes"],
            "profiles": {"product", "regulated", "brownfield"},
        },
        {
            "key": "adr",
            "title": "Architecture Decision Record",
            "kind": "markdown",
            "sections": ["Context", "Decision", "Alternatives", "Consequences"],
            "profiles": {"product", "regulated", "brownfield"},
        },
    ],
    "security": [
        {
            "key": "threat-model",
            "title": "Threat Model",
            "kind": "markdown",
            "sections": ["Trust Boundaries", "STRIDE", "Controls", "ASVS", "Residual Risk"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "data": [
        {
            "key": "data-design",
            "title": "Data and Integration Design",
            "kind": "markdown",
            "sections": ["Entities", "ERD", "Migrations", "Idempotency", "Interfaces"],
            "profiles": {"product", "regulated", "brownfield"},
        },
        {
            "key": "openapi",
            "title": "OpenAPI Contract",
            "kind": "openapi",
            "profiles": {"product", "regulated"},
        },
    ],
    "plan": [
        {
            "key": "delivery-plan",
            "title": "Delivery Plan",
            "kind": "markdown",
            "sections": ["Waves", "Tasks", "Test Strategy", "Risks", "Evidence"],
            "profiles": {"product", "regulated", "brownfield"},
        },
        {"key": "backlog", "title": "Backlog", "kind": "csv", "profiles": {"product", "regulated"}},
    ],
    "build": [
        {
            "key": "implementation",
            "title": "Implementation Record",
            "kind": "markdown",
            "sections": ["Tasks", "Files Changed", "Tests", "Deviations", "Evidence"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "verification": [
        {
            "key": "verification-report",
            "title": "Verification Report",
            "kind": "markdown",
            "sections": ["Scope", "Tests", "Results", "Defects", "Acceptance"],
            "profiles": {"product", "regulated", "brownfield"},
        },
    ],
    "production": [
        {
            "key": "production-readiness",
            "title": "Production Readiness Review",
            "kind": "markdown",
            "sections": ["SLOs", "Observability", "Backup", "Rollback", "Operations"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
    "release": [
        {
            "key": "release-notes",
            "title": "Release Notes",
            "kind": "markdown",
            "sections": ["Version", "Changes", "Migration", "Rollback", "Artifact Digest"],
            "profiles": {"product", "regulated", "brownfield"},
        },
    ],
    "operate": [
        {
            "key": "operations-review",
            "title": "Operations Review",
            "kind": "markdown",
            "sections": ["Metrics", "Incidents", "Feedback", "Backlog", "Next Review"],
            "profiles": {"product", "regulated", "brownfield"},
        }
    ],
}


def artifact_root(project: dict[str, Any]) -> Path:
    return Path(project["root"]) / ".forge" / "artifacts"


def registry_path(project: dict[str, Any]) -> Path:
    return Path(project["root"]) / ".forge" / "artifact-registry.json"


def load_registry(project: dict[str, Any]) -> dict[str, Any]:
    data = read_json(registry_path(project), {"schema_version": 1, "artifacts": []})
    if not isinstance(data, dict) or not isinstance(data.get("artifacts"), list):
        raise ForgeError("artifact registry is corrupt", "artifact_registry")
    return data


def save_registry(project: dict[str, Any], data: dict[str, Any]) -> None:
    data["schema_version"] = 1
    data["updated_at"] = now()
    write_json(registry_path(project), data)


def specs_for(stage: str, profile: str) -> list[dict[str, Any]]:
    return [
        s
        for s in SPECS.get(stage, [])
        if profile in s.get("profiles", {"product", "regulated", "brownfield"})
    ]


def spec_for(stage: str, key: str, profile: str) -> dict[str, Any]:
    spec = next((s for s in specs_for(stage, profile) if s["key"] == key), None)
    if spec:
        return spec
    generated = GENERATED_ARTIFACTS.get((stage, key))
    if generated:
        kind, generator = generated
        raise ForgeError(
            f"{stage}/{key} is {kind} evidence generated by tools; hand-written evidence is "
            f"rejected. Generate it with: {generator}",
            "artifact_generated",
        )
    raise ForgeError(f"unknown artifact {stage}/{key} for profile {profile}", "artifact_spec")


def _filename(spec: dict[str, Any]) -> str:
    return {
        "markdown": "artifact.md",
        "ux": "experience-design.md",
        "json": "artifact.json",
        "csv": "artifact.csv",
        "openapi": "openapi.json",
        "asyncapi": "asyncapi.json",
        "junit": "junit.xml",
        "sarif": "results.sarif",
        "cyclonedx": "bom.json",
    }.get(spec["kind"], "artifact.txt")


def _section_body(text: str, heading: str) -> str:
    marker = f"## {heading}"
    start = text.find(marker)
    if start < 0:
        return ""
    start += len(marker)
    end = text.find("\n## ", start)
    return text[start:] if end < 0 else text[start:end]


def _validate_ux(text: str, errors: list[str]) -> None:
    journey = _section_body(text, "Primary Journey")
    steps = [line for line in journey.splitlines() if re.match(r"^\s*\d+[.)]\s+\S", line)]
    if len(steps) < 3:
        errors.append("UX journey must list at least three numbered user steps")

    states = _section_body(text, "Interface States").lower()
    for state in ("empty", "loading", "error", "recovery"):
        if state not in states:
            errors.append(f"UX interface states must cover {state}")

    accessibility = _section_body(text, "Accessibility").lower()
    for term in ("wcag", "keyboard"):
        if term not in accessibility:
            errors.append(f"UX accessibility must address {term}")

    usability = _section_body(text, "Usability Evidence").lower()
    for term in ("method", "participant", "finding"):
        if term not in usability:
            errors.append(f"UX usability evidence must record {term}")

    blueprint = _section_body(text, "Service Blueprint").lower()
    if "handoff" not in blueprint and "human" not in blueprint:
        errors.append("UX service blueprint must identify human handoffs")


def validate_content(path: Path, spec: dict[str, Any], draft: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    kind = spec["kind"]
    if kind in GENERATED_KINDS:
        return {
            "ok": False,
            "errors": [
                f"{kind} evidence must be generated by tools; hand-written reports are rejected"
            ],
            "warnings": warnings,
        }
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    minimum = 400 if kind == "ux" else 200 if kind == "markdown" else 60
    if len(text.strip()) < minimum:
        errors.append("artifact is too short to be substantive")
    if not draft and ("<fill" in text.lower() or "todo:" in text.lower()):
        errors.append("draft placeholders must be replaced")
    if kind in ("markdown", "ux"):
        for section in spec.get("sections", []):
            if f"## {section}" not in text:
                errors.append(f"missing section: {section}")
        if "## Sources" in spec.get("sections", []) and "http" not in text:
            warnings.append("research artifact has no cited URL")
        if kind == "ux":
            _validate_ux(text, errors)
    elif kind in ("json", "openapi", "asyncapi", "sarif", "cyclonedx"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return {"ok": False, "errors": [f"invalid JSON: {exc}"], "warnings": warnings}
        if kind == "openapi" and "openapi" not in data:
            errors.append("OpenAPI artifact must contain an openapi version")
        if kind == "asyncapi" and "asyncapi" not in data:
            errors.append("AsyncAPI artifact must contain an asyncapi version")
        if kind == "sarif" and ("version" not in data or "runs" not in data):
            errors.append("SARIF artifact must contain version and runs")
        if kind == "cyclonedx" and data.get("bomFormat") != "CycloneDX":
            errors.append("SBOM must be CycloneDX")
        if kind == "json" and not isinstance(data, dict):
            errors.append("JSON artifact must be an object")
    elif kind == "csv":
        rows = list(csv.reader(text.splitlines()))
        if len(rows) < 2:
            errors.append("CSV artifact needs a header and at least one row")
    elif kind == "junit":
        if "<testsuite" not in text and "<testsuites" not in text:
            errors.append("JUnit artifact must contain testsuite data")
    else:
        warnings.append(f"no deep validator for {kind}")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def _render(project: dict[str, Any], path: Path, spec: dict[str, Any]) -> dict[str, str]:
    from .docs import render_html

    out: dict[str, str] = {}
    if spec["kind"] in ("markdown", "ux"):
        body = path.read_text(encoding="utf-8")
        html = path.with_suffix(".html")
        html.write_text(render_html(body, spec["title"]), encoding="utf-8")
        out["html"] = str(html)
    return out


def _experience_body(project: dict[str, Any], spec: dict[str, Any], stage: str) -> str:
    name = project["name"]
    return "\n".join(
        [
            f"# {spec['title']}",
            "",
            f"Project: {name}",
            "",
            f"Stage: {stage}",
            "",
            "## Primary Journey",
            "",
            "1. A new user discovers the service and confirms it solves their problem.",
            "2. The user completes the primary task with clear progress, validation and help.",
            "3. The user confirms the outcome, receives a durable record and can return later.",
            "",
            "## Information Architecture",
            "",
            "The primary task is reachable from the home view in one decision. Navigation labels use",
            "the user's language; secondary settings and history sit one level below the task.",
            "",
            "## Interface States",
            "",
            "| State | Trigger | Design response |",
            "|---|---|---|",
            "| Empty | No records or first visit | Explain the task, show a primary action and safe sample guidance. |",
            "| Loading | Work in progress | Show progress with skeleton content and keep actions disabled. |",
            "| Error | Validation or service failure | Name the problem, preserve input and offer a retry path. |",
            "| Recovery | Retry, undo or restore | Confirm the restored state and provide a way back to the task. |",
            "",
            "## Accessibility",
            "",
            "Target WCAG 2.2 AA. Every task works with the keyboard alone, focus is visible and ordered,",
            "form errors are announced, contrast meets AA, and screen-reader names match visible labels.",
            "",
            "## Usability Evidence",
            "",
            "Method: moderated task-based usability test with a think-aloud protocol.",
            "Participants: five representative users including one assistive-technology user.",
            "Findings: record completion, time-on-task and the severity-ranked issues, then link fixes.",
            "",
            "## Service Blueprint",
            "",
            "Frontstage: the user-facing journey above. Backstage: validation, persistence and",
            "notification jobs. Human handoff: support receives failures with the recorded context and",
            "can recover the user's task without asking them to repeat input.",
            "",
            "## Sources",
            "",
            "Reference: https://www.w3.org/WAI/WCAG22/quickref/",
            "",
        ]
    )


def scaffold(project: dict[str, Any], stage: str, key: str, complete: bool = False) -> Path:
    spec = spec_for(stage, key, project["profile"])
    if spec["kind"] in GENERATED_KINDS:
        raise ForgeError(
            f"{spec['kind']} evidence is generated by tools; hand-written reports are rejected",
            "artifact_generated",
        )
    root = artifact_root(project) / stage / key / "draft"
    root.mkdir(parents=True, exist_ok=True)
    path = root / _filename(spec)
    sections = spec.get("sections", [])
    if complete and spec["kind"] == "ux":
        text = _experience_body(project, spec, stage)
    elif complete:
        body = [f"# {spec['title']}", "", f"Project: {project['name']}", "", f"Stage: {stage}", ""]
        for section in sections:
            body += [
                f"## {section}",
                "",
                f"{section} for {project['name']} is recorded here with project-specific decisions, evidence and review notes.",
                "",
            ]
        if "Sources" in sections:
            body += ["Reference: https://example.com/industry-standard", ""]
        text = "\n".join(body)
    else:
        body = [
            f"# {spec['title']}",
            "",
            f"Project: {project['name']}",
            "",
            "> Draft. Replace every placeholder.",
            "",
        ]
        for section in sections:
            body += [f"## {section}", "", "<fill this section>", ""]
        text = "\n".join(body)
    if spec["kind"] == "json":
        text = json.dumps(
            {
                "schema_version": 1,
                "title": spec["title"],
                "status": "validated" if complete else "draft",
                "description": f"Machine-readable record for {project['name']}.",
                "project": project["slug"],
                "requirements": [
                    {
                        "id": f"REQ-{i:03d}",
                        "statement": f"The system shall satisfy requirement {i}.",
                        "acceptance": [f"AC-{i:03d}"],
                    }
                    for i in range(1, 4)
                ],
                "traceability": {
                    "REQ-001": ["TSK-001"],
                    "REQ-002": ["TSK-002"],
                    "REQ-003": ["TSK-003"],
                },
            },
            indent=2,
        )
    elif spec["kind"] == "openapi":
        text = json.dumps(
            {
                "openapi": "3.2.1",
                "info": {
                    "title": spec["title"],
                    "version": "0.1.0",
                    "description": f"API contract for {project['name']}.",
                },
                "servers": [{"url": "https://api.example.com"}],
                "paths": {
                    "/health": {
                        "get": {
                            "summary": "Health check",
                            "responses": {"200": {"description": "Healthy"}},
                        }
                    }
                },
            },
            indent=2,
        )
    elif spec["kind"] == "asyncapi":
        text = json.dumps(
            {
                "asyncapi": "3.0.0",
                "info": {
                    "title": spec["title"],
                    "version": "0.1.0",
                    "description": f"Event contract for {project['name']}.",
                },
                "channels": {
                    "events": {
                        "address": "events",
                        "messages": {"event": {"payload": {"type": "object"}}},
                    }
                },
            },
            indent=2,
        )
    elif spec["kind"] == "csv":
        text = "id,title,status,requirement,evidence,owner\n1,Primary outcome,planned,REQ-001,ev-001,product\n2,Failure path,planned,REQ-002,ev-002,engineering\n3,Operational readiness,planned,REQ-003,ev-003,operations\n"
    elif spec["kind"] == "junit":
        text = '<testsuites><testsuite name="forge" tests="2" failures="0"><testcase name="primary-path"/><testcase name="failure-path"/></testsuite></testsuites>'
    elif spec["kind"] == "cyclonedx":
        text = json.dumps(
            {
                "bomFormat": "CycloneDX",
                "specVersion": "1.7",
                "version": 1,
                "metadata": {
                    "component": {
                        "type": "application",
                        "name": project["slug"],
                        "version": "0.1.0",
                    }
                },
                "components": [{"type": "library", "name": "markdown-it-py", "version": "3.0.0"}],
            },
            indent=2,
        )
    path.write_text(text, encoding="utf-8")
    return path


def add_artifact(
    project: dict[str, Any],
    stage: str,
    key: str,
    source: Path,
    title: str | None = None,
    draft: bool = False,
    use_cache: bool | None = None,
) -> dict[str, Any]:
    spec = spec_for(stage, key, project["profile"])
    if spec["kind"] in GENERATED_KINDS:
        raise ForgeError(
            f"{spec['kind']} evidence is generated by tools; hand-written reports are rejected",
            "artifact_generated",
        )
    if not source.exists():
        raise ForgeError(f"artifact file not found: {source}", "artifact_file")
    cfg = cache.active_config(project, use_cache)
    content_sha = file_digest(source)
    cache_key = (
        cache.key_for(
            "artifact",
            {
                "schema_version": 1,
                "stage": stage,
                "key": key,
                "sha256": content_sha,
                "contract_version": CONTRACT_VERSION,
                "kind": spec["kind"],
                "draft": bool(draft),
            },
        )
        if cfg is not None
        else ""
    )
    cached: dict[str, Any] | None = None
    cache_info: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    if cfg is not None:
        hit = cache.get_entry(project, "artifact", cache_key)
        if hit is not None:
            cached_validation = hit["metadata"].get("validation")
            if (
                isinstance(cached_validation, dict)
                and cached_validation.get("ok") is True
                and hit["metadata"].get("draft") is bool(draft)
                and "artifact" in hit["files"]
            ):
                cached = hit
                validation = cached_validation
                cache_info = {
                    "hit": True,
                    "key": cache_key,
                    "namespace": "artifact",
                    "source": hit["source"],
                    "stored_at": hit["entry"].get("created_at"),
                }
            else:
                cache.delete_entry(project, cache_key)
    if validation is None:
        validation = validate_content(source, spec, draft)
    data = load_registry(project)
    existing = [a for a in data["artifacts"] if a["stage"] == stage and a["key"] == key]
    version = max((a["version"] for a in existing), default=0) + 1
    dest_dir = artifact_root(project) / stage / key / f"v{version}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / source.name
    shutil.copy2(source, dest)
    rendered: dict[str, str]
    if cached is not None and spec["kind"] in ("markdown", "ux"):
        raw_html = cached["files"].get("html")
        if raw_html is not None:
            html = dest.with_suffix(".html")
            html.write_bytes(raw_html)
            rendered = {"html": str(html)}
        else:
            rendered = _render(project, dest, spec)
    else:
        rendered = _render(project, dest, spec)
    if cfg is not None and cache_info is None:
        if validation["ok"]:
            files = {"artifact": dest.read_bytes()}
            for path_text in rendered.values():
                rendered_path = Path(path_text)
                if rendered_path.is_file():
                    files["html"] = rendered_path.read_bytes()
            try:
                stored = cache.put_entry(
                    project,
                    "artifact",
                    cache_key,
                    files,
                    {
                        "kind": "artifact",
                        "stage": stage,
                        "key": key,
                        "sha256": content_sha,
                        "validation": validation,
                        "draft": bool(draft),
                        "filename": source.name,
                    },
                    ttl_seconds=int(cfg["ttl_seconds"]),
                )
                cache_info = {
                    "hit": False,
                    "stored": True,
                    "key": cache_key,
                    "namespace": "artifact",
                    "source": "store",
                    "remote": stored.get("remote"),
                }
            except ForgeError as exc:
                cache_info = {
                    "hit": False,
                    "stored": False,
                    "key": cache_key,
                    "namespace": "artifact",
                    "reason": str(exc),
                }
        else:
            cache_info = {
                "hit": False,
                "stored": False,
                "key": cache_key,
                "namespace": "artifact",
                "reason": "validation failed",
            }
    entry: dict[str, Any] = {
        "id": new_id("art"),
        "stage": stage,
        "key": key,
        "title": title or spec["title"],
        "kind": spec["kind"],
        "version": version,
        "status": "validated" if validation["ok"] else "draft",
        "path": str(dest),
        "rendered": rendered,
        "sha256": file_digest(dest),
        "bytes": dest.stat().st_size,
        "provenance": {
            "created_at": now(),
            "generator": "forge",
            "generator_version": "0.2.0",
            "source": str(source),
            "contract_version": CONTRACT_VERSION,
            "validation": validation,
        },
        "approved": None,
    }
    if cache_info is not None:
        entry["cache"] = cache_info
    data["artifacts"].append(entry)
    save_registry(project, data)
    state = ensure_stage_state(project, stage)
    state.setdefault("artifact_ids", []).append(entry["id"])
    state["artifact_created"] = True
    return entry


def _approval_valid(entry: dict[str, Any]) -> bool:
    approved = entry.get("approved") or {}
    if not approved:
        return False
    approved_hash = approved.get("sha256")
    if approved_hash and approved_hash != entry.get("sha256"):
        return False
    if approved.get("artifact_id") and approved.get("artifact_id") != entry.get("id"):
        return False
    signature = signing.verify_record(approved, label="artifact approval")
    if not signature["ok"]:
        return False
    return not is_expired(approved.get("expires_at"))


def approve(project: dict[str, Any], artifact_id: str, reviewer: str = "user") -> dict[str, Any]:
    data = load_registry(project)
    entry = next((a for a in data["artifacts"] if a["id"] == artifact_id), None)
    if not entry:
        raise ForgeError(f"unknown artifact: {artifact_id}", "artifact")
    if entry["status"] != "validated":
        raise ForgeError("artifact must validate before approval", "artifact_validation")
    entry["approved"] = signing.sign_record(
        {
            "artifact_id": entry["id"],
            "at": now(),
            "by": reviewer,
            "sha256": entry["sha256"],
            "expires_at": expires_at(days=30),
        }
    )
    entry["status"] = "approved"
    save_registry(project, data)
    return entry


def list_artifacts(project: dict[str, Any], stage: str | None = None) -> list[dict[str, Any]]:
    rows = load_registry(project)["artifacts"]
    if stage:
        rows = [a for a in rows if a["stage"] == stage]
    return sorted(rows, key=lambda a: (a["stage"], a["key"], a["version"]))


def audit(project: dict[str, Any], stage: str | None = None) -> dict[str, Any]:
    stages = [stage] if stage else [s.id for s in STAGES]
    registry = load_registry(project)["artifacts"]
    result = []
    missing_total = 0
    for sid in stages:
        required = specs_for(sid, project["profile"])
        rows = []
        for spec in required:
            entries = [a for a in registry if a["stage"] == sid and a["key"] == spec["key"]]
            latest = max(entries, key=lambda a: a["version"]) if entries else None
            ok = bool(latest and latest["status"] == "approved" and _approval_valid(latest))
            if not ok:
                missing_total += 1
            rows.append(
                {
                    "key": spec["key"],
                    "title": spec["title"],
                    "required": True,
                    "status": latest["status"] if latest else "missing",
                    "artifact_id": latest["id"] if latest else None,
                    "version": latest["version"] if latest else None,
                    "ok": ok,
                }
            )
        result.append({"stage": sid, "ok": all(r["ok"] for r in rows), "artifacts": rows})
    return {"ok": missing_total == 0, "missing": missing_total, "stages": result}


def gate_ready(project: dict[str, Any], stage: str) -> dict[str, Any]:
    stage_audit = audit(project, stage)
    result = stage_audit["stages"][0] if stage_audit["stages"] else {"ok": False}
    blockers: list[str] = []
    if stage == "build":
        delivery = project.get("delivery") or {}
        tasks = delivery.get("tasks", [])
        if not tasks or not all(t.get("status") == "complete" for t in tasks):
            result["ok"] = False
            blockers.append("all delivery tasks must be complete")
        files = [
            p
            for p in Path(project["root"]).rglob("*")
            if p.is_file()
            and ".forge" not in p.parts
            and ".git" not in p.parts
            and p.suffix in {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".cs"}
        ]
        if not files:
            result["ok"] = False
            blockers.append("no implementation source files found")
    try:
        from .extensions import audit as extension_audit

        extension = extension_audit(project, stage)
        result["extensions"] = extension
        if not extension["ok"]:
            result["ok"] = False
            blockers.extend(extension["blockers"])
    except ForgeError as exc:
        result["ok"] = False
        blockers.append(f"extension configuration is invalid: {exc}")
    try:
        from .brownfield import audit as brownfield_audit

        brownfield = brownfield_audit(project, stage)
        result["brownfield"] = brownfield
        if not brownfield["ok"]:
            result["ok"] = False
            blockers.extend(brownfield["blockers"])
    except ForgeError as exc:
        result["ok"] = False
        blockers.append(f"brownfield configuration is invalid: {exc}")
    if blockers:
        result["blockers"] = blockers
    return result


def public_registry(project: dict[str, Any], stage: str | None = None) -> dict[str, Any]:
    audit_data = audit(project)
    return {
        "artifacts": list_artifacts(project, stage),
        "audit": audit_data,
    }
