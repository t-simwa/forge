from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import policy
from .core import ForgeError, now, redact
from .delivery import record_evidence
from .lifecycle import ensure_stage_state
from .stacks import commands as stack_commands


def _windows_command(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = shutil.which(command[0])
    if executable and Path(executable).suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", executable, *command[1:]]
    return command


def run(
    command: list[str] | str,
    cwd: Path,
    timeout: int = 900,
    env: dict[str, str] | None = None,
    check: bool = False,
    project: dict[str, Any] | None = None,
    profile: str = policy.IMPLEMENT,
) -> dict[str, Any]:
    if isinstance(command, str):
        command = shlex.split(command, posix=(os.name != "nt"))
    if not command:
        raise ForgeError("empty command", "command")
    if project is not None:
        policy.enforce(
            project,
            policy.check_command(project, command, profile),
            code="command_denied",
        )
    started = time.monotonic()
    merged = {**os.environ, **(env or {})}
    try:
        result = subprocess.run(
            _windows_command(command),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=merged,
            check=False,
        )
        code = result.returncode
        stdout = redact(result.stdout)
        stderr = redact(result.stderr)
    except FileNotFoundError as exc:
        code = 127
        stdout = ""
        stderr = f"{command[0]} not found: {exc}"
    except subprocess.TimeoutExpired as exc:
        code = 124
        stdout = redact((exc.stdout or "") if isinstance(exc.stdout, str) else "")
        stderr = f"command timed out after {timeout}s"
    return {
        "command": " ".join(command),
        "exit_code": code,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "cwd": str(cwd),
        "timestamp": now(),
        "ok": code == 0,
    }


def available_commands(root: Path) -> list[dict[str, Any]]:
    return stack_commands(root)


def validate(
    project: dict[str, Any], stage: str, labels: tuple[str, ...] | None = None
) -> dict[str, Any]:
    root = Path(project["root"])
    rows = []
    for item in available_commands(root):
        if labels and item["label"] not in labels:
            continue
        if not item.get("available"):
            rows.append({**item, "ok": False, "skipped": True})
            continue
        result = run(item["command"], root, timeout=1800, project=project)
        result["label"] = item["label"]
        rows.append(result)
    selected = [row for row in rows if not row.get("skipped")]
    ok = bool(selected) and all(row["ok"] for row in selected)
    return {
        "ok": ok,
        "commands": rows,
        "ran": len(selected),
        "failed": [row["command"] for row in selected if not row["ok"]],
        "timestamp": now(),
    }


def record_validation(
    project: dict[str, Any], stage: str, report: dict[str, Any], kind: str = "validation"
) -> list[dict[str, Any]]:
    entries = []
    for row in report.get("commands", []):
        if row.get("skipped"):
            continue
        entry = record_evidence(
            project,
            stage,
            {
                "command": row["command"],
                "cwd": row.get("cwd", project["root"]),
                "exit_code": row.get("exit_code", 1),
                "stdout": row.get("stdout", ""),
                "stderr": row.get("stderr", ""),
                "kind": kind,
                "duration_ms": row.get("duration_ms", 0),
            },
        )
        entries.append(entry)
    state = ensure_stage_state(project, stage)
    state["last_validation"] = {
        "ok": report.get("ok"),
        "commands": len(entries),
        "failed": report.get("failed", []),
        "kind": kind,
        "at": now(),
    }
    return entries


def docker_available() -> bool:
    return bool(shutil.which("docker"))
