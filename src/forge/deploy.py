from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import journal, policy, signing, toolchain
from .core import (
    ForgeError,
    digest,
    expires_at,
    file_digest,
    is_expired,
    new_id,
    now,
    read_json,
    redact,
)

CONFIG_FILES = (".forge/deploy.json", "deploy.json")
ADAPTERS = ("command", "webhook")
DEFAULT_TTL_MINUTES = 30
TEMPLATE = re.compile(r"\$\{([a-z_]+)\}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _config(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    for relative in CONFIG_FILES:
        path = root / relative
        if not path.exists():
            continue
        data = read_json(path, {})
        if not isinstance(data, dict):
            raise ForgeError(f"{relative} must contain a JSON object", "deploy_config")
        environments = data.get("environments") or {}
        if not isinstance(environments, dict):
            raise ForgeError("deploy environments must be a JSON object", "deploy_config")
        return data
    return {"environments": {}}


def _version(project: dict[str, Any]) -> str:
    return str(project.get("release", {}).get("version") or "0.1.0")


def _commit(project: dict[str, Any]) -> str | None:
    result = toolchain.run(
        ["git", "rev-parse", "HEAD"],
        Path(project["root"]),
        timeout=30,
        project=project,
    )
    return result["stdout"].strip() if result["ok"] else None


def _context(project: dict[str, Any], environment: str) -> dict[str, str]:
    return {
        "slug": str(project.get("slug") or project.get("id") or "project"),
        "version": _version(project),
        "commit": _commit(project) or "",
        "environment": environment,
    }


def _expand(value: Any, context: dict[str, str]) -> Any:
    if isinstance(value, str):
        return TEMPLATE.sub(lambda match: context.get(match.group(1), match.group(0)), value)
    if isinstance(value, list):
        return [_expand(row, context) for row in value]
    if isinstance(value, dict):
        return {key: _expand(row, context) for key, row in value.items()}
    return value


def _environment(
    project: dict[str, Any], name: str | None
) -> tuple[str, dict[str, Any], dict[str, str]]:
    data = _config(project)
    environments = data.get("environments") or {}
    selected = name or data.get("default_environment")
    if not selected:
        raise ForgeError("deploy requires --environment or default_environment", "deploy_config")
    selected = str(selected)
    raw = environments.get(selected)
    if not isinstance(raw, dict):
        raise ForgeError(f"unknown deployment environment: {selected}", "deploy_config")
    if raw.get("enabled") is False:
        raise ForgeError(f"deployment environment is disabled: {selected}", "deploy_environment")
    context = _context(project, selected)
    env = _expand(raw, context)
    adapter = str(env.get("adapter") or "command")
    if adapter not in ADAPTERS:
        raise ForgeError(f"unknown deployment adapter: {adapter}", "deploy_config")
    health_url = str(env.get("health_url") or "")
    parsed = urlparse(health_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ForgeError("deployment health_url must be an http or https URL", "deploy_config")
    policy.enforce(project, policy.check_host(project, health_url), code="network_denied")
    artifact = env.get("artifact")
    if not isinstance(artifact, dict):
        raise ForgeError("deployment artifact must be configured", "deploy_config")
    if adapter == "command" and not env.get("command"):
        raise ForgeError("command adapter requires command", "deploy_config")
    if adapter == "webhook":
        if not env.get("url"):
            raise ForgeError("webhook adapter requires url", "deploy_config")
        policy.enforce(project, policy.check_host(project, str(env["url"])), code="network_denied")
        token_env = str(env.get("token_env") or "")
        if token_env and not os.environ.get(token_env):
            raise ForgeError(
                f"webhook token environment variable is missing: {token_env}",
                "deploy_credentials",
            )
    env_allow = env.get("env_allow") or []
    if not isinstance(env_allow, list) or not all(isinstance(row, str) for row in env_allow):
        raise ForgeError("env_allow must be a list of environment variable names", "deploy_config")
    headers = env.get("headers") or {}
    if not isinstance(headers, dict):
        raise ForgeError("webhook headers must be a JSON object", "deploy_config")
    try:
        env["health_timeout"] = int(env.get("health_timeout", 45))
        env["timeout"] = int(env.get("timeout", 900))
    except (TypeError, ValueError) as exc:
        raise ForgeError("deployment timeouts must be integers", "deploy_config") from exc
    if env["health_timeout"] <= 0 or env["timeout"] <= 0:
        raise ForgeError("deployment timeouts must be positive", "deploy_config")
    env["health_url"] = health_url
    return selected, env, context


def _artifact(project: dict[str, Any], env: dict[str, Any]) -> dict[str, Any]:
    raw = env.get("artifact") or {}
    kind = str(raw.get("type") or raw.get("kind") or "")
    root = Path(project["root"])
    if kind == "docker":
        image = str(raw.get("image") or "")
        if not image:
            raise ForgeError("docker artifact requires image", "deploy_config")
        result = toolchain.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            root,
            timeout=60,
            project=project,
        )
        if not result["ok"] or not result["stdout"].strip():
            raise ForgeError(f"docker artifact is not available: {image}", "deploy_artifact")
        return {"type": "docker", "id": image, "digest": result["stdout"].strip()}
    if kind == "file":
        relative = str(raw.get("path") or "")
        if not relative:
            raise ForgeError("file artifact requires path", "deploy_config")
        path = (root / relative).resolve()
        try:
            path.relative_to(root.resolve())
        except ValueError as exc:
            raise ForgeError(
                "artifact path must stay inside the project", "deploy_artifact"
            ) from exc
        if not path.is_file():
            raise ForgeError(f"artifact file does not exist: {relative}", "deploy_artifact")
        return {
            "type": "file",
            "id": relative.replace("\\", "/"),
            "digest": file_digest(path),
        }
    raise ForgeError("artifact type must be docker or file", "deploy_config")


def _approvals(project: dict[str, Any]) -> list[dict[str, Any]]:
    return project.setdefault("deployment_approvals", [])


def approve(
    project: dict[str, Any],
    environment: str | None = None,
    reviewer: str | None = None,
    ttl_minutes: int | None = None,
) -> dict[str, Any]:
    selected, env, _context_values = _environment(project, environment)
    artifact = _artifact(project, env)
    reviewer = (reviewer or os.environ.get("FORGE_DEPLOY_REVIEWER") or "").strip()
    if not reviewer:
        raise ForgeError("deployment approval requires --reviewer", "deploy_approval")
    raw_ttl = (
        ttl_minutes
        if ttl_minutes is not None
        else env.get("approval_ttl_minutes", DEFAULT_TTL_MINUTES)
    )
    try:
        ttl = int(raw_ttl)
    except (TypeError, ValueError) as exc:
        raise ForgeError("approval_ttl_minutes must be an integer", "deploy_config") from exc
    if ttl <= 0:
        raise ForgeError("approval TTL must be positive", "deploy_config")
    approval = {
        "id": new_id("dap"),
        "environment": selected,
        "adapter": env["adapter"],
        "version": _version(project),
        "commit": _commit(project),
        "artifact": artifact,
        "config_digest": digest(env),
        "reviewer": reviewer,
        "issued_at": now(),
        "expires_at": expires_at(minutes=ttl),
        "consumed_at": None,
        "revoked_at": None,
        "deployment_id": None,
    }
    signing.sign_record(approval)
    _approvals(project).append(approval)
    return approval


def revoke(
    project: dict[str, Any], environment: str, approval_id: str | None = None
) -> dict[str, Any]:
    revoked = []
    for row in _approvals(project):
        if row.get("environment") != environment:
            continue
        if approval_id and row.get("id") != approval_id:
            continue
        if row.get("consumed_at") or row.get("revoked_at"):
            continue
        signature = signing.verify_record(row, label=f"deployment approval {row.get('id')}")
        if not signature["ok"]:
            raise ForgeError(
                "deployment approval signature is invalid: " + "; ".join(signature["errors"]),
                "deploy_approval",
            )
        row["revoked_at"] = now()
        signing.sign_record(row)
        revoked.append(row["id"])
    return {"ok": True, "environment": environment, "revoked": revoked}


def _matching_approval(
    project: dict[str, Any],
    environment: str,
    env: dict[str, Any],
    artifact: dict[str, Any],
    approval_id: str | None,
) -> dict[str, Any]:
    commit = _commit(project)
    version = _version(project)
    config_digest = digest(env)
    errors: list[str] = []
    for row in reversed(_approvals(project)):
        signature = signing.verify_record(row, label=f"deployment approval {row.get('id')}")
        if not signature["ok"]:
            raise ForgeError(
                "deployment approval signature is invalid: " + "; ".join(signature["errors"]),
                "deploy_approval",
            )
        if approval_id and row.get("id") != approval_id:
            continue
        if row.get("consumed_at") or row.get("revoked_at"):
            continue
        if is_expired(row.get("expires_at")):
            continue
        if row.get("environment") != environment:
            errors.append("environment")
            continue
        if row.get("version") != version:
            errors.append("version")
            continue
        if row.get("commit") != commit:
            errors.append("commit")
            continue
        if (row.get("artifact") or {}).get("digest") != artifact.get("digest"):
            errors.append("artifact")
            continue
        if row.get("config_digest") != config_digest:
            errors.append("configuration")
            continue
        return row
    detail = f": mismatched {', '.join(sorted(set(errors)))}" if errors else ""
    raise ForgeError(
        f"deployment approval is required for {environment}{detail}", "deploy_approval"
    )


def _run_command(project: dict[str, Any], env: dict[str, Any]) -> dict[str, Any]:
    command = env.get("command")
    if isinstance(command, str):
        command = shlex.split(command, posix=(os.name != "nt"))
    if not isinstance(command, list) or not command:
        raise ForgeError("command adapter requires a command", "deploy_config")
    command = [str(row) for row in command]
    policy.enforce(
        project,
        policy.check_command(project, command, policy.IMPLEMENT),
        code="command_denied",
    )
    clean = policy.scrub_env(project)
    for name in env.get("env_allow") or []:
        key = str(name)
        if key in os.environ:
            clean[key] = os.environ[key]
    started = time.monotonic()
    try:
        result = subprocess.run(
            _windows_command(command),
            cwd=str(Path(project["root"])),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=int(env["timeout"]),
            env=clean,
            check=False,
        )
        code = result.returncode
        stdout = redact(result.stdout)
        stderr = redact(result.stderr)
    except FileNotFoundError as exc:
        code = 127
        stdout = ""
        stderr = f"{command[0]} not found: {exc}"
    except subprocess.TimeoutExpired:
        code = 124
        stdout = ""
        stderr = f"command timed out after {env['timeout']}s"
    entry = {
        "command": redact(" ".join(command)),
        "exit_code": code,
        "stdout": stdout[-2000:],
        "stderr": stderr[-2000:],
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
    if code != 0:
        raise ForgeError(
            f"deployment command failed: {stderr[:1000] or stdout[:1000]}", "deploy_command"
        )
    return entry


def _windows_command(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = shutil.which(command[0])
    if executable and Path(executable).suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", executable, *command[1:]]
    return command


def _webhook(
    project: dict[str, Any],
    environment: str,
    env: dict[str, Any],
    artifact: dict[str, Any],
    deployment_id: str,
) -> dict[str, Any]:
    url = str(env["url"])
    token = ""
    token_env = env.get("token_env")
    if token_env:
        token = os.environ.get(str(token_env), "")
    body = {
        "deployment_id": deployment_id,
        "project": project["id"],
        "environment": environment,
        "version": _version(project),
        "commit": _commit(project),
        "artifact": artifact,
    }
    headers = {
        "Content-Type": "application/json",
        **{str(k): str(v) for k, v in (env.get("headers") or {}).items()},
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=int(env["timeout"])) as response:
            return {"status": response.status, "url": url}
    except urllib.error.HTTPError as exc:
        raise ForgeError(
            f"deployment webhook failed with HTTP {exc.code}", "deploy_webhook"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ForgeError(f"deployment webhook failed: {exc}", "deploy_webhook") from exc


def _probe(url: str, timeout: int = 5) -> dict[str, Any]:
    request = urllib.request.Request(url, method="GET")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            return {"code": response.status, "url": url}
    except urllib.error.HTTPError as exc:
        return {"code": exc.code, "url": url}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"code": None, "url": url, "error": str(exc)}


def _wait_health(url: str, timeout: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {"code": None, "url": url}
    while time.monotonic() < deadline:
        last = _probe(url)
        if last.get("code") is not None and 200 <= int(last["code"]) < 300:
            return {"ok": True, **last}
        time.sleep(1)
    return {"ok": False, **last}


def run(
    project: dict[str, Any],
    environment: str | None = None,
    approval_id: str | None = None,
) -> dict[str, Any]:
    selected, env, _context_values = _environment(project, environment)
    artifact = _artifact(project, env)
    approval = _matching_approval(project, selected, env, artifact, approval_id)
    deployment = {
        "id": new_id("dep"),
        "environment": selected,
        "adapter": env["adapter"],
        "version": _version(project),
        "commit": _commit(project),
        "artifact": artifact,
        "approval_id": approval["id"],
        "status": "running",
        "health": None,
        "adapter_result": None,
        "at": now(),
    }
    approval["consumed_at"] = now()
    approval["deployment_id"] = deployment["id"]
    signing.sign_record(approval)
    activity_run_id = f"deploy:{approval['id']}"

    def execute_adapter() -> dict[str, Any]:
        if env["adapter"] == "command":
            adapter_result = _run_command(project, env)
        else:
            adapter_result = _webhook(project, selected, env, artifact, deployment["id"])
        health = _wait_health(env["health_url"], int(env["health_timeout"]))
        return {"adapter_result": adapter_result, "health": health}

    def reconcile_deploy(_activity: dict[str, Any]) -> dict[str, Any]:
        existing = next(
            (
                row
                for row in project.get("deployments") or []
                if isinstance(row, dict)
                and row.get("approval_id") == approval["id"]
                and row.get("environment") == selected
                and row.get("status") == "deployed"
            ),
            None,
        )
        if existing is not None:
            return {
                "status": "completed",
                "result": {
                    "adapter_result": existing.get("adapter_result"),
                    "health": existing.get("health"),
                },
                "summary": f"deployment to {selected} already completed",
            }
        return {
            "status": "blocked",
            "reason": (
                f"deployment outcome for {selected} is uncertain; reconcile the provider "
                "before retrying"
            ),
        }

    try:
        activity = journal.run_activity(
            project,
            run_id=activity_run_id,
            activity_key=f"deploy.run:{selected}",
            kind="side_effect",
            name=f"deploy.{env['adapter']}:{selected}",
            action=execute_adapter,
            args={
                "environment": selected,
                "adapter": env["adapter"],
                "artifact_id": artifact.get("id"),
                "artifact_digest": artifact.get("digest"),
                "approval_id": approval["id"],
                "version": deployment["version"],
            },
            idempotent=False,
            reconcile=reconcile_deploy,
            owner=activity_run_id,
            metadata={"environment": selected, "deployment_id": deployment["id"]},
            summary=f"deploy {deployment['version']} to {selected}",
        )
        raw_payload = activity.get("value")
        payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
        deployment["adapter_result"] = payload.get("adapter_result")
        deployment["health"] = payload.get("health")
        if not isinstance(deployment["health"], dict) or not deployment["health"].get("ok"):
            raise ForgeError(
                f"deployment health check failed for {selected}: {deployment['health']}",
                "deploy_health",
            )
        deployment["status"] = "deployed"
        deployment["completed_at"] = now()
    except Exception as exc:
        deployment["status"] = "failed"
        deployment["completed_at"] = now()
        deployment["error"] = str(exc)[:2000]
        project.setdefault("deployments", []).append(deployment)
        project["operations"] = {
            **(project.get("operations") or {}),
            "deploy_target": selected,
            "environment": selected,
            "deployed": False,
            "deployment_id": deployment["id"],
            "error": deployment["error"],
            "at": now(),
        }
        raise
    project.setdefault("deployments", []).append(deployment)
    project["operations"] = {
        **(project.get("operations") or {}),
        "deploy_target": selected,
        "environment": selected,
        "deployed": True,
        "deployment_id": deployment["id"],
        "artifact": artifact,
        "health": deployment["health"],
        "at": now(),
    }
    return {"ok": True, "deployment": deployment, "environment": selected, "artifact": artifact}


def status(project: dict[str, Any]) -> dict[str, Any]:
    data = _config(project)
    environments = data.get("environments") or {}
    rows = []
    for name, value in environments.items():
        if not isinstance(value, dict):
            continue
        rows.append(
            {
                "name": name,
                "adapter": value.get("adapter") or "command",
                "enabled": value.get("enabled") is not False,
                "health_configured": bool(value.get("health_url")),
            }
        )
    approvals = [
        {
            "id": row.get("id"),
            "environment": row.get("environment"),
            "reviewer": row.get("reviewer"),
            "expires_at": row.get("expires_at"),
            "consumed_at": row.get("consumed_at"),
            "revoked_at": row.get("revoked_at"),
            "artifact": row.get("artifact"),
        }
        for row in _approvals(project)[-20:]
    ]
    deployments = [
        {
            "id": row.get("id"),
            "environment": row.get("environment"),
            "status": row.get("status"),
            "version": row.get("version"),
            "artifact": row.get("artifact"),
            "health": row.get("health"),
            "at": row.get("at"),
        }
        for row in (project.get("deployments") or [])[-20:]
        if row.get("environment") not in (None, "local_docker")
    ]
    return {
        "default_environment": data.get("default_environment"),
        "environments": rows,
        "approvals": approvals,
        "deployments": deployments,
    }
