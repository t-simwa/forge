from __future__ import annotations

import ast
import fnmatch
import json
import posixpath
import re
from pathlib import Path
from typing import Any

from .core import ForgeError, now, read_json, write_json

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
SOURCE_SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".go",
    ".rs",
    ".java",
    ".cs",
}
ROOT_PREFIXES = {"src", "lib", "app", "pkg"}
CHECK_STAGES = {"build", "verification", "production", "release", "operate"}
RULES_FILE = "architecture-invariants.json"
SCHEMA_VERSION = 1
JS_PATTERN = re.compile(r"(?:from\s*|require\s*\(\s*)['\"]([^'\"]+)['\"]", re.MULTILINE)
GO_PATTERN = re.compile(r'import\s*(?:\((.*?)\)|"([^"]+)")', re.DOTALL)


def _rel(path: Path, root: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def _source_files(root: Path) -> list[Path]:
    return [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and path.suffix in SOURCE_SUFFIXES
        and not any(part in IGNORE for part in path.relative_to(root).parts)
    ]


def _module_names(rel: str) -> set[str]:
    path = Path(rel)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return set()
    names = {".".join(parts)}
    if parts[0] in ROOT_PREFIXES and len(parts) > 1:
        names.add(".".join(parts[1:]))
    return names


def _module_map(files: list[Path], root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in files:
        rel = _rel(path, root)
        for name in _module_names(rel):
            result.setdefault(name, rel)
    return result


def _python_targets(
    source: str, tree: ast.AST, modules: dict[str, str]
) -> list[tuple[str, str | None, int]]:
    targets: list[tuple[str, str | None, int]] = []
    seen: set[tuple[str, int]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = modules.get(alias.name)
                value = target or alias.name
                if (value, node.lineno) not in seen:
                    seen.add((value, node.lineno))
                    targets.append((value, alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            base = Path(source).parent.as_posix()
            if node.level:
                for _ in range(node.level - 1):
                    base = posixpath.dirname(base) or "."
                prefix = "" if base in ("", ".") else f"{base}/"
                module = node.module or ""
                candidates = [f"{prefix}{module}".strip("/")]
            else:
                module = node.module or ""
                candidates = [module] if module else []
            for alias in node.names:
                if alias.name == "*":
                    candidate_names = list(candidates)
                else:
                    candidate_names = [f"{candidates[0]}.{alias.name}", *candidates]
                for candidate in candidate_names:
                    module_name = candidate.replace("/", ".")
                    target = modules.get(module_name)
                    if target:
                        if (target, node.lineno) not in seen:
                            seen.add((target, node.lineno))
                            targets.append((target, module_name, node.lineno))
                        break
                else:
                    fallback = candidates[0].replace("/", ".") if candidates else ""
                    if fallback and (fallback, node.lineno) not in seen:
                        seen.add((fallback, node.lineno))
                        targets.append((fallback, fallback, node.lineno))
    return targets


def _relative_target(source: str, spec: str, files: set[str], suffixes: set[str]) -> str | None:
    base = posixpath.normpath(posixpath.join(posixpath.dirname(source), spec))
    candidates = [
        base,
        *[f"{base}{suffix}" for suffix in sorted(suffixes)],
        *[f"{base}/index{suffix}" for suffix in sorted(suffixes)],
    ]
    return next((candidate for candidate in candidates if candidate in files), None)


def _js_targets(source: str, text: str, files: set[str]) -> list[tuple[str, str | None, int]]:
    targets: list[tuple[str, str | None, int]] = []
    seen: set[tuple[str, int]] = set()
    for match in JS_PATTERN.finditer(text):
        spec = match.group(1)
        line = text.count("\n", 0, match.start()) + 1
        if spec.startswith("."):
            target = _relative_target(source, spec, files, {".ts", ".tsx", ".js", ".jsx"})
            value = target or spec
        else:
            value = spec
        if (value, line) not in seen:
            seen.add((value, line))
            targets.append((value, spec, line))
    return targets


def _go_targets(text: str) -> list[tuple[str, str | None, int]]:
    targets: list[tuple[str, str | None, int]] = []
    seen: set[tuple[str, int]] = set()
    for match in GO_PATTERN.finditer(text):
        body = match.group(1) or ""
        specs = re.findall(r'"([^"]+)"', body)
        if match.group(2):
            specs.append(match.group(2))
        line = text.count("\n", 0, match.start()) + 1
        for spec in specs:
            if (spec, line) not in seen:
                seen.add((spec, line))
                targets.append((spec, spec, line))
    return targets


def _imports(
    path: Path,
    root: Path,
    modules: dict[str, str],
    files: set[str],
) -> list[tuple[str, str | None, int]]:
    rel = _rel(path, root)
    if path.suffix == ".py":
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            return []
        return _python_targets(rel, tree, modules)
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix in {".ts", ".tsx", ".js", ".jsx"}:
        return _js_targets(rel, text, files)
    if path.suffix == ".go":
        return _go_targets(text)
    return []


def build_graph(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    if not root.exists():
        raise ForgeError(f"project root does not exist: {root}", "architecture_root")
    source_paths = _source_files(root)
    modules = _module_map(source_paths, root)
    files = {_rel(path, root) for path in source_paths}
    nodes = []
    edges = []
    external: set[str] = set()
    unresolved: set[str] = set()
    seen: set[tuple[str, str, str | None, int]] = set()
    for path in source_paths:
        source = _rel(path, root)
        imports = _imports(path, root, modules, files)
        nodes.append({"id": source, "imports": len(imports)})
        for target, module, line in imports:
            key = (source, target, module, line)
            if key in seen:
                continue
            seen.add(key)
            edges.append({"from": source, "to": target, "module": module, "line": line})
            if target not in files:
                if module and not module.startswith(".") and "/" not in module:
                    external.add(module)
                elif module and not target.startswith("."):
                    unresolved.add(module)
    return {
        "root": str(root),
        "nodes": nodes,
        "edges": edges,
        "external": sorted(external),
        "unresolved": sorted(unresolved),
    }


def _cycles(edges: list[dict[str, Any]], files: set[str]) -> list[list[str]]:
    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        if edge["to"] in files:
            adjacency.setdefault(edge["from"], []).append(edge["to"])
    seen: set[str] = set()
    active: set[str] = set()
    stack: list[str] = []
    found: list[list[str]] = []
    keys: set[tuple[str, ...]] = set()

    def visit(node: str) -> None:
        seen.add(node)
        active.add(node)
        stack.append(node)
        for neighbour in adjacency.get(node, []):
            if neighbour not in seen:
                visit(neighbour)
            elif neighbour in active:
                index = stack.index(neighbour)
                cycle = [*stack[index:], neighbour]
                key = tuple(sorted(cycle[:-1]))
                if key not in keys:
                    keys.add(key)
                    found.append(cycle)
        stack.pop()
        active.discard(node)

    for node in sorted(adjacency):
        if node not in seen:
            visit(node)
    return found


def _list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item]
    return []


def _matches(pattern: str, target: str, modules: dict[str, list[str]]) -> bool:
    if pattern in modules:
        return any(_matches(item, target, {}) for item in modules[pattern])
    if any(char in pattern for char in "*?[]") or "/" in pattern:
        return fnmatch.fnmatch(target, pattern)
    if target == pattern or target.startswith(pattern + "."):
        return True
    return f".{pattern}." in f".{target}."


def _validate_rules(
    data: Any,
) -> tuple[dict[str, list[str]], list[dict[str, Any]], bool, list[str]]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return {}, [], False, ["rules must be a JSON object"]
    modules: dict[str, list[str]] = {}
    raw_modules = data.get("modules") or {}
    if not isinstance(raw_modules, dict):
        errors.append("modules must be an object")
    else:
        for name, value in raw_modules.items():
            patterns = _list(value)
            if patterns:
                modules[str(name)] = patterns
    rules: list[dict[str, Any]] = []
    raw_rules = data.get("rules") or []
    if not isinstance(raw_rules, list):
        errors.append("rules must be a list")
        raw_rules = []
    for index, row in enumerate(raw_rules):
        if not isinstance(row, dict):
            errors.append(f"rule {index} must be an object")
            continue
        rule_id = str(row.get("id") or f"rule-{index + 1}")
        sources = _list(row.get("from"))
        deny = _list(row.get("deny"))
        allow = _list(row.get("allow"))
        if not sources:
            errors.append(f"{rule_id}: from is required")
            continue
        if not deny and not allow:
            errors.append(f"{rule_id}: deny or allow is required")
            continue
        rules.append(
            {
                "id": rule_id,
                "from": sources,
                "deny": deny,
                "allow": allow,
                "reason": str(row.get("reason") or ""),
            }
        )
    forbid_cycles = bool(data.get("forbid_cycles"))
    return modules, rules, forbid_cycles, errors


def _rules_path(project: dict[str, Any], rules_file: str | Path | None = None) -> Path | None:
    if rules_file:
        return Path(rules_file)
    root = Path(project["root"])
    for candidate in (root / RULES_FILE, root / ".forge" / RULES_FILE):
        if candidate.exists():
            return candidate
    return None


def check(
    project: dict[str, Any], rules_file: str | Path | None = None, write: bool = True
) -> dict[str, Any]:
    path = _rules_path(project, rules_file)
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "checked_at": now(),
        "rules_path": str(path) if path else None,
        "modules": {},
        "rules": [],
        "forbid_cycles": False,
        "violations": [],
        "cycles": [],
        "errors": [],
        "warnings": [],
    }
    if not path:
        report.update(
            {
                "ok": True,
                "status": "skipped",
                "files": 0,
                "edges": 0,
                "warnings": [f"no {RULES_FILE} declared"],
            }
        )
        if write:
            root = Path(project["root"]) / ".forge" / "architecture"
            write_json(root / "report.json", report)
        return report
    try:
        data = read_json(path)
    except ForgeError as exc:
        data = None
        report["errors"].append(str(exc))
    modules, rules, forbid_cycles, errors = _validate_rules(data)
    report["modules"] = modules
    report["rules"] = rules
    report["forbid_cycles"] = forbid_cycles
    report["errors"].extend(errors)
    graph = build_graph(project)
    files = {row["id"] for row in graph["nodes"]}
    for edge in graph["edges"]:
        target = edge["to"]
        module = edge["module"] or ""
        for rule in rules:
            if not any(_matches(item, edge["from"], modules) for item in rule["from"]):
                continue
            allowed = any(_matches(item, target, modules) for item in rule["allow"])
            denied = any(_matches(item, target, modules) for item in rule["deny"])
            module_denied = any(_matches(item, module, modules) for item in rule["deny"])
            module_allowed = any(_matches(item, module, modules) for item in rule["allow"])
            if rule["allow"] and not (allowed or module_allowed):
                report["violations"].append(
                    {
                        "rule": rule["id"],
                        "kind": "outside-allow",
                        "from": edge["from"],
                        "to": target,
                        "module": module,
                        "line": edge["line"],
                        "reason": rule["reason"],
                    }
                )
            elif denied or module_denied:
                report["violations"].append(
                    {
                        "rule": rule["id"],
                        "kind": "denied",
                        "from": edge["from"],
                        "to": target,
                        "module": module,
                        "line": edge["line"],
                        "reason": rule["reason"],
                    }
                )
    if forbid_cycles:
        report["cycles"] = _cycles(graph["edges"], files)
        for cycle in report["cycles"]:
            report["violations"].append(
                {
                    "rule": "cycles",
                    "kind": "cycle",
                    "from": cycle[0],
                    "to": cycle[-2],
                    "path": cycle,
                    "reason": "cyclic dependency",
                }
            )
    report["files"] = len(graph["nodes"])
    report["edges"] = len(graph["edges"])
    report["external"] = graph["external"]
    report["unresolved"] = graph["unresolved"]
    report["ok"] = not report["violations"] and not report["errors"]
    report["status"] = "pass" if report["ok"] else "fail"
    if write:
        write_json(Path(project["root"]) / ".forge" / "architecture" / "report.json", report)
    return report


def require(
    project: dict[str, Any], stage: str | None = None, rules_file: str | Path | None = None
) -> dict[str, Any]:
    if stage and stage not in CHECK_STAGES:
        return {"ok": True, "status": "not-applicable"}
    report = check(project, rules_file)
    if not report["ok"]:
        details = "; ".join(
            f"{row['rule']} {row['from']} -> {row['to']}" for row in report["violations"][:5]
        )
        if report["errors"]:
            details = (details + "; " if details else "") + "; ".join(report["errors"][:5])
        raise ForgeError(f"architecture invariants failed: {details}", "architecture")
    return report


def record(project: dict[str, Any], stage: str, report: dict[str, Any]) -> dict[str, Any]:
    from .delivery import record_evidence

    return record_evidence(
        project,
        stage,
        {
            "command": "forge invariant",
            "cwd": project["root"],
            "exit_code": 0 if report["ok"] else 2,
            "stdout": json.dumps(
                {
                    "status": report["status"],
                    "files": report.get("files", 0),
                    "edges": report.get("edges", 0),
                    "violations": report.get("violations", []),
                    "cycles": report.get("cycles", []),
                    "errors": report.get("errors", []),
                },
                indent=2,
            )[:8000],
            "stderr": "",
            "kind": "architecture",
        },
    )
