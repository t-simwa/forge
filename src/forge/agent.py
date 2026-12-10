from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import policy, sandbox, verification
from .core import ForgeError, now, redact


def executor(project: dict[str, Any] | None = None) -> str:
    env = os.environ.get("FORGE_EXECUTOR")
    if env:
        return env.strip().lower()
    if project:
        configured = (project.get("autonomy") or {}).get("settings", {}).get("executor")
        if configured:
            return str(configured).strip().lower()
    return "kilo"


def kilo_command() -> str | None:
    return shutil.which("kilo")


def available() -> bool:
    return executor() in ("kilo", "auto") and kilo_command() is not None


def _windows_command(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = shutil.which(command[0]) or command[0]
    if Path(executable).suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", executable, *command[1:]]
    return command


def workspace(project: dict[str, Any], step_id: str) -> Path:
    root = Path(project["root"]) / ".forge" / "autonomy" / step_id
    (root / "logs").mkdir(parents=True, exist_ok=True)
    (root / "artifacts").mkdir(parents=True, exist_ok=True)
    return root


def write_prompt(project: dict[str, Any], step_id: str, prompt: str) -> Path:
    path = workspace(project, step_id) / "prompt.md"
    path.write_text(prompt, encoding="utf-8")
    return path


def sandbox_root(project: dict[str, Any], step_id: str) -> Path:
    return sandbox.prepare(project, step_id)


def run_prompt(
    project: dict[str, Any],
    step_id: str,
    prompt: str,
    title: str,
    timeout: int = 3600,
    cwd: Path | None = None,
    kind: str = "implementation",
) -> dict[str, Any]:
    path = write_prompt(project, step_id, prompt)
    profile = policy.profile_for(kind)
    run_root = Path(cwd).resolve() if cwd else sandbox.prepare(project, step_id)
    policy.enforce(
        project,
        policy.check_workspace(project, run_root, profile),
        code="workspace_denied",
    )
    real_root = Path(project["root"]).resolve()
    real_before = verification.hash_tree(real_root) if run_root != real_root else None
    agent_env = sandbox.env(project, profile, run_root)
    step_workspace = Path(path).parent
    rules = policy.approval_rules(project, kind, run_root, step_workspace)
    approval = {
        "kind": kind,
        "profile": profile,
        "rules": rules,
        "hash": policy.approval_hash(rules),
        "at": now(),
    }
    approval_path = step_workspace / "approval.json"
    approval_path.write_text(json.dumps(approval, indent=2), encoding="utf-8")
    agent_env["KILO_PERMISSION"] = json.dumps(rules)
    mode = executor(project)
    if mode == "manual" or (mode == "auto" and kilo_command() is None):
        return {
            "status": "manual",
            "ok": False,
            "prompt": str(path),
            "policy": profile,
            "sandbox": str(run_root),
            "approval": approval["hash"],
            "approvals": str(approval_path),
            "message": "Manual executor selected. Run the prompt with an agent, then approve the step again.",
            "timestamp": now(),
        }
    executable = kilo_command()
    if not executable:
        raise ForgeError(
            "Kilo CLI is not available; set FORGE_EXECUTOR=manual or install Kilo",
            "agent_unavailable",
        )
    instruction = (
        "Read and execute the Forge step prompt at the absolute path below. "
        "Follow it exactly. Do not modify .forge/project.json, .forge/events.jsonl or the artifact "
        "registry directly. Write every required output into the step workspace.\n\n"
        f"{path}"
    )
    command = [
        executable,
        "run",
        "--format",
        "json",
        "--title",
        f"Forge: {title}",
        instruction,
    ]
    started = now()
    try:
        result = subprocess.run(
            _windows_command(command),
            cwd=str(run_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=agent_env,
            check=False,
        )
        code = result.returncode
        stdout = redact(result.stdout)
        stderr = redact(result.stderr)
    except subprocess.TimeoutExpired:
        code = 124
        stdout = ""
        stderr = f"agent timed out after {timeout}s"
    log = workspace(project, step_id) / "logs" / "agent.log"
    log.write_text(
        json.dumps(
            {
                "command": " ".join(command[:-1]),
                "prompt": str(path),
                "exit_code": code,
                "stdout": stdout,
                "stderr": stderr,
                "started_at": started,
                "finished_at": now(),
                "policy": profile,
                "sandbox": str(run_root),
                "approval": approval["hash"],
                "approval_rules": rules,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    if real_before is not None:
        sandbox.assert_unchanged(project, real_before)
    return {
        "status": "complete" if code == 0 else "failed",
        "ok": code == 0,
        "exit_code": code,
        "prompt": str(path),
        "log": str(log),
        "policy": profile,
        "sandbox": str(run_root),
        "approval": approval["hash"],
        "approvals": str(approval_path),
        "stdout_excerpt": stdout[-4000:],
        "stderr_excerpt": stderr[-4000:],
        "timestamp": now(),
    }


def read_output(project: dict[str, Any], step_id: str, name: str) -> Any:
    path = workspace(project, step_id) / name
    if not path.exists():
        raise ForgeError(
            f"agent did not write {name} in the step workspace: {path}",
            "agent_output",
        )
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ForgeError(f"agent output is not valid JSON: {path}: {exc}", "agent_output") from exc
