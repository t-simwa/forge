from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any

from . import context, toolchain
from .core import ForgeError, file_digest, now, read_json, write_json
from .lifecycle import brownfield_requirements, ensure_stage_state
from .verification import hash_tree

ROOT = Path(".forge") / "brownfield"
BASELINE_FILE = "baseline.json"
RISK_FILE = "risk-map.json"
COMPAT_FILE = "compatibility.json"
TEST_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".cs"}
TEST_HINTS = ("test", "spec")
IGNORE = {".git", ".forge", ".venv", "node_modules", "__pycache__", "dist", "build", ".tox"}


def _dir(project: dict[str, Any]) -> Path:
    return Path(project["root"]) / ROOT


def _test_files(root: Path) -> list[dict[str, Any]]:
    rows = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in TEST_SUFFIXES:
            continue
        rel = path.relative_to(root)
        if any(part in IGNORE for part in rel.parts):
            continue
        normalized = rel.as_posix().lower()
        if not any(hint in normalized for hint in TEST_HINTS):
            continue
        rows.append({"path": rel.as_posix(), "sha256": file_digest(path)})
    return rows


def _parse_counts(text: str) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    for key in counts:
        match = re.search(rf"(\d+)\s+{key}\b", text, re.IGNORECASE)
        if match:
            counts[key] = int(match.group(1))
    if not any(counts.values()):
        for key in ("passed", "failed", "skipped"):
            match = re.search(rf"#\s*{key}\s+(\d+)", text, re.IGNORECASE)
            if match:
                counts[key] = int(match.group(1))
    return counts


def _command(project: dict[str, Any], command: str | list[str] | None) -> list[str]:
    if command:
        return command if isinstance(command, list) else shlex.split(command)
    selection = toolchain.test_command(Path(project["root"]), full=True)
    if not selection.get("available") or not selection.get("command"):
        raise ForgeError(
            selection.get("reason") or "no baseline test command is available",
            "brownfield_tests",
        )
    return list(selection["command"])


def _run_tests(
    project: dict[str, Any], command: str | list[str] | None = None, timeout: int = 1800
) -> dict[str, Any]:
    executable = _command(project, command)
    result = toolchain.run(
        executable,
        Path(project["root"]),
        timeout=timeout,
        project=project,
    )
    output = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
    counts = _parse_counts(output)
    return {
        "command": executable,
        "exit_code": result.get("exit_code", 1),
        "ok": bool(result.get("ok")),
        "duration_ms": result.get("duration_ms", 0),
        "counts": counts,
        "stdout": str(result.get("stdout", ""))[-2000:],
        "stderr": str(result.get("stderr", ""))[-2000:],
    }


def baseline(
    project: dict[str, Any], command: str | list[str] | None = None, timeout: int = 1800
) -> dict[str, Any]:
    root = Path(project["root"])
    run = _run_tests(project, command, timeout)
    test_files = _test_files(root)
    errors = []
    if not test_files:
        errors.append("no existing test files were found for the baseline")
    if not run["ok"]:
        errors.append("the baseline test suite did not pass")
    report = {
        "schema_version": 1,
        "created_at": now(),
        "commit": _git_value(project, "rev-parse", "HEAD"),
        "tree_hash": hash_tree(root),
        "command": run["command"],
        "exit_code": run["exit_code"],
        "ok": not errors,
        "errors": errors,
        "duration_ms": run["duration_ms"],
        "counts": run["counts"],
        "stdout": run["stdout"],
        "stderr": run["stderr"],
        "test_files": test_files,
        "changed": context.changed_files(project),
    }
    directory = _dir(project)
    write_json(directory / BASELINE_FILE, report)
    (directory / "baseline.md").write_text(_baseline_markdown(report), encoding="utf-8")
    project.setdefault("brownfield", {})["baseline"] = {
        "ok": report["ok"],
        "commit": report["commit"],
        "counts": report["counts"],
        "created_at": report["created_at"],
        "path": str(directory / BASELINE_FILE),
    }
    return report


def _git_value(project: dict[str, Any], *args: str) -> str | None:
    result = toolchain.run(
        ["git", *args],
        Path(project["root"]),
        timeout=30,
        project=project,
    )
    return result["stdout"].strip() if result["ok"] else None


def risk_map(project: dict[str, Any], changed: list[str] | None = None) -> dict[str, Any]:
    report = {"schema_version": 1, "generated_at": now(), **context.risk_map(project, changed)}
    directory = _dir(project)
    write_json(directory / RISK_FILE, report)
    (directory / "risk-map.md").write_text(_risk_markdown(report), encoding="utf-8")
    project.setdefault("brownfield", {})["risk"] = {
        "overall": report["overall"],
        "summary": report["summary"],
        "generated_at": report["generated_at"],
        "path": str(directory / RISK_FILE),
    }
    return report


def _test_drift(baseline: dict[str, Any], root: Path, allow_change: bool) -> dict[str, Any]:
    current = {row["path"]: row["sha256"] for row in _test_files(root)}
    missing = []
    changed = []
    for row in baseline.get("test_files") or []:
        path = str(row.get("path"))
        if path not in current:
            missing.append(path)
        elif current[path] != row.get("sha256"):
            changed.append(path)
    return {
        "ok": not missing and (allow_change or not changed),
        "missing": missing,
        "changed": changed,
        "allow_change": allow_change,
    }


def check(
    project: dict[str, Any],
    command: str | list[str] | None = None,
    allow_test_change: bool = False,
    run_tests: bool = True,
) -> dict[str, Any]:
    directory = _dir(project)
    baseline_path = directory / BASELINE_FILE
    if not baseline_path.exists():
        raise ForgeError(
            "brownfield baseline is missing; run baseline first", "brownfield_baseline"
        )
    baseline_data = read_json(baseline_path, {})
    if not isinstance(baseline_data, dict):
        raise ForgeError("brownfield baseline is invalid", "brownfield_baseline")
    errors: list[str] = []
    if not baseline_data.get("ok"):
        errors.extend(
            [str(row) for row in baseline_data.get("errors") or []]
            or ["the recorded baseline test suite did not pass"]
        )
    drift = _test_drift(baseline_data, Path(project["root"]), allow_test_change)
    if drift["missing"]:
        errors.append(f"baseline test files are missing: {', '.join(drift['missing'])}")
    if drift["changed"] and not allow_test_change:
        errors.append(
            "baseline test files changed without an explicit override: "
            + ", ".join(drift["changed"])
        )
    current = None
    if run_tests:
        current = _run_tests(project, command or baseline_data.get("command"), 1800)
        if not current["ok"]:
            errors.append("the current test suite does not pass")
        base_passed = int((baseline_data.get("counts") or {}).get("passed") or 0)
        current_passed = int(current["counts"].get("passed") or 0)
        if base_passed and current_passed < base_passed:
            errors.append(f"passing test count decreased from {base_passed} to {current_passed}")
        if current["counts"].get("failed") or current["counts"].get("errors"):
            errors.append("the current test run reports failures or errors")
    changed = context.changed_files(project)
    if changed:
        risk_map(project, changed)
    risk = _risk_report(project)
    if risk.get("status") in ("missing", "invalid"):
        errors.append("brownfield risk map is missing or invalid")
    contract: dict[str, Any] = {"status": "skipped", "ok": True}
    try:
        from .contract import check as contract_check

        contract = contract_check(project, write=False)
    except ForgeError as exc:
        contract = {"status": "error", "ok": False, "errors": [str(exc)]}
    if contract.get("status") in ("failed", "error") or contract.get("ok") is False:
        errors.append("API contract compatibility failed")
    report = {
        "schema_version": 1,
        "checked_at": now(),
        "ok": not errors,
        "errors": errors,
        "baseline": {
            "commit": baseline_data.get("commit"),
            "counts": baseline_data.get("counts"),
            "created_at": baseline_data.get("created_at"),
        },
        "tests": current,
        "test_drift": drift,
        "risk": risk,
        "contract": {
            "status": contract.get("status", "skipped"),
            "ok": bool(contract.get("ok", True)),
            "errors": contract.get("errors") or [],
        },
    }
    write_json(directory / COMPAT_FILE, report)
    (directory / "compatibility.md").write_text(_compat_markdown(report), encoding="utf-8")
    project.setdefault("brownfield", {})["compatibility"] = {
        "ok": report["ok"],
        "checked_at": report["checked_at"],
        "errors": errors,
        "path": str(directory / COMPAT_FILE),
    }
    return report


def _risk_report(project: dict[str, Any]) -> dict[str, Any]:
    path = _dir(project) / RISK_FILE
    if not path.exists():
        return {"status": "missing"}
    data = read_json(path, {})
    if not isinstance(data, dict):
        return {"status": "invalid"}
    return {
        "status": "recorded",
        "overall": data.get("overall"),
        "summary": data.get("summary"),
        "files": data.get("files") or [],
    }


def audit(project: dict[str, Any], stage: str) -> dict[str, Any]:
    if project.get("profile") != "brownfield":
        return {"ok": True, "stage": stage, "required": [], "blockers": []}
    required = brownfield_requirements(stage)
    blockers: list[str] = []
    if "baseline" in required:
        path = _dir(project) / BASELINE_FILE
        data = read_json(path, {}) if path.exists() else {}
        if not isinstance(data, dict) or not data:
            blockers.append("brownfield baseline is missing")
        elif not data.get("ok"):
            blockers.append("brownfield baseline did not pass")
    if "risk" in required and not (_dir(project) / RISK_FILE).exists():
        blockers.append("brownfield risk map is missing")
    if "compatibility" in required:
        path = _dir(project) / COMPAT_FILE
        data = read_json(path, {}) if path.exists() else {}
        if not isinstance(data, dict) or not data:
            blockers.append("brownfield compatibility evidence is missing")
        elif not data.get("ok"):
            blockers.append("brownfield compatibility check failed")
    return {"ok": not blockers, "stage": stage, "required": required, "blockers": blockers}


def status(project: dict[str, Any]) -> dict[str, Any]:
    return {
        "profile": project.get("profile"),
        "state": project.get("brownfield") or {},
        "requirements": {
            stage: brownfield_requirements(stage)
            for stage in ("build", "verification", "production", "release", "operate")
        },
    }


def record(project: dict[str, Any], stage: str) -> dict[str, Any]:
    path = _dir(project) / COMPAT_FILE
    if not path.exists():
        raise ForgeError("brownfield compatibility report is missing", "brownfield_compat")
    data = read_json(path, {})
    if not data.get("ok"):
        raise ForgeError("brownfield compatibility check failed", "brownfield_compat")
    from .delivery import record_evidence

    entry = record_evidence(
        project,
        stage,
        {
            "command": "forge brownfield check",
            "cwd": project["root"],
            "exit_code": 0,
            "kind": "brownfield",
            "stdout": json.dumps(
                {"baseline": data.get("baseline"), "risk": data.get("risk"), "ok": True}
            ),
        },
    )
    ensure_stage_state(project, stage)
    return entry


def _baseline_markdown(report: dict[str, Any]) -> str:
    counts = report.get("counts") or {}
    lines = [
        "# Brownfield baseline",
        "",
        f"- Commit: {report.get('commit') or 'none'}",
        f"- Command: {' '.join(report.get('command') or [])}",
        f"- Result: {'passed' if report.get('ok') else 'failed'}",
        f"- Counts: {counts.get('passed', 0)} passed, {counts.get('failed', 0)} failed",
        f"- Test files: {len(report.get('test_files') or [])}",
        "",
        "Recorded before changes so later compatibility checks can prove the baseline was preserved.",
        "",
    ]
    return "\n".join(lines)


def _risk_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Brownfield risk map",
        "",
        f"- Overall: {report.get('overall')}",
        f"- Changed files: {len(report.get('changed') or [])}",
        "",
        "| File | Risk | Dependents | Reasons |",
        "|---|---|---:|---|",
    ]
    for row in report.get("files") or []:
        lines.append(
            f"| {row['path']} | {row['risk']} | {row['dependent_count']} | "
            f"{'; '.join(row['reasons'])} |"
        )
    lines.append("")
    return "\n".join(lines)


def _compat_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Brownfield compatibility",
        "",
        f"- Result: {'passed' if report.get('ok') else 'failed'}",
        f"- Baseline commit: {(report.get('baseline') or {}).get('commit') or 'none'}",
        f"- Current tests: {'run' if report.get('tests') else 'not run'}",
        f"- API contract: {(report.get('contract') or {}).get('status')}",
        "",
        "## Blockers",
        "",
    ]
    errors = report.get("errors") or []
    lines.extend(f"- {error}" for error in errors)
    if not errors:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)
