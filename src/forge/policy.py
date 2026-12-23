from __future__ import annotations

import fnmatch
import os
import re
import shlex
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .core import ForgeError, digest, now

READ_ONLY = "read-only"
IMPLEMENT = "implement"

READ_ONLY_KINDS = {
    "research",
    "artifacts",
    "verification",
    "review",
    "task-review",
    "questions",
}
IMPLEMENT_KINDS = {
    "implementation",
    "task-red",
    "task-green",
    "task-repair",
    "repair",
    "repository",
    "ci",
    "publish",
    "deploy",
}

DEFAULT_NETWORK_ALLOW = [
    "github.com",
    "*.github.com",
    "api.github.com",
    "raw.githubusercontent.com",
    "codeload.github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "registry.yarnpkg.com",
    "proxy.golang.org",
    "sum.golang.org",
    "crates.io",
    "static.crates.io",
    "api.nuget.org",
]

SENSITIVE_PARTS = {
    ".git",
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "credentials",
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".pfx", ".p12"}

URL_RE = re.compile(r"(?i)\bhttps?://[^\s'\"<>`]+")

COMMAND_DENY = [
    r"\brm\s+-[a-z]*[rf]",
    r"\bdel\s+/[fsq]",
    r"\brd\s+/s",
    r"\bformat(\.com)?\b",
    r"\bmkfs(\.\w+)?\b",
    r"\bdd\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\btaskkill\b",
    r"\breg\s+delete\b",
    r"\bgit\s+push\b",
    r"\bgit\s+reset\s+--hard\b",
    r"\bgit\s+clean\s+-[a-z]*f",
    r"\bgit\s+checkout\s+--\s+\.",
    r"\bgh\s+repo\s+delete\b",
    r"\bgh\s+release\s+delete\b",
    r"\bcurl\b",
    r"\bwget\b",
    r"\binvoke-webrequest\b",
    r"\binvoke-restmethod\b",
    r"\bssh\b",
    r"\bscp\b",
    r"\bsftp\b",
    r"\bnc\b",
    r"\bncat\b",
    r"\btelnet\b",
    r"\bftp\b",
    r"\bpip\s+install\b",
    r"\bnpm\s+install\b",
    r"\bpnpm\s+add\b",
    r"\byarn\s+add\b",
    r"\bdocker\s+(?:system\s+prune|rm\s+-f|rmi)\b",
    r"\b(?:powershell|pwsh)\s+-(?:enc|encodedcommand)\b",
    r"\bforge\s+wizard\b",
]

COMMAND_ALLOW_PREFIXES = [
    "git status",
    "git diff",
    "git log",
    "git show",
    "git add",
    "git commit",
    "git branch",
    "git rev-parse",
    "git worktree",
    "git merge",
    "git init",
    "git config",
    "git remote",
    "git tag",
    "git ls-files",
    "python",
    "python3",
    "py",
    "pytest",
    "ruff",
    "mypy",
    "cyclonedx-py",
    "syft",
    "cosign",
    "npm",
    "npx",
    "pnpm",
    "yarn",
    "bun",
    "node",
    "deno",
    "go",
    "cargo",
    "dotnet",
    "java",
    "gradle",
    "mvn",
    "make",
    "cmake",
    "docker",
    "gh repo view",
    "gh auth status",
    "gh api",
    "gh release view",
    "ls",
    "dir",
    "cat",
    "type",
    "echo",
    "mkdir",
    "touch",
    "cp",
    "copy",
    "move",
    "rename",
    "findstr",
    "grep",
    "where",
    "which",
    "test",
    "forge context",
    "forge invariant",
]

READ_ONLY_PREFIXES = [
    "git status",
    "git diff",
    "git log",
    "git show",
    "git rev-parse",
    "git branch --list",
    "git remote -v",
    "git ls-files",
    "ls",
    "dir",
    "cat",
    "type",
    "findstr",
    "grep",
    "pytest",
    "python -m pytest",
    "python -m ruff",
    "ruff",
    "mypy",
    "npm test",
    "npm run test",
    "pnpm test",
    "yarn test",
    "bun test",
    "go test",
    "cargo test",
    "dotnet test",
    "docker ps",
    "gh repo view",
    "gh auth status",
    "gh api",
    "gh release view",
    "forge context",
    "forge invariant",
]


def defaults() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "filesystem": {
            "write": ["."],
            "deny": [".env*", ".git", "*.pem", "*.key", "*.pfx", "*.p12"],
        },
        "network": {"mode": "deny", "allow": list(DEFAULT_NETWORK_ALLOW)},
        "commands": {"deny": [], "allow": []},
        "secrets": {
            "mode": "broker",
            "env_allow": [
                "KILO_HOME",
                "KILO_CONFIG",
                "KILO_DATA",
                "OPENCODE_CONFIG",
                "FORGE_*",
            ],
        },
        "github": {"allow_write": None, "repo": None, "branch": "main"},
    }


def ensure(project: dict[str, Any]) -> dict[str, Any]:
    base = defaults()
    raw = project.setdefault("policy", {})
    for key, value in base.items():
        if isinstance(value, dict) and isinstance(raw.get(key), dict):
            merged = {**value, **raw[key]}
            raw[key] = merged
        else:
            raw.setdefault(key, value)
    if not isinstance(raw.get("github"), dict):
        raw["github"] = base["github"]
    return raw


def profile_for(kind: str) -> str:
    if kind in READ_ONLY_KINDS:
        return READ_ONLY
    return IMPLEMENT


def _decision(action: str, value: Any, allowed: bool, reason: str, profile: str) -> dict[str, Any]:
    return {
        "action": action,
        "value": str(value)[:1000],
        "allowed": allowed,
        "reason": reason,
        "profile": profile,
        "at": now(),
    }


def record_violation(
    project: dict[str, Any], decision: dict[str, Any], code: str = "policy_denied"
) -> dict[str, Any]:
    entry = {**decision, "code": code}
    project.setdefault("policy_violations", []).append(entry)
    return entry


def enforce(
    project: dict[str, Any], decision: dict[str, Any], code: str = "policy_denied"
) -> dict[str, Any]:
    if not decision["allowed"]:
        record_violation(project, decision, code)
        raise ForgeError(str(decision["reason"]), code)
    return decision


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return ""


def _sensitive(rel: str) -> bool:
    parts = [part.lower() for part in Path(rel).parts]
    for part in parts:
        if part in SENSITIVE_PARTS or part.startswith(".env"):
            return True
    suffix = Path(rel).suffix.lower()
    return suffix in SENSITIVE_SUFFIXES


def check_path(
    project: dict[str, Any],
    path: str | Path,
    root: str | Path | None = None,
    operation: str = "write",
    profile: str = IMPLEMENT,
) -> dict[str, Any]:
    base = Path(root or project["root"]).resolve()
    target = Path(path).resolve()
    rel = _relative(target, base)
    if not rel and target != base:
        return _decision(
            "filesystem", target, False, f"path is outside the allowed root: {target}", profile
        )
    if _sensitive(rel):
        return _decision(
            "filesystem", target, False, f"path is protected by policy: {rel}", profile
        )
    if operation == "write" and profile == READ_ONLY:
        return _decision(
            "filesystem",
            target,
            False,
            f"profile {READ_ONLY} cannot write: {rel or target}",
            profile,
        )
    return _decision("filesystem", target, True, "path is inside the allowed root", profile)


def check_workspace(
    project: dict[str, Any], path: str | Path, profile: str = IMPLEMENT
) -> dict[str, Any]:
    root = Path(project["root"]).resolve()
    target = Path(path).resolve()
    worktrees = (root.parent / ".forge-worktrees").resolve()
    if target == root or root in target.parents or worktrees in target.parents:
        return _decision("workspace", target, True, "workspace is inside the sandbox root", profile)
    return _decision(
        "workspace",
        target,
        False,
        f"workspace is outside the project and worktree roots: {target}",
        profile,
    )


def check_command(
    project: dict[str, Any], command: list[str] | str, profile: str = IMPLEMENT
) -> dict[str, Any]:
    command_text = shlex.join(command) if isinstance(command, list) else command
    text = command_text.strip()
    lower = text.lower()
    for pattern in COMMAND_DENY:
        if re.search(pattern, lower):
            return _decision(
                "command", text, False, f"command is denied by policy: {text[:300]}", profile
            )
    configured = (ensure(project).get("commands") or {}).get("deny") or []
    for pattern in configured:
        if str(pattern).lower() in lower:
            return _decision(
                "command",
                text,
                False,
                f"command is denied by project policy: {text[:300]}",
                profile,
            )
    for url in URL_RE.findall(text):
        host = check_host(project, url, profile)
        if not host["allowed"]:
            return _decision(
                "network",
                host["value"],
                False,
                f"command URL host is not allowlisted: {host['value']}",
                profile,
            )
    if profile == READ_ONLY:
        if not any(lower.startswith(prefix) for prefix in READ_ONLY_PREFIXES):
            return _decision(
                "command",
                text,
                False,
                f"profile {READ_ONLY} cannot run: {text[:300]}",
                profile,
            )
        return _decision("command", text, True, "read-only command is allowed", profile)
    if not any(lower.startswith(prefix) for prefix in COMMAND_ALLOW_PREFIXES):
        return _decision(
            "command", text, False, f"command is not on the allowlist: {text[:300]}", profile
        )
    return _decision("command", text, True, "command is allowed", profile)


def _host(value: str) -> str:
    raw = value.strip()
    parsed = urlparse(raw if "://" in raw else f"//{raw}")
    return (parsed.hostname or "").lower().rstrip(".")


def check_host(project: dict[str, Any], host: str, profile: str = IMPLEMENT) -> dict[str, Any]:
    name = _host(host)
    if not name:
        return _decision("network", host, False, "network host is empty", profile)
    if name in {"localhost", "127.0.0.1", "::1"}:
        return _decision("network", name, True, "loopback host is allowed", profile)
    network = ensure(project).get("network") or {}
    if network.get("mode") == "allow":
        return _decision("network", name, True, "project allows all network hosts", profile)
    allow = [str(row).lower() for row in network.get("allow") or []]
    for pattern in allow:
        if pattern == name or fnmatch.fnmatch(name, pattern):
            return _decision("network", name, True, f"host is allowlisted: {pattern}", profile)
    return _decision("network", name, False, f"host is not allowlisted: {name}", profile)


def check_github(
    project: dict[str, Any],
    action: str,
    kind: str = "repository",
    profile: str = IMPLEMENT,
) -> dict[str, Any]:
    read_actions = {"status", "view", "read", "auth"}
    write_actions = {"create", "push", "release", "ruleset", "security", "write", "delete"}
    if action in read_actions:
        return _decision("github", action, True, "GitHub read action is allowed", profile)
    if action not in write_actions:
        return _decision("github", action, False, f"unknown GitHub action: {action}", profile)
    config = ensure(project).get("github") or {}
    allowed = config.get("allow_write")
    if allowed is None:
        allowed = kind in {"repository", "ci", "publish", "release"}
    if not allowed:
        return _decision(
            "github",
            action,
            False,
            f"GitHub write action is not allowed for {kind}: {action}",
            profile,
        )
    scope = config.get("repo")
    if scope and project.get("repository", {}).get("name") not in {scope, None}:
        return _decision(
            "github",
            action,
            False,
            f"GitHub action is outside the allowed repository: {scope}",
            profile,
        )
    return _decision("github", action, True, "GitHub write action is allowed", profile)


def scrub_env(project: dict[str, Any], env: dict[str, str] | None = None) -> dict[str, str]:
    source = dict(os.environ if env is None else env)
    config = ensure(project).get("secrets") or {}
    allow = [str(row) for row in config.get("env_allow") or []]
    safe_names = {
        "APPDATA",
        "COMSPEC",
        "HOME",
        "HOMEDRIVE",
        "HOMEPATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "LOCALAPPDATA",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATH",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PYTHONIOENCODING",
        "PYTHONPATH",
        "PYTHONUTF8",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "TEMP",
        "TERM",
        "TMP",
        "TMPDIR",
        "USERPROFILE",
        "WINDIR",
    }
    secret_names = re.compile(
        r"(?i)(token|secret|password|passwd|api[_-]?key|private|credential|auth|cookie|session)"
    )
    clean: dict[str, str] = {}
    for key, value in source.items():
        if key.upper() in safe_names:
            clean[key] = value
            continue
        if any(fnmatch.fnmatchcase(key, pattern) for pattern in allow):
            clean[key] = value
            continue
        if key.upper().startswith(("AWS_", "GITHUB_", "GH_", "OPENAI_", "ANTHROPIC_")):
            continue
        if secret_names.search(key):
            continue
        clean[key] = value
    return clean


def describe(project: dict[str, Any], kind: str = "research") -> dict[str, Any]:
    config = ensure(project)
    profile = profile_for(kind)
    return {
        "schema_version": config.get("schema_version", 1),
        "kind": kind,
        "profile": profile,
        "filesystem": config.get("filesystem"),
        "network": config.get("network"),
        "commands": {
            "allow": COMMAND_ALLOW_PREFIXES if profile == IMPLEMENT else READ_ONLY_PREFIXES,
            "deny": COMMAND_DENY,
        },
        "secrets": config.get("secrets"),
        "github": config.get("github"),
        "violations": len(project.get("policy_violations") or []),
    }


def _path_patterns(path: Path) -> set[str]:
    value = str(path.resolve())
    slashed = value.replace("\\", "/")
    return {
        value,
        slashed,
        f"{value}/*",
        f"{value}/**",
        f"{slashed}/*",
        f"{slashed}/**",
    }


def _relative_patterns(anchor: Path, target: Path) -> set[str]:
    relative = os.path.relpath(target.resolve(), anchor.resolve()).replace("\\", "/")
    if relative in ("", "."):
        return {"**"}
    return {
        relative,
        f"{relative}/*",
        f"{relative}/**",
    }


def _permission_anchors(run_root: Path, workspace: Path) -> set[Path]:
    workspace_resolved = workspace.resolve()
    anchors: set[Path] = set()
    for start in (run_root.resolve(), workspace_resolved):
        for candidate in (start, *start.parents):
            if candidate != workspace_resolved:
                anchors.add(candidate)
    return anchors


def approval_rules(
    project: dict[str, Any], kind: str, run_root: Path, workspace: Path
) -> dict[str, Any]:
    """Build a Kilo permission manifest for one step.

    The manifest is injected through KILO_PERMISSION and evaluated by Kilo before
    a tool runs. Kilo sends file paths relative to the session worktree: that is
    run_root when the sandbox is a Git worktree, but Kilo falls back to a higher
    ancestor (the drive root on Windows for non-Git projects) when it is not.
    Include workspace-relative patterns for every ancestor anchor so the same
    workspace rule matches regardless of which worktree Kilo chooses; never emit
    a bare "**" anchor (that would allow the whole worktree).
    external_directory rules stay absolute.
    """
    profile = profile_for(kind)
    workspace_patterns: set[str] = set()
    for anchor in _permission_anchors(run_root, workspace):
        for pattern in _relative_patterns(anchor, workspace):
            if pattern != "**":
                workspace_patterns.add(pattern)

    read: dict[str, str] = {"*": "allow"}
    read[".git/*"] = "deny"
    read["*/.git/*"] = "deny"
    read["*.env"] = "deny"
    read["*.env.*"] = "deny"
    read["*.pem"] = "deny"
    read["*.key"] = "deny"
    read["*.env.example"] = "allow"

    edit: dict[str, str] = {"*": "deny"}
    if profile == IMPLEMENT:
        edit["*"] = "allow"
    for pattern in workspace_patterns:
        edit[pattern] = "allow"
    edit["*.env"] = "deny"
    edit["*.env.*"] = "deny"
    edit["*.pem"] = "deny"
    edit["*.key"] = "deny"
    edit[".git/*"] = "deny"
    edit["*/.git/*"] = "deny"

    bash: dict[str, str] = {"*": "deny"}
    allowed = COMMAND_ALLOW_PREFIXES if profile == IMPLEMENT else READ_ONLY_PREFIXES
    for prefix in allowed:
        bash[prefix] = "allow"
        bash[f"{prefix} *"] = "allow"
    for pattern in (ensure(project).get("commands") or {}).get("allow") or []:
        bash[str(pattern)] = "allow"

    external: dict[str, str] = {"*": "deny"}
    for pattern in _path_patterns(workspace):
        external[pattern] = "allow"

    network = "allow" if profile == READ_ONLY and kind == "research" else "deny"
    rules: dict[str, Any] = {
        "*": {"*": "deny"},
        "read": read,
        "grep": {"*": "allow"},
        "glob": {"*": "allow"},
        "list": {"*": "allow"},
        "edit": edit,
        "write": edit,
        "patch": edit,
        "multiedit": edit,
        "bash": bash,
        "webfetch": {"*": network},
        "websearch": {"*": network},
        "parallel_*": {"*": network},
        "mcp": {"*": network},
        "external_directory": external,
        "task": {"*": "deny"},
        "question": {"*": "deny"},
        "suggest": {"*": "deny"},
        "repo_clone": {"*": "deny"},
        "repo_overview": {"*": "deny"},
        "agent_manager": {"*": "deny"},
        "doom_loop": {"*": "deny"},
        # Explicit browser denials must come after, and cover, any global Kilo
        # Playwright permissions (which otherwise merge in after the wildcard deny).
        "playwright_*": {"*": "deny"},
        "playwright_browser_*": {"*": "deny"},
        "playwright_webmcp_*": {"*": "deny"},
        "playwright_browser_evaluate": {"*": "deny"},
        "playwright_browser_run_code_unsafe": {"*": "deny"},
        "playwright_browser_file_upload": {"*": "deny"},
        "playwright_browser_drop": {"*": "deny"},
        "browser": {"*": "deny"},
        "browser_*": {"*": "deny"},
        "webmcp_*": {"*": "deny"},
    }
    return rules


def approval_hash(rules: dict[str, Any]) -> str:
    return digest(rules)
