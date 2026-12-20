from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import context as context_engine
from . import evidence as evidence_store
from . import security as security_engine
from .core import ForgeError, now, read_json, write_json
from .lifecycle import ensure_stage_state

IGNORE = {
    ".git",
    ".forge",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".playwright-artifacts",
    "dist",
    "build",
    ".tox",
    ".nox",
}
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".cs"}
TEST_HINTS = ("test", "spec")


def _ignore(_directory: str, names: list[str]) -> set[str]:
    return {
        name for name in names if name in IGNORE or name.endswith(".pyc") or name.startswith(".env")
    }


def hash_tree(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root)
        if any(part in IGNORE or part.startswith(".env") for part in rel.parts):
            continue
        digest.update(str(rel).replace("\\", "/").encode("utf-8"))
        digest.update(b"\0")
        try:
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError:
            digest.update(b"unreadable")
    return digest.hexdigest()


def _git(root: Path, *args: str) -> str:
    if not (root / ".git").exists() or not shutil.which("git"):
        return ""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def _diff(root: Path) -> str:
    diff = _git(root, "diff", "HEAD~1..HEAD")
    if diff.strip():
        return diff[:60000]
    diff = _git(root, "diff", "--stat")
    return diff[:12000]


def _files(root: Path, suffixes: set[str]) -> list[str]:
    return [
        str(path.relative_to(root)).replace("\\", "/")
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and path.suffix in suffixes
        and not any(
            part in IGNORE or part.startswith(".env") for part in path.relative_to(root).parts
        )
    ]


def review_root(project: dict[str, Any], step_id: str) -> Path:
    root = Path(project["root"]) / ".forge" / "autonomy" / step_id / "review-root"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(project["root"], root, ignore=_ignore)
    return root


def review_packet(project: dict[str, Any], stage: str, step_id: str) -> dict[str, Any]:
    root = Path(project["root"])
    state = ensure_stage_state(project, stage)
    packet = evidence_store.build_packet(project, stage)
    artifact_documents = []
    for row in packet["candidate"]["artifacts"]:
        path = Path(row.get("path") or "")
        if not path.exists() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        artifact_documents.append(
            {
                "key": row["key"],
                "version": row["version"],
                "sha256": row["sha256"],
                "text": text[:12000],
            }
        )
    return {
        "schema_version": 1,
        "stage": stage,
        "step_id": step_id,
        "created_at": now(),
        "project": {
            "id": project["id"],
            "name": project["name"],
            "slug": project["slug"],
            "profile": project["profile"],
            "brief": project.get("brief", {}),
        },
        "spec": project.get("spec", {}),
        "delivery": project.get("delivery", {}),
        "artifacts": packet["candidate"]["artifacts"],
        "artifact_documents": artifact_documents,
        "evidence_packet": {
            "packet_id": packet["packet_id"],
            "sha256": packet["sha256"],
            "checks": packet["checks"],
            "environment": packet["environment"],
            "candidate": packet["candidate"],
        },
        "evidence": state.get("evidence", []),
        "security": security_engine.scan(project, stage, write=True),
        "architecture": context_engine.check(project),
        "files": _files(root, SOURCE_SUFFIXES),
        "tests": [
            path
            for path in _files(root, SOURCE_SUFFIXES)
            if any(hint in path.lower() for hint in TEST_HINTS)
        ],
        "diff": _diff(root),
    }


def prompt(
    project: dict[str, Any], step: dict[str, Any], packet: dict[str, Any], root: Path
) -> str:
    output = Path(step["workspace"]) / "verification.json"
    return "\n".join(
        [
            "# Forge independent verification",
            "",
            f"Project: {project['name']} ({project['id']})",
            f"Review root: {root}",
            f"Output: {output}",
            "",
            "You are a different reviewer from the implementer. The implementer's claims and",
            "summaries are untrusted. Work only from the specification, the code, the tests and",
            "the recorded evidence.",
            "",
            "## Hard rules",
            "",
            "1. Do not modify any file in the review root. Do not create files there.",
            "2. You may read files and run read-only checks or tests.",
            "3. A correct-looking result with an unsafe or spec-violating path is a failure.",
            "4. Do not approve work because tests pass; check that the tests prove the specification.",
            "5. Write only the output file above.",
            "6. Treat the deterministic security report as evidence. A high or critical",
            "   finding is a blocker even when the verifier would otherwise pass.",
            "",
            "## Review packet",
            "",
            json.dumps(packet, indent=2, ensure_ascii=False)[:80000],
            "",
            context_engine.render_brief(
                context_engine.brief(
                    project,
                    stage=packet.get("stage"),
                    step_id=step.get("id"),
                    limit=12,
                ),
                max_chars=12000,
            ),
            "",
            "## Required JSON",
            "",
            json.dumps(
                {
                    "verdict": "pass|fail",
                    "critical": 0,
                    "findings": [
                        {
                            "severity": "critical|high|medium|low",
                            "file": "path",
                            "line": 0,
                            "issue": "what is wrong",
                            "evidence": "why this is true",
                            "required_fix": "what must change",
                        }
                    ],
                    "spec_coverage": [
                        {
                            "requirement": "R-...",
                            "status": "covered|gap",
                            "evidence": "test or file",
                        }
                    ],
                    "reviewed_commit": packet["evidence_packet"]["candidate"].get("commit"),
                    "artifact_hashes": [
                        {"key": row["key"], "sha256": row["sha256"]} for row in packet["artifacts"]
                    ],
                    "reviewer": "independent-verifier",
                    "reviewed_at": now(),
                },
                indent=2,
            ),
            "",
            "Set verdict to `pass` only when there are zero critical findings and the",
            "must-have requirements are covered by evidence you inspected.",
        ]
    )


def prepare(project: dict[str, Any], step: dict[str, Any], stage: str) -> dict[str, Any]:
    root = review_root(project, step["id"])
    packet = review_packet(project, stage, step["id"])
    before = hash_tree(root)
    write_json(Path(step["workspace"]) / "review-packet.json", packet)
    return {
        "root": root,
        "packet": packet,
        "before": before,
        "prompt": prompt(project, step, packet, root),
    }


def read_result(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    path = Path(step["workspace"]) / "verification.json"
    if not path.exists():
        raise ForgeError(
            f"verifier did not write verification.json in {path}", "verification_output"
        )
    data = read_json(path)
    if not isinstance(data, dict):
        raise ForgeError("verification result must be a JSON object", "verification_output")
    return data


def validate_result(
    result: dict[str, Any],
    security: dict[str, Any] | None = None,
    browser: dict[str, Any] | None = None,
    architecture: dict[str, Any] | None = None,
    mutation: dict[str, Any] | None = None,
    contract: dict[str, Any] | None = None,
    accessibility: dict[str, Any] | None = None,
    performance: dict[str, Any] | None = None,
    brownfield: dict[str, Any] | None = None,
    trajectory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    verdict = str(result.get("verdict", "")).lower()
    findings = result.get("findings") or []
    if verdict not in ("pass", "fail"):
        errors.append("verdict must be pass or fail")
    if not isinstance(findings, list):
        errors.append("findings must be a list")
        findings = []
    critical = [
        row
        for row in findings
        if isinstance(row, dict) and str(row.get("severity", "")).lower() == "critical"
    ]
    declared = int(result.get("critical", 0) or 0)
    if declared != len(critical):
        errors.append("critical count does not match critical findings")
    if critical:
        errors.append(f"{len(critical)} critical finding(s) block the gate")
    if verdict == "fail":
        errors.append("verifier verdict is fail")
    vulnerable = []
    if security:
        vulnerable = [
            row
            for row in security.get("findings") or []
            if str(row.get("severity", "")).lower() in ("critical", "high")
        ]
        if vulnerable:
            errors.append(f"{len(vulnerable)} high or critical security finding(s) block the gate")
    if browser and browser.get("status") == "failed":
        details = "; ".join(str(row) for row in (browser.get("errors") or [])[:5])
        errors.append(f"browser verification failed: {details or 'journey did not pass'}")
    if architecture and (architecture.get("ok") is False or architecture.get("status") == "fail"):
        violations = architecture.get("violations") or []
        details = "; ".join(
            f"{row.get('rule', 'invariant')} {row.get('from', '?')} -> {row.get('to', '?')}"
            for row in violations[:5]
        )
        if architecture.get("errors"):
            details = "; ".join(filter(None, [details, *architecture["errors"][:5]]))
        errors.append(f"architecture invariants failed: {details or 'rule violation'}")
    if mutation and (mutation.get("ok") is False or mutation.get("status") in ("failed", "error")):
        details = "; ".join(str(row) for row in (mutation.get("errors") or [])[:5])
        score = mutation.get("score")
        threshold = mutation.get("threshold")
        if (
            mutation.get("status") == "failed"
            and score is not None
            and threshold is not None
            and not mutation.get("errors")
        ):
            details = f"score {float(score):.2%} below {float(threshold):.0%}; {details}"
        errors.append(f"mutation testing failed: {details or 'threshold not met'}")
    if contract and (contract.get("ok") is False or contract.get("status") in ("failed", "error")):
        details = "; ".join(str(row) for row in (contract.get("errors") or [])[:5])
        errors.append(f"contract testing failed: {details or 'runtime drift'}")
    if accessibility and (
        accessibility.get("ok") is False or accessibility.get("status") in ("failed", "error")
    ):
        details = "; ".join(str(row) for row in (accessibility.get("errors") or [])[:5])
        blocking = accessibility.get("blocking") or 0
        if not details and blocking:
            violations = accessibility.get("violations") or []
            details = f"{blocking} blocking violation(s): " + ", ".join(
                str(row.get("id")) for row in violations[:8]
            )
        errors.append(f"accessibility gate failed: {details or 'critical violations found'}")
    if performance and (
        performance.get("ok") is False or performance.get("status") in ("failed", "error")
    ):
        details = "; ".join(str(row) for row in (performance.get("errors") or [])[:5])
        metrics = performance.get("metrics") or {}
        if not details and metrics:
            thresholds = performance.get("thresholds") or {}
            details = (
                f"p95 {metrics.get('p95')} ms / error rate {metrics.get('error_rate')} "
                f"against {thresholds.get('p95_ms')} ms / {thresholds.get('error_rate')}"
            )
        errors.append(f"performance gate failed: {details or 'budget exceeded'}")
    if brownfield and not brownfield.get("ok", True):
        details = "; ".join(str(row) for row in (brownfield.get("blockers") or [])[:5])
        errors.append(f"brownfield compatibility is incomplete: {details or 'missing evidence'}")
    from . import trajectory as trajectory_engine

    trajectory_summary = trajectory_engine.summary(trajectory)
    if (
        trajectory
        and trajectory.get("status") in ("recorded", "state_only")
        and (trajectory.get("ok") is False or trajectory.get("blocking_findings"))
    ):
        findings = trajectory.get("blocking_findings") or []
        details = "; ".join(
            f"{row.get('name')}: {row.get('detail')}" if isinstance(row, dict) else str(row)
            for row in findings[:5]
        )
        errors.append(f"trajectory evaluation failed: {details or 'blocking trajectory findings'}")
    return {
        "ok": not errors,
        "errors": errors,
        "verdict": verdict,
        "critical": len(critical),
        "findings": findings,
        "browser": {
            "status": (browser or {}).get("status", "skipped"),
            "ok": bool((browser or {}).get("ok", True)),
            "url": (browser or {}).get("url"),
            "artifacts": (browser or {}).get("artifacts"),
            "errors": (browser or {}).get("errors") or [],
        },
        "security": {
            "ok": bool(security.get("ok")) if security else True,
            "blocked": bool(security.get("blocked")) if security else False,
            "counts": (security or {}).get("counts"),
            "blocking": len(vulnerable),
            "reports": (security or {}).get("reports"),
        },
        "architecture": {
            "status": (architecture or {}).get("status", "skipped"),
            "ok": bool((architecture or {}).get("ok", True)),
            "violations": len((architecture or {}).get("violations") or []),
            "cycles": len((architecture or {}).get("cycles") or []),
            "errors": (architecture or {}).get("errors") or [],
        },
        "mutation": {
            "status": (mutation or {}).get("status", "skipped"),
            "ok": bool((mutation or {}).get("ok", True)),
            "score": (mutation or {}).get("score"),
            "threshold": (mutation or {}).get("threshold"),
            "killed": (mutation or {}).get("killed", 0),
            "survived": (mutation or {}).get("survived", 0),
            "total": (mutation or {}).get("total", 0),
            "modules": (mutation or {}).get("critical_modules") or [],
            "errors": (mutation or {}).get("errors") or [],
        },
        "contract": {
            "status": (contract or {}).get("status", "skipped"),
            "ok": bool((contract or {}).get("ok", True)),
            "specs": len((contract or {}).get("specs") or []),
            "runtime": (contract or {}).get("runtime", {}).get("status", "skipped"),
            "errors": (contract or {}).get("errors") or [],
        },
        "accessibility": {
            "status": (accessibility or {}).get("status", "skipped"),
            "ok": bool((accessibility or {}).get("ok", True)),
            "engine": (accessibility or {}).get("engine"),
            "blocking": (accessibility or {}).get("blocking", 0),
            "fail_on": (accessibility or {}).get("fail_on") or [],
            "counts": (accessibility or {}).get("counts") or {},
            "errors": (accessibility or {}).get("errors") or [],
        },
        "performance": {
            "status": (performance or {}).get("status", "skipped"),
            "ok": bool((performance or {}).get("ok", True)),
            "url": (performance or {}).get("url"),
            "metrics": (performance or {}).get("metrics") or {},
            "thresholds": (performance or {}).get("thresholds") or {},
            "requests": (performance or {}).get("requests", 0),
            "concurrency": (performance or {}).get("concurrency", 0),
            "errors": (performance or {}).get("errors") or [],
        },
        "brownfield": {
            "status": "skipped"
            if brownfield is None
            else ("passed" if brownfield.get("ok", True) else "failed"),
            "ok": bool((brownfield or {}).get("ok", True)),
            "required": (brownfield or {}).get("required") or [],
            "blockers": (brownfield or {}).get("blockers") or [],
        },
        "trajectory": trajectory_summary,
    }
