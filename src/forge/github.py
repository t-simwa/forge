from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import journal, policy
from .core import SECRET_PATTERNS, ForgeError, digest, now, redact
from .stacks import ensure_baseline

BASE_BRANCH = "main"
REQUIRED_CHECK = "verify"
REVIEWER_ENV = "FORGE_PR_REVIEWER"
TIMEOUT_ENV = "FORGE_PR_TIMEOUT"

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
        "bypass_actors": [],
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "pull_request",
                "parameters": {
                    "dismiss_stale_reviews_on_push": True,
                    "require_code_owner_review": False,
                    "require_last_push_approval": True,
                    "required_approving_review_count": 1,
                    "required_review_thread_resolution": True,
                    "allowed_merge_methods": ["squash"],
                },
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": REQUIRED_CHECK}],
                },
            },
            {
                "type": "merge_queue",
                "parameters": {
                    "check_response_timeout_minutes": 60,
                    "grouping_strategy": "ALLGREEN",
                    "max_entries_to_build": 5,
                    "max_entries_to_merge": 5,
                    "merge_method": "SQUASH",
                    "min_entries_to_merge": 1,
                    "min_entries_to_merge_wait_minutes": 5,
                },
            },
        ],
    }


def _apply_ruleset(project: dict[str, Any]) -> dict[str, Any]:
    full = f"{project['repository']['owner']}/{repo_name(project)}"
    root = Path(project["root"])
    existing = run(["gh", "api", f"repos/{full}/rulesets"], root)
    ruleset_id: int | None = None
    if existing["ok"]:
        try:
            rows = json.loads(existing["stdout"] or "[]")
            for row in rows:
                if row.get("name") == "forge-main-protection":
                    ruleset_id = int(row["id"])
                    break
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass
    payload = root / ".forge" / "github" / "ruleset.json"
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_text(json.dumps(_ruleset_payload(), indent=2), encoding="utf-8")
    if ruleset_id is None:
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
        return {"ok": result["ok"], "created": True, "result": result}
    result = run(
        [
            "gh",
            "api",
            "--method",
            "PUT",
            f"repos/{full}/rulesets/{ruleset_id}",
            "--input",
            str(payload),
        ],
        root,
    )
    return {"ok": result["ok"], "updated": True, "ruleset_id": ruleset_id, "result": result}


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
            "protections": [
                "pull-request-only",
                "required-review",
                "required-verify-check",
                "merge-queue",
                "secret-scanning",
                "push-protection",
                "dependabot",
            ],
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
        "pr_flow": True,
        "base_branch": BASE_BRANCH,
        "required_check": REQUIRED_CHECK,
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
    remote_main = run(["git", "ls-remote", "--heads", "origin", BASE_BRANCH], root)
    bootstrap = create is not None or not (remote_main["ok"] and remote_main["stdout"].strip())
    pushed = None
    if push:
        pushed = (
            run(["git", "push", "-u", "origin", BASE_BRANCH], root)
            if bootstrap
            else {
                "ok": True,
                "skipped": True,
                "reason": "remote main already exists; later changes require a pull request",
                "at": now(),
            }
        )
    security = [] if not push else _security(project)
    ruleset = {} if not push else _apply_ruleset(project)
    protections_ok = bool(ruleset.get("ok")) if push else False
    pushed_at = project["repository"].get("pushed_at")
    if pushed and pushed.get("ok") and not pushed.get("skipped"):
        pushed_at = now()
    project["repository"].update(
        {
            "status": "ready" if (pushed and pushed["ok"] and protections_ok) else "created",
            "pushed_at": pushed_at,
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


def _full_name(project: dict[str, Any]) -> str:
    return f"{project['repository']['owner']}/{repo_name(project)}"


def _reviewer(project: dict[str, Any], reviewer: str | None) -> str | None:
    return (
        reviewer
        or project.get("repository", {}).get("reviewer")
        or os.environ.get(REVIEWER_ENV)
        or None
    )


def _timeout() -> int:
    try:
        return max(60, int(os.environ.get(TIMEOUT_ENV, "900")))
    except ValueError:
        return 900


def _branch_name(project: dict[str, Any]) -> str:
    stamp = re.sub(r"[^0-9A-Za-z]+", "-", now()).strip("-")
    slug = re.sub(r"[^0-9A-Za-z]+", "-", str(project.get("slug") or "change")).strip("-")
    return f"forge/{slug}-{stamp}"


def _check_state(check: dict[str, Any]) -> str:
    return str(check.get("conclusion") or check.get("state") or "").upper()


def _check_name(check: dict[str, Any]) -> str:
    return str(check.get("name") or check.get("context") or "")


def pull_request_status(project: dict[str, Any], ref: str | int) -> dict[str, Any]:
    root = Path(project["root"])
    fields = (
        "number,url,state,isDraft,mergeable,mergeStateStatus,reviewDecision,"
        "statusCheckRollup,headRefName,baseRefName"
    )
    result = run(["gh", "pr", "view", str(ref), "--json", fields], root)
    if not result["ok"]:
        return {"ok": False, "error": result["stderr"] or result["stdout"], "result": result}
    try:
        pr = json.loads(result["stdout"] or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"invalid pull request JSON: {exc}", "result": result}
    reasons: list[str] = []
    if str(pr.get("state", "")).upper() != "OPEN":
        reasons.append("pull request is not open")
    if pr.get("isDraft"):
        reasons.append("pull request is a draft")
    if str(pr.get("baseRefName", "")) != BASE_BRANCH:
        reasons.append(f"base branch must be {BASE_BRANCH}")
    if str(pr.get("reviewDecision", "")).upper() != "APPROVED":
        reasons.append("pull request is not approved")
    if str(pr.get("mergeable", "")).upper() == "CONFLICTING":
        reasons.append("pull request has conflicts")
    checks = pr.get("statusCheckRollup") or []
    verify = [check for check in checks if _check_name(check) == REQUIRED_CHECK]
    if not verify:
        reasons.append(f"required check {REQUIRED_CHECK} has not reported")
    elif any(_check_state(check) not in {"SUCCESS", "NEUTRAL", "SKIPPED"} for check in verify):
        reasons.append(f"required check {REQUIRED_CHECK} is not green")
    return {
        "ok": not reasons,
        "pull_request": pr,
        "reasons": reasons,
        "result": result,
    }


def wait_for_pull_request(project: dict[str, Any], ref: str | int) -> dict[str, Any]:
    root = Path(project["root"])
    checks = run(
        ["gh", "pr", "checks", str(ref), "--watch", "--fail-fast"],
        root,
        timeout=_timeout(),
    )
    status = pull_request_status(project, ref)
    return {"ok": status["ok"], "checks": checks, "status": status}


def request_review(
    project: dict[str, Any], ref: str | int, reviewer: str | None = None
) -> dict[str, Any]:
    login = _reviewer(project, reviewer)
    if not login:
        return {"ok": True, "skipped": True, "reason": "no reviewer configured"}
    result = run(
        ["gh", "pr", "edit", str(ref), "--add-reviewer", login],
        Path(project["root"]),
    )
    return {"ok": result["ok"], "reviewer": login, "result": result}


def open_pull_request(
    project: dict[str, Any],
    message: str,
    body: str = "",
    kind: str = "ci",
    branch: str | None = None,
    reviewer: str | None = None,
    wait: bool = True,
) -> dict[str, Any]:
    policy.enforce(project, policy.check_github(project, "push", kind), code="github_denied")
    for host in ("github.com", "api.github.com"):
        policy.enforce(project, policy.check_host(project, host), code="network_denied")
    root = Path(project["root"])
    repository = project.get("repository") or {}
    if not repository.get("url"):
        raise ForgeError("repository is not configured", "github_repo")
    if repository.get("pr_flow") is False:
        raise ForgeError("direct main pushes are disabled; PR flow is off", "github_pr")
    findings = scan_secrets(root)
    if findings:
        raise ForgeError(f"secret scan blocked push: {findings[0]['path']}", "secret_scan")
    current = run(["git", "branch", "--show-current"], root)
    if not current["ok"]:
        raise ForgeError(f"cannot read git branch: {current['stderr']}", "git_branch")
    current_branch = current["stdout"].strip()
    target = branch or (
        current_branch if current_branch.startswith("forge/") else _branch_name(project)
    )
    if target == BASE_BRANCH:
        raise ForgeError("refusing to commit directly to main", "github_pr")
    if current_branch not in {BASE_BRANCH, target}:
        raise ForgeError(
            "switch to main or the Forge review branch before submitting", "git_branch"
        )
    if current_branch != target:
        checkout = run(["git", "checkout", "-B", target], root)
        if not checkout["ok"]:
            raise ForgeError(f"git branch failed: {checkout['stderr']}", "git_branch")
    run(["git", "add", "-A"], root)
    status = run(["git", "status", "--porcelain"], root)
    commit: dict[str, Any] | None = None
    if status["stdout"].strip():
        commit = run(["git", "commit", "-m", message, "--no-gpg-sign"], root)
        if not commit["ok"]:
            raise ForgeError(f"git commit failed: {commit['stderr']}", "git_commit")
    else:
        raise ForgeError("nothing to submit for review", "git_empty")
    push = run(["git", "push", "-u", "origin", target], root)
    if not push["ok"]:
        raise ForgeError(f"git branch push failed: {push['stderr']}", "github_push")
    listing = run(
        [
            "gh",
            "pr",
            "list",
            "--head",
            target,
            "--base",
            BASE_BRANCH,
            "--state",
            "open",
            "--json",
            "number,url",
        ],
        root,
    )
    rows: list[dict[str, Any]] = []
    if listing["ok"]:
        try:
            rows = json.loads(listing["stdout"] or "[]")
        except json.JSONDecodeError:
            rows = []
    created: dict[str, Any] | None = None
    if not rows:
        body_text = (
            body
            or f"Forge change from {target}.\n\nRequires review and the {REQUIRED_CHECK} check."
        )
        created = run(
            [
                "gh",
                "pr",
                "create",
                "--base",
                BASE_BRANCH,
                "--head",
                target,
                "--title",
                message,
                "--body",
                body_text,
            ],
            root,
        )
        if not created["ok"]:
            raise ForgeError(f"pull request creation failed: {created['stderr']}", "github_pr")
    status_result = pull_request_status(project, target)
    pr = status_result.get("pull_request") or {}
    number = pr.get("number")
    review = request_review(project, number or target, reviewer)
    wait_result = wait_for_pull_request(project, number or target) if wait else None
    if wait_result is not None:
        status_result = wait_result["status"]
        pr = status_result.get("pull_request") or pr
    result = {
        "ok": bool(status_result.get("ok")),
        "branch": target,
        "pull_request": pr,
        "status": status_result,
        "push": push,
        "commit": commit,
        "review": review,
    }
    project.setdefault("repository", {}).update(
        {
            "pr_flow": True,
            "base_branch": BASE_BRANCH,
            "required_check": REQUIRED_CHECK,
            "last_pull_request": {
                "number": pr.get("number"),
                "url": pr.get("url"),
                "branch": target,
                "at": now(),
            },
        }
    )
    return result


def merge_pull_request(project: dict[str, Any], ref: str | int) -> dict[str, Any]:
    status = pull_request_status(project, ref)
    if not status.get("ok"):
        reasons = "; ".join(status.get("reasons") or [status.get("error", "not mergeable")])
        raise ForgeError(f"pull request is not mergeable: {reasons}", "github_pr_gate")
    merge = run(
        ["gh", "pr", "merge", str(ref), "--auto", "--squash", "--delete-branch"],
        Path(project["root"]),
    )
    if not merge["ok"]:
        raise ForgeError(f"pull request merge failed: {merge['stderr']}", "github_merge")
    return {"ok": True, "pull_request": status.get("pull_request"), "merge": merge}


def wait_for_merge(project: dict[str, Any], ref: str | int) -> dict[str, Any]:
    root = Path(project["root"])
    deadline = time.monotonic() + _timeout()
    last: dict[str, Any] = {}
    while True:
        result = run(
            [
                "gh",
                "pr",
                "view",
                str(ref),
                "--json",
                "state,mergeCommit,url,autoMergeRequest",
            ],
            root,
            timeout=min(60, max(10, int(deadline - time.monotonic()))),
        )
        if not result["ok"]:
            return {"ok": False, "error": result["stderr"], "result": result}
        try:
            pr = json.loads(result["stdout"] or "{}")
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"invalid pull request JSON: {exc}", "result": result}
        last = {"pull_request": pr, "result": result}
        state = str(pr.get("state", "")).upper()
        if state == "MERGED":
            return {"ok": True, **last}
        if state != "OPEN" or not pr.get("autoMergeRequest"):
            return {"ok": False, **last}
        if time.monotonic() >= deadline:
            return {"ok": False, "error": "merge queue timed out", **last}
        time.sleep(5)


def sync(
    project: dict[str, Any],
    message: str,
    kind: str = "ci",
    reviewer: str | None = None,
    wait: bool = True,
) -> dict[str, Any]:
    return open_pull_request(project, message, kind=kind, reviewer=reviewer, wait=wait)


def release_history(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Return published releases in publication order without duplicates."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in project.get("releases") or []:
        if not isinstance(row, dict):
            continue
        if row.get("ok") is False:
            continue
        tag = str(row.get("tag") or row.get("version") or "")
        if not tag or tag in seen:
            continue
        seen.add(tag)
        rows.append(row)
    return rows


def previous_release(project: dict[str, Any], version: str | None = None) -> dict[str, Any] | None:
    """Return the most recent release other than the supplied version."""
    current = str(version or project.get("release", {}).get("version") or "").lstrip("v")
    for row in reversed(release_history(project)):
        value = str(row.get("version") or row.get("tag") or "").lstrip("v")
        if not current or value != current:
            return row
    return None


def publish(
    project: dict[str, Any],
    version: str,
    notes: str,
    kind: str = "publish",
    assets: list[str] | None = None,
) -> dict[str, Any]:
    tag = f"v{version.lstrip('v')}"
    run_id = f"github.publish:{project.get('id', 'project')}:{tag}"
    asset_paths = [str(path) for path in (assets or [])]

    def reconcile(_activity: dict[str, Any]) -> dict[str, Any]:
        existing = next(
            (
                row
                for row in project.get("releases") or []
                if isinstance(row, dict) and str(row.get("tag")) == tag and row.get("ok") is True
            ),
            None,
        )
        if existing is not None:
            return {
                "status": "completed",
                "result": {
                    "ok": True,
                    "tag": tag,
                    "url": (project.get("repository") or {}).get("url"),
                    "pull_request": existing.get("pull_request"),
                    "result": {"ok": True, "reconciled": True},
                },
                "summary": f"GitHub release {tag} already exists",
            }
        return {
            "status": "blocked",
            "reason": (
                f"GitHub release outcome for {tag} is uncertain; reconcile the release "
                "on GitHub before retrying"
            ),
        }

    result = journal.run_activity(
        project,
        run_id=run_id,
        activity_key="github.publish",
        kind="side_effect",
        name=f"github.publish:{tag}",
        action=lambda: _publish_impl(project, version, notes, kind, assets),
        args={
            "version": version,
            "tag": tag,
            "notes_hash": digest(notes),
            "kind": kind,
            "assets": asset_paths,
        },
        idempotent=False,
        reconcile=reconcile,
        owner=run_id,
        metadata={"tag": tag, "kind": kind},
        summary=f"publish GitHub release {tag}",
    )
    value = result.get("value")
    return value if isinstance(value, dict) else {"ok": bool(result.get("ok"))}


def _publish_impl(
    project: dict[str, Any],
    version: str,
    notes: str,
    kind: str = "publish",
    assets: list[str] | None = None,
) -> dict[str, Any]:
    policy.enforce(project, policy.check_github(project, "release", kind), code="github_denied")
    for host in ("github.com", "api.github.com"):
        policy.enforce(project, policy.check_host(project, host), code="network_denied")
    root = Path(project["root"])
    pr = open_pull_request(
        project,
        f"chore: release {version}",
        body=f"Forge release {version}. This pull request must pass review and {REQUIRED_CHECK}.",
        kind=kind,
        wait=True,
    )
    if not pr.get("ok"):
        return {"ok": False, "pull_request": pr.get("pull_request"), "sync": pr}
    number = (pr.get("pull_request") or {}).get("number")
    if not number:
        raise ForgeError("release pull request number is missing", "github_pr")
    merge_pull_request(project, number)
    merged = wait_for_merge(project, number)
    if not merged.get("ok"):
        return {
            "ok": False,
            "pull_request": merged.get("pull_request"),
            "merge": merged,
            "sync": pr,
        }
    fetch = run(["git", "fetch", "origin", BASE_BRANCH], root)
    checkout = run(["git", "checkout", BASE_BRANCH], root)
    fast_forward = run(["git", "merge", "--ff-only", f"origin/{BASE_BRANCH}"], root)
    if not all(row["ok"] for row in (fetch, checkout, fast_forward)):
        raise ForgeError("release branch could not fast-forward to merged main", "git_release")
    tag = f"v{version.lstrip('v')}"
    tagged = run(["git", "tag", "-a", tag, "-m", f"Forge release {tag}"], root)
    pushed_tag = run(["git", "push", "origin", tag], root)
    if not tagged["ok"] or not pushed_tag["ok"]:
        raise ForgeError("release tag failed", "git_release")
    notes_file = root / ".forge" / "release" / f"{tag}.md"
    notes_file.parent.mkdir(parents=True, exist_ok=True)
    notes_file.write_text(notes, encoding="utf-8")
    command = ["gh", "release", "create", tag, "--title", tag, "--notes-file", str(notes_file)]
    for asset in assets or []:
        if Path(asset).exists():
            command.append(str(Path(asset)))
    result = run(command, root)
    record = {
        "version": version,
        "tag": tag,
        "url": project["repository"]["url"],
        "at": now(),
        "pull_request": (merged.get("pull_request") or {}).get("number"),
        "ok": bool(result["ok"]),
    }
    releases = project.setdefault("releases", [])
    existing = next(
        (row for row in releases if isinstance(row, dict) and str(row.get("tag")) == tag),
        None,
    )
    if existing is None:
        releases.append(record)
    else:
        existing.update(record)
    project["release"] = {
        **(project.get("release") or {}),
        "previous": previous_release(project, version),
    }
    return {
        "ok": result["ok"],
        "tag": tag,
        "url": project["repository"]["url"],
        "pull_request": merged.get("pull_request"),
        "result": result,
    }
