from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import compression, policy, router, sandbox, telemetry, verification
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
    handoff_path = path.parent / "context-handoff.md"
    with contextlib.suppress(ForgeError, OSError):
        from . import context as context_engine

        handoff = context_engine.handoff(project, step_id=step_id, write=True)
        handoff_path.write_text(handoff["markdown"], encoding="utf-8")
        prompt = (
            prompt
            + "\n\n## Context handoff\n\n"
            + f"Read `{handoff_path}` before exploring. It indexes symbols, docs, decisions, "
            + "dependencies, artifacts and changed files.\n"
        )
    compressed = compression.compress_project(project, prompt, "prompt", "prompt")
    prompt = compressed["text"]
    path.write_text(prompt, encoding="utf-8")
    stats_path = path.parent / "prompt.compression.json"
    if compressed["stats"].get("truncated"):
        stats_path.write_text(json.dumps(compressed["stats"], indent=2), encoding="utf-8")
    elif stats_path.exists():
        stats_path.unlink()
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
    run_id: str | None = None,
    trace_step_id: str | None = None,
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
    run = next((row for row in project.get("runs", []) if row.get("id") == run_id), None)
    if run is None and run_id:
        raise ForgeError(f"unknown run: {run_id}", "telemetry_run")
    if run is None:
        run = telemetry.start_run(
            project,
            {
                "id": trace_step_id or step_id,
                "kind": kind,
                "stage": project.get("current_stage"),
                "title": title,
            },
            approval={"id": approval["hash"], "source": "agent"},
        )
    tracing_step = trace_step_id or step_id
    if mode == "manual" or (mode == "auto" and kilo_command() is None):
        began = time.monotonic()
        attempt = telemetry.start_attempt(
            project,
            run,
            step_id=tracing_step,
            kind=kind,
            executor=mode,
            prompt=prompt,
            title=title,
            cwd=str(run_root),
        )
        attempt_done = telemetry.finish_attempt(
            project,
            run,
            attempt,
            status="manual",
            outcome="manual",
            duration_ms=int((time.monotonic() - began) * 1000),
        )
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
            "run_id": run["id"],
            "attempt_id": attempt_done["id"],
            "trace_id": run["trace_id"],
            "telemetry": telemetry_summary(run, attempt_done),
        }
    executable = kilo_command()
    if not executable:
        began = time.monotonic()
        attempt = telemetry.start_attempt(
            project,
            run,
            step_id=tracing_step,
            kind=kind,
            executor=mode,
            prompt=prompt,
            title=title,
            cwd=str(run_root),
        )
        telemetry.finish_attempt(
            project,
            run,
            attempt,
            status="failed",
            outcome="agent_unavailable",
            duration_ms=int((time.monotonic() - began) * 1000),
            error="Kilo CLI is not available",
        )
        raise ForgeError(
            "Kilo CLI is not available; set FORGE_EXECUTOR=manual or install Kilo",
            "agent_unavailable",
        )
    routed = router.route(project, kind, project.get("current_stage"))
    if routed.get("configured") and not routed.get("budget", {}).get("allowed", True):
        raise ForgeError(
            "routing budget is exhausted; approve a larger budget or stop", "router_budget"
        )
    if routed.get("configured") and not routed.get("models"):
        raise ForgeError("no eligible model is available for this task", "router_no_model")
    specs = routed.get("models") or [None]
    if not routed.get("fallback", True):
        specs = specs[:1]
    instruction = (
        "Read and execute the Forge step prompt at the absolute path below. "
        "Follow it exactly. Do not modify .forge/project.json, .forge/events.jsonl or the artifact "
        "registry directly. Write every required output into the step workspace.\n\n"
        f"{path}"
    )
    base_command = [executable, "run", "--format", "json"]
    timeout_seconds = timeout
    if routed.get("timeout"):
        timeout_seconds = min(timeout, int(routed["timeout"]))
    attempts_log = []
    final_attempt = None
    final_command: list[str] = []
    stdout = ""
    stderr = ""
    code = 1
    status = "failed"
    for spec in specs:
        began = time.monotonic()
        attempt = telemetry.start_attempt(
            project,
            run,
            step_id=tracing_step,
            kind=kind,
            executor=mode,
            prompt=prompt,
            title=title,
            cwd=str(run_root),
        )
        command = list(base_command)
        if spec:
            command.extend(["--model", str(spec["selector"])])
        command.extend(["--title", f"Forge: {title}", instruction])
        final_command = command
        started = now()
        raw_stdout = ""
        try:
            result = subprocess.run(
                _windows_command(command),
                cwd=str(run_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                env=agent_env,
                check=False,
            )
            code = result.returncode
            raw_stdout = result.stdout or ""
            stdout = redact(raw_stdout)
            stderr = redact(result.stderr or "")
        except subprocess.TimeoutExpired:
            code = 124
            stdout = ""
            raw_stdout = ""
            stderr = f"agent timed out after {timeout_seconds}s"
        parsed = telemetry.parse_kilo_events(
            raw_stdout,
            run_id=run["id"],
            attempt_id=attempt["id"],
            trace=run["trace_id"],
            parent=attempt["span_id"],
        )
        telemetry.record_spans(project, parsed["spans"])
        status = "complete" if code == 0 and not parsed["errors"] else "failed"
        error_text = stderr.strip()
        if parsed["errors"]:
            error_text = " | ".join([error_text, *parsed["errors"]]).strip(" |")
        step_budget = router.within_step(
            project, project.get("current_stage"), parsed["cost"], parsed["tokens"]
        )
        if status == "complete" and not step_budget["ok"]:
            status = "failed"
            error_text = (
                "step budget exceeded: "
                f"cost {step_budget['cost']}/{step_budget['cost_limit']} "
                f"tokens {step_budget['tokens']}/{step_budget['token_limit']}"
            )
        attempt_done = telemetry.finish_attempt(
            project,
            run,
            attempt,
            status=status,
            outcome="complete" if status == "complete" else ("timeout" if code == 124 else "error"),
            duration_ms=int((time.monotonic() - began) * 1000),
            tokens=parsed["tokens"],
            cost=parsed["cost"],
            model=parsed["model"] or (spec.get("model") if spec else None),
            provider=parsed["provider"] or (spec.get("provider") if spec else None),
            exit_code=code,
            error=error_text,
            tool_calls=parsed["tool_calls"],
            span_count=len(parsed["spans"]),
        )
        attempts_log.append(
            {
                "attempt_id": attempt_done["id"],
                "model": attempt_done.get("model"),
                "provider": attempt_done.get("provider"),
                "status": status,
                "exit_code": code,
                "error": error_text[:1000] if error_text else None,
                "budget": step_budget,
                "started_at": started,
                "finished_at": now(),
            }
        )
        final_attempt = attempt_done
        if status == "complete":
            break
        if not step_budget["ok"]:
            break
    if final_attempt is None:
        raise ForgeError("agent did not execute an attempt", "agent_attempt")
    log = workspace(project, step_id) / "logs" / "agent.log"
    stdout_compressed = compression.compress_project(project, stdout, "log", "agent.stdout")
    stderr_compressed = compression.compress_project(project, stderr, "log", "agent.stderr")
    stdout_log = str(stdout_compressed["text"])
    stderr_log = str(stderr_compressed["text"])
    log.write_text(
        json.dumps(
            {
                "command": " ".join(final_command[:-1]),
                "prompt": str(path),
                "exit_code": code,
                "stdout": stdout_log,
                "stderr": stderr_log,
                "compression": [stdout_compressed["stats"], stderr_compressed["stats"]],
                "started_at": attempts_log[0]["started_at"] if attempts_log else None,
                "finished_at": now(),
                "policy": profile,
                "sandbox": str(run_root),
                "approval": approval["hash"],
                "approval_rules": rules,
                "router": {
                    "configured": routed.get("configured"),
                    "primary": routed.get("primary"),
                    "fallback": routed.get("fallback"),
                    "budget": routed.get("budget"),
                },
                "attempts": attempts_log,
                "run_id": run["id"],
                "attempt_id": final_attempt["id"],
                "trace_id": run["trace_id"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    if real_before is not None:
        sandbox.assert_unchanged(project, real_before)
    return {
        "status": status,
        "ok": status == "complete",
        "exit_code": code,
        "prompt": str(path),
        "log": str(log),
        "policy": profile,
        "sandbox": str(run_root),
        "approval": approval["hash"],
        "approvals": str(approval_path),
        "stdout_excerpt": stdout_log[-4000:],
        "stderr_excerpt": stderr_log[-4000:],
        "timestamp": now(),
        "run_id": run["id"],
        "attempt_id": final_attempt["id"],
        "trace_id": run["trace_id"],
        "router": routed,
        "attempts": attempts_log,
        "compression": [stdout_compressed["stats"], stderr_compressed["stats"]],
        "telemetry": telemetry_summary(run, final_attempt),
    }


def telemetry_summary(run: dict[str, Any], attempt: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": run["id"],
        "attempt_id": attempt["id"],
        "trace_id": run["trace_id"],
        "status": attempt["status"],
        "model": attempt.get("model"),
        "provider": attempt.get("provider"),
        "tokens": attempt.get("tokens"),
        "cost": attempt.get("cost"),
        "duration_ms": attempt.get("duration_ms"),
        "tool_calls": attempt.get("tool_calls"),
        "spans": attempt.get("spans"),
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
