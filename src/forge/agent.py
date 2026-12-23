from __future__ import annotations

import contextlib
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from . import compression, journal, policy, router, sandbox, telemetry, verification
from .core import ForgeError, digest, now, redact

_ORIGINAL_SUBPROCESS_RUN = subprocess.run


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


def write_prompt(
    project: dict[str, Any],
    step_id: str,
    prompt: str,
    resume_context: dict[str, Any] | None = None,
) -> Path:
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
    if resume_context:
        prompt = prompt + journal.replay_prompt(resume_context)
    path.write_text(prompt, encoding="utf-8")
    stats_path = path.parent / "prompt.compression.json"
    if compressed["stats"].get("truncated"):
        stats_path.write_text(json.dumps(compressed["stats"], indent=2), encoding="utf-8")
    elif stats_path.exists():
        stats_path.unlink()
    return path


def _stream_command(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: int,
    on_line: Any,
) -> dict[str, Any]:
    if subprocess.run is not _ORIGINAL_SUBPROCESS_RUN:
        try:
            result = subprocess.run(
                command,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=env,
                check=False,
            )
            raw_out = result.stdout or ""
            for line in raw_out.splitlines():
                on_line(line)
            return {
                "code": result.returncode,
                "stdout": raw_out,
                "stderr": result.stderr or "",
                "timed_out": False,
            }
        except subprocess.TimeoutExpired as exc:
            raw_out = exc.stdout if isinstance(exc.stdout, str) else ""
            for line in raw_out.splitlines():
                on_line(line)
            return {
                "code": 124,
                "stdout": raw_out,
                "stderr": f"agent timed out after {timeout}s",
                "timed_out": True,
            }
    process = subprocess.Popen(
        _windows_command(command),
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    lines: queue.Queue[tuple[str, str | None]] = queue.Queue()

    def reader(name: str, stream: Any) -> None:
        try:
            for line in iter(stream.readline, ""):
                lines.put((name, line))
        except (OSError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError, ValueError):
                stream.close()
            lines.put((name, None))

    threads = [
        threading.Thread(target=reader, args=("stdout", process.stdout), daemon=True),
        threading.Thread(target=reader, args=("stderr", process.stderr), daemon=True),
    ]
    for thread in threads:
        thread.start()
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    done: set[str] = set()
    timed_out = False
    deadline = time.monotonic() + timeout
    try:
        while len(done) < 2:
            remaining = deadline - time.monotonic()
            if remaining <= 0 and process.poll() is None:
                timed_out = True
                process.kill()
            try:
                name, stream_line = lines.get(timeout=0.1)
            except queue.Empty:
                if process.poll() is not None and len(done) >= 2:
                    break
                continue
            if stream_line is None:
                done.add(name)
                continue
            if name == "stdout":
                stdout_parts.append(stream_line)
                on_line(stream_line)
            else:
                stderr_parts.append(stream_line)
        process.wait(timeout=5)
    except BaseException:
        with contextlib.suppress(OSError):
            process.kill()
        with contextlib.suppress(Exception):
            process.wait(timeout=5)
        raise
    return {
        "code": 124 if timed_out else process.returncode,
        "stdout": "".join(stdout_parts),
        "stderr": (f"agent timed out after {timeout}s" if timed_out else "".join(stderr_parts)),
        "timed_out": timed_out,
    }


def _journal_event_line(
    project: dict[str, Any],
    run: dict[str, Any],
    attempt: dict[str, Any],
    tracing_step: str,
    attempt_key: str,
    line: str,
    recorded_span_ids: set[str],
) -> None:
    stripped = line.strip()
    if not stripped:
        return
    try:
        event = json.loads(stripped)
    except json.JSONDecodeError:
        return
    if not isinstance(event, dict):
        return
    kind = event.get("type")
    if kind == "tool_use":
        raw_part = event.get("part")
        part: dict[str, Any] = raw_part if isinstance(raw_part, dict) else {}
        raw_state = part.get("state")
        state: dict[str, Any] = raw_state if isinstance(raw_state, dict) else {}
        call_id = str(part.get("callID") or part.get("id") or "")
        if not call_id:
            return
        tool = str(part.get("tool") or "unknown")
        status = str(state.get("status") or "running")
        arguments = state.get("input") if isinstance(state.get("input"), dict) else {}
        args = {"tool": tool, "call_id": call_id, "arguments_hash": digest(arguments)}
        activity_key = f"tool:{attempt['id']}:{call_id}"
        title = redact(str(state.get("title") or part.get("title") or f"{tool} call"))[:300]
        journal.start_activity(
            project,
            run_id=run["id"],
            activity_key=activity_key,
            kind="tool",
            name=f"tool.{tool}",
            args=args,
            parent_key=attempt_key,
            attempt_id=attempt["id"],
            step_id=tracing_step,
            metadata={"call_id": call_id, "tool": tool, "title": title},
        )
        if status in ("completed", "error"):
            output = str(state.get("output") or "")
            tool_error = redact(str(state.get("error") or ""))[:600]
            if status == "completed":
                journal.complete_activity(
                    project,
                    run_id=run["id"],
                    activity_key=activity_key,
                    result={
                        "status": "completed",
                        "output_hash": hashlib.sha256(output.encode("utf-8")).hexdigest()
                        if output
                        else None,
                        "output_chars": len(output),
                    },
                    summary=title,
                )
            else:
                journal.fail_activity(
                    project,
                    run_id=run["id"],
                    activity_key=activity_key,
                    error=tool_error or "tool error",
                    status="failed",
                    summary=title,
                )
            parsed = telemetry.parse_kilo_events(
                stripped + "\n",
                run_id=run["id"],
                attempt_id=attempt["id"],
                trace=run["trace_id"],
                parent=attempt["span_id"],
            )
            for span in parsed["spans"]:
                if span["kind"] == "tool" and span["span_id"] not in recorded_span_ids:
                    telemetry.append_span(project, span)
                    recorded_span_ids.add(span["span_id"])
    elif kind == "step_finish":
        parsed = telemetry.parse_kilo_events(
            stripped + "\n",
            run_id=run["id"],
            attempt_id=attempt["id"],
            trace=run["trace_id"],
            parent=attempt["span_id"],
        )
        for span in parsed["spans"]:
            if span["kind"] == "model":
                generation = str(span.get("attributes", {}).get("generation_id") or span["span_id"])
                activity_key = f"model:{attempt['id']}:{generation}"
                model = str(span.get("attributes", {}).get("model") or "")
                provider = str(span.get("attributes", {}).get("provider") or "")
                journal.start_activity(
                    project,
                    run_id=run["id"],
                    activity_key=activity_key,
                    kind="model",
                    name="model.step",
                    args={"generation_id": generation, "model": model, "provider": provider},
                    parent_key=attempt_key,
                    attempt_id=attempt["id"],
                    step_id=tracing_step,
                    metadata={"model": model, "provider": provider},
                )
                journal.complete_activity(
                    project,
                    run_id=run["id"],
                    activity_key=activity_key,
                    result={
                        "model": model,
                        "provider": provider,
                        "tokens": span.get("attributes", {}).get("tokens"),
                        "cost": span.get("attributes", {}).get("cost"),
                        "finish_reason": span.get("attributes", {}).get("finish_reason"),
                    },
                    summary=f"model step {model or 'unknown'}",
                )
                if span["span_id"] not in recorded_span_ids:
                    telemetry.append_span(project, span)
                    recorded_span_ids.add(span["span_id"])
    elif kind == "error":
        raw_error = event.get("error")
        if isinstance(raw_error, dict):
            raw_error = raw_error.get("message") or json.dumps(raw_error)
        event_error = str(raw_error or "")
        error_key = f"error:{attempt['id']}:{hashlib.sha256(event_error.encode()).hexdigest()[:12]}"
        journal.start_activity(
            project,
            run_id=run["id"],
            activity_key=error_key,
            kind="error",
            name="agent.error",
            args={"message_hash": hashlib.sha256(event_error.encode()).hexdigest()},
            parent_key=attempt_key,
            attempt_id=attempt["id"],
            step_id=tracing_step,
            metadata={"error": redact(event_error)[:300]},
        )
        journal.fail_activity(
            project,
            run_id=run["id"],
            activity_key=error_key,
            error=redact(event_error)[:600],
            status="failed",
            summary="agent error event",
        )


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
    resume: bool = False,
) -> dict[str, Any]:
    mode = executor(project)
    run = next((row for row in project.get("runs", []) if row.get("id") == run_id), None)
    if run is None and run_id:
        raise ForgeError(f"unknown run: {run_id}", "telemetry_run")
    resume_context = (
        journal.resume_context(project, run_id) if resume and run_id is not None else None
    )
    path = write_prompt(project, step_id, prompt, resume_context=resume_context)
    profile = policy.profile_for(kind)
    run_root = Path(cwd).resolve() if cwd else sandbox.prepare(project, step_id, reuse=resume)
    policy.enforce(
        project,
        policy.check_workspace(project, run_root, profile),
        code="workspace_denied",
    )
    real_root = Path(project["root"]).resolve()
    real_before = verification.hash_tree(real_root) if run_root != real_root else None
    agent_env = sandbox.env(project, profile, run_root)
    if kind == "research" and os.environ.get("PARALLEL_API_KEY"):
        # Kilo's Parallel MCP server reads this from the process environment.
        # Research is the only step allowed to use Parallel tools.
        agent_env["PARALLEL_API_KEY"] = os.environ["PARALLEL_API_KEY"]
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
        attempt_key = f"attempt:{attempt['id']}"
        journal.start_activity(
            project,
            run_id=run["id"],
            activity_key=attempt_key,
            kind="attempt",
            name=f"attempt.{attempt['number']}",
            args={"step_id": tracing_step, "kind": kind, "number": attempt["number"]},
            attempt_id=attempt["id"],
            step_id=tracing_step,
            metadata={"title": title, "executor": mode},
        )
        attempt_done = telemetry.finish_attempt(
            project,
            run,
            attempt,
            status="manual",
            outcome="manual",
            duration_ms=int((time.monotonic() - began) * 1000),
        )
        journal.complete_activity(
            project,
            run_id=run["id"],
            activity_key=attempt_key,
            result={"status": "manual", "outcome": "manual", "prompt": str(path)},
            summary="manual prompt written",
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
        attempt_key = f"attempt:{attempt['id']}"
        journal.start_activity(
            project,
            run_id=run["id"],
            activity_key=attempt_key,
            kind="attempt",
            name=f"attempt.{attempt['number']}",
            args={"step_id": tracing_step, "kind": kind, "number": attempt["number"]},
            attempt_id=attempt["id"],
            step_id=tracing_step,
            metadata={"title": title, "executor": mode},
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
        journal.fail_activity(
            project,
            run_id=run["id"],
            activity_key=attempt_key,
            error="Kilo CLI is not available",
            status="failed",
            summary="agent unavailable",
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
    if kind == "research":
        timeout_seconds = min(timeout_seconds, 300)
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
        attempt_key = f"attempt:{attempt['id']}"
        journal.start_activity(
            project,
            run_id=run["id"],
            activity_key=attempt_key,
            kind="attempt",
            name=f"attempt.{attempt['number']}",
            args={"step_id": tracing_step, "kind": kind, "number": attempt["number"]},
            attempt_id=attempt["id"],
            step_id=tracing_step,
            metadata={"title": title, "executor": mode, "resumed": bool(resume)},
        )
        command = list(base_command)
        if spec:
            command.extend(["--model", str(spec["selector"])])
        command.extend(["--title", f"Forge: {title}", instruction])
        final_command = command
        started = now()
        raw_stdout = ""
        recorded_span_ids: set[str] = set()

        def on_line(
            line: str,
            current_attempt: dict[str, Any] = attempt,
            current_key: str = attempt_key,
            seen: set[str] = recorded_span_ids,
        ) -> None:
            _journal_event_line(
                project, run, current_attempt, tracing_step, current_key, line, seen
            )

        streamed = _stream_command(
            _windows_command(command),
            cwd=run_root,
            env=agent_env,
            timeout=timeout_seconds,
            on_line=on_line,
        )
        code = int(streamed["code"])
        raw_stdout = str(streamed["stdout"] or "")
        stdout = redact(raw_stdout)
        stderr = redact(str(streamed["stderr"] or ""))
        parsed = telemetry.parse_kilo_events(
            raw_stdout,
            run_id=run["id"],
            attempt_id=attempt["id"],
            trace=run["trace_id"],
            parent=attempt["span_id"],
        )
        for span in parsed["spans"]:
            if span["span_id"] not in recorded_span_ids:
                telemetry.append_span(project, span)
                recorded_span_ids.add(span["span_id"])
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
        if status == "complete":
            journal.complete_activity(
                project,
                run_id=run["id"],
                activity_key=attempt_key,
                result={
                    "status": status,
                    "outcome": "complete",
                    "exit_code": code,
                    "tool_calls": parsed["tool_calls"],
                    "tokens": parsed["tokens"],
                    "cost": parsed["cost"],
                },
                summary=f"attempt {attempt['number']} completed with {parsed['tool_calls']} tool calls",
            )
        else:
            journal.fail_activity(
                project,
                run_id=run["id"],
                activity_key=attempt_key,
                error=error_text or f"exit code {code}",
                status="failed",
                summary=f"attempt {attempt['number']} failed",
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
