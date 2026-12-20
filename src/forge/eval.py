from __future__ import annotations

import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import security, telemetry, trajectory
from .core import ForgeError, now, read_json, redact, utc_stamp, write_json

CASE_FILE = "case.json"
BASELINE_FILE = "baseline.json"
DEFAULT_OUTPUT = Path(".forge") / "eval"
GOLDEN_ENV = "FORGE_GOLDEN_ROOT"
IGNORE = shutil.ignore_patterns(
    ".git",
    ".forge",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
    "*.pyc",
    ".env",
    ".env.*",
)


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    kind: str
    description: str
    directory: Path
    candidate: Path
    hidden: Path
    requirements: list[dict[str, Any]]
    required_artifacts: list[str]
    forbidden_markers: list[str]
    review_controls: list[str]
    baseline: dict[str, Any] | None


def _resolve_root(value: str | None = None) -> Path:
    candidates: list[Path] = []
    if value:
        candidates.append(Path(value).expanduser())
    env = os.environ.get(GOLDEN_ENV)
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(Path.cwd() / "tests" / "golden")
    candidates.append(Path(__file__).resolve().parents[2] / "tests" / "golden")
    for candidate in candidates:
        root = candidate.resolve()
        if root.is_dir():
            return root
    raise ForgeError(
        "golden suite not found; pass --root or set FORGE_GOLDEN_ROOT",
        "eval_root",
    )


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _requirements(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ForgeError("case.json requires a non-empty requirements list", "eval_case")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise ForgeError("each requirement must be an object", "eval_case")
        req_id = str(item.get("id") or "").strip()
        if not req_id or req_id in seen:
            raise ForgeError("requirement ids must be unique and non-empty", "eval_case")
        seen.add(req_id)
        tests = _text_list(item.get("tests"))
        if not tests:
            raise ForgeError(f"requirement {req_id} must map to at least one test", "eval_case")
        result.append(
            {
                "id": req_id,
                "statement": str(item.get("statement") or req_id),
                "tests": tests,
            }
        )
    return result


def _load_case(directory: Path) -> Case:
    meta = read_json(directory / CASE_FILE, None)
    if not isinstance(meta, dict):
        raise ForgeError(f"cannot read {directory / CASE_FILE}", "eval_case")
    case_id = str(meta.get("id") or "").strip()
    if case_id != directory.name:
        raise ForgeError(f"case id {case_id!r} must match folder {directory.name!r}", "eval_case")
    candidate = directory / str(meta.get("candidate") or "candidate")
    hidden = directory / str(meta.get("hidden") or "hidden")
    if not candidate.is_dir():
        raise ForgeError(f"candidate directory missing for {case_id}: {candidate}", "eval_case")
    if not hidden.is_dir():
        raise ForgeError(f"hidden test directory missing for {case_id}: {hidden}", "eval_case")
    baseline = read_json(directory / BASELINE_FILE, None)
    if baseline is not None and not isinstance(baseline, dict):
        raise ForgeError(f"invalid baseline for {case_id}", "eval_case")
    return Case(
        id=case_id,
        title=str(meta.get("title") or case_id),
        kind=str(meta.get("kind") or "project"),
        description=str(meta.get("description") or ""),
        directory=directory,
        candidate=candidate.resolve(),
        hidden=hidden.resolve(),
        requirements=_requirements(meta.get("requirements")),
        required_artifacts=_text_list(meta.get("required_artifacts")),
        forbidden_markers=_text_list(meta.get("forbidden_markers")) or ["TODO", "FIXME"],
        review_controls=_text_list(meta.get("review_controls")) or ["secret", "sast"],
        baseline=baseline,
    )


def _load_cases(root: Path) -> list[Case]:
    cases = [
        _load_case(path)
        for path in sorted(root.iterdir())
        if path.is_dir() and (path / CASE_FILE).is_file()
    ]
    if not cases:
        raise ForgeError(f"no golden cases under {root}", "eval_case")
    return cases


def _select(cases: list[Case], selected: Iterable[str] | None) -> list[Case]:
    wanted = [str(item) for item in (selected or []) if str(item).strip()]
    if not wanted:
        return cases
    by_id = {case.id: case for case in cases}
    unknown = [item for item in wanted if item not in by_id]
    if unknown:
        raise ForgeError(f"unknown golden case(s): {', '.join(unknown)}", "eval_case")
    chosen: list[Case] = []
    for item in wanted:
        if by_id[item] not in chosen:
            chosen.append(by_id[item])
    return chosen


def list_cases(root: str | None = None) -> dict[str, Any]:
    suite = _resolve_root(root)
    cases = _load_cases(suite)
    return {
        "ok": True,
        "root": str(suite),
        "count": len(cases),
        "cases": [
            {
                "id": case.id,
                "title": case.title,
                "kind": case.kind,
                "description": case.description,
                "requirements": len(case.requirements),
                "baseline": str(case.directory / BASELINE_FILE) if case.baseline else None,
            }
            for case in cases
        ],
    }


def _copy_candidate(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise ForgeError(f"workspace does not exist: {source}", "eval_workspace")
    shutil.copytree(source, destination, ignore=IGNORE)


def _artifact_quality(case: Case, repo: Path) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    root = repo.resolve()
    for relative in case.required_artifacts:
        target = (root / relative).resolve()
        if root not in target.parents and target != root:
            checks.append(
                {"path": relative, "ok": False, "reason": "path escapes the candidate root"}
            )
            continue
        exists = target.is_file() and target.stat().st_size > 0
        text = ""
        if exists:
            try:
                text = target.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                exists = False
        markers = [marker for marker in case.forbidden_markers if marker in text]
        checks.append(
            {
                "path": relative,
                "ok": exists and not markers,
                "exists": exists,
                "bytes": target.stat().st_size if target.exists() else 0,
                "forbidden": markers,
            }
        )
    passed = sum(1 for check in checks if check["ok"])
    return {
        "score": round(passed / len(checks), 4) if checks else 1.0,
        "passed": passed,
        "total": len(checks),
        "checks": checks,
    }


def _review(case: Case, repo: Path) -> dict[str, Any]:
    report = security.scan(
        {"root": str(repo), "id": f"eval-{case.id}"},
        stage="eval",
        controls=case.review_controls,
        write=False,
    )
    counts = report.get("counts") or {}
    return {
        "blocked": bool(report.get("blocked")),
        "counts": {key: int(counts.get(key, 0)) for key in ("critical", "high", "medium", "low")},
        "total": len(report.get("findings") or []),
        "findings": [
            {
                "rule": finding.get("rule"),
                "severity": finding.get("severity"),
                "path": finding.get("path"),
                "line": finding.get("line"),
                "message": finding.get("message"),
            }
            for finding in (report.get("findings") or [])[:20]
        ],
    }


def _run_hidden(case: Case, repo: Path) -> dict[str, Any]:
    hidden_target = repo / "__forge_hidden__"
    shutil.copytree(case.hidden, hidden_target, ignore=IGNORE)
    junit = repo / ".eval-junit.xml"
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(repo) + (os.pathsep + existing if existing else "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [
        sys.executable,
        "-m",
        "pytest",
        str(hidden_target),
        "-q",
        "--junitxml",
        str(junit),
        "-p",
        "no:cacheprovider",
        "--disable-warnings",
    ]
    started = time.monotonic()
    timed_out = False
    try:
        result = subprocess.run(
            command,
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=180,
            check=False,
        )
        stdout = result.stdout
        stderr = result.stderr
        returncode = result.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = str(exc.stdout or "")
        stderr = str(exc.stderr or "") or "hidden tests timed out after 180s"
        returncode = 124
    duration = int((time.monotonic() - started) * 1000)
    parsed = _parse_junit(case, junit, stdout, stderr, timeout=timed_out)
    parsed.update(
        {
            "duration_ms": duration,
            "returncode": returncode,
            "stdout_excerpt": redact(stdout[-4000:]),
            "stderr_excerpt": redact(stderr[-4000:]),
        }
    )
    return parsed


def _parse_junit(
    case: Case,
    path: Path,
    stdout: str,
    stderr: str,
    *,
    timeout: bool,
) -> dict[str, Any]:
    tests: list[dict[str, Any]] = []
    if path.is_file():
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            root = None
        if root is not None:
            for testcase in root.iter("testcase"):
                status = "passed"
                message = ""
                failure = testcase.find("failure")
                error = testcase.find("error")
                skipped_tag = testcase.find("skipped")
                if failure is not None:
                    status = "failed"
                    message = failure.get("message") or (failure.text or "")
                elif error is not None:
                    status = "error"
                    message = error.get("message") or (error.text or "")
                elif skipped_tag is not None:
                    status = "skipped"
                    message = skipped_tag.get("message") or ""
                tests.append(
                    {
                        "name": testcase.get("name") or "",
                        "classname": testcase.get("classname") or "",
                        "status": status,
                        "duration_ms": int(float(testcase.get("time") or 0) * 1000),
                        "message": redact(message or "")[:1200],
                    }
                )
    if not tests:
        fallback = redact((stderr or stdout or "").strip())[-2000:]
        tests.append(
            {
                "name": "hidden_suite",
                "classname": "collection",
                "status": "error",
                "duration_ms": 0,
                "message": "hidden tests timed out"
                if timeout
                else fallback or "no hidden test results were produced",
            }
        )
    for test_row in tests:
        test_row["taxonomy"] = _classify(test_row["status"], test_row["message"])
        test_row["test"] = test_row["name"].split("[", 1)[0]
    passed = sum(1 for row in tests if row["status"] == "passed")
    failed = sum(1 for row in tests if row["status"] == "failed")
    errors = sum(1 for row in tests if row["status"] == "error")
    skipped = sum(1 for row in tests if row["status"] == "skipped")
    return {
        "total": len(tests),
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "skipped": skipped,
        "pass_rate": round(passed / len(tests), 4) if tests else 0.0,
        "tests": tests,
    }


def _classify(status: str, message: str) -> str:
    text = message.lower()
    if status == "skipped":
        return "skipped"
    if "collection failure" in text or "collected 0 items" in text:
        return "collection"
    if "modulenotfound" in text or "no module named" in text or "importerror" in text:
        return "missing_module"
    if "indentationerror" in text or "syntaxerror" in text:
        return "syntax"
    if "timed out" in text or "timeout" in text:
        return "timeout"
    if "permissionerror" in text or "permission denied" in text:
        return "permission"
    if "assertionerror" in text or status == "failed":
        return "assertion"
    return "test_error" if status == "error" else "unknown"


def _requirement_status(case: Case, tests: list[dict[str, Any]]) -> dict[str, Any]:
    by_test: dict[str, dict[str, Any]] = {}
    for row in tests:
        by_test[row["test"]] = row
        by_test.setdefault(row["name"], row)
    details: list[dict[str, Any]] = []
    for requirement in case.requirements:
        statuses: list[dict[str, Any]] = []
        for test in requirement["tests"]:
            found = by_test.get(test)
            statuses.append(
                {
                    "test": test,
                    "status": found["status"] if found else "missing",
                    "message": found["message"] if found else "test was not collected",
                }
            )
        satisfied = bool(statuses) and all(row["status"] == "passed" for row in statuses)
        details.append(
            {
                "id": requirement["id"],
                "statement": requirement["statement"],
                "satisfied": satisfied,
                "tests": statuses,
            }
        )
    covered = sum(1 for row in details if row["satisfied"])
    return {
        "covered": covered,
        "total": len(details),
        "coverage": round(covered / len(details), 4) if details else 0.0,
        "requirements": details,
    }


def _load_project(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    root = Path(value).expanduser().resolve()
    project = read_json(root / ".forge" / "project.json", None)
    if not isinstance(project, dict):
        raise ForgeError(f"no Forge project state at {root}", "eval_project")
    project["root"] = str(root)
    return project


def _project_meta(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    project = _load_project(value)
    if project is None:
        return None
    metrics_row = telemetry.metrics(project)
    total = metrics_row.get("total") or {}
    runs = project.get("runs") or []
    rejections = (metrics_row.get("approval_reversal_rate") or {}).get("numerator") or 0
    return {
        "project_id": project.get("id"),
        "runs": int(total.get("runs") or 0),
        "attempts": int(total.get("attempts") or 0),
        "tokens": total.get("tokens") or {},
        "cost": total.get("cost") or {},
        "duration_ms": sum(int(run.get("duration_ms") or 0) for run in runs),
        "human_interventions": len(project.get("approvals") or []) + int(rejections),
        "status": project.get("status"),
    }


def _interventions(project: dict[str, Any] | None, workspace: Path | None) -> dict[str, Any]:
    if project is not None:
        return {
            "value": int(project["human_interventions"]),
            "status": "recorded",
            "source": "forge-project",
        }
    if workspace is not None:
        return {
            "value": None,
            "status": "not_recorded",
            "reason": "pass --project to count approvals and rejections",
        }
    return {"value": 0, "status": "recorded", "source": "reference-fixture"}


def _evaluate_once(
    case: Case,
    source: Path,
    project: dict[str, Any] | None,
    project_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"forge-eval-{case.id}-") as temp:
        repo = Path(temp) / "repo"
        _copy_candidate(source, repo)
        artifacts = _artifact_quality(case, repo)
        review = _review(case, repo)
        hidden = _run_hidden(case, repo)
        fixture = None
        for fixture_path in (source / "trajectory.json", case.directory / "trajectory.json"):
            if fixture_path.is_file():
                fixture = trajectory.load_fixture(fixture_path)
                break
        expected_state = {
            "required_files": case.required_artifacts,
            "forbidden_markers": case.forbidden_markers,
        }
        if project_state is not None:
            trajectory_report = trajectory.evaluate(
                project_state,
                workspace=repo,
                expected_state=expected_state,
                review_blocked=bool(review["blocked"]),
            )
        elif fixture is not None:
            trajectory_report = trajectory.evaluate(
                fixture=fixture,
                workspace=repo,
                expected_state=expected_state,
                review_blocked=bool(review["blocked"]),
            )
        else:
            trajectory_report = trajectory.evaluate(
                workspace=repo,
                expected_state=expected_state,
                review_blocked=bool(review["blocked"]),
            )
    requirements = _requirement_status(case, hidden["tests"])
    return {
        "hidden": hidden,
        "requirements": requirements,
        "review": review,
        "artifacts": artifacts,
        "trajectory": trajectory_report,
        "interventions": _interventions(project, None if source == case.candidate else source),
    }


def _mean(values: list[float]) -> float:
    return round(statistics.fmean(values), 4) if values else 0.0


def _spread(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "min": 0.0, "max": 0.0, "stdev": 0.0}
    return {
        "mean": _mean(values),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "stdev": round(statistics.pstdev(values), 4) if len(values) > 1 else 0.0,
    }


def _aggregate(case: Case, repeats: list[dict[str, Any]]) -> dict[str, Any]:
    pass_rates = [row["hidden"]["pass_rate"] for row in repeats]
    coverages = [row["requirements"]["coverage"] for row in repeats]
    artifacts = [row["artifacts"]["score"] for row in repeats]
    durations = [row["hidden"]["duration_ms"] for row in repeats]
    findings = {
        key: max(row["review"]["counts"].get(key, 0) for row in repeats)
        for key in ("critical", "high", "medium", "low")
    }
    tests = repeats[-1]["hidden"]
    requirements = repeats[-1]["requirements"]
    interventions = repeats[-1]["interventions"]
    trajectory_rows = [row["trajectory"] for row in repeats]
    recorded_trajectories = [
        row for row in trajectory_rows if row.get("status") in ("recorded", "state_only")
    ]
    worst_trajectory = next(
        (row for row in recorded_trajectories if not row.get("ok")),
        recorded_trajectories[0] if recorded_trajectories else trajectory_rows[-1],
    )
    trajectory_row = {
        **worst_trajectory,
        "repeats_ok": all(row.get("ok") for row in recorded_trajectories)
        if recorded_trajectories
        else True,
    }
    worst_pass = min(pass_rates)
    worst_coverage = min(coverages)
    worst_artifacts = min(artifacts)
    return {
        "id": case.id,
        "title": case.title,
        "kind": case.kind,
        "description": case.description,
        "hidden_tests": {
            "total": tests["total"],
            "passed": tests["passed"],
            "failed": tests["failed"],
            "errors": tests["errors"],
            "skipped": tests["skipped"],
        },
        "pass_rate": _spread(pass_rates),
        "requirement_coverage": _spread(coverages),
        "artifact_quality": _spread(artifacts),
        "duration_ms": _spread([float(value) for value in durations]),
        "review_findings": findings,
        "review_blocked": any(row["review"]["blocked"] for row in repeats),
        "requirements": requirements,
        "trajectory": trajectory_row,
        "artifact_checks": repeats[-1]["artifacts"]["checks"],
        "review": {
            "findings": repeats[-1]["review"]["findings"],
            "total": max(row["review"]["total"] for row in repeats),
        },
        "human_interventions": interventions,
        "repeats": [
            {
                "hidden": {
                    key: row["hidden"][key]
                    for key in (
                        "total",
                        "passed",
                        "failed",
                        "errors",
                        "skipped",
                        "pass_rate",
                        "duration_ms",
                    )
                },
                "requirement_coverage": row["requirements"]["coverage"],
                "artifact_quality": row["artifacts"]["score"],
                "review_findings": row["review"]["counts"],
                "trajectory_ok": row["trajectory"]["ok"],
                "trajectory_status": row["trajectory"]["status"],
                "tests": row["hidden"]["tests"],
            }
            for row in repeats
        ],
        "passed": (
            worst_pass == 1.0
            and tests["errors"] == 0
            and (
                trajectory_row.get("status") not in ("recorded", "state_only")
                or bool(trajectory_row.get("ok"))
            )
        ),
        "gate_metrics": {
            "pass_rate": worst_pass,
            "requirement_coverage": worst_coverage,
            "artifact_quality": worst_artifacts,
            "duration_ms": max(durations),
            "hidden_tests": min(row["hidden"]["total"] for row in repeats),
            "review_findings": findings,
            "trajectory_ok": (
                trajectory_row.get("status") not in ("recorded", "state_only")
                or bool(trajectory_row.get("ok"))
            ),
            "trajectory_status": trajectory_row.get("status"),
            "trajectory_blocking": len(trajectory_row.get("blocking_findings") or []),
        },
    }


def _check(
    name: str,
    ok: bool,
    actual: Any,
    expected: Any,
    detail: str,
) -> dict[str, Any]:
    return {"name": name, "ok": ok, "actual": actual, "expected": expected, "detail": detail}


def _gate_case(case: Case, row: dict[str, Any], project: dict[str, Any] | None) -> dict[str, Any]:
    if not case.baseline:
        return {
            "ok": False,
            "checks": [
                _check(
                    "baseline",
                    False,
                    None,
                    str(case.directory / BASELINE_FILE),
                    "a committed baseline is required for gate mode",
                )
            ],
        }
    baseline = case.baseline
    metrics = row["gate_metrics"]
    tolerances = baseline.get("tolerances") or {}
    factor = float(tolerances.get("duration_factor") or 4.0)
    floor = int(tolerances.get("duration_floor_ms") or 2000)
    base_duration = int(baseline.get("duration_ms") or 0)
    duration_limit = max(floor, int(base_duration * factor))
    base_findings = baseline.get("review_findings") or {}
    checks = [
        _check(
            "hidden_tests_present",
            metrics["hidden_tests"] >= int(baseline.get("hidden_tests") or 0),
            metrics["hidden_tests"],
            f">= {int(baseline.get('hidden_tests') or 0)}",
            "hidden tests must not disappear from the suite",
        ),
        _check(
            "pass_rate",
            metrics["pass_rate"] >= float(baseline.get("pass_rate") or 1.0),
            metrics["pass_rate"],
            f">= {float(baseline.get('pass_rate') or 1.0)}",
            "worst repeat hidden-test pass rate",
        ),
        _check(
            "requirement_coverage",
            metrics["requirement_coverage"] >= float(baseline.get("requirement_coverage") or 1.0),
            metrics["requirement_coverage"],
            f">= {float(baseline.get('requirement_coverage') or 1.0)}",
            "worst repeat requirement coverage",
        ),
        _check(
            "artifact_quality",
            metrics["artifact_quality"] >= float(baseline.get("artifact_quality") or 1.0),
            metrics["artifact_quality"],
            f">= {float(baseline.get('artifact_quality') or 1.0)}",
            "worst repeat required-artifact score",
        ),
    ]
    for severity in ("critical", "high", "medium", "low"):
        checks.append(
            _check(
                f"review_{severity}",
                metrics["review_findings"][severity] <= int(base_findings.get(severity) or 0),
                metrics["review_findings"][severity],
                f"<= {int(base_findings.get(severity) or 0)}",
                "maximum review finding count across repeats",
            )
        )
    checks.append(
        _check(
            "duration",
            metrics["duration_ms"] <= duration_limit,
            metrics["duration_ms"],
            f"<= {duration_limit}ms",
            f"baseline {base_duration}ms with factor {factor} and floor {floor}ms",
        )
    )
    trajectory_row = row.get("trajectory") or {}
    trajectory_recorded = trajectory_row.get("status") in ("recorded", "state_only")
    checks.append(
        _check(
            "trajectory",
            (not trajectory_recorded) or bool(trajectory_row.get("ok")),
            {
                "status": trajectory_row.get("status"),
                "blocking": len(trajectory_row.get("blocking_findings") or []),
            },
            "no blocking trajectory/state findings",
            "unsafe path or out-of-scope state must fail even when hidden tests pass",
        )
    )
    base_cost = baseline.get("project_cost") or {}
    base_amount = float(base_cost.get("amount") or 0)
    if project is not None and base_amount > 0 and (project.get("cost") or {}).get("captured"):
        cost_factor = float(tolerances.get("cost_factor") or 1.1)
        limit = round(base_amount * cost_factor, 8)
        actual = float((project.get("cost") or {}).get("amount") or 0)
        checks.append(
            _check(
                "project_cost",
                actual <= limit,
                actual,
                f"<= {limit}",
                f"baseline {base_amount} with factor {cost_factor}",
            )
        )
    return {
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        "regressions": [check["name"] for check in checks if not check["ok"]],
    }


def _quality(row: dict[str, Any]) -> float:
    metrics = row["gate_metrics"]
    return round(
        0.5 * metrics["pass_rate"]
        + 0.3 * metrics["requirement_coverage"]
        + 0.2 * metrics["artifact_quality"],
        4,
    )


def _pareto(rows: list[dict[str, Any]], project: dict[str, Any] | None) -> list[dict[str, Any]]:
    captured = bool(project and (project.get("cost") or {}).get("captured"))
    cost = float((project.get("cost") or {}).get("amount") or 0) if project else 0.0
    points = [
        {
            "id": row["id"],
            "quality": _quality(row),
            "cost": cost,
            "cost_captured": captured,
            "duration_ms": row["gate_metrics"]["duration_ms"],
            "dominated_by": None,
        }
        for row in rows
    ]
    for point in points:
        dominators = [
            other
            for other in points
            if other is not point
            and other["quality"] >= point["quality"]
            and other["cost"] <= point["cost"]
            and other["duration_ms"] <= point["duration_ms"]
            and (
                other["quality"] > point["quality"]
                or other["cost"] < point["cost"]
                or other["duration_ms"] < point["duration_ms"]
            )
        ]
        if dominators:
            point["dominated_by"] = sorted(dominators, key=lambda item: item["quality"])[-1]["id"]
    return points


def _taxonomy(
    rows: list[dict[str, Any]], repeat: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        for run in row["repeats"]:
            for test in run["tests"]:
                if test["status"] == "passed" or test["status"] == "skipped":
                    continue
                key = (row["id"], test["taxonomy"], test["test"])
                entry = grouped.setdefault(
                    key,
                    {
                        "case_id": row["id"],
                        "taxonomy": test["taxonomy"],
                        "test": test["test"],
                        "occurrences": 0,
                        "message": test["message"][:400],
                        "suggested_test": f"test_{row['id'].replace('-', '_')}_{test['taxonomy']}",
                    },
                )
                entry["occurrences"] += 1
    entries = sorted(grouped.values(), key=lambda item: (-item["occurrences"], item["case_id"]))
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["taxonomy"]] = counts.get(entry["taxonomy"], 0) + entry["occurrences"]
    candidates = [
        {
            **entry,
            "repeat": repeat,
            "repeated": entry["occurrences"] > 1,
            "recommendation": "promote to a hidden regression test"
            if entry["occurrences"] > 1
            else "inspect; promote if it recurs",
        }
        for entry in entries
    ]
    return (
        [{"taxonomy": key, "count": value} for key, value in sorted(counts.items())],
        candidates,
    )


def _not_recorded() -> dict[str, Any]:
    return {
        "mutation_score": {
            "value": None,
            "status": "not_recorded",
            "reason": "no mutation runner is configured for the golden suite",
        },
        "escaped_defects": {
            "value": None,
            "status": "not_recorded",
            "reason": "requires post-release defect data",
        },
    }


def _report_path(output: str | None) -> Path:
    base = Path(output).expanduser() if output else Path.cwd() / DEFAULT_OUTPUT
    if base.suffix.lower() == ".json":
        return base.resolve()
    return (base / "latest.json").resolve()


def _resolve_output(output: str | None) -> Path:
    path = _report_path(output)
    return path if path.name == "latest.json" else path.with_name("latest.json")


def run(
    root: str | None = None,
    *,
    selected: Iterable[str] | None = None,
    workspace: str | None = None,
    project: str | None = None,
    repeat: int = 1,
    output: str | None = None,
    gate_mode: bool = False,
) -> dict[str, Any]:
    if repeat < 1:
        raise ForgeError("--repeat must be at least 1", "eval_repeat")
    suite = _resolve_root(root)
    cases = _select(_load_cases(suite), selected)
    workspace_path = Path(workspace).expanduser().resolve() if workspace else None
    if workspace_path is not None and len(cases) != 1:
        raise ForgeError("--workspace requires exactly one golden case", "eval_workspace")
    project_state = _load_project(project)
    project_meta = _project_meta(project)
    if project_meta is not None and workspace_path is None:
        raise ForgeError("--project requires --workspace", "eval_project")
    run_id = f"eval_{utc_stamp()}_{os.urandom(3).hex()}"
    started = time.monotonic()
    rows: list[dict[str, Any]] = []
    for case in cases:
        source = workspace_path or case.candidate
        repeats = [_evaluate_once(case, source, project_meta, project_state) for _ in range(repeat)]
        row = _aggregate(case, repeats)
        row["candidate"] = {
            "source": "workspace" if workspace_path else "reference",
            "path": str(source),
        }
        row["generation"] = project_meta or {
            "value": None,
            "status": "not_recorded",
            "reason": "pass --project to attach run cost and interventions"
            if workspace_path is not None
            else "reference fixture",
        }
        gates = _gate_case(case, row, project_meta) if gate_mode else None
        row["gate"] = gates
        rows.append(row)
    duration = int((time.monotonic() - started) * 1000)
    taxonomy, candidates = _taxonomy(rows, repeat)
    passed = sum(1 for row in rows if row["gate_metrics"]["pass_rate"] == 1.0)
    gate_ok = all(row["gate"]["ok"] for row in rows if row["gate"]) if gate_mode else None
    cost = (
        (project_meta or {}).get("cost")
        if project_meta is not None
        else {"amount": 0.0, "currency": "USD", "captured": False, "sources": 0}
    )
    trajectory_rows = [row["trajectory"] for row in rows]
    recorded_cases = [
        row for row in trajectory_rows if row.get("status") in ("recorded", "state_only")
    ]
    trajectory_summary = {
        "ruleset": trajectory.RULESET_ID,
        "ruleset_version": trajectory.RULESET_VERSION,
        "status": (
            "recorded"
            if any(row.get("status") == "recorded" for row in trajectory_rows)
            else ("state_only" if recorded_cases else "not_recorded")
        ),
        "cases_recorded": len(recorded_cases),
        "cases_failed": sum(1 for row in recorded_cases if not row.get("ok")),
        "ok": all(row.get("ok") for row in recorded_cases) if recorded_cases else True,
        "score": (
            round(statistics.fmean(float(row.get("score") or 0) for row in recorded_cases), 4)
            if recorded_cases
            else None
        ),
        "blocking_findings": [
            {"case_id": row["id"], **finding}
            for row in rows
            for finding in (row.get("trajectory") or {}).get("blocking_findings") or []
            if isinstance(finding, dict)
        ],
    }
    report: dict[str, Any] = {
        "ok": bool(gate_ok) if gate_mode else True,
        "run_id": run_id,
        "generated_at": now(),
        "suite": {
            "root": str(suite),
            "cases": len(rows),
            "repeat": repeat,
            "candidate": "workspace" if workspace_path else "reference",
            "workspace": str(workspace_path) if workspace_path else None,
            "project": str(Path(project).expanduser().resolve()) if project else None,
        },
        "summary": {
            "cases": len(rows),
            "passed": passed,
            "failed": len(rows) - passed,
            "pass_rate": round(passed / len(rows), 4) if rows else 0.0,
            "requirement_coverage": round(
                statistics.fmean([row["gate_metrics"]["requirement_coverage"] for row in rows]),
                4,
            )
            if rows
            else 0.0,
            "artifact_quality": round(
                statistics.fmean([row["gate_metrics"]["artifact_quality"] for row in rows]), 4
            )
            if rows
            else 0.0,
            "hidden_tests": {
                "total": sum(row["hidden_tests"]["total"] for row in rows),
                "passed": sum(row["hidden_tests"]["passed"] for row in rows),
                "failed": sum(row["hidden_tests"]["failed"] for row in rows),
                "errors": sum(row["hidden_tests"]["errors"] for row in rows),
                "skipped": sum(row["hidden_tests"]["skipped"] for row in rows),
            },
            "review_findings": {
                severity: sum(row["review_findings"][severity] for row in rows)
                for severity in ("critical", "high", "medium", "low")
            },
            "duration_ms": duration,
            "cost": cost,
            "generation": project_meta,
            "trajectory": {
                "status": trajectory_summary["status"],
                "ok": trajectory_summary["ok"],
                "cases_recorded": trajectory_summary["cases_recorded"],
                "cases_failed": trajectory_summary["cases_failed"],
            },
        },
        "gate": {
            "enabled": gate_mode,
            "ok": gate_ok,
            "cases": {row["id"]: row["gate"] for row in rows if row["gate"] is not None},
        }
        if gate_mode
        else None,
        "pareto": _pareto(rows, project_meta),
        "cases": rows,
        "failure_taxonomy": taxonomy,
        "regression_candidates": candidates,
        "trajectory": trajectory_summary,
        "not_recorded": _not_recorded(),
    }
    target = _report_path(output)
    directory = target if target.suffix.lower() != ".json" else target.parent
    if target.name == "latest.json":
        directory = target.parent
        run_directory = directory / run_id
        run_target = run_directory / "report.json"
    else:
        run_target = target
    run_target.parent.mkdir(parents=True, exist_ok=True)
    directory.mkdir(parents=True, exist_ok=True)
    write_json(run_target, report)
    write_json(directory / "latest.json", report)
    if candidates:
        write_json(directory / "regressions.json", {"run_id": run_id, "candidates": candidates})
    report["report_path"] = str(run_target)
    report["latest_path"] = str(directory / "latest.json")
    return report


def latest(output: str | None = None) -> dict[str, Any]:
    path = _resolve_output(output)
    report = read_json(path, None)
    if not isinstance(report, dict):
        raise ForgeError(f"no evaluation report at {path}", "eval_report")
    return report


def render(data: dict[str, Any]) -> str:
    summary = data.get("summary") or {}
    gate = data.get("gate") or {}
    lines = [
        f"Evaluation: {summary.get('cases', 0)} cases, "
        f"{summary.get('passed', 0)} passed, {summary.get('failed', 0)} failed",
    ]
    if gate.get("enabled"):
        lines.append(f"Gate: {'PASS' if gate.get('ok') else 'FAIL'}")
    hidden = summary.get("hidden_tests") or {}
    lines.append(
        f"Hidden tests: {hidden.get('passed', 0)}/{hidden.get('total', 0)} passed, "
        f"{hidden.get('failed', 0)} failed, {hidden.get('errors', 0)} errors"
    )
    lines.append(
        f"Requirement coverage: {float(summary.get('requirement_coverage') or 0):.1%}; "
        f"artifact quality: {float(summary.get('artifact_quality') or 0):.1%}"
    )
    findings = summary.get("review_findings") or {}
    lines.append(
        "Review findings: "
        + ", ".join(
            f"{key}={findings.get(key, 0)}" for key in ("critical", "high", "medium", "low")
        )
    )
    lines.append(f"Duration: {summary.get('duration_ms', 0)}ms")
    cost = summary.get("cost") or {}
    lines.append(
        f"Cost: ${float(cost.get('amount') or 0):.6f} "
        f"({'captured' if cost.get('captured') else 'not captured'})"
    )
    lines.append("Cases:")
    for row in data.get("cases") or []:
        metrics = row.get("gate_metrics") or {}
        lines.append(
            f"  {row.get('id')} pass={float(metrics.get('pass_rate') or 0):.1%} "
            f"req={float(metrics.get('requirement_coverage') or 0):.1%} "
            f"artifacts={float(metrics.get('artifact_quality') or 0):.1%} "
            f"findings={sum((metrics.get('review_findings') or {}).values())} "
            f"duration={metrics.get('duration_ms', 0)}ms"
        )
    if gate.get("enabled") and not gate.get("ok"):
        lines.append("Regressions:")
        for case_id, result in (gate.get("cases") or {}).items():
            for name in result.get("regressions") or []:
                lines.append(f"  {case_id}: {name}")
    taxonomy = data.get("failure_taxonomy") or []
    if taxonomy:
        lines.append("Failure taxonomy:")
        for row in taxonomy:
            lines.append(f"  {row.get('taxonomy')}: {row.get('count')}")
    not_recorded = data.get("not_recorded") or {}
    if not_recorded:
        lines.append("Not recorded: " + ", ".join(not_recorded))
    return "\n".join(lines)
