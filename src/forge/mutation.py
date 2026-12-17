from __future__ import annotations

import ast
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .core import ForgeError, now, read_json, redact, write_json
from .stacks import commands as stack_commands

RULES_FILE = "mutation.json"
DEFAULT_THRESHOLD = 0.75
DEFAULT_MAX_MUTANTS = 50
CHECK_STAGES = {"build", "verification", "production", "release", "operate"}
REPORT_DIR = Path(".forge") / "mutation"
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

COMPARE_REPLACEMENTS = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}
BINOP_REPLACEMENTS = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Div,
    ast.Mod: ast.Add,
}
BOOLOP_REPLACEMENTS = {ast.And: ast.Or, ast.Or: ast.And}


def _ignore(_directory: str, names: list[str]) -> set[str]:
    return {
        name for name in names if name in IGNORE or name.endswith(".pyc") or name.startswith(".env")
    }


def _rules_path(project: dict[str, Any], value: str | Path | None = None) -> Path | None:
    root = Path(project["root"])
    if value:
        path = Path(value)
        return path if path.is_absolute() else root / path
    for candidate in (root / RULES_FILE, root / ".forge" / RULES_FILE):
        if candidate.exists():
            return candidate
    return None


def _load(project: dict[str, Any], value: str | Path | None = None) -> dict[str, Any]:
    path = _rules_path(project, value)
    if path is None:
        return {
            "configured": False,
            "path": None,
            "critical_modules": [],
            "threshold": DEFAULT_THRESHOLD,
            "max_mutants": DEFAULT_MAX_MUTANTS,
            "test_command": [],
            "errors": [],
        }
    if not path.exists():
        return {
            "configured": True,
            "path": str(path),
            "critical_modules": [],
            "threshold": DEFAULT_THRESHOLD,
            "max_mutants": DEFAULT_MAX_MUTANTS,
            "test_command": [],
            "errors": [f"mutation rules file does not exist: {path}"],
        }
    try:
        data = read_json(path)
    except ForgeError as exc:
        return {
            "configured": True,
            "path": str(path),
            "critical_modules": [],
            "threshold": DEFAULT_THRESHOLD,
            "max_mutants": DEFAULT_MAX_MUTANTS,
            "test_command": [],
            "errors": [str(exc)],
        }
    errors: list[str] = []
    if not isinstance(data, dict):
        errors.append("mutation rules must be a JSON object")
        data = {}
    modules = data.get("critical_modules") or data.get("modules") or []
    if not isinstance(modules, list) or not modules:
        errors.append("critical_modules must be a non-empty list")
        modules = []
    modules = [str(value).replace("\\", "/") for value in modules if str(value).strip()]
    if not modules:
        errors.append("critical_modules must be a non-empty list")
    threshold = data.get("threshold", DEFAULT_THRESHOLD)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        errors.append("threshold must be a number")
        threshold = DEFAULT_THRESHOLD
    if not 0 <= threshold <= 1:
        errors.append("threshold must be between 0 and 1")
    max_mutants = data.get("max_mutants", DEFAULT_MAX_MUTANTS)
    try:
        max_mutants = int(max_mutants)
    except (TypeError, ValueError):
        errors.append("max_mutants must be an integer")
        max_mutants = DEFAULT_MAX_MUTANTS
    if max_mutants < 1:
        errors.append("max_mutants must be at least 1")
        max_mutants = DEFAULT_MAX_MUTANTS
    test_command = data.get("test_command") or []
    if isinstance(test_command, str):
        test_command = shlex.split(test_command, posix=(os.name != "nt"))
    if test_command and not isinstance(test_command, list):
        errors.append("test_command must be a string or list")
        test_command = []
    return {
        "configured": True,
        "path": str(path),
        "critical_modules": modules,
        "threshold": threshold,
        "max_mutants": max_mutants,
        "test_command": [str(value) for value in test_command],
        "errors": errors,
    }


def _resolve_modules(root: Path, patterns: list[str]) -> tuple[list[str], list[str]]:
    modules: set[str] = set()
    errors: list[str] = []
    for pattern in patterns:
        if Path(pattern).is_absolute():
            errors.append(f"critical module must be relative: {pattern}")
            continue
        candidates = (
            list(root.glob(pattern)) if any(char in pattern for char in "*?[") else [root / pattern]
        )
        matched = False
        pattern_error = False
        for path in candidates:
            if not path.is_file():
                continue
            try:
                resolved = path.resolve()
                resolved.relative_to(root.resolve())
            except (OSError, ValueError):
                errors.append(f"critical module is outside the project: {pattern}")
                pattern_error = True
                continue
            if path.suffix != ".py":
                errors.append(f"critical module must be Python: {pattern}")
                pattern_error = True
                continue
            rel = str(resolved.relative_to(root.resolve())).replace("\\", "/")
            if any(part in {"tests", "test", "__tests__"} for part in Path(rel).parts[:-1]):
                errors.append(f"critical module cannot be a test file: {rel}")
                pattern_error = True
                continue
            modules.add(rel)
            matched = True
        if not matched and not pattern_error:
            errors.append(f"critical module did not match a file: {pattern}")
    return sorted(modules), errors


def _command(root: Path, configured: list[str]) -> list[str]:
    command = list(configured)
    if not command:
        item = next((row for row in stack_commands(root) if row["label"] == "test"), None)
        if item and item.get("available"):
            command = list(item["command"])
    if command and command[0] in ("python", "python3", "py"):
        command[0] = sys.executable
    return command


def _candidate_nodes(source: str, limit: int) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    rows: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for index, operator in enumerate(node.ops):
                compare_replacement = COMPARE_REPLACEMENTS.get(type(operator))
                if compare_replacement:
                    rows.append(
                        {
                            "kind": "compare",
                            "line": node.lineno,
                            "column": node.col_offset,
                            "index": index,
                            "original": type(operator).__name__,
                            "replacement": compare_replacement.__name__,
                        }
                    )
        elif isinstance(node, ast.BinOp):
            binop_replacement = BINOP_REPLACEMENTS.get(type(node.op))
            if binop_replacement:
                rows.append(
                    {
                        "kind": "binop",
                        "line": node.lineno,
                        "column": node.col_offset,
                        "index": 0,
                        "original": type(node.op).__name__,
                        "replacement": binop_replacement.__name__,
                    }
                )
        elif isinstance(node, ast.BoolOp):
            boolop_replacement = BOOLOP_REPLACEMENTS.get(type(node.op))
            if boolop_replacement:
                rows.append(
                    {
                        "kind": "boolop",
                        "line": node.lineno,
                        "column": node.col_offset,
                        "index": 0,
                        "original": type(node.op).__name__,
                        "replacement": boolop_replacement.__name__,
                    }
                )
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            rows.append(
                {
                    "kind": "not",
                    "line": node.lineno,
                    "column": node.col_offset,
                    "index": 0,
                    "original": "Not",
                    "replacement": "operand",
                }
            )
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            rows.append(
                {
                    "kind": "constant",
                    "line": node.lineno,
                    "column": node.col_offset,
                    "index": 0,
                    "original": str(node.value),
                    "replacement": str(not node.value),
                }
            )
    rows.sort(key=lambda row: (row["line"], row["column"], row["kind"], row["index"]))
    return rows[:limit]


def _same(node: ast.AST, candidate: dict[str, Any], kind: str) -> bool:
    return (
        candidate["kind"] == kind
        and getattr(node, "lineno", None) == candidate["line"]
        and getattr(node, "col_offset", None) == candidate["column"]
    )


def _mutate(source: str, candidate: dict[str, Any]) -> str:
    tree = ast.parse(source)

    class Transformer(ast.NodeTransformer):
        done = False

        def visit_Compare(self, node: ast.Compare) -> ast.AST:
            if not self.done and _same(node, candidate, "compare"):
                index = candidate["index"]
                if index < len(node.ops):
                    ops = list(node.ops)
                    ops[index] = COMPARE_REPLACEMENTS[type(ops[index])]()
                    node.ops = ops
                    self.done = True
                    return node
            return self.generic_visit(node)

        def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
            if not self.done and _same(node, candidate, "binop"):
                node.op = BINOP_REPLACEMENTS[type(node.op)]()
                self.done = True
                return node
            return self.generic_visit(node)

        def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
            if not self.done and _same(node, candidate, "boolop"):
                node.op = BOOLOP_REPLACEMENTS[type(node.op)]()
                self.done = True
                return node
            return self.generic_visit(node)

        def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
            if not self.done and _same(node, candidate, "not"):
                self.done = True
                return node.operand
            return self.generic_visit(node)

        def visit_Constant(self, node: ast.Constant) -> ast.AST:
            if (
                not self.done
                and _same(node, candidate, "constant")
                and isinstance(node.value, bool)
            ):
                node.value = not node.value
                self.done = True
                return node
            return node

    transformed = Transformer().visit(tree)
    if candidate["kind"] == "not":
        ast.fix_missing_locations(transformed)
    return ast.unparse(transformed) + "\n"


def _windows_command(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = shutil.which(command[0])
    if executable and Path(executable).suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", executable, *command[1:]]
    return command


def _run(command: list[str], cwd: Path, timeout: int) -> dict[str, Any]:
    started = time.monotonic()
    try:
        result = subprocess.run(
            _windows_command(command),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return {
            "exit_code": result.returncode,
            "stdout": redact(result.stdout[-4000:]),
            "stderr": redact(result.stderr[-4000:]),
            "timed_out": False,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
    except FileNotFoundError as exc:
        return {
            "exit_code": 127,
            "stdout": "",
            "stderr": redact(f"{command[0]} not found: {exc}"),
            "timed_out": False,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": 124,
            "stdout": "",
            "stderr": f"mutation test timed out after {timeout}s",
            "timed_out": True,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }


def _report(
    project: dict[str, Any],
    config: dict[str, Any],
    status: str,
    errors: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "checked_at": now(),
        "root": str(project["root"]),
        "rules_path": config.get("path"),
        "configured": bool(config.get("configured")),
        "status": status,
        "ok": status in ("passed", "skipped"),
        "critical_modules": config.get("critical_modules", []),
        "threshold": config.get("threshold", DEFAULT_THRESHOLD),
        "max_mutants": config.get("max_mutants", DEFAULT_MAX_MUTANTS),
        "test_command": config.get("test_command", []),
        "score": None,
        "killed": 0,
        "survived": 0,
        "total": 0,
        "mutants": [],
        "errors": errors or [],
        "duration_ms": 0,
    }


def check(
    project: dict[str, Any],
    rules_file: str | Path | None = None,
    write: bool = True,
    runner: Callable[[list[str], Path, int], dict[str, Any]] | None = None,
    timeout: int = 300,
) -> dict[str, Any]:
    started = time.monotonic()
    config = _load(project, rules_file)
    report = _report(project, config, "skipped")
    if not config["configured"]:
        report["reason"] = "no mutation rules declared"
        if write:
            write_json(Path(project["root"]) / REPORT_DIR / "report.json", report)
        return report
    if config["errors"]:
        report["status"] = "error"
        report["ok"] = False
        report["errors"] = list(config["errors"])
        if write:
            write_json(Path(project["root"]) / REPORT_DIR / "report.json", report)
        return report
    root = Path(project["root"])
    modules, errors = _resolve_modules(root, config["critical_modules"])
    if errors:
        report["status"] = "error"
        report["ok"] = False
        report["errors"] = errors
        if write:
            write_json(root / REPORT_DIR / "report.json", report)
        return report
    command = _command(root, config["test_command"])
    report["test_command"] = command
    if not command:
        report["status"] = "error"
        report["ok"] = False
        report["errors"] = ["no test command is defined for mutation testing"]
        if write:
            write_json(root / REPORT_DIR / "report.json", report)
        return report

    execute = runner or _run
    workspace = Path(tempfile.mkdtemp(prefix="forge-mutation-"))
    copy_root = workspace / "project"
    try:
        try:
            shutil.copytree(root, copy_root, ignore=_ignore)
        except OSError as exc:
            report["status"] = "error"
            report["ok"] = False
            report["errors"] = [f"cannot prepare the mutation workspace: {exc}"]
            return _finish(report, root, write, started)
        baseline = execute(command, copy_root, timeout)
        if baseline["exit_code"] != 0:
            report["status"] = "failed"
            report["ok"] = False
            report["baseline"] = baseline
            report["errors"] = ["the baseline test suite failed before mutation testing"]
            return _finish(report, root, write, started)
        remaining = int(config["max_mutants"])
        for relative in modules:
            if remaining < 1:
                break
            source_path = copy_root / relative
            try:
                original = source_path.read_text(encoding="utf-8")
                candidates = _candidate_nodes(original, remaining)
            except (OSError, SyntaxError) as exc:
                report["errors"].append(f"cannot read or parse {relative}: {exc}")
                continue
            remaining -= len(candidates)
            if not candidates:
                report["errors"].append(f"no mutable logic found in {relative}")
                continue
            for candidate in candidates:
                row = {
                    **candidate,
                    "module": relative,
                    "status": "error",
                    "duration_ms": 0,
                }
                try:
                    mutated = _mutate(original, candidate)
                    source_path.write_text(mutated, encoding="utf-8")
                    result = execute(command, copy_root, timeout)
                    row.update(
                        {
                            "status": "killed" if result["exit_code"] != 0 else "survived",
                            "exit_code": result["exit_code"],
                            "timed_out": bool(result.get("timed_out")),
                            "duration_ms": result.get("duration_ms", 0),
                        }
                    )
                except (OSError, SyntaxError, KeyError) as exc:
                    row["error"] = str(exc)
                finally:
                    source_path.write_text(original, encoding="utf-8")
                report["mutants"].append(row)
        report["total"] = len(report["mutants"])
        report["killed"] = sum(row["status"] == "killed" for row in report["mutants"])
        report["survived"] = sum(row["status"] == "survived" for row in report["mutants"])
        if report["total"]:
            report["score"] = round(report["killed"] / report["total"], 4)
        if report["errors"]:
            report["status"] = "failed"
        elif not report["total"]:
            report["status"] = "failed"
            report["errors"].append("no mutants were produced")
        elif float(report["score"]) < float(config["threshold"]):
            report["status"] = "failed"
            report["errors"].append(
                f"mutation score {report['score']:.2%} is below the {config['threshold']:.0%} threshold"
            )
        else:
            report["status"] = "passed"
        report["ok"] = report["status"] == "passed"
        return _finish(report, root, write, started)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def _finish(report: dict[str, Any], root: Path, write: bool, started: float) -> dict[str, Any]:
    report["duration_ms"] = round((time.monotonic() - started) * 1000)
    if write:
        write_json(root / REPORT_DIR / "report.json", report)
    return report


def require(
    project: dict[str, Any], stage: str | None = None, rules_file: str | Path | None = None
) -> dict[str, Any]:
    if stage and stage not in CHECK_STAGES:
        return {"ok": True, "status": "not-applicable"}
    report = check(project, rules_file, write=False)
    if report["status"] in ("failed", "error"):
        details = "; ".join(report.get("errors", [])[:5])
        raise ForgeError(f"mutation testing failed: {details or 'threshold not met'}", "mutation")
    return report


def latest(project: dict[str, Any]) -> dict[str, Any] | None:
    try:
        value = read_json(Path(project["root"]) / REPORT_DIR / "report.json", None)
    except ForgeError:
        return None
    return value if isinstance(value, dict) else None
