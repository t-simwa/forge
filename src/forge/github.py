from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import policy
from .core import SECRET_PATTERNS, ForgeError, now, redact
from .stacks import ensure_baseline

SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".playwright-artifacts",
    "dist",
    "build",
}


def _command(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = shutil.which(command[0]) or command[0]
    if Path(executable).suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", executable, *command[1:]]
    return command


def run(
    command: list[str],
    cwd: Path,
    input_text: str | None = None,
    timeout: int = 300,
) -> dict[str, Any]:
    try:
        result = subprocess.run(
            _command(command),
            cwd=str(cwd),
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return {
            "command": " ".join(command),
            "ok": result.returncode == 0,
            "exit_code": result.returncode,
            "stdout": redact(result.stdout),
            "stderr": redact(result.stderr),
            "at": now(),
        }
    except FileNotFoundError as exc:
        return {
            "command": " ".join(command),
            "ok": False,
            "exit_code": 127,
            "stdout": "",
            "stderr": str(exc),
            "at": now(),
        }
    except subprocess.TimeoutExpired:
        return {
            "command": " ".join(command),
            "ok": False,
            "exit_code": 124,
            "stdout": "",
            "stderr": f"timed out after {timeout}s",
            "at": now(),
        }


def available() -> bool:
    return bool(shutil.which("gh") and shutil.which("git"))


def auth_status() -> dict[str, Any]:
    if not shutil.which("gh"):
        return {"ok": False, "error": "gh is not installed"}
    result = run(["gh", "auth", "status"], Path.cwd())
    return {"ok": result["ok"], "output": result["stdout"] or result["stderr"]}


def owner() -> str:
    result = run(["gh", "api", "user", "--jq", ".login"], Path.cwd())
    if not result["ok"] or not result["stdout"].strip():
        raise ForgeError("GitHub CLI is not authenticated", "github_auth")
    return result["stdout"].strip()


def repo_name(project: dict[str, Any]) -> str:
    return str(project.get("repository", {}).get("name") or project["slug"])


def github_url(project: dict[str, Any]) -> str:
    return f"https://github.com/{project['repository']['owner']}/{repo_name(project)}"


def scan_secrets(root: Path) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.stat().st_size > 2_000_000:
            continue
        if path.suffix.lower() in {
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".webp",
            ".ico",
            ".pdf",
            ".zip",
            ".gz",
            ".woff",
            ".woff2",
            ".ttf",
            ".mp4",
            ".webm",
            ".pyc",
        }:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pattern in SECRET_PATTERNS:
            for match in pattern.finditer(text):
                findings.append({"path": str(rel), "match": match.group(0)[:80]})
                break
    return findings


def _git_ready(project: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    root = Path(project["root"])
    actions: list[dict[str, Any]] = []
    if not (root / ".git").exists():
        actions.append(run(["git", "init", "-b", "main"], root))
    actions.append(run(["git", "config", "user.name", "Forge"], root))
    actions.append(run(["git", "config", "user.email", "forge@localhost"], root))
    status = run(["git", "status", "--porcelain"], root)
    if status["ok"] and status["stdout"].strip():
        actions.append(run(["git", "add", "-A"], root))
        actions.append(
            run(
                [
                    "git",
                    "commit",
                    "-m",
                    "chore: forge autonomous checkpoint",
                    "--no-gpg-sign",
                ],
                root,
            )
        )
    return {"actions": actions, "clean": not bool(status["stdout"].strip())}


def _security(project: dict[str, Any]) -> list[dict[str, Any]]:
    owner_name = project["repository"]["owner"]
    repo = repo_name(project)
    full = f"{owner_name}/{repo}"
    rows = [
        run(
            [
                "gh",
                "repo",
                "edit",
                full,
                "--enable-secret-scanning",
                "--enable-secret-scanning-push-protection",
                "--delete-branch-on-merge",
            ],
            Path(project["root"]),
        ),
        run(
            ["gh", "api", "-X", "PUT", f"repos/{full}/vulnerability-alerts"],
            Path(project["root"]),
        ),
        run(
            ["gh", "api", "-X", "PUT", f"repos/{full}/automated-security-fixes"],
            Path(project["root"]),
        ),
    ]
    return rows


def _ruleset_payload() -> dict[str, Any]:
    return {
        "name": "forge-main-protection",
        "target": "branch",
        "enforcement": "active",
        "conditions": {
            "ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []},
        },
        "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "pull_request",
                "parameters": {
                    "dismiss_stale_reviews_on_push": True,
                    "require_code_owner_review": False,
                    "require_last_push_approval": False,
                    "required_approving_review_count": 1,
                    "required_review_thread_resolution": True,
                },
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "verify"}],
                },
            },
        ],
    }


def _apply_ruleset(project: dict[str, Any]) -> dict[str, Any]:
    full = f"{project['repository']['owner']}/{repo_name(project)}"
    root = Path(project["root"])
    existing = run(["gh", "api", f"repos/{full}/rulesets"], root)
    if existing["ok"]:
        try:
            rows = json.loads(existing["stdout"] or "[]")
            if any(row.get("name") == "forge-main-protection" for row in rows):
                return {"ok": True, "skipped": True, "reason": "ruleset already exists"}
        except json.JSONDecodeError:
            pass
    payload = root / ".forge" / "github" / "ruleset.json"
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_text(json.dumps(_ruleset_payload(), indent=2), encoding="utf-8")
    result = run(
        [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{full}/rulesets",
            "--input",
            str(payload),
        ],
        root,
    )
    return {"ok": result["ok"], "result": result}


def prepare_repository(
    project: dict[str, Any],
    dry_run: bool = False,
    private: bool = True,
    push: bool = True,
    kind: str = "repository",
) -> dict[str, Any]:
    policy.enforce(
        project,
        policy.check_github(project, "create", kind),
        code="github_denied",
    )
    for host in ("github.com", "api.github.com"):
        policy.enforce(project, policy.check_host(project, host), code="network_denied")
    if dry_run:
        baseline = ensure_baseline(project)
        return {
            "ok": True,
            "dry_run": True,
            "baseline": baseline,
            "would_create": f"{owner()}/{repo_name(project)}",
            "visibility": "private" if private else "public",
            "protections": ["ruleset", "secret-scanning", "push-protection", "dependabot"],
        }
    if not available():
        raise ForgeError("git and gh are required for repository setup", "github_tool")
    root = Path(project["root"])
    findings = scan_secrets(root)
    if findings:
        raise ForgeError(
            f"secret scan blocked repository creation: {findings[0]['path']}",
            "secret_scan",
        )
    baseline = ensure_baseline(project)
    owner_name = owner()
    repo = repo_name(project)
    full = f"{owner_name}/{repo}"
    project["repository"] = {
        **(project.get("repository") or {}),
        "provider": "github",
        "owner": owner_name,
        "name": repo,
        "visibility": "private" if private else "public",
        "url": f"https://github.com/{full}",
        "baseline": baseline,
        "created_at": now(),
    }
    git = _git_ready(project, dry_run=False)
    view = run(["gh", "repo", "view", full, "--json", "url"], root)
    create: dict[str, Any] | None = None
    if not view["ok"]:
        visibility = "--private" if private else "--public"
        create = run(
            [
                "gh",
                "repo",
                "create",
                full,
                visibility,
                "--description",
                f"{project['name']} - created by Forge",
            ],
            root,
        )
        if not create["ok"]:
            raise ForgeError(
                f"GitHub repository creation failed: {create['stderr']}", "github_create"
            )
    remote = run(["git", "remote", "get-url", "origin"], root)
    if not remote["ok"]:
        run(["git", "remote", "add", "origin", f"https://github.com/{full}.git"], root)
    pushed = run(["git", "push", "-u", "origin", "main"], root) if push else None
    security = [] if not push else _security(project)
    ruleset = {} if not push else _apply_ruleset(project)
    protections_ok = bool(ruleset.get("ok")) if push else False
    project["repository"].update(
        {
            "status": "ready" if (pushed and pushed["ok"] and protections_ok) else "created",
            "pushed_at": now() if pushed and pushed["ok"] else None,
            "ruleset": ruleset,
            "security": [{"ok": row["ok"], "command": row["command"]} for row in security],
            "git": git,
            "warnings": [
                row["stderr"]
                for row in [*security, ruleset.get("result", {})]
                if isinstance(row, dict) and row.get("stderr")
            ],
        }
    )
    return {
        "ok": bool(pushed and pushed["ok"] and protections_ok),
        "repository": project["repository"],
        "baseline": baseline,
        "git": git,
        "pushed": pushed,
        "security": security,
        "ruleset": ruleset,
    }


def sync(
    project: dict[str, Any], message: str, kind: str = "ci"
) -> dict[str, Any]:
    policy.enforce(project, policy.check_github(project, "push", kind), code="github_denied")
    for host in ("github.com", "api.github.com"):
        policy.enforce(project, policy.check_host(project, host), code="network_denied")
    root = Path(project["root"])
    if not project.get("repository", {}).get("url"):
        raise ForgeError("repository is not configured", "github_repo")
    findings = scan_secrets(root)
    if findings:
        raise ForgeError(f"secret scan blocked push: {findings[0]['path']}", "secret_scan")
    run(["git", "add", "-A"], root)
    status = run(["git", "status", "--porcelain"], root)
    if status["stdout"].strip():
        commit = run(["git", "commit", "-m", message, "--no-gpg-sign"], root)
        if not commit["ok"]:
            raise ForgeError(f"git commit failed: {commit['stderr']}", "git_commit")
    push = run(["git", "push"], root)
    return {"ok": push["ok"], "push": push, "status": status}


def publish(
    project: dict[str, Any], version: str, notes: str, kind: str = "publish"
) -> dict[str, Any]:
    policy.enforce(project, policy.check_github(project, "release", kind), code="github_denied")
    for host in ("github.com", "api.github.com"):
        policy.enforce(project, policy.check_host(project, host), code="network_denied")
    root = Path(project["root"])
    sync(project, f"chore: release {version}")
    tag = f"v{version.lstrip('v')}"
    run(["git", "tag", "-a", tag, "-m", f"Forge release {tag}"], root)
    run(["git", "push", "origin", tag], root)
    notes_file = root / ".forge" / "release" / f"{tag}.md"
    notes_file.parent.mkdir(parents=True, exist_ok=True)
    notes_file.write_text(notes, encoding="utf-8")
    result = run(
        ["gh", "release", "create", tag, "--title", tag, "--notes-file", str(notes_file)],
        root,
    )
    return {"ok": result["ok"], "tag": tag, "url": project["repository"]["url"], "result": result}
