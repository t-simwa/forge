from __future__ import annotations

import ast
import fnmatch
import glob
import heapq
import json
import os
import posixpath
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core import ForgeError, now, read_json, write_json

MANIFEST_FILES = ("forge-workspace.json", ".forge/workspace.json")
ROOT = Path(".forge") / "workspace"
SCHEMA_VERSION = 1
TOP_KEYS = {
    "schema_version",
    "name",
    "repositories",
    "packages",
    "dependencies",
    "rules",
    "forbid_cycles",
    "discover",
    "build_order",
    "package_build_order",
}
REPO_KEYS = {"id", "path", "url", "ref"}
PACKAGE_KEYS = {"name", "path", "repository", "version"}
DEPENDENCY_KEYS = {"from", "to", "kind", "reason", "version"}
RULE_KEYS = {"id", "from", "deny", "allow", "reason"}
WALK_IGNORE = {
    ".git",
    ".forge",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".next",
    ".turbo",
    ".cache",
    "coverage",
    "dist",
    "build",
    "target",
    "vendor",
    "site-packages",
}
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs"}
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
JS_IMPORT = re.compile(r"(?:from\s*|require\s*\(\s*)['\"]([^'\"]+)['\"]")
GO_IMPORT = re.compile(r'import\s*(?:\((.*?)\)|"([^"]+)")', re.DOTALL)
GO_REQUIRE = re.compile(r"^\s*([A-Za-z0-9][^\s()]*)\s+(v[^\s]+)")
RUST_USE = re.compile(r"(?:^|\n)\s*(?:pub\s+)?(?:use|extern\s+crate)\s+([A-Za-z_][A-Za-z0-9_]*)")
PY_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*)$")


@dataclass
class _Repo:
    id: str
    path: str
    abs_path: Path
    url: str | None = None
    ref: str | None = None
    exists: bool = True
    declared: bool = True


@dataclass
class _Dep:
    source_id: str
    target: str
    kind: str
    source: str
    section: str = ""
    spec: str | None = None
    path_spec: str | None = None


@dataclass
class _Pkg:
    name: str
    kind: str
    version: str | None
    path: str
    abs_path: Path
    manifest: str
    repository: str
    deps: list[_Dep] = field(default_factory=list)


def manifest_path(project: dict[str, Any]) -> Path | None:
    root = Path(project["root"])
    for relative in MANIFEST_FILES:
        candidate = root / relative
        if candidate.is_file():
            return candidate
    return None


def _display(path: Path, root: Path) -> str:
    try:
        text = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        text = Path(os.path.relpath(path.resolve(), root.resolve())).as_posix()
    return posixpath.normpath(text)


def _relative(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or "\x00" in text:
        return None
    return posixpath.normpath(text)


def _is_ignored(path: Path, base: Path) -> bool:
    try:
        parts = path.resolve().relative_to(base.resolve()).parts
    except ValueError:
        parts = path.parts
    return any(part in WALK_IGNORE for part in parts)


def _read_json(path: Path, errors: list[str], root: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{_display(path, root)}: {exc}")
        return None


def _read_toml(path: Path, errors: list[str], root: Path) -> dict[str, Any] | None:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        errors.append(f"{_display(path, root)}: {exc}")
        return None
    return data if isinstance(data, dict) else None


def _expand_patterns(base: Path, patterns: list[str]) -> list[Path]:
    selected: list[Path] = []
    seen: set[Path] = set()
    for raw in patterns:
        if not isinstance(raw, str) or not raw.strip():
            continue
        text = raw.strip().replace("\\", "/")
        negated = text.startswith("!")
        pattern = text[1:] if negated else text
        matches = {
            Path(item).resolve()
            for item in glob.glob(str(base / pattern), recursive=True)
            if Path(item).is_dir() and not _is_ignored(Path(item), base)
        }
        for match in sorted(matches):
            if negated:
                if match in seen:
                    seen.discard(match)
                    selected = [row for row in selected if row != match]
            elif match not in seen:
                seen.add(match)
                selected.append(match)
    return selected


def _patterns(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item.strip()]
    if isinstance(value, dict):
        packages = value.get("packages")
        if isinstance(packages, list):
            return [str(item) for item in packages if isinstance(item, str) and item.strip()]
    return []


def _python_dep(spec: str) -> tuple[str, str | None] | None:
    text = spec.split(";", 1)[0].strip()
    match = PY_NAME.match(text)
    if not match:
        return None
    name = match.group(1)
    rest = match.group(2).strip()
    if rest.startswith("(") and rest.endswith(")"):
        rest = rest[1:-1].strip()
    return name, rest or None


def _js_deps(data: dict[str, Any], source_id: str, manifest: str) -> list[_Dep]:
    deps: list[_Dep] = []
    for section in (
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
    ):
        table = data.get(section)
        if not isinstance(table, dict):
            continue
        for name, spec in sorted(table.items()):
            if isinstance(spec, str):
                deps.append(
                    _Dep(
                        source_id=source_id,
                        target=str(name),
                        kind="npm",
                        source=manifest,
                        section=section,
                        spec=spec,
                    )
                )
    return deps


def _python_deps(data: dict[str, Any], source_id: str, manifest: str) -> list[_Dep]:
    deps: list[_Dep] = []
    project = data.get("project")
    if not isinstance(project, dict):
        return deps
    raw = project.get("dependencies")
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, str):
                continue
            parsed = _python_dep(item)
            if parsed:
                deps.append(
                    _Dep(
                        source_id=source_id,
                        target=parsed[0],
                        kind="python",
                        source=manifest,
                        section="dependencies",
                        spec=parsed[1],
                    )
                )
    optional = project.get("optional-dependencies")
    if isinstance(optional, dict):
        for section, values in sorted(optional.items()):
            if not isinstance(values, list):
                continue
            for item in values:
                if not isinstance(item, str):
                    continue
                parsed = _python_dep(item)
                if parsed:
                    deps.append(
                        _Dep(
                            source_id=source_id,
                            target=parsed[0],
                            kind="python",
                            source=manifest,
                            section=f"optional:{section}",
                            spec=parsed[1],
                        )
                    )
    return deps


def _go_deps(text: str, source_id: str, manifest: str) -> list[_Dep]:
    deps: list[_Dep] = []
    in_block = False
    for line in text.splitlines():
        stripped = line.split("//", 1)[0].strip()
        if not stripped:
            continue
        if stripped.startswith("require ("):
            in_block = True
            continue
        if in_block and stripped == ")":
            in_block = False
            continue
        if in_block:
            candidate = stripped
        elif stripped.startswith("require "):
            candidate = stripped[len("require ") :].strip()
        else:
            continue
        match = GO_REQUIRE.match(candidate)
        if match:
            deps.append(
                _Dep(
                    source_id=source_id,
                    target=match.group(1),
                    kind="go",
                    source=manifest,
                    section="require",
                    spec=match.group(2),
                )
            )
    return deps


def _cargo_deps(
    data: dict[str, Any],
    source_id: str,
    manifest: str,
    workspace_versions: dict[str, str] | None = None,
) -> list[_Dep]:
    deps: list[_Dep] = []
    tables = ("dependencies", "dev-dependencies", "build-dependencies")
    for section in tables:
        table = data.get(section)
        if not isinstance(table, dict):
            continue
        for key, value in sorted(table.items()):
            target = str(key)
            spec: str | None = None
            path_spec: str | None = None
            if isinstance(value, str):
                spec = value
            elif isinstance(value, dict):
                if isinstance(value.get("package"), str):
                    target = value["package"]
                if isinstance(value.get("version"), str):
                    spec = value["version"]
                if isinstance(value.get("path"), str):
                    path_spec = value["path"]
                if value.get("workspace") is True and spec is None and workspace_versions:
                    spec = workspace_versions.get(target)
            deps.append(
                _Dep(
                    source_id=source_id,
                    target=target,
                    kind="cargo",
                    source=manifest,
                    section=section,
                    spec=spec,
                    path_spec=path_spec,
                )
            )
    return deps


def _npm_workspaces(data: dict[str, Any]) -> list[str]:
    workspaces = data.get("workspaces")
    if isinstance(workspaces, list):
        return _patterns(workspaces)
    if isinstance(workspaces, dict):
        return _patterns(workspaces)
    return []


def _package_json(
    directory: Path,
    repo: _Repo,
    root: Path,
    errors: list[str],
    *,
    include_root: bool = True,
) -> tuple[_Pkg | None, list[Path]]:
    file = directory / "package.json"
    data = _read_json(file, errors, root)
    if not isinstance(data, dict):
        return None, []
    patterns = _npm_workspaces(data)
    manifest = _display(file, root)
    name = data.get("name")
    members = _expand_patterns(directory, patterns) if patterns else []
    pkg: _Pkg | None = None
    if (
        include_root
        and isinstance(name, str)
        and name.strip()
        and (not patterns or not data.get("private"))
    ):
        path = _display(directory, root)
        pkg = _Pkg(
            name=name.strip(),
            kind="npm",
            version=str(data["version"]) if data.get("version") is not None else None,
            path=path,
            abs_path=directory.resolve(),
            manifest=manifest,
            repository=repo.id,
            deps=_js_deps(data, name.strip(), manifest),
        )
    return pkg, members


def _pyproject(
    directory: Path, repo: _Repo, root: Path, errors: list[str]
) -> tuple[_Pkg | None, list[str]]:
    file = directory / "pyproject.toml"
    data = _read_toml(file, errors, root)
    if data is None:
        return None, []
    manifest = _display(file, root)
    project = data.get("project")
    pkg: _Pkg | None = None
    if isinstance(project, dict):
        name = project.get("name")
        if isinstance(name, str) and name.strip():
            pkg = _Pkg(
                name=name.strip(),
                kind="python",
                version=str(project["version"]) if project.get("version") is not None else None,
                path=_display(directory, root),
                abs_path=directory.resolve(),
                manifest=manifest,
                repository=repo.id,
                deps=_python_deps(data, name.strip(), manifest),
            )
    tool = data.get("tool")
    uv = tool.get("uv") if isinstance(tool, dict) else None
    workspace = uv.get("workspace") if isinstance(uv, dict) else None
    patterns = _patterns(workspace.get("members")) if isinstance(workspace, dict) else []
    return pkg, patterns


def _go_mod(directory: Path, repo: _Repo, root: Path, errors: list[str]) -> _Pkg | None:
    file = directory / "go.mod"
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"{_display(file, root)}: {exc}")
        return None
    module: str | None = None
    for line in text.splitlines():
        stripped = line.split("//", 1)[0].strip()
        if stripped.startswith("module "):
            module = stripped[len("module ") :].strip().strip('"')
            break
    if not module:
        return None
    manifest = _display(file, root)
    return _Pkg(
        name=module,
        kind="go",
        version=None,
        path=_display(directory, root),
        abs_path=directory.resolve(),
        manifest=manifest,
        repository=repo.id,
        deps=_go_deps(text, module, manifest),
    )


def _go_uses(directory: Path, errors: list[str], root: Path) -> list[str]:
    file = directory / "go.work"
    if not file.is_file():
        return []
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"{_display(file, root)}: {exc}")
        return []
    uses: list[str] = []
    in_block = False
    for line in text.splitlines():
        stripped = line.split("//", 1)[0].strip()
        if not stripped:
            continue
        if stripped.startswith("use ("):
            in_block = True
            continue
        if in_block and stripped == ")":
            in_block = False
            continue
        if in_block:
            value = stripped
        elif stripped.startswith("use "):
            value = stripped[len("use ") :].strip()
        else:
            continue
        value = value.strip().strip('"').replace("\\", "/")
        if value:
            uses.append(value)
    return uses


def _cargo(
    directory: Path,
    repo: _Repo,
    root: Path,
    errors: list[str],
    inherited: dict[str, str] | None = None,
) -> tuple[_Pkg | None, list[Path], dict[str, str]]:
    file = directory / "Cargo.toml"
    data = _read_toml(file, errors, root)
    if data is None:
        return None, [], {}
    manifest = _display(file, root)
    workspace = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    workspace_deps: dict[str, str] = {}
    raw_ws_deps = workspace.get("dependencies") if isinstance(workspace, dict) else None
    if isinstance(raw_ws_deps, dict):
        for key, value in raw_ws_deps.items():
            if isinstance(value, str):
                workspace_deps[str(key)] = value
            elif isinstance(value, dict) and isinstance(value.get("version"), str):
                workspace_deps[str(key)] = value["version"]
    pkg: _Pkg | None = None
    effective = inherited if inherited is not None else workspace_deps
    package = data.get("package")
    if isinstance(package, dict):
        name = package.get("name")
        if isinstance(name, str) and name.strip():
            pkg = _Pkg(
                name=name.strip(),
                kind="cargo",
                version=str(package["version"]) if package.get("version") is not None else None,
                path=_display(directory, root),
                abs_path=directory.resolve(),
                manifest=manifest,
                repository=repo.id,
                deps=_cargo_deps(data, name.strip(), manifest, effective),
            )
    member_patterns = _patterns(workspace.get("members")) if isinstance(workspace, dict) else []
    excludes = _patterns(workspace.get("exclude")) if isinstance(workspace, dict) else []
    excluded = set(_expand_patterns(directory, excludes))
    members = [
        path for path in _expand_patterns(directory, member_patterns) if path not in excluded
    ]
    return pkg, members, workspace_deps


def _discover_repo(repo: _Repo, root: Path, errors: list[str]) -> list[_Pkg]:
    directory = repo.abs_path
    packages: list[_Pkg] = []
    seen_paths: set[Path] = set()

    def add(pkg: _Pkg | None) -> None:
        if pkg is None or pkg.abs_path in seen_paths:
            return
        seen_paths.add(pkg.abs_path)
        packages.append(pkg)

    if (directory / "package.json").is_file():
        root_pkg, members = _package_json(directory, repo, root, errors)
        add(root_pkg)
        for member in members:
            if (member / "package.json").is_file():
                pkg, _ = _package_json(member, repo, root, errors, include_root=True)
                add(pkg)

    if (directory / "pyproject.toml").is_file():
        root_pkg, patterns = _pyproject(directory, repo, root, errors)
        add(root_pkg)
        for member in _expand_patterns(directory, patterns):
            if (member / "pyproject.toml").is_file():
                pkg, _ = _pyproject(member, repo, root, errors)
                add(pkg)

    if (directory / "Cargo.toml").is_file():
        root_pkg, members, workspace_versions = _cargo(directory, repo, root, errors)
        add(root_pkg)
        for member in members:
            if (member / "Cargo.toml").is_file():
                pkg, _, _ = _cargo(member, repo, root, errors, inherited=workspace_versions)
                add(pkg)

    if (directory / "go.mod").is_file():
        add(_go_mod(directory, repo, root, errors))
    if (directory / "go.work").is_file():
        for use in _go_uses(directory, errors, root):
            target = (directory / use).resolve()
            if not target.is_dir() or not (target / "go.mod").is_file():
                errors.append(
                    f"go.work use path {use!r} has no go.mod under {_display(target, root)}"
                )
                continue
            pkg = _go_mod(target, repo, root, errors)
            if pkg is not None:
                pkg.path = _display(target, root)
                add(pkg)

    return sorted(packages, key=lambda row: (row.path, row.name))


def _load_manifest(path: Path, root: Path, errors: list[str]) -> dict[str, Any] | None:
    try:
        data = read_json(path)
    except ForgeError as exc:
        errors.append(str(exc))
        return None
    if not isinstance(data, dict):
        errors.append(f"{path.name} must contain a JSON object")
        return None
    for key in sorted(set(data) - TOP_KEYS):
        errors.append(f"{path.name}: unknown setting: {key}")
    version = data.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        errors.append(f"{path.name}: schema_version must be {SCHEMA_VERSION}")
    for flag in ("forbid_cycles", "discover"):
        if flag in data and not isinstance(data[flag], bool):
            errors.append(f"{path.name}: {flag} must be a boolean")
    if "build_order" in data and not isinstance(data["build_order"], list):
        errors.append(f"{path.name}: build_order must be a list of repository ids")
    if "package_build_order" in data and not isinstance(data["package_build_order"], list):
        errors.append(f"{path.name}: package_build_order must be a list of package names")
    return data


def _parse_repositories(
    data: dict[str, Any],
    root: Path,
    violations: list[dict[str, Any]],
    errors: list[str],
) -> list[_Repo]:
    raw = data.get("repositories", [])
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        errors.append("repositories must be a list")
        return []
    repos: list[_Repo] = []
    ids: set[str] = set()
    paths: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            errors.append(f"repository {index + 1} must be an object")
            continue
        for key in sorted(set(item) - REPO_KEYS):
            errors.append(f"repository {index + 1}: unknown setting: {key}")
        repo_id = item.get("id")
        if not isinstance(repo_id, str) or not repo_id.strip():
            errors.append(f"repository {index + 1}: id is required")
            continue
        repo_id = repo_id.strip()
        relative = _relative(item.get("path"))
        if relative is None:
            violations.append(
                {
                    "rule": "workspace-manifest",
                    "kind": "invalid-path",
                    "from": repo_id,
                    "to": str(item.get("path") or ""),
                    "reason": "repository path must be a relative local path",
                }
            )
            continue
        for field_name in ("url", "ref"):
            if field_name in item and not isinstance(item[field_name], str):
                errors.append(f"repository {repo_id}: {field_name} must be a string")
        if repo_id in ids:
            violations.append(
                {
                    "rule": "workspace-members",
                    "kind": "duplicate-name",
                    "from": repo_id,
                    "to": repo_id,
                    "reason": "duplicate repository id",
                }
            )
            continue
        if relative in paths:
            violations.append(
                {
                    "rule": "workspace-members",
                    "kind": "duplicate-path",
                    "from": repo_id,
                    "to": relative,
                    "reason": "duplicate repository path",
                }
            )
            continue
        ids.add(repo_id)
        paths.add(relative)
        abs_path = (root / relative).resolve()
        exists = abs_path.is_dir()
        if not exists:
            violations.append(
                {
                    "rule": "workspace-members",
                    "kind": "missing-member",
                    "from": repo_id,
                    "to": relative,
                    "reason": "repository path does not exist",
                }
            )
        repos.append(
            _Repo(
                id=repo_id,
                path=relative,
                abs_path=abs_path,
                url=str(item["url"]) if isinstance(item.get("url"), str) else None,
                ref=str(item["ref"]) if isinstance(item.get("ref"), str) else None,
                exists=exists,
            )
        )
    return repos


def _ensure_root_repo(
    repos: list[_Repo],
    data: dict[str, Any],
    root: Path,
    violations: list[dict[str, Any]],
) -> list[_Repo]:
    if any(repo.path == "." for repo in repos):
        return repos
    has_root_manifests = any(
        (root / name).is_file()
        for name in ("package.json", "pyproject.toml", "Cargo.toml", "go.mod", "go.work")
    )
    declared_packages = data.get("packages")
    needs_root = not repos or has_root_manifests
    if not needs_root and isinstance(declared_packages, list):
        for item in declared_packages:
            if not isinstance(item, dict):
                continue
            rel = _relative(item.get("path"))
            if not rel or rel.startswith("..") or rel == ".":
                continue
            covered = any(
                rel == repo.path or rel.startswith(repo.path.rstrip("/") + "/")
                for repo in repos
                if repo.path != "."
            )
            if not covered:
                needs_root = True
    if not needs_root:
        return repos
    if any(repo.id == "root" for repo in repos):
        violations.append(
            {
                "rule": "workspace-members",
                "kind": "duplicate-name",
                "from": "root",
                "to": "root",
                "reason": "implicit root repository collides with a declared repository id",
            }
        )
        return repos
    return [
        _Repo(id="root", path=".", abs_path=root.resolve(), exists=True, declared=False),
        *repos,
    ]


def _validate_dependencies(data: dict[str, Any], errors: list[str]) -> list[dict[str, Any]]:
    raw = data.get("dependencies", [])
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        errors.append("dependencies must be a list")
        return []
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            errors.append(f"dependency {index + 1} must be an object")
            continue
        for key in sorted(set(item) - DEPENDENCY_KEYS):
            errors.append(f"dependency {index + 1}: unknown setting: {key}")
        source = item.get("from")
        target = item.get("to")
        if not isinstance(source, str) or not source.strip():
            errors.append(f"dependency {index + 1}: from is required")
            continue
        if not isinstance(target, str) or not target.strip():
            errors.append(f"dependency {index + 1}: to is required")
            continue
        version = item.get("version")
        if version is not None and not isinstance(version, str):
            errors.append(f"dependency {index + 1}: version must be a string")
            version = None
        rows.append(
            {
                "from": source.strip(),
                "to": target.strip(),
                "kind": str(item.get("kind") or "declared"),
                "reason": str(item.get("reason") or ""),
                "version": version.strip() if isinstance(version, str) else None,
            }
        )
    return rows


def _rules_list(value: Any) -> list[str]:
    values = value if isinstance(value, list) else [value]
    return [str(item) for item in values if isinstance(item, str) and item]


def _validate_rules(data: dict[str, Any], errors: list[str]) -> list[dict[str, Any]]:
    raw = data.get("rules", [])
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        errors.append("rules must be a list")
        return []
    rules: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            errors.append(f"rule {index + 1} must be an object")
            continue
        for key in sorted(set(item) - RULE_KEYS):
            errors.append(f"rule {index + 1}: unknown setting: {key}")
        rule_id = str(item.get("id") or f"rule-{index + 1}")
        sources = _rules_list(item.get("from"))
        deny = _rules_list(item.get("deny"))
        allow = _rules_list(item.get("allow"))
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
                "reason": str(item.get("reason") or ""),
            }
        )
    return rules


def _match(pattern: str, target: str) -> bool:
    return target == pattern or fnmatch.fnmatchcase(target, pattern)


def _cycles(nodes: set[str], edges: list[dict[str, Any]]) -> list[list[str]]:
    adjacency: dict[str, list[str]] = {node: [] for node in nodes}
    for edge in edges:
        source = str(edge.get("from"))
        target = str(edge.get("to"))
        if source in nodes and target in nodes:
            adjacency.setdefault(source, []).append(target)
    for values in adjacency.values():
        values.sort()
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


def _topo(nodes: list[str], edges: list[dict[str, Any]]) -> tuple[list[str], bool]:
    node_set = set(nodes)
    deps: dict[str, set[str]] = {node: set() for node in nodes}
    dependents: dict[str, set[str]] = {node: set() for node in nodes}
    for edge in edges:
        source = str(edge.get("from"))
        target = str(edge.get("to"))
        if (
            source in node_set
            and target in node_set
            and source != target
            and target not in deps[source]
        ):
            deps[source].add(target)
            dependents[target].add(source)
    pending = {node: len(deps[node]) for node in nodes}
    ready = [node for node in nodes if pending[node] == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        node = heapq.heappop(ready)
        order.append(node)
        for parent in sorted(dependents[node]):
            pending[parent] -= 1
            if pending[parent] == 0:
                heapq.heappush(ready, parent)
    if len(order) < len(nodes):
        remaining = sorted(node_set - set(order))
        return [*order, *remaining], False
    return order, True


def _version_parts(text: str) -> list[int] | None:
    cleaned = str(text).strip().lower().lstrip("v=")
    if "+" in cleaned:
        cleaned = cleaned.split("+", 1)[0]
    if "-" in cleaned:
        cleaned = cleaned.split("-", 1)[0]
    if not cleaned:
        return None
    pieces = cleaned.split(".")
    numbers: list[int] = []
    for piece in pieces:
        if piece in ("x", "*"):
            break
        if not piece.isdigit():
            return None
        numbers.append(int(piece))
    return numbers or None


def _padded(parts: list[int]) -> tuple[int, int, int]:
    values = [*parts, 0, 0, 0]
    return values[0], values[1], values[2]


def _version_tuple(text: str) -> tuple[int, int, int] | None:
    cleaned = str(text).strip()
    if "-" in cleaned or "dev" in cleaned.lower() or "rc" in cleaned.lower():
        return None
    parts = _version_parts(cleaned)
    return _padded(parts) if parts else None


def _next_prefix(parts: list[int]) -> tuple[int, int, int]:
    if len(parts) == 1:
        return parts[0] + 1, 0, 0
    if len(parts) == 2:
        return parts[0], parts[1] + 1, 0
    return parts[0], parts[1], parts[2] + 1


def _semver_token(version: tuple[int, int, int], token: str, ecosystem: str) -> bool | None:
    token = token.strip()
    if not token or token in ("*", "x", "X", "latest"):
        return True
    match = re.match(r"^(<=|>=|<|>|=|\^|~|~>)?\s*(.+)$", token)
    if not match:
        return None
    operator = match.group(1) or ""
    raw = match.group(2).strip()
    if raw.startswith(("v", "=")):
        raw = raw.lstrip("v=")
    if raw in ("*", "x", "X"):
        return True
    parts = _version_parts(raw)
    if not parts or len(parts) > 3:
        return None
    if operator == "~>":
        operator = "~"
    if not operator:
        operator = "^" if ecosystem == "cargo" else "="
    partial = len(parts) < 3 or "x" in raw.lower() or "*" in raw
    if operator == "^":
        low = _padded(parts)
        if len(parts) == 1 or parts[0] > 0:
            high = (parts[0] + 1, 0, 0)
        elif len(parts) == 2 or parts[1] > 0:
            high = (0, parts[1] + 1, 0)
        else:
            high = (0, 0, parts[2] + 1)
        return low <= version < high
    if operator == "~":
        low = _padded(parts)
        high = (parts[0] + 1, 0, 0) if len(parts) == 1 else (parts[0], parts[1] + 1, 0)
        return low <= version < high
    if operator == "=":
        if partial:
            low = _padded(parts)
            return low <= version < _next_prefix(parts)
        return version == _padded(parts)
    low = _padded(parts)
    if operator == ">=":
        return version >= low
    if operator == ">":
        if partial:
            return version >= _next_prefix(parts)
        return version > low
    if operator == "<":
        return version < low
    if operator == "<=":
        if partial:
            return version < _next_prefix(parts)
        return version <= low
    return None


def _satisfies_semver(version_text: str, constraint: str, ecosystem: str) -> bool | None:
    version = _version_tuple(version_text)
    if version is None:
        return None
    text = constraint.strip()
    if not text or text in ("*", "x", "X", "latest"):
        return True
    if "||" in text:
        results = []
        for part in text.split("||"):
            results.append(_satisfies_semver(version_text, part, ecosystem))
        if any(result is True for result in results):
            return True
        if any(result is None for result in results):
            return None
        return False
    hyphen = re.match(r"^\s*(\S+)\s+-\s+(\S+)\s*$", text)
    if hyphen:
        lower = _version_parts(hyphen.group(1))
        upper = _version_parts(hyphen.group(2))
        if not lower or not upper:
            return None
        low_ok = version >= _padded(lower)
        high_ok = version < _next_prefix(upper) if len(upper) < 3 else version <= _padded(upper)
        return low_ok and high_ok
    tokens = re.split(r"[\s,]+", text.strip())
    for token in tokens:
        if not token:
            continue
        result = _semver_token(version, token, ecosystem)
        if result is None:
            return None
        if not result:
            return False
    return True


def _satisfies_python(version_text: str, constraint: str) -> bool | None:
    version = _version_tuple(version_text)
    if version is None:
        return None
    text = constraint.strip()
    if not text or text == "*":
        return True
    for item in [part.strip() for part in text.split(",") if part.strip()]:
        match = re.match(r"^(===|==|!=|>=|<=|~=|>|<)\s*(.+)$", item)
        if not match:
            return None
        operator = match.group(1)
        raw = match.group(2).strip()
        wildcard = raw.endswith(".*")
        base = raw[:-2] if wildcard else raw
        parts = _version_parts(base)
        if not parts:
            return None
        low = _padded(parts)
        if operator in ("==", "===", "!="):
            match_prefix = low <= version < _next_prefix(parts) if wildcard else version == low
            if operator == "!=":
                if match_prefix:
                    return False
            elif not match_prefix:
                return False
            continue
        if operator == "~=":
            if len(parts) < 2:
                return None
            high = _next_prefix([*parts[:-1], 0]) if len(parts) == 2 else _next_prefix(parts[:-1])
            if not (low <= version < high):
                return False
            continue
        if operator == ">=":
            if version < low:
                return False
        elif operator == ">":
            if version <= low:
                return False
        elif operator == "<=":
            if version > low:
                return False
        elif operator == "<" and version >= low:
            return False
    return True


def _npm_constraint(spec: str | None) -> str | None:
    if spec is None:
        return None
    text = spec.strip()
    if not text:
        return None
    if text.startswith("workspace:"):
        inner = text[len("workspace:") :].strip()
        if inner in ("*", "^", "~"):
            return None
        return inner or None
    if text.startswith(("file:", "link:", "portal:", "npm:", "git+", "http://", "https://")):
        return None
    return text


def _satisfies(kind: str, spec: str, version: str | None) -> bool | None:
    if version is None:
        return None
    if kind == "python":
        return _satisfies_python(version, spec)
    if kind == "cargo":
        return _satisfies_semver(version, spec, "cargo")
    return _satisfies_semver(version, spec, "npm")


def _check_order(
    label: str,
    node_ids: list[str],
    edges: list[dict[str, Any]],
    declared: Any,
    violations: list[dict[str, Any]],
) -> None:
    if declared is None:
        return
    if not isinstance(declared, list) or any(not isinstance(item, str) for item in declared):
        return
    rule = "build-order" if label == "build_order" else "package-build-order"
    known = set(node_ids)
    duplicates = sorted({item for item in declared if declared.count(item) > 1})
    if duplicates:
        violations.append(
            {
                "rule": rule,
                "kind": "build-order",
                "from": ",".join(duplicates),
                "to": label,
                "reason": "build order contains duplicate entries",
            }
        )
    unknown = sorted(set(declared) - known)
    missing = sorted(known - set(declared))
    if unknown:
        violations.append(
            {
                "rule": rule,
                "kind": "build-order",
                "from": ",".join(unknown),
                "to": label,
                "reason": "build order references unknown ids",
            }
        )
    if missing:
        violations.append(
            {
                "rule": rule,
                "kind": "build-order",
                "from": ",".join(missing),
                "to": label,
                "reason": f"build order omits {len(missing)} id(s)",
            }
        )
    if duplicates or not set(declared) <= known:
        return
    positions = {item: index for index, item in enumerate(declared)}
    for edge in edges:
        source = str(edge.get("from"))
        target = str(edge.get("to"))
        if source not in positions or target not in positions or source == target:
            continue
        if positions[target] > positions[source]:
            violations.append(
                {
                    "rule": rule,
                    "kind": "build-order",
                    "from": source,
                    "to": target,
                    "reason": f"{target} must build before {source}",
                }
            )


def _walk_files(directory: Path) -> list[Path]:
    files: list[Path] = []
    if not directory.is_dir():
        return files
    for current, dirnames, filenames in os.walk(directory):
        dirnames[:] = sorted(
            name for name in dirnames if name not in WALK_IGNORE and not name.startswith(".")
        )
        for filename in sorted(filenames):
            path = Path(current) / filename
            if path.suffix.lower() in SOURCE_SUFFIXES:
                files.append(path)
    return files


def _owner_for_file(
    path: Path, packages: list[_Pkg], repos: list[_Repo]
) -> tuple[_Pkg | None, _Repo | None]:
    resolved = path.resolve()
    best_pkg: _Pkg | None = None
    for pkg in packages:
        if (resolved == pkg.abs_path or pkg.abs_path in resolved.parents) and (
            best_pkg is None or len(pkg.abs_path.parts) > len(best_pkg.abs_path.parts)
        ):
            best_pkg = pkg
    best_repo: _Repo | None = None
    for repo in repos:
        if (resolved == repo.abs_path or repo.abs_path in resolved.parents) and (
            best_repo is None or len(repo.abs_path.parts) > len(best_repo.abs_path.parts)
        ):
            best_repo = repo
    return best_pkg, best_repo


def _python_import_names(packages: list[_Pkg]) -> dict[str, str]:
    candidates: dict[str, set[str]] = {}
    for pkg in packages:
        if pkg.kind != "python":
            continue
        for base in (pkg.abs_path, pkg.abs_path / "src"):
            if not base.is_dir():
                continue
            for child in sorted(base.iterdir()):
                if child.name in WALK_IGNORE or child.name.startswith("."):
                    continue
                if child.is_dir() and (child / "__init__.py").is_file():
                    candidates.setdefault(child.name, set()).add(pkg.name)
                elif child.is_file() and child.suffix == ".py" and child.stem != "__init__":
                    candidates.setdefault(child.stem, set()).add(pkg.name)
        normalized = re.sub(r"[-_.]+", "_", pkg.name).lower()
        candidates.setdefault(normalized, set()).add(pkg.name)
    return {name: next(iter(values)) for name, values in candidates.items() if len(values) == 1}


def _js_target(spec: str, names: set[str]) -> str | None:
    best: str | None = None
    for name in names:
        if (spec == name or spec.startswith(name + "/")) and (
            best is None or len(name) > len(best)
        ):
            best = name
    return best


def _go_target(spec: str, modules: set[str]) -> str | None:
    best: str | None = None
    for module in modules:
        if (spec == module or spec.startswith(module + "/")) and (
            best is None or len(module) > len(best)
        ):
            best = module
    return best


def _import_edges(packages: list[_Pkg], repos: list[_Repo], root: Path) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, int]] = set()
    if not packages:
        return edges
    npm_names = {pkg.name for pkg in packages if pkg.kind == "npm"}
    python_names = _python_import_names(packages)
    go_modules = {pkg.name for pkg in packages if pkg.kind == "go"}
    rust_names: dict[str, str] = {}
    for pkg in packages:
        if pkg.kind == "cargo":
            rust_names[pkg.name] = pkg.name
            rust_names[pkg.name.replace("-", "_")] = pkg.name
    files: set[Path] = set()
    for pkg in packages:
        for path in _walk_files(pkg.abs_path):
            files.add(path.resolve())

    def add(source: _Pkg, target: str, language: str, file: Path, line: int) -> None:
        if target == source.name:
            return
        rel = _display(file, root)
        key = (source.name, target, rel, line)
        if key in seen:
            return
        seen.add(key)
        edges.append(
            {
                "from": source.name,
                "to": target,
                "kind": "import",
                "language": language,
                "source": rel,
                "line": line,
            }
        )

    for path in sorted(files):
        owner, _repo = _owner_for_file(path, packages, repos)
        if owner is None:
            continue
        suffix = path.suffix.lower()
        if suffix == ".py":
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(text)
            except (OSError, SyntaxError):
                continue
            found: list[tuple[str, int]] = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        found.append((alias.name.split(".")[0], node.lineno))
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    found.append((node.module.split(".")[0], node.lineno))
            for name, line in found:
                target = python_names.get(name)
                if target:
                    add(owner, target, "python", path, line)
        elif suffix in (".ts", ".tsx", ".js", ".jsx"):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in JS_IMPORT.finditer(text):
                spec = match.group(1)
                if spec.startswith((".", "/")):
                    continue
                target = _js_target(spec, npm_names)
                if target:
                    line = text.count("\n", 0, match.start()) + 1
                    add(owner, target, "npm", path, line)
        elif suffix == ".go":
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in GO_IMPORT.finditer(text):
                body = match.group(1) or ""
                specs = re.findall(r'"([^"]+)"', body)
                if match.group(2):
                    specs.append(match.group(2))
                line = text.count("\n", 0, match.start()) + 1
                for spec in specs:
                    target = _go_target(spec, go_modules)
                    if target:
                        add(owner, target, "go", path, line)
        elif suffix == ".rs":
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in RUST_USE.finditer(text):
                target = rust_names.get(match.group(1))
                if target:
                    line = text.count("\n", 0, match.start()) + 1
                    add(owner, target, "rust", path, line)
    return edges


def _is_test_file(relative: str) -> bool:
    path = Path(relative)
    if any(part in TEST_DIRS for part in path.parts):
        return True
    name = path.name.lower()
    return "test" in name or "spec" in name


def _package_tests(pkg: _Pkg, root: Path) -> list[str]:
    tests: list[str] = []
    for path in _walk_files(pkg.abs_path):
        relative = _display(path, pkg.abs_path)
        if _is_test_file(relative):
            tests.append(_display(path, root))
    return sorted(set(tests))


def _impact(
    report: dict[str, Any],
    project: dict[str, Any],
    targets: list[str],
    depth: int = 3,
) -> dict[str, Any]:
    root = Path(project["root"]).resolve()
    if report.get("status") == "skipped":
        return {
            "configured": False,
            "ok": True,
            "changed": [],
            "missing": [],
            "affected_packages": [],
            "affected_repositories": [],
            "tests": [],
            "groups": [],
            "depth": depth,
        }
    package_rows = report.get("packages") or []
    repo_rows = report.get("repositories") or []
    pkg_paths = [(str(row["path"]), row) for row in package_rows if isinstance(row, dict)]
    pkg_paths.sort(key=lambda item: (-len(Path(item[0]).parts), item[0]))
    repo_paths = [(str(row["path"]), row) for row in repo_rows if isinstance(row, dict)]
    repo_paths.sort(key=lambda item: (-len(Path(item[0]).parts), item[0]))
    pkg_by_name = {str(row["name"]): row for row in package_rows if isinstance(row, dict)}
    repo_by_id = {str(row["id"]): row for row in repo_rows if isinstance(row, dict)}

    def locate(value: str) -> dict[str, Any] | None:
        text = str(value).strip().replace("\\", "/")
        if not text:
            return None
        if text in pkg_by_name:
            row = pkg_by_name[text]
            return {
                "input": value,
                "node": text,
                "package": text,
                "repository": row.get("repository"),
                "path": row.get("path"),
            }
        if text in repo_by_id:
            row = repo_by_id[text]
            return {
                "input": value,
                "node": text,
                "package": None,
                "repository": text,
                "path": row.get("path"),
            }
        candidate = Path(text)
        absolute = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
        rel = _display(absolute, root)
        for base, row in pkg_paths:
            base_path = (root / base).resolve()
            if absolute == base_path or base_path in absolute.parents:
                return {
                    "input": value,
                    "node": str(row["name"]),
                    "package": str(row["name"]),
                    "repository": row.get("repository"),
                    "path": rel,
                }
        for base, row in repo_paths:
            base_path = (root / base).resolve()
            if absolute == base_path or base_path in absolute.parents:
                return {
                    "input": value,
                    "node": str(row["id"]),
                    "package": None,
                    "repository": str(row["id"]),
                    "path": rel,
                }
        return None

    resolved: list[dict[str, Any]] = []
    missing: list[str] = []
    for target in targets:
        found = locate(target)
        if found:
            resolved.append(found)
        else:
            missing.append(target)

    limit = max(0, min(int(depth), 12))
    package_edges = [
        edge
        for edge in report.get("edges") or []
        if isinstance(edge, dict)
        and str(edge.get("from")) in pkg_by_name
        and str(edge.get("to")) in pkg_by_name
    ]
    repo_edges = [edge for edge in report.get("repository_edges") or [] if isinstance(edge, dict)]

    def reverse(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
        table: dict[str, list[str]] = {}
        for edge in edges:
            source = str(edge.get("from"))
            target = str(edge.get("to"))
            if source != target:
                table.setdefault(target, []).append(source)
        for values in table.values():
            values.sort()
        return table

    pkg_reverse = reverse(package_edges)
    repo_reverse = reverse(repo_edges)
    pkg_distance: dict[str, int] = {}
    repo_distance: dict[str, int] = {}
    queue: list[tuple[str, str, int]] = []
    for row in resolved:
        if row.get("package"):
            pkg_distance.setdefault(str(row["package"]), 0)
            queue.append(("package", str(row["package"]), 0))
        repo = row.get("repository")
        if repo:
            repo_distance.setdefault(str(repo), 0)
            queue.append(("repository", str(repo), 0))
    for repo in list(repo_distance):
        if repo_by_id.get(repo):
            repo_distance.setdefault(repo, 0)
    while queue:
        kind, node, distance = queue.pop(0)
        if distance >= limit:
            continue
        if kind == "package":
            for parent in pkg_reverse.get(node, []):
                if parent not in pkg_distance:
                    pkg_distance[parent] = distance + 1
                    queue.append(("package", parent, distance + 1))
                    repo = pkg_by_name.get(parent, {}).get("repository")
                    if repo and repo not in repo_distance:
                        repo_distance[str(repo)] = distance + 1
                        queue.append(("repository", str(repo), distance + 1))
        else:
            for parent in repo_reverse.get(node, []):
                if parent not in repo_distance:
                    repo_distance[parent] = distance + 1
                    queue.append(("repository", parent, distance + 1))
    for row in resolved:
        repo = row.get("repository")
        if row.get("package") and repo and str(repo) not in repo_distance:
            repo_distance[str(repo)] = 0
    affected_packages = [
        {
            "name": name,
            "repository": pkg_by_name[name].get("repository"),
            "path": pkg_by_name[name].get("path"),
            "depth": distance,
        }
        for name, distance in sorted(pkg_distance.items(), key=lambda item: (item[1], item[0]))
        if name in pkg_by_name
    ]
    affected_repositories = [
        {"id": name, "path": repo_by_id[name].get("path"), "depth": distance}
        for name, distance in sorted(repo_distance.items(), key=lambda item: (item[1], item[0]))
        if name in repo_by_id
    ]
    package_lookup = {row["name"]: row for row in package_rows if isinstance(row, dict)}
    groups: list[dict[str, Any]] = []
    tests: list[str] = []
    for row in affected_packages:
        pkg_data = package_lookup.get(row["name"])
        if not pkg_data:
            continue
        pkg_abs = (root / str(pkg_data["path"])).resolve()
        pkg = _Pkg(
            name=str(pkg_data["name"]),
            kind=str(pkg_data.get("kind") or "declared"),
            version=pkg_data.get("version"),
            path=str(pkg_data["path"]),
            abs_path=pkg_abs,
            manifest=str(pkg_data.get("manifest") or ""),
            repository=str(pkg_data.get("repository") or ""),
        )
        package_tests = _package_tests(pkg, root)
        groups.append(
            {
                "package": pkg.name,
                "repository": pkg.repository,
                "path": pkg.path,
                "tests": package_tests,
                "external": not _within_root(pkg_abs, root),
            }
        )
        tests.extend(package_tests)
    return {
        "configured": True,
        "ok": bool(report.get("ok", True)),
        "changed": resolved,
        "missing": missing,
        "affected_packages": affected_packages,
        "affected_repositories": affected_repositories,
        "tests": sorted(set(tests)),
        "groups": groups,
        "depth": limit,
    }


def _within_root(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def check(project: dict[str, Any], write: bool = True) -> dict[str, Any]:
    root = Path(project["root"])
    if not root.exists():
        raise ForgeError(f"project root does not exist: {root}", "workspace_root")
    path = manifest_path(project)
    if not path:
        report: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "checked_at": now(),
            "manifest_path": None,
            "name": None,
            "ok": True,
            "status": "skipped",
            "root": str(root),
            "repositories": [],
            "packages": [],
            "edges": [],
            "repository_edges": [],
            "repository_order": [],
            "package_order": [],
            "repository_order_complete": True,
            "package_order_complete": True,
            "declared_build_order": None,
            "declared_package_order": None,
            "cycles": [],
            "repository_cycles": [],
            "violations": [],
            "drift": [],
            "warnings": [f"no {MANIFEST_FILES[0]} declared"],
            "errors": [],
            "counts": {
                "repositories": 0,
                "packages": 0,
                "edges": 0,
                "violations": 0,
                "errors": 0,
            },
        }
        return report
    errors: list[str] = []
    violations: list[dict[str, Any]] = []
    warnings: list[str] = []
    data = _load_manifest(path, root, errors)
    if data is None:
        data = {}
    name = data.get("name") if isinstance(data.get("name"), str) else None
    discover = bool(data.get("discover", True))
    forbid_cycles = bool(data.get("forbid_cycles", True))
    repos = _parse_repositories(data, root, violations, errors)
    repos = _ensure_root_repo(repos, data, root, violations)
    repos = sorted(repos, key=lambda row: row.id)
    repo_ids = {repo.id for repo in repos}

    declared_raw = data.get("packages", [])
    if declared_raw is None:
        declared_raw = []
    declared_packages: list[dict[str, Any]] = []
    if not isinstance(declared_raw, list):
        errors.append("packages must be a list")
        declared_raw = []
    for index, item in enumerate(declared_raw):
        if not isinstance(item, dict):
            errors.append(f"package {index + 1} must be an object")
            continue
        for key in sorted(set(item) - PACKAGE_KEYS):
            errors.append(f"package {index + 1}: unknown setting: {key}")
        pkg_name = item.get("name")
        if not isinstance(pkg_name, str) or not pkg_name.strip():
            errors.append(f"package {index + 1}: name is required")
            continue
        relative = _relative(item.get("path"))
        if relative is None:
            violations.append(
                {
                    "rule": "workspace-manifest",
                    "kind": "invalid-path",
                    "from": pkg_name,
                    "to": str(item.get("path") or ""),
                    "reason": "package path must be a relative local path",
                }
            )
            continue
        repo_id = item.get("repository")
        if repo_id is not None and not isinstance(repo_id, str):
            errors.append(f"package {pkg_name}: repository must be a string")
            repo_id = None
        if isinstance(repo_id, str) and repo_id not in repo_ids:
            violations.append(
                {
                    "rule": "workspace-packages",
                    "kind": "missing-member",
                    "from": pkg_name,
                    "to": repo_id,
                    "reason": "package references an unknown repository",
                }
            )
        declared_packages.append(
            {
                "name": pkg_name.strip(),
                "path": relative,
                "repository": repo_id,
                "version": str(item["version"]) if item.get("version") is not None else None,
            }
        )

    discovered: list[_Pkg] = []
    if discover:
        for repo in repos:
            if repo.exists:
                discovered.extend(_discover_repo(repo, root, errors))
    discovered.sort(key=lambda row: (row.path, row.name))

    packages: list[_Pkg] = []
    by_path: dict[str, _Pkg] = {}
    by_name: dict[str, _Pkg] = {}
    for pkg in discovered:
        if pkg.name in by_name:
            violations.append(
                {
                    "rule": "workspace-packages",
                    "kind": "duplicate-name",
                    "from": pkg.name,
                    "to": pkg.path,
                    "reason": f"duplicate package name; first declared at {by_name[pkg.name].path}",
                }
            )
            continue
        by_name[pkg.name] = pkg
        by_path[pkg.path] = pkg
        packages.append(pkg)

    if discover and declared_packages:
        declared_paths = {row["path"] for row in declared_packages}
        for row in declared_packages:
            discovered_pkg = by_path.get(row["path"])
            if discovered_pkg is None:
                violations.append(
                    {
                        "rule": "workspace-packages",
                        "kind": "package-drift",
                        "from": row["name"],
                        "to": row["path"],
                        "reason": "declared package is not discovered at its path",
                    }
                )
                continue
            if discovered_pkg.name != row["name"]:
                violations.append(
                    {
                        "rule": "workspace-packages",
                        "kind": "package-drift",
                        "from": row["name"],
                        "to": row["path"],
                        "reason": f"declared name differs from discovered {discovered_pkg.name}",
                    }
                )
            if row["version"] is not None and row["version"] != discovered_pkg.version:
                violations.append(
                    {
                        "rule": "workspace-packages",
                        "kind": "package-drift",
                        "from": row["name"],
                        "to": row["path"],
                        "reason": (
                            f"declared version {row['version']} differs from "
                            f"discovered {discovered_pkg.version}"
                        ),
                    }
                )
            if row["repository"] and row["repository"] != discovered_pkg.repository:
                violations.append(
                    {
                        "rule": "workspace-packages",
                        "kind": "package-drift",
                        "from": row["name"],
                        "to": row["path"],
                        "reason": (
                            f"declared repository {row['repository']} differs from "
                            f"discovered {discovered_pkg.repository}"
                        ),
                    }
                )
        for pkg in sorted(packages, key=lambda row: row.path):
            if pkg.path not in declared_paths:
                violations.append(
                    {
                        "rule": "workspace-packages",
                        "kind": "package-drift",
                        "from": pkg.name,
                        "to": pkg.path,
                        "reason": "discovered package is not declared in packages",
                    }
                )
    elif not discover and declared_packages:
        for row in declared_packages:
            if row["name"] in by_name:
                violations.append(
                    {
                        "rule": "workspace-packages",
                        "kind": "duplicate-name",
                        "from": row["name"],
                        "to": row["path"],
                        "reason": "duplicate declared package name",
                    }
                )
                continue
            relative = row["path"]
            abs_path = (root / relative).resolve()
            exists = abs_path.is_dir()
            if not exists:
                violations.append(
                    {
                        "rule": "workspace-members",
                        "kind": "missing-member",
                        "from": row["name"],
                        "to": relative,
                        "reason": "package path does not exist",
                    }
                )
            repository = row["repository"]
            if not repository:
                candidates = [
                    repo
                    for repo in repos
                    if abs_path == repo.abs_path or repo.abs_path in abs_path.parents
                ]
                if candidates:
                    candidates.sort(key=lambda item: len(item.abs_path.parts), reverse=True)
                    repository = candidates[0].id
                elif relative == "." or not relative.startswith(".."):
                    repository = "root"
                else:
                    repository = ""
            manifest_file: Path | None = None
            for name_part in ("package.json", "pyproject.toml", "Cargo.toml", "go.mod"):
                if (abs_path / name_part).is_file():
                    manifest_file = abs_path / name_part
                    break
            pkg = _Pkg(
                name=row["name"],
                kind="declared",
                version=row["version"],
                path=relative,
                abs_path=abs_path,
                manifest=_display(manifest_file, root) if manifest_file else "",
                repository=repository or "",
            )
            by_name[pkg.name] = pkg
            by_path[pkg.path] = pkg
            packages.append(pkg)
    packages.sort(key=lambda row: row.name)

    declarations = _validate_dependencies(data, errors)
    rules = _validate_rules(data, errors)
    valid_nodes = set(repo_ids) | set(by_name)
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str, str, str, str]] = set()

    for row in declarations:
        source = row["from"]
        target = row["to"]
        if source not in valid_nodes or target not in valid_nodes:
            violations.append(
                {
                    "rule": "workspace-dependencies",
                    "kind": "missing-dependency",
                    "from": source,
                    "to": target,
                    "reason": row["reason"] or "dependency endpoint is not a workspace node",
                }
            )
            continue
        if source == target:
            violations.append(
                {
                    "rule": "workspace-dependencies",
                    "kind": "self-dependency",
                    "from": source,
                    "to": target,
                    "reason": "a node cannot depend on itself",
                }
            )
            continue
        key = (source, target, row["kind"], _display(path, root), "", "")
        if key in seen_edges:
            violations.append(
                {
                    "rule": "workspace-dependencies",
                    "kind": "duplicate-dependency",
                    "from": source,
                    "to": target,
                    "reason": "duplicate declared dependency",
                }
            )
            continue
        seen_edges.add(key)
        edge = {
            "from": source,
            "to": target,
            "kind": row["kind"],
            "source": _display(path, root),
        }
        if row["reason"]:
            edge["reason"] = row["reason"]
        if row["version"]:
            edge["spec"] = row["version"]
        edges.append(edge)
        spec = row["version"]
        if spec:
            version_target = by_name.get(target)
            if version_target:
                result = _satisfies(version_target.kind, spec, version_target.version)
                if result is False:
                    violations.append(
                        {
                            "rule": "version-drift",
                            "kind": "version-drift",
                            "from": source,
                            "to": target,
                            "spec": spec,
                            "target_version": version_target.version,
                            "reason": "declared dependency version is not satisfied",
                        }
                    )
                elif result is None:
                    warnings.append(
                        f"{source} -> {target}: version constraint {spec!r} was not evaluated"
                    )

    npm_by_name = {pkg.name: pkg for pkg in packages if pkg.kind == "npm"}
    py_by_name = {
        re.sub(r"[-_.]+", "-", pkg.name).lower(): pkg for pkg in packages if pkg.kind == "python"
    }
    cargo_by_name = {pkg.name: pkg for pkg in packages if pkg.kind == "cargo"}
    go_by_module = {pkg.name: pkg for pkg in packages if pkg.kind == "go"}
    abs_pkg_paths: dict[Path, _Pkg] = {pkg.abs_path: pkg for pkg in packages}

    for pkg in packages:
        for dep in pkg.deps:
            target_pkg: _Pkg | None = None
            if dep.kind == "npm":
                target_pkg = npm_by_name.get(dep.target)
                if target_pkg is None and dep.spec and dep.spec.startswith("workspace:"):
                    violations.append(
                        {
                            "rule": "workspace-dependencies",
                            "kind": "missing-local-package",
                            "from": pkg.name,
                            "to": dep.target,
                            "reason": "workspace dependency does not resolve to a local package",
                        }
                    )
                    continue
            elif dep.kind == "python":
                normalized = re.sub(r"[-_.]+", "-", dep.target).lower()
                target_pkg = py_by_name.get(normalized)
            elif dep.kind == "cargo":
                if dep.target in cargo_by_name:
                    target_pkg = cargo_by_name[dep.target]
                elif dep.path_spec:
                    candidate = root / Path(dep.source).parent / dep.path_spec
                    candidate_path = candidate.resolve()
                    target_pkg = abs_pkg_paths.get(candidate_path)
                    if target_pkg is None:
                        violations.append(
                            {
                                "rule": "workspace-dependencies",
                                "kind": "missing-local-package",
                                "from": pkg.name,
                                "to": dep.path_spec,
                                "reason": "Cargo path dependency does not resolve to a workspace package",
                            }
                        )
                        continue
                if target_pkg is None and dep.spec and dep.path_spec is None:
                    continue
            elif dep.kind == "go":
                best: str | None = None
                for module in go_by_module:
                    if (dep.target == module or dep.target.startswith(module + "/")) and (
                        best is None or len(module) > len(best)
                    ):
                        best = module
                if best:
                    target_pkg = go_by_module[best]
            if target_pkg is None:
                continue
            if target_pkg.name == pkg.name:
                violations.append(
                    {
                        "rule": "workspace-dependencies",
                        "kind": "self-dependency",
                        "from": pkg.name,
                        "to": target_pkg.name,
                        "reason": "a package cannot depend on itself",
                    }
                )
                continue
            source_label = dep.source
            key = (
                pkg.name,
                target_pkg.name,
                dep.kind,
                source_label,
                dep.section,
                dep.spec or "",
            )
            if key in seen_edges:
                continue
            seen_edges.add(key)
            edge = {
                "from": pkg.name,
                "to": target_pkg.name,
                "kind": dep.kind,
                "source": source_label,
            }
            if dep.section:
                edge["section"] = dep.section
            if dep.spec:
                edge["spec"] = dep.spec
            edges.append(edge)
            constraint: str | None = None
            if dep.kind == "npm":
                constraint = _npm_constraint(dep.spec)
            elif dep.kind in ("python", "cargo"):
                constraint = dep.spec
            if constraint:
                result = _satisfies(target_pkg.kind, constraint, target_pkg.version)
                if result is False:
                    violations.append(
                        {
                            "rule": "version-drift",
                            "kind": "version-drift",
                            "from": pkg.name,
                            "to": target_pkg.name,
                            "spec": dep.spec,
                            "target_version": target_pkg.version,
                            "source": source_label,
                            "reason": "local dependency version does not match target version",
                        }
                    )
                elif result is None:
                    warnings.append(
                        f"{pkg.name} -> {target_pkg.name}: version constraint "
                        f"{dep.spec!r} was not evaluated"
                    )

    edges.extend(_import_edges(packages, repos, root))

    unique_edges: list[dict[str, Any]] = []
    edge_keys: set[tuple[str, str, str, str, int]] = set()
    for edge in edges:
        key_edge = (
            str(edge.get("from")),
            str(edge.get("to")),
            str(edge.get("kind")),
            str(edge.get("source") or ""),
            int(edge.get("line") or 0),
        )
        if key_edge in edge_keys:
            continue
        edge_keys.add(key_edge)
        unique_edges.append(edge)
    edges = unique_edges

    for edge in edges:
        source = str(edge.get("from"))
        target = str(edge.get("to"))
        for rule in rules:
            if not any(_match(pattern, source) for pattern in rule["from"]):
                continue
            allowed = any(_match(pattern, target) for pattern in rule["allow"])
            denied = any(_match(pattern, target) for pattern in rule["deny"])
            if rule["allow"] and not allowed:
                violations.append(
                    {
                        "rule": rule["id"],
                        "kind": "outside-allow",
                        "from": source,
                        "to": target,
                        "edge_kind": edge.get("kind"),
                        "reason": rule["reason"],
                    }
                )
            elif denied:
                violations.append(
                    {
                        "rule": rule["id"],
                        "kind": "denied",
                        "from": source,
                        "to": target,
                        "edge_kind": edge.get("kind"),
                        "reason": rule["reason"],
                    }
                )

    def repo_of(node: str) -> str:
        if node in repo_ids:
            return node
        package = by_name.get(node)
        return package.repository if package else ""

    repo_rollup: dict[tuple[str, str], int] = {}
    for edge in edges:
        source_repo = repo_of(str(edge.get("from")))
        target_repo = repo_of(str(edge.get("to")))
        if not source_repo or not target_repo or source_repo == target_repo:
            continue
        key_repo = (source_repo, target_repo)
        repo_rollup[key_repo] = repo_rollup.get(key_repo, 0) + 1
    repository_edges = [
        {"from": source, "to": target, "count": count}
        for (source, target), count in sorted(repo_rollup.items())
    ]

    repository_ids = sorted(repo_ids)
    package_ids = sorted(by_name)
    package_edges_only = [
        edge
        for edge in edges
        if str(edge.get("from")) in by_name and str(edge.get("to")) in by_name
    ]
    repository_order, repository_complete = _topo(repository_ids, repository_edges)
    package_order, package_complete = _topo(package_ids, package_edges_only)
    cycles = _cycles(valid_nodes, edges)
    repository_cycles = _cycles(set(repository_ids), repository_edges)
    if forbid_cycles:
        for cycle in cycles:
            violations.append(
                {
                    "rule": "cycles",
                    "kind": "cycle",
                    "from": cycle[0],
                    "to": cycle[-2],
                    "path": cycle,
                    "reason": "cyclic workspace dependency",
                }
            )
    _check_order(
        "build_order",
        repository_ids,
        repository_edges,
        data.get("build_order"),
        violations,
    )
    _check_order(
        "package_build_order",
        package_ids,
        package_edges_only,
        data.get("package_build_order"),
        violations,
    )

    declared_build = data.get("build_order") if isinstance(data.get("build_order"), list) else None
    declared_package_build = (
        data.get("package_build_order")
        if isinstance(data.get("package_build_order"), list)
        else None
    )
    ok = not violations and not errors
    report = {
        "schema_version": SCHEMA_VERSION,
        "checked_at": now(),
        "manifest_path": str(path),
        "name": name,
        "ok": ok,
        "status": "pass" if ok else "fail",
        "root": str(root),
        "repositories": [
            {
                "id": repo.id,
                "path": repo.path,
                "url": repo.url,
                "ref": repo.ref,
                "exists": repo.exists,
                "declared": repo.declared,
            }
            for repo in repos
        ],
        "packages": [
            {
                "name": pkg.name,
                "kind": pkg.kind,
                "version": pkg.version,
                "path": pkg.path,
                "manifest": pkg.manifest,
                "repository": pkg.repository,
            }
            for pkg in packages
        ],
        "edges": edges,
        "repository_edges": repository_edges,
        "repository_order": repository_order,
        "package_order": package_order,
        "repository_order_complete": repository_complete,
        "package_order_complete": package_complete,
        "declared_build_order": declared_build,
        "declared_package_order": declared_package_build,
        "cycles": cycles,
        "repository_cycles": repository_cycles,
        "violations": violations,
        "drift": [
            row for row in violations if row.get("kind") in ("version-drift", "package-drift")
        ],
        "warnings": warnings,
        "errors": errors,
        "counts": {
            "repositories": len(repos),
            "packages": len(packages),
            "edges": len(edges),
            "repository_edges": len(repository_edges),
            "violations": len(violations),
            "errors": len(errors),
        },
    }
    if write:
        directory = root / ROOT
        write_json(directory / "report.json", report)
        write_json(
            directory / "graph.json",
            {
                "schema_version": SCHEMA_VERSION,
                "generated_at": report["checked_at"],
                "manifest_path": report["manifest_path"],
                "repositories": report["repositories"],
                "packages": report["packages"],
                "edges": report["edges"],
                "repository_edges": report["repository_edges"],
                "repository_order": report["repository_order"],
                "package_order": report["package_order"],
            },
        )
    return report


def graph(project: dict[str, Any]) -> dict[str, Any]:
    return check(project, write=False)


def _compact_report(report: dict[str, Any], limit: int = 12) -> dict[str, Any]:
    if report.get("status") == "skipped":
        return {"status": "skipped", "ok": True}
    edges = report.get("edges") or []
    return {
        "status": report.get("status"),
        "ok": bool(report.get("ok")),
        "name": report.get("name"),
        "manifest_path": report.get("manifest_path"),
        "repositories": report.get("repositories", [])[:limit],
        "packages": report.get("packages", [])[:limit],
        "edges": edges[: max(0, limit * 2)],
        "repository_edges": report.get("repository_edges", [])[:limit],
        "repository_order": report.get("repository_order", []),
        "package_order": report.get("package_order", [])[: max(0, limit * 2)],
        "repository_order_complete": report.get("repository_order_complete", True),
        "package_order_complete": report.get("package_order_complete", True),
        "violations": report.get("violations", [])[:limit],
        "drift": report.get("drift", [])[:limit],
        "errors": report.get("errors", [])[:limit],
        "counts": report.get("counts", {}),
    }


def brief(project: dict[str, Any], limit: int = 12) -> dict[str, Any]:
    report = check(project, write=False)
    if report.get("status") == "skipped":
        return {
            "ok": True,
            "status": "skipped",
            "configured": False,
            "repositories": [],
            "packages": [],
            "repository_edges": [],
            "repository_order": [],
            "package_order": [],
            "violations": [],
        }
    compact = _compact_report(report, limit)
    compact["configured"] = True
    return compact


def summary(project: dict[str, Any], limit: int = 12) -> dict[str, Any] | None:
    path = manifest_path(project)
    if not path:
        return None
    report = check(project, write=False)
    return {
        "configured": True,
        "status": report.get("status"),
        "ok": bool(report.get("ok")),
        "name": report.get("name"),
        **_compact_report(report, limit),
    }


def impact(
    project: dict[str, Any],
    changed: list[str] | None = None,
    depth: int = 3,
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    current = report if report is not None else check(project, write=False)
    return _impact(current, project, list(changed or []), depth)


def test_plan(
    project: dict[str, Any],
    changed: list[str] | None = None,
    explicit: list[str] | None = None,
    depth: int = 3,
) -> dict[str, Any]:
    report = check(project, write=False)
    if report.get("status") == "skipped":
        return {
            "configured": False,
            "ok": True,
            "changed": [],
            "affected_packages": [],
            "affected_repositories": [],
            "tests": [],
            "groups": [],
            "external": [],
        }
    root = Path(project["root"]).resolve()
    result = _impact(report, project, list(changed or []) + list(explicit or []), depth)
    local_tests: list[str] = []
    external_tests: list[str] = []
    groups: list[dict[str, Any]] = []
    for row in result["groups"]:
        tests = list(row.get("tests") or [])
        if row.get("external"):
            external_tests.extend(tests)
        else:
            for test in tests:
                local = _display(root / str(test), root)
                local_tests.append(local)
        groups.append(
            {
                **row,
                "selected": tests,
            }
        )
    affected_repos = [row["id"] for row in result["affected_repositories"]]
    return {
        "configured": True,
        "ok": bool(report.get("ok", True)),
        "changed": result["changed"],
        "missing": result["missing"],
        "affected_packages": sorted(str(row["name"]) for row in result["affected_packages"]),
        "affected_repositories": affected_repos,
        "tests": sorted(set(local_tests)),
        "external_tests": sorted(set(external_tests)),
        "groups": groups,
        "external": [row for row in groups if row.get("external")],
        "reason": "workspace impact resolved",
    }


def record(project: dict[str, Any], stage: str, report: dict[str, Any]) -> dict[str, Any]:
    from .delivery import record_evidence

    payload = {
        "status": report.get("status"),
        "ok": report.get("ok"),
        "counts": report.get("counts"),
        "repository_order": report.get("repository_order"),
        "package_order": report.get("package_order"),
        "violations": report.get("violations", [])[:25],
        "errors": report.get("errors", [])[:25],
    }
    return record_evidence(
        project,
        stage,
        {
            "command": "forge workspace",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 2,
            "stdout": json.dumps(payload, indent=2)[:8000],
            "stderr": "",
            "kind": "workspace",
        },
    )


def render(report: dict[str, Any], action: str = "check") -> str:
    if report.get("action"):
        action = str(report["action"])
    nested = report.get("workspace")
    if action == "impact" and isinstance(nested, dict):
        changed = nested.get("changed") or []
        packages = nested.get("affected_packages") or []
        repositories = nested.get("affected_repositories") or []
        lines = [
            f"workspace impact: {'resolved' if changed else 'no workspace match'}",
            "- changed nodes: " + (", ".join(str(row.get("node")) for row in changed) or "none"),
            "- affected packages: "
            + (", ".join(str(row.get("name")) for row in packages) or "none"),
            "- affected repositories: "
            + (", ".join(str(row.get("id")) for row in repositories) or "none"),
        ]
        groups = nested.get("groups") or []
        external = [str(row.get("package")) for row in groups if row.get("external")]
        if external:
            lines.append("- external packages: " + ", ".join(external))
        return "\n".join(lines)
    status = report.get("status", "pass" if report.get("ok") else "fail")
    lines = [
        f"workspace graph ({action}): {status}",
        f"- repositories: {len(report.get('repositories') or [])}",
        f"- packages: {len(report.get('packages') or [])}",
        f"- edges: {len(report.get('edges') or [])}",
    ]
    order = report.get("repository_order") or []
    if order:
        lines.append("- repository build order: " + " -> ".join(str(item) for item in order))
    package_order = report.get("package_order") or []
    if package_order:
        lines.append("- package build order: " + " -> ".join(str(item) for item in package_order))
    violations = report.get("violations") or []
    if violations:
        lines.append(f"- violations: {len(violations)}")
        for row in violations[:10]:
            lines.append(
                f"  - {row.get('rule')} [{row.get('kind')}] "
                f"{row.get('from')} -> {row.get('to')}: {row.get('reason')}"
            )
    errors = report.get("errors") or []
    if errors:
        lines.append(f"- errors: {len(errors)}")
        for error in errors[:10]:
            lines.append(f"  - {error}")
    if report.get("configured") is False or status == "skipped":
        lines.append("- no workspace manifest declared")
    return "\n".join(lines)
