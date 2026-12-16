from __future__ import annotations

import ast
import contextlib
import fnmatch
import json
import posixpath
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from . import compression, workspace
from .core import ForgeError, atomic_write, now, read_json, write_json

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
DOC_SUFFIXES = {".md", ".markdown", ".rst", ".txt", ".html", ".htm"}
DOC_IGNORE = set(IGNORE) | {"site-packages", ".idea", ".vscode"}
MAX_DOC_BYTES = 1_000_000
CONTEXT_SCHEMA_VERSION = 1
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "with",
}
TEST_DIRS = {
    "test",
    "tests",
    "spec",
    "specs",
    "e2e",
    "integration",
    "integration_tests",
    "__tests__",
}
TEST_CONFIG_NAMES = {
    "pyproject.toml",
    "setup.cfg",
    "setup.py",
    "requirements.txt",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "go.mod",
    "go.sum",
    "cargo.toml",
    "cargo.lock",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "tox.ini",
    "pytest.ini",
    "conftest.py",
    "jest.config.js",
    "jest.config.ts",
    "vitest.config.js",
    "vitest.config.ts",
}
JS_SYMBOL_PATTERNS = [
    (re.compile(r"\b(?:export\s+)?(?:default\s+)?class\s+([A-Za-z_$][\w$]*)"), "class"),
    (
        re.compile(r"\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)"),
        "function",
    ),
    (
        re.compile(
            r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
            r"(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
        ),
        "function",
    ),
    (
        re.compile(r"\b(?:export\s+)?(?:interface|type|enum)\s+([A-Za-z_$][\w$]*)"),
        "type",
    ),
]
GO_SYMBOL_PATTERN = re.compile(r"^\s*(?:func|type)\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", re.MULTILINE)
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


def _is_test_path(rel: str) -> bool:
    path = Path(rel)
    parts = [part.lower() for part in path.parts]
    if any(part in TEST_DIRS for part in parts[:-1]):
        return True
    name = path.name.lower()
    stem = path.stem.lower()
    if stem == "test" or stem.startswith("test_") or stem.endswith("_test"):
        return True
    if stem.startswith("spec_") or ".test." in name or ".spec." in name:
        return True
    return any(name.endswith(suffix) for suffix in ("test.java", "tests.cs"))


def test_files(project: dict[str, Any]) -> list[str]:
    root = Path(project["root"])
    return [_rel(path, root) for path in _source_files(root) if _is_test_path(_rel(path, root))]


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


def _with_workspace(project: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    ws = workspace.check(project, write=False)
    if ws.get("status") == "skipped":
        report["workspace"] = {"ok": True, "status": "skipped"}
        return report
    report["workspace"] = ws
    if not ws.get("ok"):
        for row in ws.get("violations") or []:
            item = dict(row)
            item["workspace"] = True
            report["violations"].append(item)
        for error in ws.get("errors") or []:
            report["errors"].append(f"workspace: {error}")
        report["ok"] = False
        report["status"] = "fail"
    return report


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
        _with_workspace(project, report)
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
    _with_workspace(project, report)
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
                    "workspace": (
                        {
                            "status": (report.get("workspace") or {}).get("status"),
                            "counts": (report.get("workspace") or {}).get("counts"),
                        }
                        if report.get("workspace")
                        else None
                    ),
                },
                indent=2,
            )[:8000],
            "stderr": "",
            "kind": "architecture",
        },
    )


def _doc_files(root: Path) -> list[Path]:
    result: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in DOC_SUFFIXES:
            continue
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            continue
        if any(part in DOC_IGNORE for part in parts):
            if ".forge" not in parts:
                continue
            index = parts.index(".forge")
            if len(parts) <= index + 2 or parts[index + 1] not in {"artifacts", "docs"}:
                continue
        if path.stat().st_size > MAX_DOC_BYTES:
            continue
        result.append(path)
    result.sort(key=lambda path: (".forge" in path.relative_to(root).parts, _rel(path, root)))
    return result


def _plain(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"[`*_>#|]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _headings(text: str, suffix: str) -> list[str]:
    if suffix in {".html", ".htm"}:
        values = re.findall(r"<h[1-6][^>]*>(.*?)</h[1-6]>", text, re.IGNORECASE | re.DOTALL)
    elif suffix in {".md", ".markdown"}:
        values = re.findall(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", text, re.MULTILINE)
    else:
        values = []
    result: list[str] = []
    for value in values:
        cleaned = _plain(value)
        if cleaned and cleaned not in result:
            result.append(cleaned[:160])
    return result[:40]


def _doc_title(path: Path, text: str, headings: list[str]) -> str:
    if path.suffix.lower() in {".html", ".htm"}:
        match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        if match and _plain(match.group(1)):
            return _plain(match.group(1))[:160]
    if headings:
        return headings[0]
    return path.stem.replace("-", " ").replace("_", " ").strip()[:160]


def _doc_index(project: dict[str, Any]) -> list[dict[str, Any]]:
    root = Path(project["root"])
    result: list[dict[str, Any]] = []
    for path in _doc_files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        suffix = path.suffix.lower()
        headings = _headings(text, suffix)
        rel = _rel(path, root)
        result.append(
            {
                "path": rel,
                "title": _doc_title(path, text, headings),
                "headings": headings,
                "summary": _plain(text)[:800],
                "kind": suffix.lstrip("."),
            }
        )
    return result


def _terms(query: str) -> list[str]:
    values = [item.lower() for item in re.findall(r"[A-Za-z0-9_]+", query)]
    terms = [item for item in values if item not in STOPWORDS]
    return terms or values


def _doc_matches(path: Path, terms: list[str], limit: int = 4) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    result: list[dict[str, Any]] = []
    for number, line in enumerate(lines, start=1):
        lowered = line.lower()
        if any(term in lowered for term in terms):
            result.append({"line": number, "text": line.strip()[:300]})
            if len(result) >= limit:
                break
    return result


def docs(project: dict[str, Any], query: str = "", limit: int = 25) -> dict[str, Any]:
    terms = _terms(query) if query else []
    rows: list[tuple[int, dict[str, Any]]] = []
    for row in _doc_index(project):
        score = 0
        if terms:
            title = str(row["title"]).lower()
            headings = " ".join(row["headings"]).lower()
            summary = str(row["summary"]).lower()
            score += 3 * sum(title.count(term) for term in terms)
            score += 2 * sum(headings.count(term) for term in terms)
            score += sum(summary.count(term) for term in terms)
            if not score:
                continue
        item = dict(row)
        if terms:
            item["matches"] = _doc_matches(Path(project["root"]) / row["path"], terms)
        rows.append((score, item))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["path"]))
    selected = [row for _, row in rows[: max(0, limit)]]
    return {"query": query, "count": len(rows), "docs": selected}


def _python_symbols(rel: str, text: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    lines = text.splitlines()
    result: list[dict[str, Any]] = []

    def walk(body: list[ast.stmt], prefix: str, in_class: bool) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qualified = f"{prefix}.{node.name}" if prefix else node.name
                if isinstance(node, ast.ClassDef):
                    kind = "class"
                elif in_class:
                    kind = "method"
                else:
                    kind = "function"
                raw = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
                result.append(
                    {
                        "file": rel,
                        "line": node.lineno,
                        "name": node.name,
                        "qualified": qualified,
                        "kind": kind,
                        "signature": raw[:300],
                        "doc": (ast.get_docstring(node) or "").strip()[:300],
                    }
                )
                walk(node.body, qualified, isinstance(node, ast.ClassDef))

    walk(tree.body, "", False)
    return result


def _js_symbols(rel: str, text: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for pattern, kind in JS_SYMBOL_PATTERNS:
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            name = match.group(1)
            if (name, line) in seen:
                continue
            seen.add((name, line))
            result.append(
                {
                    "file": rel,
                    "line": line,
                    "name": name,
                    "qualified": name,
                    "kind": kind,
                    "signature": text.splitlines()[line - 1].strip()[:300],
                    "doc": "",
                }
            )
    return result


def _go_symbols(rel: str, text: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for match in GO_SYMBOL_PATTERN.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        raw = text.splitlines()[line - 1].strip()
        result.append(
            {
                "file": rel,
                "line": line,
                "name": match.group(1),
                "qualified": match.group(1),
                "kind": "type" if raw.startswith("type") else "function",
                "signature": raw[:300],
                "doc": "",
            }
        )
    return result


def _symbols_for_file(path: Path, root: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    rel = _rel(path, root)
    if path.suffix == ".py":
        return _python_symbols(rel, text)
    if path.suffix in {".ts", ".tsx", ".js", ".jsx"}:
        return _js_symbols(rel, text)
    if path.suffix == ".go":
        return _go_symbols(rel, text)
    return []


def _all_symbols(project: dict[str, Any]) -> list[dict[str, Any]]:
    root = Path(project["root"])
    result: list[dict[str, Any]] = []
    for path in _source_files(root):
        try:
            result.extend(_symbols_for_file(path, root))
        except OSError:
            continue
    result.sort(key=lambda row: (row["file"], row["line"], row["qualified"]))
    return result


def _symbol_score(row: dict[str, Any], query: str) -> int:
    name = str(row["name"]).lower()
    qualified = str(row["qualified"]).lower()
    needle = query.lower()
    if name == needle or qualified == needle:
        return 0
    if name.startswith(needle) or qualified.startswith(needle):
        return 1
    if needle in qualified:
        return 2
    return 3


def find_symbol(project: dict[str, Any], query: str, limit: int = 20) -> dict[str, Any]:
    needle = query.strip().lower()
    if not needle:
        raise ForgeError("symbol query is required", "context_query")
    rows = [row for row in _all_symbols(project) if _symbol_score(row, needle) < 3]
    rows.sort(key=lambda row: (_symbol_score(row, needle), row["file"], row["line"]))
    return {"query": query, "count": len(rows), "symbols": rows[: max(0, limit)]}


def _dependency(name: str, spec: str, manager: str, source: str) -> dict[str, str]:
    return {"name": name, "spec": spec or "*", "manager": manager, "source": source}


def _requirement(value: str) -> tuple[str, str] | None:
    value = value.split(";", 1)[0].strip()
    if not value or value.startswith(("#", "-", "git+", "http:", "https:")):
        return None
    match = re.match(r"^([A-Za-z0-9_.-]+)\s*(.*)$", value)
    if not match:
        return None
    return match.group(1), match.group(2).strip() or "*"


def _dependencies(project: dict[str, Any]) -> list[dict[str, str]]:
    root = Path(project["root"])
    rows: list[dict[str, str]] = []
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        project_table = data.get("project") if isinstance(data, dict) else None
        dependencies = (
            project_table.get("dependencies") if isinstance(project_table, dict) else None
        )
        if isinstance(dependencies, list):
            for value in dependencies:
                parsed = _requirement(str(value))
                if parsed:
                    rows.append(_dependency(parsed[0], parsed[1], "pip", "pyproject.toml"))
    requirements = root / "requirements.txt"
    if requirements.exists():
        try:
            lines = requirements.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            parsed = _requirement(line)
            if parsed:
                rows.append(_dependency(parsed[0], parsed[1], "pip", "requirements.txt"))
    package = root / "package.json"
    if package.exists():
        try:
            data = json.loads(package.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            for section in (
                "dependencies",
                "devDependencies",
                "peerDependencies",
                "optionalDependencies",
            ):
                values = data.get(section)
                if not isinstance(values, dict):
                    continue
                for name, spec in values.items():
                    rows.append(_dependency(str(name), str(spec), "npm", "package.json"))
    go_mod = root / "go.mod"
    if go_mod.exists():
        try:
            text = go_mod.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for match in re.finditer(r"^\s*([\w./-]+)\s+(v[\w.\-+]+)", text, re.MULTILINE):
            rows.append(_dependency(match.group(1), match.group(2), "go", "go.mod"))
    cargo = root / "Cargo.toml"
    if cargo.exists():
        try:
            data = tomllib.loads(cargo.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        if isinstance(data, dict):
            for section in ("dependencies", "dev-dependencies", "build-dependencies"):
                values = data.get(section)
                if not isinstance(values, dict):
                    continue
                for name, spec in values.items():
                    rendered = spec if isinstance(spec, str) else json.dumps(spec, sort_keys=True)
                    rows.append(_dependency(str(name), rendered, "cargo", "Cargo.toml"))
    unique: dict[tuple[str, str, str, str], dict[str, str]] = {}
    for row in rows:
        unique[(row["manager"], row["name"], row["spec"], row["source"])] = row
    return [unique[key] for key in sorted(unique)]


def _decision_rows(project: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, value in enumerate(project.get("decisions") or []):
        if not isinstance(value, dict):
            continue
        row = {
            "id": str(value.get("id") or f"decision-{index + 1}"),
            "type": str(value.get("type") or "decision"),
            "stage": value.get("stage"),
            "at": value.get("at") or value.get("recorded_at"),
            "summary": str(value.get("summary") or value.get("title") or ""),
        }
        if row["type"] == "recommendations":
            questions = value.get("questions") or []
            selected = value.get("selected") or value.get("answers") or []
            row["questions"] = questions
            row["selected"] = selected
            row["summary"] = f"{len(questions)} recommendation question(s)"
        elif row["type"] == "research_budget":
            row["summary"] = (
                f"research budget {value.get('status') or value.get('action') or ''}".strip()
            )
        elif not row["summary"]:
            row["summary"] = row["type"]
        rows.append(row)
    for value in project.get("repo_decisions") or []:
        if not isinstance(value, dict):
            continue
        rows.append(
            {
                "id": str(value.get("id") or "repo-decision"),
                "type": "repository",
                "stage": value.get("stage"),
                "at": value.get("at"),
                "summary": str(value.get("summary") or value.get("decision") or ""),
                "path": value.get("path"),
            }
        )
    root = Path(project["root"])
    for path in sorted((root / "docs" / "decisions").glob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".markdown"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        headings = _headings(text, path.suffix.lower())
        rows.append(
            {
                "id": _rel(path, root),
                "type": "adr",
                "stage": None,
                "at": None,
                "summary": _doc_title(path, text, headings),
                "excerpt": _plain(text)[:800],
                "path": _rel(path, root),
                "headings": headings,
            }
        )
    rows.sort(key=lambda row: str(row.get("at") or ""), reverse=True)
    return rows


def decisions(project: dict[str, Any], query: str = "", limit: int = 20) -> dict[str, Any]:
    rows = _decision_rows(project)
    if query:
        terms = _terms(query)
        rows = [
            row
            for row in rows
            if any(term in json.dumps(row, ensure_ascii=False).lower() for term in terms)
        ]
    return {"query": query, "count": len(rows), "decisions": rows[: max(0, limit)]}


def index(project: dict[str, Any], write: bool = False) -> dict[str, Any]:
    graph = build_graph(project)
    symbols = _all_symbols(project)
    docs_index = _doc_index(project)
    dependencies = _dependencies(project)
    decision_rows = _decision_rows(project)
    data = {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "generated_at": now(),
        "project": project.get("id"),
        "root": project["root"],
        "graph": {
            "nodes": graph["nodes"],
            "edges": graph["edges"],
            "external": graph["external"],
            "unresolved": graph["unresolved"],
        },
        "symbols": symbols,
        "docs": docs_index,
        "dependencies": dependencies,
        "decisions": decision_rows,
        "stats": {
            "files": len(graph["nodes"]),
            "edges": len(graph["edges"]),
            "symbols": len(symbols),
            "docs": len(docs_index),
            "dependencies": len(dependencies),
            "decisions": len(decision_rows),
        },
    }
    result = {"ok": True, **data}
    if write:
        path = Path(project["root"]) / ".forge" / "context" / "index.json"
        write_json(path, data)
        result["path"] = str(path)
    return result


def _resolve_files(
    root: Path, files: set[str], targets: list[str]
) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    resolved: set[str] = set()
    symbols: list[dict[str, Any]] = []
    missing: list[str] = []
    symbol_rows: list[dict[str, Any]] | None = None
    for target in targets:
        value = target.strip().replace("\\", "/")
        if not value:
            continue
        path = Path(value)
        if path.is_absolute():
            with contextlib.suppress(ValueError):
                value = path.resolve().relative_to(root.resolve()).as_posix()
        value = posixpath.normpath(value)
        if value in files:
            resolved.add(value)
            continue
        matches = sorted(
            candidate
            for candidate in files
            if candidate == value
            or candidate.endswith("/" + value)
            or value.endswith("/" + candidate)
        )
        if matches:
            resolved.add(matches[0])
            continue
        if "::" in value:
            file_part, symbol_part = value.split("::", 1)
            file_matches = sorted(
                candidate
                for candidate in files
                if candidate == file_part or candidate.endswith("/" + file_part)
            )
            if file_matches:
                resolved.add(file_matches[0])
                symbols.append({"target": target, "name": symbol_part, "file": file_matches[0]})
                continue
        if symbol_rows is None:
            symbol_rows = _all_symbols({"root": str(root)})
        found = [row for row in symbol_rows if _symbol_score(row, value) < 3]
        if found:
            for row in found:
                resolved.add(str(row["file"]))
                symbols.append({"target": target, **row})
            continue
        missing.append(target)
    return sorted(resolved), symbols, missing


def impact(
    project: dict[str, Any],
    targets: list[str] | None = None,
    changed: list[str] | None = None,
    depth: int = 3,
) -> dict[str, Any]:
    root = Path(project["root"]).resolve()
    graph = build_graph(project)
    files = {str(row["id"]) for row in graph["nodes"]}
    combined = [*(targets or []), *(changed or [])]
    starts, symbols, missing = _resolve_files(root, files, combined)
    limit = max(0, min(int(depth), 12))
    ws_impact: dict[str, Any] | None = None
    if workspace.manifest_path(project):
        ws_impact = workspace.impact(project, changed=combined, depth=limit)
        ws_resolved = {
            str(row.get("input")) for row in ws_impact.get("changed") or [] if row.get("node")
        }
        missing = [item for item in missing if item not in ws_resolved]
    reverse: dict[str, list[str]] = {}
    for edge in graph["edges"]:
        target = str(edge["to"])
        source = str(edge["from"])
        if target in files and source in files:
            reverse.setdefault(target, []).append(source)
    for values in reverse.values():
        values.sort()
    affected: dict[str, int] = dict.fromkeys(starts, 0)
    queue = [(start, 0) for start in starts]
    while queue:
        node, distance = queue.pop(0)
        if distance >= limit:
            continue
        for parent in reverse.get(node, []):
            if parent not in affected:
                affected[parent] = distance + 1
                queue.append((parent, distance + 1))
    rows = [{"path": path, "depth": affected[path]} for path in sorted(affected)]
    direct = sorted({parent for start in starts for parent in reverse.get(start, [])})
    tests = [str(row["path"]) for row in rows if _is_test_path(str(row["path"]))]
    return {
        "ok": not missing,
        "targets": starts,
        "symbols": symbols,
        "missing": missing,
        "affected": rows,
        "direct": direct,
        "tests": tests,
        "depth": limit,
        "files": len(files),
        "edges": len(graph["edges"]),
        "workspace": ws_impact or {"configured": False},
    }


def risk_map(project: dict[str, Any], changed: list[str] | None = None) -> dict[str, Any]:
    target_files = _normalize_paths(changed or _changed_files(project))
    graph = build_graph(project)
    reverse: dict[str, list[str]] = {}
    for edge in graph["edges"]:
        reverse.setdefault(str(edge["to"]), []).append(str(edge["from"]))
    critical = (
        "auth",
        "security",
        "payment",
        "billing",
        "migration",
        "schema",
        "openapi",
        "public",
        "api/",
    )
    high = ("config", "settings", "database", "repository", "service", "contract", "deploy")
    low = ("docs/", "doc/", "readme", "changelog")
    rows = []
    for path in target_files:
        lowered = path.lower()
        dependents = sorted(set(reverse.get(path, [])))
        name = Path(lowered).name
        reasons: list[str] = []
        if (
            any(hint in name for hint in ("test", "spec"))
            or "tests/" in lowered
            or "spec/" in lowered
        ):
            level = "low"
            reasons.append("test or specification file")
        elif any(token in lowered for token in critical) or len(dependents) >= 15:
            level = "critical"
            if any(token in lowered for token in critical):
                reasons.append("security, data, migration or public-interface path")
            if len(dependents) >= 15:
                reasons.append(f"{len(dependents)} reverse dependents")
        elif any(token in lowered for token in high) or len(dependents) >= 5:
            level = "high"
            if any(token in lowered for token in high):
                reasons.append("configuration, persistence or service boundary")
            if len(dependents) >= 5:
                reasons.append(f"{len(dependents)} reverse dependents")
        elif any(token in lowered for token in low):
            level = "low"
            reasons.append("documentation-only change")
        else:
            level = "medium"
            reasons.append(
                f"{len(dependents)} reverse dependents"
                if dependents
                else "source change without direct dependents"
            )
        rows.append(
            {
                "path": path,
                "risk": level,
                "reasons": reasons,
                "dependents": dependents[:20],
                "dependent_count": len(dependents),
            }
        )
    rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    overall = max((row["risk"] for row in rows), key=lambda value: rank[str(value)], default="low")
    return {
        "ok": True,
        "changed": target_files,
        "overall": overall,
        "files": rows,
        "summary": {
            "critical": sum(row["risk"] == "critical" for row in rows),
            "high": sum(row["risk"] == "high" for row in rows),
            "medium": sum(row["risk"] == "medium" for row in rows),
            "low": sum(row["risk"] == "low" for row in rows),
        },
        "graph": {"files": len(graph["nodes"]), "edges": len(graph["edges"])},
    }


def _changed_files(project: dict[str, Any]) -> list[str]:
    root = Path(project["root"])
    if not (root / ".git").exists():
        return []
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    paths: list[str] = []
    for line in result.stdout.splitlines():
        value = line[3:].strip() if len(line) > 3 else ""
        if not value:
            continue
        if " -> " in value:
            value = value.split(" -> ", 1)[1]
        value = value.replace("\\", "/").strip('"')
        if value:
            paths.append(value)
    return sorted(set(paths))


def _artifact_rows(project: dict[str, Any], limit: int = 20) -> list[dict[str, Any]]:
    path = Path(project["root"]) / ".forge" / "artifact-registry.json"
    data = read_json(path, {})
    rows = data.get("artifacts") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    result: list[dict[str, Any]] = []
    for row in rows[-limit:]:
        if not isinstance(row, dict):
            continue
        result.append(
            {
                "stage": row.get("stage"),
                "key": row.get("key"),
                "version": row.get("version"),
                "status": row.get("status"),
                "path": row.get("path"),
            }
        )
    return result


def _step_row(project: dict[str, Any], step_id: str | None) -> dict[str, Any] | None:
    autonomy_state = project.get("autonomy") or {}
    steps = autonomy_state.get("steps") or []
    if not isinstance(steps, list):
        return None
    if step_id:
        return next((row for row in steps if row.get("id") == step_id), None)
    for row in steps:
        if isinstance(row, dict) and row.get("status") not in {"complete", "done"}:
            return row
    return None


def changed_files(project: dict[str, Any]) -> list[str]:
    return _changed_files(project)


def _normalize_paths(values: list[str] | None) -> list[str]:
    result: set[str] = set()
    for value in values or []:
        text = str(value).strip().replace("\\", "/")
        if text:
            result.add(posixpath.normpath(text))
    return sorted(result)


def _test_plan_full(
    reason: str, changed: list[str], explicit: list[str], available: list[str]
) -> dict[str, Any]:
    return {
        "ok": True,
        "full": True,
        "strategy": "full-suite",
        "changed": changed,
        "explicit": explicit,
        "selected": [],
        "available": available,
        "reason": reason,
    }


def test_plan(
    project: dict[str, Any],
    changed: list[str] | None = None,
    tests: list[str] | None = None,
    depth: int = 3,
) -> dict[str, Any]:
    root = Path(project["root"]).resolve()
    files = list(changed) if changed is not None else _changed_files(project)
    changed_rows = _normalize_paths(files)
    explicit = _normalize_paths(tests)
    available = test_files(project)
    ws_plan = (
        workspace.test_plan(project, changed=changed_rows, explicit=explicit, depth=depth)
        if workspace.manifest_path(project)
        else None
    )

    def attach(plan: dict[str, Any]) -> dict[str, Any]:
        if ws_plan is not None and ws_plan.get("configured"):
            plan["workspace"] = ws_plan
        return plan

    if not changed_rows and not explicit:
        return attach(
            _test_plan_full("no changed files or tests supplied", changed_rows, explicit, available)
        )
    for value in changed_rows:
        path = Path(value)
        name = path.name.lower()
        if name in TEST_CONFIG_NAMES or path.suffix.lower() not in SOURCE_SUFFIXES:
            return attach(
                _test_plan_full(
                    f"{value} changes test configuration or non-source input",
                    changed_rows,
                    explicit,
                    available,
                )
            )
    if ws_plan is not None and ws_plan.get("configured") and not ws_plan.get("ok", True):
        return attach(
            _test_plan_full("workspace graph is invalid", changed_rows, explicit, available)
        )
    graph = build_graph(project)
    known = {str(row["id"]) for row in graph["nodes"]}
    resolved, _, missing = _resolve_files(root, known, changed_rows)
    if ws_plan is not None and ws_plan.get("configured"):
        ws_resolved = {
            str(row.get("input")) for row in ws_plan.get("changed") or [] if row.get("node")
        }
        missing = [item for item in missing if item not in ws_resolved]
    if missing:
        return attach(
            _test_plan_full(
                "changed files are not in the source graph",
                changed_rows,
                explicit,
                available,
            )
        )
    explicit_rows, _, missing_tests = _resolve_files(root, known, explicit)
    if missing_tests:
        return attach(
            {
                "ok": False,
                "full": False,
                "strategy": "affected-tests",
                "changed": changed_rows,
                "explicit": explicit,
                "selected": [],
                "available": available,
                "reason": (
                    "explicit tests are not in the source graph: " + ", ".join(missing_tests)
                ),
            }
        )
    result = impact(project, changed=changed_rows, depth=depth)
    selected = set(result["tests"]) | set(explicit_rows)
    selected.update(path for path in resolved if _is_test_path(path))
    if ws_plan is not None and ws_plan.get("configured"):
        selected.update(str(item) for item in ws_plan.get("tests") or [])
        if ws_plan.get("external_tests"):
            plan = _test_plan_full(
                "workspace impact includes tests outside the project root",
                changed_rows,
                explicit,
                available,
            )
            plan["strategy"] = "workspace-full-suite"
            return attach(plan)
    if not selected:
        return attach(_test_plan_full("no impacted tests found", changed_rows, explicit, available))
    return attach(
        {
            "ok": True,
            "full": False,
            "strategy": "affected-tests",
            "changed": changed_rows,
            "explicit": explicit,
            "selected": sorted(selected),
            "available": available,
            "reason": "selected impacted tests",
        }
    )


def handoff(
    project: dict[str, Any],
    step_id: str | None = None,
    changed: list[str] | None = None,
    write: bool = True,
) -> dict[str, Any]:
    root = Path(project["root"])
    step = _step_row(project, step_id)
    files = list(changed) if changed is not None else _changed_files(project)
    graph = build_graph(project)
    docs_rows = _doc_index(project)[:20]
    decision_rows = _decision_rows(project)[:20]
    dependency_rows = _dependencies(project)[:40]
    stage = project.get("current_stage")
    state = (project.get("stages") or {}).get(stage, {}) if isinstance(stage, str) else {}
    evidence = state.get("evidence") if isinstance(state, dict) else None
    workspace_summary = workspace.summary(project, 10)
    queries = [
        f"forge context --path {root} --action find --query <symbol>",
        f"forge context --path {root} --action impact --changed <path>",
        f"forge context --path {root} --action docs --query <topic>",
        f"forge context --path {root} --action decision --query <topic>",
    ]
    if workspace_summary:
        queries.extend(
            [
                f"forge workspace --path {root} --action graph",
                f"forge workspace --path {root} --action brief",
            ]
        )
    data = {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "generated_at": now(),
        "project": {
            "id": project.get("id"),
            "name": project.get("name"),
            "root": project["root"],
            "stage": stage,
            "profile": project.get("profile"),
        },
        "step": step,
        "changed": files,
        "graph": {
            "files": len(graph["nodes"]),
            "edges": len(graph["edges"]),
            "external": graph["external"][:40],
            "unresolved": graph["unresolved"][:40],
        },
        "symbols": _all_symbols(project)[:80],
        "docs": docs_rows,
        "decisions": decision_rows,
        "dependencies": dependency_rows,
        "artifacts": _artifact_rows(project),
        "evidence": {
            "count": len(evidence) if isinstance(evidence, list) else 0,
        },
        "workspace": workspace_summary,
        "queries": queries,
    }
    markdown = compression.compress_project(project, render_handoff(data), "handoff", "handoff")[
        "text"
    ]
    result: dict[str, Any] = {
        "ok": True,
        "path": None,
        "json_path": None,
        "markdown": markdown,
        "data": data,
    }
    if write:
        directory = root / ".forge" / "context"
        directory.mkdir(parents=True, exist_ok=True)
        json_path = directory / "handoff.json"
        write_json(json_path, data)
        markdown_path = directory / "handoff.md"
        atomic_write(markdown_path, markdown)
        result["path"] = str(markdown_path)
        result["json_path"] = str(json_path)
    return result


def brief(
    project: dict[str, Any],
    stage: str | None = None,
    step_id: str | None = None,
    changed: list[str] | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    graph = build_graph(project)
    step = _step_row(project, step_id)
    current = stage or project.get("current_stage")
    state = (project.get("stages") or {}).get(current, {}) if isinstance(current, str) else {}
    evidence = state.get("evidence") if isinstance(state, dict) else None
    workspace_summary = workspace.summary(project, min(max(0, limit), 12))
    queries = [
        f"forge context --path {project['root']} --action find --query <symbol>",
        f"forge context --path {project['root']} --action impact --changed <path>",
        f"forge context --path {project['root']} --action docs --query <topic>",
        f"forge context --path {project['root']} --action decision --query <topic>",
    ]
    if workspace_summary:
        queries.extend(
            [
                f"forge workspace --path {project['root']} --action graph",
                f"forge workspace --path {project['root']} --action brief",
            ]
        )
    return {
        "project": project.get("name"),
        "stage": current,
        "step": step,
        "changed": changed if changed is not None else _changed_files(project),
        "graph": {
            "files": len(graph["nodes"]),
            "edges": len(graph["edges"]),
            "external": graph["external"][:limit],
            "unresolved": graph["unresolved"][:limit],
        },
        "symbols": _all_symbols(project)[: max(0, limit)],
        "docs": _doc_index(project)[: max(0, limit)],
        "decisions": _decision_rows(project)[: max(0, limit)],
        "dependencies": _dependencies(project)[: max(0, limit)],
        "artifacts": _artifact_rows(project, limit),
        "evidence": {"count": len(evidence) if isinstance(evidence, list) else 0},
        "workspace": workspace_summary,
        "queries": queries,
    }


def _table(rows: list[dict[str, Any]], columns: list[tuple[str, str]]) -> list[str]:
    if not rows:
        return ["_None recorded._"]
    lines = [
        "| " + " | ".join(label for _, label in columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in rows:
        values = []
        for key, _ in columns:
            value = row.get(key)
            text = "" if value is None else str(value)
            values.append(text.replace("|", "\\|")[:180])
        lines.append("| " + " | ".join(values) + " |")
    return lines


def render_handoff(data: dict[str, Any]) -> str:
    project = data.get("project") or {}
    lines = [
        f"# Forge handoff: {project.get('name') or project.get('id')}",
        "",
        f"Generated: {data.get('generated_at')}",
        f"Stage: {project.get('stage')}",
        f"Profile: {project.get('profile')}",
        f"Root: {project.get('root')}",
        "",
    ]
    step = data.get("step") or {}
    if step:
        lines += [
            "## Current step",
            "",
            f"- {step.get('id')}: {step.get('title')} ({step.get('kind')})",
            f"- Status: {step.get('status')}",
            "",
        ]
    statements = [
        f"{data['graph']['files']} source files",
        f"{data['graph']['edges']} dependency edges",
        f"{len(data.get('symbols') or [])} indexed symbols",
        f"{len(data.get('docs') or [])} docs",
        f"{len(data.get('decisions') or [])} decisions",
        f"{len(data.get('dependencies') or [])} dependencies",
    ]
    lines += ["## Indexed context", "", "- " + "\n- ".join(statements), ""]
    ws = data.get("workspace")
    if ws and ws.get("configured"):
        lines += [
            "## Workspace graph",
            "",
            f"- Name: {ws.get('name') or '(unnamed)'}",
            f"- Repositories: {len(ws.get('repositories') or [])}; "
            f"packages: {len(ws.get('packages') or [])}",
            "- Repository build order: "
            + (" -> ".join(str(item) for item in ws.get("repository_order") or []) or "_none_"),
            "- Package build order: "
            + (" -> ".join(str(item) for item in ws.get("package_order") or []) or "_none_"),
            f"- Status: {ws.get('status')}",
        ]
        if ws.get("violations"):
            lines.append(f"- Violations: {len(ws['violations'])}")
        lines.append("")
    lines += ["## Changed files", ""]
    changed = data.get("changed") or []
    lines += [f"- {path}" for path in changed] if changed else ["_None._"]
    lines += ["", "## Symbols", ""]
    lines += _table(
        data.get("symbols") or [],
        [("file", "File"), ("line", "Line"), ("qualified", "Symbol"), ("kind", "Kind")],
    )
    lines += ["", "## Docs", ""]
    lines += _table(
        data.get("docs") or [], [("path", "Path"), ("title", "Title"), ("kind", "Kind")]
    )
    lines += ["", "## Decisions", ""]
    lines += _table(
        data.get("decisions") or [],
        [("at", "At"), ("type", "Type"), ("stage", "Stage"), ("summary", "Summary")],
    )
    lines += ["", "## Dependencies", ""]
    lines += _table(
        data.get("dependencies") or [],
        [("manager", "Manager"), ("name", "Name"), ("spec", "Spec")],
    )
    lines += ["", "## Artifacts", ""]
    lines += _table(
        data.get("artifacts") or [],
        [("stage", "Stage"), ("key", "Key"), ("version", "Version"), ("status", "Status")],
    )
    lines += [
        "",
        "## Evidence",
        "",
        f"- Recorded entries: {data.get('evidence', {}).get('count', 0)}",
        "",
    ]
    lines += [
        "## Query instead of reading the whole repo",
        "",
        *[f"- `{command}`" for command in data.get("queries") or []],
        "",
        "Use `find` for symbols, `impact` before edits, `docs` for documentation,",
        "`decision` for recorded choices and `index` for a full machine-readable snapshot.",
        "",
    ]
    return "\n".join(lines)


def render_brief(data: dict[str, Any], max_chars: int = 12000) -> str:
    lines = [
        "### Context plane",
        "",
        "Use these queries instead of reading the whole repository:",
    ]
    lines += [f"- `{command}`" for command in data.get("queries") or []]
    lines += ["", *render_handoff_body(data), ""]
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 40] + "\n\n_Context brief truncated._\n"
    return text


def render_handoff_body(data: dict[str, Any]) -> list[str]:
    lines = [
        f"Stage `{data.get('stage')}` has "
        f"{data.get('graph', {}).get('files', 0)} files and "
        f"{data.get('graph', {}).get('edges', 0)} edges.",
    ]
    ws = data.get("workspace")
    if ws and ws.get("configured"):
        order = " -> ".join(str(item) for item in ws.get("repository_order") or [])
        lines += [
            "",
            f"Workspace: {len(ws.get('repositories') or [])} repos, "
            f"{len(ws.get('packages') or [])} packages; build order {order or 'none'}"
            + (f"; {len(ws['violations'])} violation(s)" if ws.get("violations") else ""),
        ]
    changed = data.get("changed") or []
    if changed:
        lines += ["", "Changed files: " + ", ".join(f"`{path}`" for path in changed[:20])]
    decisions = data.get("decisions") or []
    if decisions:
        lines += ["", "Recorded decisions:"]
        lines += [
            f"- {row.get('type')}: {str(row.get('summary') or '')[:180]}" for row in decisions[:8]
        ]
    docs_rows = data.get("docs") or []
    if docs_rows:
        lines += ["", "Docs: " + ", ".join(f"`{row.get('path')}`" for row in docs_rows[:12])]
    symbols = data.get("symbols") or []
    if symbols:
        lines += ["", "Symbols:"]
        lines += [
            f"- `{row.get('qualified')}` ({row.get('kind')}) in `{row.get('file')}:{row.get('line')}`"
            for row in symbols[:12]
        ]
    dependencies = data.get("dependencies") or []
    if dependencies:
        lines += [
            "",
            "Dependencies: "
            + ", ".join(f"`{row.get('name')}` {row.get('spec')}" for row in dependencies[:12]),
        ]
    return lines
