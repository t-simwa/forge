from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path
from typing import Any

from . import browser, policy, router, security, supply_chain
from . import evidence as evidence_store
from .artifacts import audit as artifact_audit
from .artifacts import specs_for
from .core import ForgeError, digest
from .lifecycle import ensure_stage_state, stage_def

RISK = {
    "research": "LOW",
    "questions": "LOW",
    "artifacts": "MEDIUM",
    "implementation": "HIGH",
    "verification": "HIGH",
    "repository": "HIGH",
    "ci": "HIGH",
    "supply-chain": "MEDIUM",
    "publish": "CRITICAL",
    "deploy": "CRITICAL",
    "evidence": "MEDIUM",
    "gate": "HIGH",
    "advance": "LOW",
}
RISK_ORDER = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
TTL_MINUTES = 30


def risk_for(step: dict[str, Any]) -> str:
    value = RISK.get(step.get("kind", ""), "HIGH")
    if step.get("stage") == "release" and step.get("kind") in {"publish", "deploy"}:
        return "CRITICAL"
    return value


def _step_position(step: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    stage_steps = [row for row in steps if row.get("stage") == step.get("stage")]
    ids = [row["id"] for row in stage_steps]
    number = ids.index(step["id"]) + 1 if step["id"] in ids else None
    pending = sum(1 for row in stage_steps if row.get("status") in {"pending", "awaiting_approval"})
    return {"number": number, "total": len(stage_steps), "pending": pending}


def _git(root: Path, *args: str) -> str | None:
    if not (root / ".git").exists():
        return None
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _numstat(root: Path, *args: str) -> dict[str, Any]:
    raw = _git(root, *args)
    files: list[str] = []
    additions = 0
    deletions = 0
    if not raw:
        return {"files": files, "additions": additions, "deletions": deletions}
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add, delete, path = parts[0], parts[1], parts[2]
        files.append(path)
        additions += int(add) if add.isdigit() else 0
        deletions += int(delete) if delete.isdigit() else 0
    return {"files": files, "additions": additions, "deletions": deletions}


def working_tree(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    if not (root / ".git").exists():
        return {
            "available": False,
            "dirty": False,
            "files": [],
            "additions": 0,
            "deletions": 0,
            "note": "not a git repository",
        }
    status = _git(root, "status", "--porcelain")
    rows = [line for line in (status or "").splitlines() if line.strip()]
    staged = _numstat(root, "diff", "--cached", "--numstat")
    unstaged = _numstat(root, "diff", "--numstat")
    files = sorted({*staged["files"], *unstaged["files"], *(row[3:] for row in rows)})
    additions = staged["additions"] + unstaged["additions"]
    deletions = staged["deletions"] + unstaged["deletions"]
    return {
        "available": True,
        "dirty": bool(rows),
        "files": files[:50],
        "file_count": len(files),
        "truncated": len(files) > 50,
        "additions": additions,
        "deletions": deletions,
    }


def _planned(project: dict[str, Any], step: dict[str, Any]) -> list[dict[str, Any]]:
    kind = step.get("kind")
    stage = stage_def(step["stage"])
    if kind == "implementation":
        tasks = (project.get("delivery") or {}).get("tasks") or []
        return [
            {
                "kind": "task",
                "id": task.get("id"),
                "title": task.get("title"),
                "status": task.get("status"),
                "validation": task.get("validation"),
                "files": task.get("files") or [],
            }
            for task in tasks
            if task.get("status") != "complete"
        ]
    if kind == "artifacts":
        return [
            {
                "kind": "artifact",
                "key": spec["key"],
                "title": spec["title"],
                "artifact_kind": spec["kind"],
            }
            for spec in specs_for(stage.id, project["profile"])
        ]
    if kind == "questions":
        from .questions import for_stage

        answers = ensure_stage_state(project, stage.id).get("answers") or {}
        return [
            {"kind": "question", "id": row["id"], "title": row.get("question") or row["id"]}
            for row in for_stage(stage.id)
            if row["id"] not in answers
        ]
    summary = {
        "research": "Run Parallel search and fetch, then write cited research.json.",
        "verification": "Build the independent review packet and run the verification gates.",
        "repository": "Prepare the private repository, branch and first checkpoint.",
        "ci": "Generate and push the stack-aware CI and security baseline.",
        "supply-chain": "Generate SBOM, JUnit, coverage and attestation evidence.",
        "publish": "Publish the verified release and its assets.",
        "deploy": "Deploy the verified release with its recorded configuration.",
        "evidence": "Run validation and security commands and record exit codes and hashes.",
        "gate": "Verify the evidence packet and record the stage gate decision.",
        "advance": "Advance the lifecycle only after the gate is bound and valid.",
    }
    return [{"kind": "action", "title": summary.get(str(kind or ""), step.get("detail", ""))}]


def _runs(project: dict[str, Any], step: dict[str, Any]) -> list[str]:
    kind = step.get("kind")
    if kind in {"research", "questions", "advance"}:
        return ["No shell commands."]
    if kind == "implementation":
        planned = _planned(project, step)
        validations = sorted({row["validation"] for row in planned if row.get("validation")})
        return validations or ["stack lint, test and build commands"]
    if kind == "artifacts":
        return ["artifact validation (json, markdown, openapi, sarif, cyclonedx)"]
    if kind == "verification":
        return ["forge verify --independent", "forge browser --record", "security controls"]
    if kind == "repository":
        return ["git init", "git add -A", "git commit", "gh repo create --private"]
    if kind == "ci":
        return ["write .github/workflows/ci.yml", "git push", "gh api repository security settings"]
    if kind == "supply-chain":
        return ["forge supply-chain --stage release --record"]
    if kind == "publish":
        return ["gh release create", "upload SBOM, JUnit, coverage, attestation"]
    if kind == "deploy":
        return ["docker compose build", "docker compose up -d", "health check"]
    if kind == "evidence":
        return ["stack lint, test and build", "forge security --control <all> --record"]
    if kind == "gate":
        return ["forge gate --action pass", "evidence packet and approval validation"]
    return [str(step.get("detail") or kind)]


def _security_status(project: dict[str, Any], stage_id: str) -> dict[str, Any]:
    state = ensure_stage_state(project, stage_id)
    required = {f"forge security --control {control}" for control in security.CONTROLS}
    latest: dict[str, dict[str, Any]] = {}
    for row in state.get("evidence", []):
        if row.get("kind") == "security":
            latest[str(row.get("command"))] = row
    missing = sorted(required - set(latest))
    failed = sorted(
        command
        for command in required & set(latest)
        if int(latest[command].get("exit_code", 1)) != 0
    )
    return {
        "ok": not missing and not failed,
        "missing": missing,
        "failed": failed,
        "recorded": len(required & set(latest)),
        "required": len(required),
    }


def _evidence(project: dict[str, Any], step: dict[str, Any]) -> list[dict[str, Any]]:
    stage_id = step["stage"]
    state = ensure_stage_state(project, stage_id)
    rows: list[dict[str, Any]] = []
    for artifact in artifact_audit(project, stage_id)["stages"][0]["artifacts"]:
        rows.append(
            {
                "label": f"artifact {artifact['key']}",
                "status": "ok" if artifact["ok"] else artifact["status"],
                "detail": artifact["title"],
            }
        )
    evidence = state.get("evidence") or []
    if evidence:
        last = evidence[-1]
        rows.append(
            {
                "label": "validation evidence",
                "status": "ok" if int(last.get("exit_code", 1)) == 0 else "failed",
                "detail": str(last.get("command")),
            }
        )
    else:
        rows.append(
            {"label": "validation evidence", "status": "missing", "detail": "no command recorded"}
        )
    if stage_id in evidence_store.HIGH_RISK_STAGES or step.get("kind") in {
        "verification",
        "gate",
        "publish",
        "deploy",
    }:
        status = _security_status(project, stage_id)
        rows.append(
            {
                "label": "security controls",
                "status": "ok"
                if status["ok"]
                else f"{status['recorded']}/{status['required']} recorded",
                "detail": ", ".join(status["missing"] + status["failed"]) or "all controls pass",
            }
        )
    if step.get("kind") in {"verification", "gate", "publish", "deploy"}:
        report = browser.latest(project, stage_id)
        if report:
            rows.append(
                {
                    "label": "browser journey",
                    "status": str(report.get("status") or "unknown"),
                    "detail": str(report.get("url") or "no url"),
                }
            )
        else:
            rows.append(
                {"label": "browser journey", "status": "missing", "detail": "run forge browser"}
            )
    if step.get("kind") == "supply-chain" or stage_id == "release":
        report = supply_chain.verify(project, stage_id)
        rows.append(
            {
                "label": "supply chain",
                "status": "ok" if report.get("ok") else "missing",
                "detail": "; ".join(report.get("errors") or []) or "verified for current commit",
            }
        )
    verification = state.get("verification") or {}
    if verification:
        rows.append(
            {
                "label": "verification verdict",
                "status": "ok" if verification.get("ok") else str(verification.get("verdict")),
                "detail": f"{verification.get('critical', 0)} critical, "
                f"{len(verification.get('findings') or [])} findings",
            }
        )
    return rows


def _policy(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    described = policy.describe(project, step.get("kind", "research"))
    network = described.get("network") or {}
    filesystem = described.get("filesystem") or {}
    secrets = described.get("secrets") or {}
    return {
        "profile": described.get("profile"),
        "write_scope": filesystem.get("write") or filesystem,
        "network": network.get("allow") or network,
        "secrets": (
            f"{secrets.get('mode', 'none')} · {len(secrets.get('env_allow') or [])} env patterns"
        ),
        "github": described.get("github"),
        "commands": described.get("commands"),
        "violations": described.get("violations", 0),
    }


def _rollback(step: dict[str, Any]) -> str:
    kind = step.get("kind")
    if kind == "implementation":
        return (
            "Task worktrees are isolated; a failed task does not change the base branch. "
            "The last good commit remains, and the step retries before it stops."
        )
    if kind in {"artifacts", "evidence", "supply-chain"}:
        return (
            "New artifacts and evidence are staged; an unapproved draft is never promoted. "
            "Existing approved versions remain valid until a replacement passes."
        )
    if kind in {"repository", "ci", "publish", "deploy"}:
        return (
            "Remote changes are not rolled back automatically. Inspect the branch, PR, release "
            "or deployment, then retry only after confirming the remote state."
        )
    return (
        "The last checkpoint is preserved. Rejection pauses the project and does not delete "
        "committed work."
    )


def _commands(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    pid = project["id"]
    sid = step["id"]
    return {
        "next": f'forge run next "{pid}"',
        "approve": f'forge run "{pid}" --action approve --step {sid}',
        "reject": f'forge run "{pid}" --action reject --step {sid} --reason "..."',
        "diff": f'forge review "{pid}" --view diff --step {sid}',
        "evidence": f'forge review "{pid}" --view evidence --step {sid}',
        "policy": f'forge policy "{pid}" --step {sid}',
    }


def _diff_preview(
    project: dict[str, Any], step: dict[str, Any], tree: dict[str, Any], changed: list[str]
) -> dict[str, Any]:
    root = Path(project["root"])
    patch = ""
    if tree.get("available"):
        patch = (
            _git(root, "diff", "HEAD", "--no-color", "--unified=1")
            or _git(root, "diff", "--no-color", "--unified=1")
            or ""
        )
    limit = 4000
    return {
        "headline": (
            f"{tree.get('file_count', 0)} working-tree files, "
            f"+{tree.get('additions', 0)}/-{tree.get('deletions', 0)}"
            if tree.get("available")
            else "working tree unavailable"
        ),
        "working_tree": tree,
        "planned_files": changed[:50],
        "patch": patch[:limit],
        "patch_truncated": len(patch) > limit,
        "command": f'forge review "{project["id"]}" --view diff --step {step["id"]}',
    }


def _preview_commands(
    project: dict[str, Any], step: dict[str, Any], planned: list[dict[str, Any]]
) -> list[str]:
    kind = step.get("kind")
    stage = step["stage"]
    if kind == "implementation":
        validations = sorted({row["validation"] for row in planned if row.get("validation")})
        return validations or [
            "edit files in isolated task workspaces",
            "run task validation commands",
        ]
    if kind == "artifacts":
        rows = []
        for row in planned:
            if row.get("kind") == "artifact":
                rows.append(f"write .forge/artifacts/{stage}/{row['key']}/<version>/artifact.md")
        return rows[:12]
    if kind == "research":
        return ["parallel_web_search", "parallel_web_fetch", "write research.json"]
    if kind == "questions":
        return [
            f'forge next "{project["id"]}" --stage {stage}',
            f'forge answer "{project["id"]}" --stage {stage} --question <id> --value <value>',
        ]
    commands = {
        "verification": [
            f'forge verify "{project["id"]}" --independent',
            f'forge browser "{project["id"]}" --stage {stage} --record',
            "forge security --control <all> --record",
        ],
        "repository": [
            "git init",
            "git add -A",
            "git commit -m <message>",
            "gh repo create <owner>/<repo> --private",
            "git push -u origin main",
            "gh api repos/<owner>/<repo>/rulesets",
        ],
        "ci": [
            f'forge github "{project["id"]}" --action ci',
            "git push origin <branch>",
        ],
        "supply-chain": [f'forge supply-chain "{project["id"]}" --stage {stage} --record'],
        "publish": [
            f"verify release gate for {stage}",
            "git tag -a v<version> -m <message>",
            "git push origin v<version>",
            "gh release create v<version> --notes-file <notes> <assets...>",
        ],
        "deploy": [
            "docker build -t <image> .",
            "docker run --rm -d --name <container> -p 127.0.0.1::<port> <image>",
            "GET <health_url>",
            "smoke GET <smoke_paths>",
            "docker stop <container>; docker rm <container>",
        ],
        "evidence": [
            f'forge validate "{project["id"]}" --stage {stage} --record',
            "forge security --control <all> --record",
        ],
        "gate": [
            f'forge gate "{project["id"]}" --stage {stage} --action pass',
            "verify evidence packet and approval binding",
        ],
        "advance": [f'forge stage "{project["id"]}" --stage {stage} --action next'],
        "human": [
            f'forge wizard "{project["id"]}" --action status',
            "complete human-only credential/infrastructure steps",
        ],
    }
    return commands.get(str(kind or ""), _runs(project, step))


def _preview_artifacts(
    project: dict[str, Any],
    step: dict[str, Any],
    planned: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    root = Path(project["root"])
    kind = step.get("kind")
    stage = step["stage"]
    rows: list[dict[str, Any]] = []

    def add(path: str, artifact_kind: str, action: str, relative_to_root: bool = True) -> None:
        exists = (root / path).exists() if relative_to_root else Path(path).exists()
        rows.append(
            {
                "path": path,
                "kind": artifact_kind,
                "action": action,
                "exists": exists,
            }
        )

    if kind == "implementation":
        for path in sorted({path for row in planned for path in row.get("files") or []}):
            add(str(path), "source file", "create or modify")
    if kind == "artifacts":
        for row in planned:
            if row.get("kind") == "artifact":
                add(
                    f".forge/artifacts/{stage}/{row['key']}",
                    str(row.get("artifact_kind") or "artifact"),
                    "author, validate and approve",
                )
    if stage == "release" or kind in {"supply-chain", "publish"}:
        for name in (
            "sbom.cdx.json",
            "junit.xml",
            "coverage.json",
            "attestation.json",
            "release-manifest.json",
        ):
            add(
                f".forge/release/evidence/{name}",
                "tool-generated release evidence",
                "generate and verify" if kind != "publish" else "attach to release",
            )
        if kind == "publish":
            version = str((project.get("release") or {}).get("version") or "0.1.0").lstrip("v")
            add(
                ".forge/artifacts/release/release-notes/v1/artifact.md",
                "release notes",
                "attach as release body",
            )
            rows.append(
                {
                    "path": f"release tag v{version}",
                    "kind": "git tag",
                    "action": "sign and push through PR flow",
                    "exists": False,
                }
            )
    if kind in {"verification", "evidence", "gate"} or stage in evidence_store.HIGH_RISK_STAGES:
        add(f".forge/security/{stage}/security.sarif", "security SARIF", "generate from tool")
        add(f".forge/security/{stage}/security.json", "security report", "generate from tool")
    if kind in {"repository", "ci"}:
        add(".github/workflows/forge-ci.yml", "CI workflow", "generate and push")
        add("Dockerfile", "container baseline", "keep in repository")
    if kind == "deploy":
        add("Dockerfile", "container image", "build")
        add("docker-compose.yml", "compose baseline", "inspect")
    return rows[:40]


def _preview_environment(
    project: dict[str, Any],
    step: dict[str, Any],
    stage: Any,
    tree: dict[str, Any],
    candidate: dict[str, Any],
    settings: dict[str, Any],
    policy_view: dict[str, Any],
) -> dict[str, Any]:
    raw_repository = project.get("repository")
    repository: dict[str, Any] = raw_repository if isinstance(raw_repository, dict) else {}
    raw_release = project.get("release")
    release: dict[str, Any] = raw_release if isinstance(raw_release, dict) else {}
    raw_operations = project.get("operations")
    operations: dict[str, Any] = raw_operations if isinstance(raw_operations, dict) else {}
    raw_deploy = project.get("deploy")
    deploy_config: dict[str, Any] = raw_deploy if isinstance(raw_deploy, dict) else {}
    version = str(release.get("version") or "0.1.0")
    environment = {
        "root": project["root"],
        "workspace": step.get("workspace"),
        "stage": stage.id,
        "step_kind": step.get("kind"),
        "profile": project.get("profile"),
        "executor": settings.get("executor"),
        "approval_mode": settings.get("approval", "every_step"),
        "execution": settings.get("execution", "serial"),
        "git_available": bool(tree.get("available")),
        "branch": candidate.get("branch"),
        "commit": candidate.get("commit"),
        "dirty": candidate.get("dirty"),
        "repository": {
            "provider": repository.get("provider", "github"),
            "owner": repository.get("owner"),
            "name": repository.get("name"),
            "url": repository.get("url"),
            "visibility": repository.get("visibility") or settings.get("github"),
            "base_branch": repository.get("base_branch", "main"),
            "status": repository.get("status"),
        },
        "release": {
            "version": version,
            "tag": release.get("tag") or f"v{version.lstrip('v')}",
            "published": bool(release.get("published")),
        },
        "deploy": {
            "mode": settings.get("deploy") or operations.get("mode") or "local_docker",
            "environment": operations.get("environment")
            or operations.get("deploy_target")
            or deploy_config.get("environment")
            or "local_docker",
            "health_url": operations.get("health_url") or deploy_config.get("health_url"),
            "url": operations.get("url") or deploy_config.get("url"),
        },
        "network": policy_view.get("network"),
        "secrets": policy_view.get("secrets"),
    }
    return environment


def build(
    project: dict[str, Any],
    step: dict[str, Any],
    steps: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stage = stage_def(step["stage"])
    candidate = evidence_store.candidate(project, stage.id)
    settings = settings or {}
    budget_state = router.budget(project, step.get("stage"))
    try:
        routed = router.route(project, str(step.get("kind") or "implementation"), step.get("stage"))
    except ForgeError as exc:
        routed = {"ok": False, "reason": str(exc), "primary": None, "budget": budget_state}
    primary_model = routed.get("primary") or {}
    token_caps = [
        value
        for value in (
            (budget_state.get("step") or {}).get("token_limit"),
            (budget_state.get("attempt") or {}).get("token_limit"),
        )
        if value is not None
    ]
    cost_preview = None
    if primary_model.get("cost_per_1k") is not None and token_caps:
        cost_preview = round(float(primary_model["cost_per_1k"]) * min(token_caps) / 1000, 6)
    tree = working_tree(project)
    planned = _planned(project, step)
    artifact_paths = [
        f".forge/artifacts/{stage.id}/{row['key']}"
        for row in planned
        if row.get("kind") == "artifact"
    ]
    task_files = sorted({path for row in planned for path in row.get("files") or []})
    changed = sorted({*artifact_paths, *task_files})
    diff_headline = (
        f"{tree.get('file_count', 0)} working-tree files, "
        f"+{tree.get('additions', 0)}/-{tree.get('deletions', 0)}"
        if tree.get("available")
        else "working tree unavailable"
    )
    policy_view = _policy(project, step)
    preview_commands = _preview_commands(project, step, planned)
    preview_artifacts = _preview_artifacts(project, step, planned)
    preview_diff = _diff_preview(project, step, tree, changed)
    preview_environment = _preview_environment(
        project, step, stage, tree, candidate, settings, policy_view
    )
    product = {
        "name": project["name"],
        "id": project["id"],
        "stage": stage.id,
        "stage_name": stage.name,
        "root": project["root"],
    }
    card = {
        "schema_version": 1,
        "project": product,
        "step": {
            "id": step["id"],
            "kind": step.get("kind"),
            "key": step.get("key"),
            "title": step.get("title"),
            "detail": step.get("detail"),
            "status": step.get("status"),
            "attempts": step.get("attempts", 0),
            "position": _step_position(step, steps or [step]),
        },
        "risk": risk_for(step),
        "acts_on": {
            "root": project["root"],
            "branch": candidate.get("branch"),
            "commit": (candidate.get("commit") or "")[:10] or None,
            "dirty": candidate.get("dirty"),
            "workspace": step.get("workspace"),
        },
        "changes": {
            "planned": planned,
            "planned_count": len(planned),
            "files": changed[:50],
            "note": "Planned targets; the working tree preview is the current repository state.",
        },
        "diff": {
            "working_tree": tree,
            "headline": diff_headline,
            "preview": f'forge review "{project["id"]}" --view diff --step {step["id"]}',
        },
        "preview": {
            "diff": preview_diff,
            "commands": preview_commands,
            "artifacts": preview_artifacts,
            "environment": preview_environment,
        },
        "runs": _runs(project, step),
        "evidence": _evidence(project, step),
        "policy": policy_view,
        "budget": {
            "tracked": bool(budget_state.get("limits")) or bool(routed.get("configured")),
            "executor": settings.get("executor"),
            "repair_attempts": settings.get("repair_attempts"),
            "workers": settings.get("workers"),
            "workers_reserved": True,
            "execution": settings.get("execution", "serial"),
            "spend": settings.get("spend"),
            "model": (routed.get("primary") or {}).get("selector"),
            "route": routed.get("kind"),
            "fallback": routed.get("fallback"),
            "project_remaining": (budget_state.get("project") or {}).get("cost_remaining"),
            "stage_remaining": (budget_state.get("stage") or {}).get("cost_remaining"),
            "cost_per_1k": primary_model.get("cost_per_1k"),
            "step_limit": budget_state.get("step"),
            "attempt_limit": budget_state.get("attempt"),
            "cost_preview": cost_preview,
            "allowed": budget_state.get("allowed", True),
            "note": (
                "Model and remaining budget are selected by the router."
                if routed.get("configured")
                else "No router config; the executor default model is used and budgets are unset."
            ),
        },
        "approval": {
            "required": True,
            "mode": settings.get("approval", "every_step"),
            "ttl_minutes": TTL_MINUTES,
            "scope": {
                "step_id": step["id"],
                "step_kind": step.get("kind"),
                "stage": stage.id,
                "commit": candidate.get("commit"),
                "tree_hash": candidate.get("tree_hash"),
                "artifacts": [
                    {
                        "key": row["key"],
                        "id": row.get("artifact_id"),
                        "version": row.get("version"),
                        "sha256": row.get("sha256"),
                    }
                    for row in candidate.get("artifacts") or []
                ],
            },
            "effect": (
                f"Single use. Authorises only this step, expires {TTL_MINUTES} minutes after "
                "approval, and is bound to the commit and artifact hashes shown here."
            ),
        },
        "failure": {
            "rejection": (
                "Rejecting pauses the project, records the reason and preserves the last checkpoint."
            ),
            "execution": (
                f"A failed execution retries up to {settings.get('repair_attempts', 3)} times, "
                "then stops with its error."
            ),
            "rollback": _rollback(step),
        },
        "commands": _commands(project, step),
    }
    card["hash"] = digest(card)
    return card


def _wrap(label: str, value: str, width: int = 92) -> list[str]:
    prefix = f" {label:<10} "
    lines = textwrap.wrap(value, width=width, break_long_words=False, break_on_hyphens=False)
    if not lines:
        return [prefix.rstrip()]
    out = [prefix + lines[0]]
    out.extend(" " * len(prefix) + line for line in lines[1:])
    return out


def render(card: dict[str, Any]) -> str:
    width = 94
    title = (
        f"APPROVAL NEEDED  {card['project']['name']} / {card['project']['stage_name']}"
        f"  Risk: {card['risk']}"
    )
    lines = ["=" * width, title[:width], "=" * width]
    lines.append(f"{card['step']['title']}")
    if card["step"].get("detail"):
        lines.extend(textwrap.wrap(card["step"]["detail"], width=width))
    lines.append("")
    acts = card["acts_on"]
    lines.extend(_wrap("ACTS ON", f"{acts['root']}"))
    lines.extend(
        _wrap(
            "",
            f"branch {acts.get('branch') or 'none'} @ {acts.get('commit') or 'no commit'}"
            f" · working tree {'dirty' if acts.get('dirty') else 'clean'}",
        )
    )
    changes = card["changes"]
    summary = f"{changes['planned_count']} planned item(s); {card['diff']['headline']}"
    lines.extend(_wrap("CHANGES", summary))
    for row in changes["planned"][:6]:
        if row.get("kind") == "task":
            text = f"task {row.get('id')} — {row.get('title')} ({row.get('validation') or 'no command'})"
        elif row.get("kind") == "artifact":
            text = f"artifact {row['key']} — {row['title']}"
        else:
            text = str(row.get("title"))
        lines.extend(_wrap("", text))
    if len(changes["planned"]) > 6:
        lines.extend(_wrap("", f"... {len(changes['planned']) - 6} more"))
    if changes.get("files"):
        lines.extend(_wrap("", "files: " + ", ".join(changes["files"][:8])))
    preview = card.get("preview") or {}
    preview_diff = preview.get("diff") or {}
    if preview_diff.get("patch"):
        patch_lines = str(preview_diff.get("patch")).splitlines()
        lines.append(" DIFF       preview (first lines)")
        for patch_line in patch_lines[:8]:
            lines.append("   " + patch_line[:88])
        if len(patch_lines) > 8 or preview_diff.get("patch_truncated"):
            lines.append("   ...")
    preview_commands = preview.get("commands") or []
    if preview_commands:
        lines.extend(_wrap("COMMANDS", str(preview_commands[0])))
        for command in preview_commands[1:4]:
            lines.extend(_wrap("", str(command)))
        if len(preview_commands) > 4:
            lines.extend(_wrap("", f"... {len(preview_commands) - 4} more"))
    preview_artifacts = preview.get("artifacts") or []
    for artifact in preview_artifacts[:5]:
        state = "exists" if artifact.get("exists") else "planned"
        lines.extend(
            _wrap(
                "ARTIFACTS",
                f"{artifact.get('path')} [{artifact.get('kind')}; {artifact.get('action')}; {state}]",
            )
        )
    if len(preview_artifacts) > 5:
        lines.extend(_wrap("", f"... {len(preview_artifacts) - 5} more"))
    preview_env = preview.get("environment") or {}
    if preview_env:
        repo = preview_env.get("repository") or {}
        release = preview_env.get("release") or {}
        deploy = preview_env.get("deploy") or {}
        environment_text = (
            f"root {preview_env.get('root')} · stage {preview_env.get('stage')} · "
            f"executor {preview_env.get('executor')} · approval {preview_env.get('approval_mode')} · "
            f"repo {repo.get('owner') or 'unset'}/{repo.get('name') or 'unset'} "
            f"({repo.get('visibility') or 'unset'}) · release {release.get('version')} "
            f"{release.get('tag')} · deploy {deploy.get('mode')} {deploy.get('environment')}"
        )
        lines.extend(_wrap("ENVIRON", environment_text))
    lines.extend(_wrap("RUNS", " · ".join(card["runs"])))
    for row in card["evidence"]:
        lines.extend(
            _wrap("EVIDENCE", f"[{row['status']}] {row['label']} — {row.get('detail') or ''}")
        )
    pol = card["policy"]
    lines.extend(
        _wrap(
            "POLICY",
            f"profile {pol.get('profile')} · network {pol.get('network')} · "
            f"secrets {pol.get('secrets')} · violations {pol.get('violations')}",
        )
    )
    budget = card["budget"]
    routed_model = budget.get("model") or "executor default"
    remaining = budget.get("stage_remaining")
    preview = budget.get("cost_preview")
    preview_text = f" · cost preview {preview}" if preview is not None else ""
    lines.extend(
        _wrap(
            "BUDGET",
            f"model {routed_model} · remaining {remaining if remaining is not None else 'unset'}"
            f"{preview_text} · executor {budget.get('executor')} · repair attempts "
            f"{budget.get('repair_attempts')} · workers {budget.get('workers')} "
            f"(reserved; execution {budget.get('execution', 'serial')}) · spend {budget.get('spend')}",
        )
    )
    approval = card["approval"]
    lines.extend(
        _wrap(
            "APPROVAL",
            f"single use · expires {approval['ttl_minutes']} min after approval · "
            f"scope step {approval['scope']['step_id']} · commit "
            f"{(approval['scope'].get('commit') or 'none')[:10]}",
        )
    )
    failure = card["failure"]
    lines.extend(_wrap("IF FAILS", failure["rollback"]))
    lines.extend(_wrap("REJECT", failure["rejection"]))
    lines.append("")
    lines.extend(_wrap("NEXT", card["commands"]["approve"]))
    lines.extend(_wrap("", "review: " + card["commands"]["diff"]))
    lines.extend(_wrap("", "evidence: " + card["commands"]["evidence"]))
    lines.append("=" * width)
    return "\n".join(lines)


def render_diff(data: dict[str, Any]) -> str:
    width = 94
    lines = ["=" * width]
    lines.append(f"DIFF PREVIEW  {data['project']} / {data['step']['title']}"[:width])
    lines.append("=" * width)
    tree = data["working_tree"]
    candidate = data["candidate"]
    lines.append(
        f"Branch {candidate.get('branch') or 'none'} @ {(candidate.get('commit') or 'none')[:10]}"
        f" · {'dirty' if tree.get('dirty') else 'clean'}"
    )
    lines.append(
        f"Working tree: {tree.get('file_count', 0)} files, "
        f"+{tree.get('additions', 0)}/-{tree.get('deletions', 0)}"
    )
    if data.get("stat"):
        lines.append("")
        lines.append(data["stat"])
    if data.get("untracked"):
        lines.append("")
        lines.append("Untracked:")
        lines.extend(f"  {path}" for path in data["untracked"][:20])
        if len(data["untracked"]) > 20:
            lines.append(f"  ... {len(data['untracked']) - 20} more")
    lines.append("")
    if data.get("patch"):
        lines.append(data["patch"])
        if data.get("truncated"):
            lines.append("... patch truncated; rerun with more context if needed.")
    else:
        lines.append("No tracked changes.")
    lines.append("=" * width)
    return "\n".join(lines)


def render_evidence(data: dict[str, Any]) -> str:
    width = 94
    lines = ["=" * width]
    lines.append(f"EVIDENCE  {data['project']} / {data['step']['title']}"[:width])
    lines.append("=" * width)
    candidate = data["candidate"]
    lines.append(
        f"Commit {(candidate.get('commit') or 'none')[:10]}"
        f" · artifact fingerprint {str(candidate.get('fingerprint') or 'none')[:16]}"
    )
    artifacts = data["artifacts"]
    lines.append(f"Artifacts: {'ok' if artifacts.get('ok') else 'blocked'}")
    for row in artifacts.get("artifacts") or []:
        lines.append(
            f"  [{row.get('status')}] {row['key']} v{row.get('version') or '-'} — {row['title']}"
        )
    lines.append("")
    if data["evidence"]:
        lines.append("Recorded evidence:")
        for row in data["evidence"][-20:]:
            lines.append(
                f"  [{row.get('exit_code')}] {row.get('kind')}: {row.get('command')}"
                f" ({row.get('id')})"
            )
    else:
        lines.append("Recorded evidence: none")
    security_status = data["security"]
    lines.append("")
    lines.append(
        f"Security: {security_status['recorded']}/{security_status['required']} controls"
        f" · {'ok' if security_status['ok'] else 'blocked'}"
    )
    if security_status["missing"]:
        lines.append("  missing: " + ", ".join(security_status["missing"]))
    if security_status["failed"]:
        lines.append("  failed: " + ", ".join(security_status["failed"]))
    browser_report = data.get("browser") or {}
    if browser_report:
        lines.append(
            f"Browser: {browser_report.get('status')} — {browser_report.get('url') or 'no url'}"
        )
    else:
        lines.append("Browser: not run")
    gate = data["gate"]
    lines.append(
        f"Gate: {gate.get('status') or 'not attempted'}"
        f" · {'ok' if gate.get('ok') else 'blocked'}"
        f" · packet {gate.get('packet_hash') or 'none'}"
    )
    if gate.get("errors"):
        lines.append("  " + "; ".join(gate["errors"]))
    research = data.get("research") or {}
    research_warnings = research.get("warnings") or []
    if research_warnings:
        lines.append(
            f"Research warnings: {len(research_warnings)} unsupported claim(s) need user review"
        )
        for warning in research_warnings[:10]:
            lines.append(
                f"  claim {warning.get('claim_index')}: {warning.get('claim') or warning.get('message')}"
            )
    failure = data.get("failure")
    if failure:
        lines.append(
            f"Step failure: {failure.get('error') or 'unknown'}"
            f" (attempts {failure.get('attempts') if failure.get('attempts') is not None else '?'})"
        )
    if data.get("supply_chain") is not None:
        supply = data["supply_chain"]
        lines.append(f"Supply chain: {'ok' if supply.get('ok') else 'blocked'}")
        if supply.get("errors"):
            lines.append("  " + "; ".join(supply["errors"]))
    verification = data.get("verification") or {}
    if verification:
        lines.append(
            f"Verification: {verification.get('verdict')}"
            f" · critical {verification.get('critical', 0)}"
            f" · findings {len(verification.get('findings') or [])}"
        )
    lines.append("=" * width)
    return "\n".join(lines)


def review_diff(
    project: dict[str, Any], step: dict[str, Any], limit: int = 20000
) -> dict[str, Any]:
    root = Path(project["root"])
    if not (root / ".git").exists():
        raise ForgeError("review diff requires a git repository", "review_diff")
    stat = _git(root, "diff", "--stat")
    patch = _git(root, "diff") or ""
    staged = _git(root, "diff", "--cached", "--stat")
    staged_patch = _git(root, "diff", "--cached") or ""
    combined = "\n".join(part for part in (patch, staged_patch) if part)
    untracked = [
        line[3:]
        for line in (_git(root, "status", "--porcelain") or "").splitlines()
        if line.startswith("?? ")
    ]
    truncated = len(combined) > limit
    return {
        "ok": True,
        "view": "diff",
        "project": project["id"],
        "stage": step["stage"],
        "step": {"id": step["id"], "kind": step.get("kind"), "title": step.get("title")},
        "candidate": evidence_store.candidate(project, step["stage"]),
        "working_tree": working_tree(project),
        "stat": "\n".join(part for part in (stat, staged) if part),
        "untracked": untracked,
        "patch": combined[:limit],
        "truncated": truncated,
        "note": "Working-tree preview only; it may include changes unrelated to this step.",
    }


def review_evidence(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    stage_id = step["stage"]
    state = ensure_stage_state(project, stage_id)
    rows = []
    for row in state.get("evidence", []):
        rows.append(
            {
                "id": row.get("id"),
                "kind": row.get("kind"),
                "command": row.get("command"),
                "exit_code": row.get("exit_code"),
                "cwd": row.get("cwd"),
                "at": row.get("at") or row.get("recorded_at"),
                "stdout_hash": row.get("stdout_hash"),
                "artifact_hashes": row.get("artifact_hashes"),
            }
        )
    gate = evidence_store.verify_gate(project, stage_id)
    supply = supply_chain.verify(project, stage_id) if stage_id == "release" else None
    research = state.get("research") or {}
    research_view = {
        "status": research.get("status"),
        "sources": len(research.get("sources") or []),
        "claims": len(research.get("claims") or []),
        "unsupported_claims": [
            {
                "claim_index": index,
                "claim": claim.get("claim"),
                "confidence": claim.get("confidence"),
            }
            for index, claim in enumerate(research.get("claims") or [], start=1)
            if not claim.get("supported", True)
        ],
        "warnings": research.get("warnings") or [],
    }
    error = str(step.get("error") or "")
    status = step.get("status")
    failure = (
        {
            "status": status,
            "attempts": step.get("attempts"),
            "error": error[:2000],
        }
        if error or status == "failed"
        else None
    )
    return {
        "ok": True,
        "view": "evidence",
        "project": project["id"],
        "stage": stage_id,
        "step": {
            "id": step["id"],
            "kind": step.get("kind"),
            "title": step.get("title"),
            "status": status,
            "attempts": step.get("attempts"),
            "error": error[:2000] or None,
        },
        "candidate": evidence_store.candidate(project, stage_id),
        "artifacts": artifact_audit(project, stage_id)["stages"][0],
        "evidence": rows,
        "security": _security_status(project, stage_id),
        "browser": browser.latest(project, stage_id),
        "verification": state.get("verification") or {},
        "research": research_view,
        "failure": failure,
        "gate": {
            "status": state.get("gate_status"),
            "ok": gate.get("ok"),
            "errors": gate.get("errors"),
            "packet_id": gate.get("packet_id"),
            "packet_hash": gate.get("packet_hash"),
            "approval_id": gate.get("approval_id"),
        },
        "supply_chain": supply,
    }
