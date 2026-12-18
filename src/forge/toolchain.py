from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import cache, context, contract, mutation, policy
from . import security as security_engine
from .core import ForgeError, file_digest, now, redact
from .delivery import record_evidence
from .lifecycle import ensure_stage_state
from .stacks import commands as stack_commands
from .stacks import detect as detect_stack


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


def test_command(root: Path, tests: list[str] | None = None, full: bool = False) -> dict[str, Any]:
    stack = detect_stack(root)
    item = next((row for row in available_commands(root) if row["label"] == "test"), None)
    if not item:
        return {
            "command": [],
            "available": False,
            "full": True,
            "tests": [],
            "reason": "no test command is defined for this stack",
        }
    selected = [str(value).replace("\\", "/") for value in tests or []]
    if full or not selected:
        return {
            "command": list(item["command"]),
            "available": bool(item.get("available")),
            "full": True,
            "tests": [],
            "reason": "full suite",
        }
    command = list(item["command"])
    if stack.id in ("python", "generic") or stack.id == "node":
        command.extend(selected)
    elif stack.id == "go":
        directories = sorted({f"./{Path(value).parent.as_posix()}" for value in selected})
        directories = ["." if value == "./." else value for value in directories]
        command = ["go", "test", *directories]
    else:
        return {
            "command": command,
            "available": bool(item.get("available")),
            "full": True,
            "tests": [],
            "reason": f"selected tests are not supported for {stack.id}",
        }
    return {
        "command": command,
        "available": bool(item.get("available")),
        "full": False,
        "tests": selected,
        "reason": "affected tests",
    }


def _full_selection(selection: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        **selection,
        "ok": True,
        "full": True,
        "strategy": "full-suite",
        "selected": [],
        "reason": reason,
    }


def _cache_hit(
    project: dict[str, Any],
    cfg: dict[str, Any],
    root: Path,
    stage: str,
    label: str,
    command: list[str],
    selection: dict[str, Any] | None,
    target: Path,
    output_paths: list[str],
) -> tuple[dict[str, Any] | None, str]:
    cache_key = cache.verification_key(
        project, stage, label, command, selection, root, output_paths
    )
    hit = cache.get_entry(project, "verification", cache_key)
    if hit is None:
        return None, cache_key
    try:
        payload = json.loads(hit["files"]["data"].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
        cache.delete_entry(project, cache_key)
        return None, cache_key
    if (
        not isinstance(payload, dict)
        or payload.get("ok") is not True
        or payload.get("exit_code") != 0
        or payload.get("command") != " ".join(command)
    ):
        cache.delete_entry(project, cache_key)
        return None, cache_key
    restored: dict[str, Any] | None = None
    if label in ("build", "package") and output_paths:
        meta_outputs = hit["metadata"].get("outputs")
        if not isinstance(meta_outputs, dict) or not meta_outputs.get("captured"):
            cache.delete_entry(project, cache_key)
            return None, cache_key
        if meta_outputs.get("files") and "outputs" not in hit["files"]:
            cache.delete_entry(project, cache_key)
            return None, cache_key
        if "outputs" in hit["files"]:
            try:
                restored = cache.restore_outputs(
                    target,
                    hit["files"]["outputs"],
                    output_paths,
                    max_bytes=int(cfg["max_entry_bytes"]),
                )
            except ForgeError:
                cache.delete_entry(project, cache_key)
                return None, cache_key
    result = dict(payload)
    result["cwd"] = str(target)
    result["label"] = label
    result["cache"] = {
        "hit": True,
        "key": cache_key,
        "namespace": "verification",
        "source": hit["source"],
        "stored_at": hit["entry"].get("created_at"),
        "original_duration_ms": int(payload.get("duration_ms") or 0),
        "original_timestamp": payload.get("timestamp"),
        "outputs_restored": restored["restored"] if restored else [],
    }
    return result, cache_key


def _cache_store(
    project: dict[str, Any],
    cfg: dict[str, Any],
    root: Path,
    cache_key: str,
    stage: str,
    label: str,
    result: dict[str, Any],
    output_paths: list[str],
) -> dict[str, Any]:
    payload = {
        key: value
        for key, value in result.items()
        if key not in ("label", "selection", "stage", "cache")
    }
    files = {"data": json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")}
    metadata: dict[str, Any] = {
        "kind": "verification",
        "stage": stage,
        "label": label,
        "command": result.get("command"),
        "duration_ms": int(result.get("duration_ms") or 0),
        "ok": True,
        "exit_code": 0,
    }
    outputs: dict[str, Any] = {"captured": False, "files": [], "bytes": 0}
    if label in ("build", "package") and output_paths:
        try:
            archive = cache.archive_outputs(
                root, output_paths, max_bytes=int(cfg["max_entry_bytes"])
            )
        except ForgeError as exc:
            outputs = {"captured": False, "files": [], "bytes": 0, "reason": str(exc)}
        else:
            if archive["files"]:
                files["outputs"] = archive["archive"]
                paths = [row["path"] for row in archive["files"]]
                outputs = {
                    "captured": True,
                    "files": paths,
                    "bytes": int(archive["bytes"]),
                }
                metadata["outputs"] = outputs
            else:
                outputs = {"captured": True, "files": [], "bytes": 0}
                metadata["outputs"] = outputs
    try:
        cache.put_entry(
            project,
            "verification",
            cache_key,
            files,
            metadata,
            ttl_seconds=int(cfg["ttl_seconds"]),
        )
    except ForgeError as exc:
        return {
            "hit": False,
            "stored": False,
            "key": cache_key,
            "namespace": "verification",
            "reason": str(exc),
            "outputs": outputs,
        }
    return {
        "hit": False,
        "stored": True,
        "key": cache_key,
        "namespace": "verification",
        "outputs": outputs,
    }


def run_tests(
    project: dict[str, Any],
    stage: str,
    changed: list[str] | None = None,
    tests: list[str] | None = None,
    full: bool = False,
    timeout: int = 1800,
    root: Path | None = None,
) -> dict[str, Any]:
    target = Path(root or project["root"])
    scoped = {**project, "root": str(target)}
    plan = context.test_plan(scoped, changed=changed, tests=tests)
    if full:
        plan = _full_selection(plan, "integration full suite")
    if not plan["ok"]:
        raise ForgeError(str(plan["reason"]), "test_selection")
    spec = test_command(target, tests=plan["selected"], full=plan["full"])
    if spec["full"] and not plan["full"]:
        plan = _full_selection(plan, spec["reason"])
    if not spec["available"] or not spec["command"]:
        return {
            "ok": True,
            "skipped": True,
            "reason": spec["reason"],
            "selection": plan,
            "stage": stage,
        }
    cfg = cache.active_config(project)
    cache_key = ""
    if cfg is not None:
        cached, cache_key = _cache_hit(
            project,
            cfg,
            target,
            stage,
            "test",
            spec["command"],
            plan,
            target,
            [],
        )
        if cached is not None:
            cached["selection"] = plan
            cached["stage"] = stage
            return cached
    result = run(spec["command"], target, timeout=timeout, project=scoped)
    result["selection"] = plan
    result["stage"] = stage
    if cfg is not None and result.get("ok"):
        result["cache"] = _cache_store(
            project,
            cfg,
            target,
            cache_key,
            stage,
            "test",
            result,
            [],
        )
    return result


def validate(
    project: dict[str, Any],
    stage: str,
    labels: tuple[str, ...] | None = None,
    changed: list[str] | None = None,
    tests: list[str] | None = None,
    full: bool = False,
    use_cache: bool | None = None,
) -> dict[str, Any]:
    root = Path(project["root"])
    cfg = cache.active_config(project, use_cache)
    selection = None
    if changed is not None or tests is not None or full:
        selection = context.test_plan(project, changed=changed, tests=tests)
        if full:
            selection = _full_selection(selection, "full suite")
        if not selection["ok"]:
            return {
                "ok": False,
                "commands": [],
                "ran": 0,
                "failed": [selection["reason"]],
                "selection": selection,
                "timestamp": now(),
            }
    rows = []
    for item in available_commands(root):
        if labels and item["label"] not in labels:
            continue
        if selection and item["label"] == "test":
            spec = test_command(root, tests=selection["selected"], full=selection["full"])
            if spec["full"] and not selection["full"]:
                selection = _full_selection(selection, spec["reason"])
            item = {
                **item,
                "command": spec["command"],
                "available": spec["available"],
                "selection": selection,
            }
        if not item.get("available"):
            rows.append({**item, "ok": False, "skipped": True})
            continue
        label = str(item["label"])
        command = [str(part) for part in item["command"]]
        item_selection = item.get("selection", selection)
        cache_key = ""
        if cfg is not None and label in ("lint", "test", "build", "package"):
            cached, cache_key = _cache_hit(
                project,
                cfg,
                root,
                stage,
                label,
                command,
                item_selection,
                root,
                list(cfg["output_paths"]),
            )
            if cached is not None:
                rows.append(cached)
                continue
        result = run(command, root, timeout=1800, project=project)
        result["label"] = label
        if cfg is not None and label in ("lint", "test", "build", "package") and result.get("ok"):
            result["cache"] = _cache_store(
                project,
                cfg,
                root,
                cache_key,
                stage,
                label,
                result,
                list(cfg["output_paths"]),
            )
        rows.append(result)
    selected = [row for row in rows if not row.get("skipped")]
    ok = bool(selected) and all(row["ok"] for row in selected)
    return {
        "ok": ok,
        "commands": rows,
        "ran": len(selected),
        "failed": [row["command"] for row in selected if not row["ok"]],
        "selection": selection,
        "timestamp": now(),
    }


def record_validation(
    project: dict[str, Any], stage: str, report: dict[str, Any], kind: str = "validation"
) -> list[dict[str, Any]]:
    entries = []
    for row in report.get("commands", []):
        if row.get("skipped"):
            continue
        payload: dict[str, Any] = {
            "command": row["command"],
            "cwd": row.get("cwd", project["root"]),
            "exit_code": row.get("exit_code", 1),
            "stdout": row.get("stdout", ""),
            "stderr": row.get("stderr", ""),
            "kind": kind,
            "duration_ms": row.get("duration_ms", 0),
        }
        if row.get("cache") is not None:
            payload["cache"] = row["cache"]
        entry = record_evidence(project, stage, payload)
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


def security_scan(
    project: dict[str, Any],
    stage: str,
    controls: tuple[str, ...] | None = None,
    write: bool = True,
) -> dict[str, Any]:
    return security_engine.scan(project, stage, controls=controls, write=write)


def record_security(
    project: dict[str, Any], stage: str, report: dict[str, Any]
) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage)
    state["evidence"] = [row for row in state.get("evidence", []) if row.get("kind") != "security"]
    artifacts = []
    for key, path in (report.get("reports") or {}).items():
        artifact_path = Path(path)
        if artifact_path.exists():
            artifacts.append(
                {
                    "key": key,
                    "path": str(artifact_path),
                    "sha256": file_digest(artifact_path),
                }
            )
    entries = []
    findings = report.get("findings") or []
    for control in report.get("controls") or []:
        control_id = str(control.get("id"))
        rows = [row for row in findings if row.get("control") == control_id]
        failed = int(control.get("blocking", 0)) > 0
        payload = {
            "control": control,
            "findings": rows,
            "reports": report.get("reports"),
            "threshold": report.get("threshold"),
            "blocked": report.get("blocked"),
            "generated_at": report.get("generated_at"),
        }
        entry = record_evidence(
            project,
            stage,
            {
                "command": f"forge security --control {control_id}",
                "cwd": project["root"],
                "exit_code": 1 if failed else 0,
                "stdout": json.dumps(payload, indent=2)[:8000],
                "stderr": "",
                "artifact_hashes": artifacts,
                "kind": "security",
            },
        )
        entries.append(entry)
    state["last_security"] = {
        "ok": report.get("ok"),
        "blocked": report.get("blocked"),
        "counts": report.get("counts"),
        "controls": report.get("controls"),
        "reports": report.get("reports"),
        "at": now(),
    }
    return entries


def security_gate(
    project: dict[str, Any],
    stage: str,
    controls: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    report = security_scan(project, stage, controls=controls)
    entries = record_security(project, stage, report)
    result = security_engine.summary(report)
    result["findings"] = report.get("findings") or []
    result["evidence"] = entries
    return result


def mutation_scan(project: dict[str, Any], stage: str) -> dict[str, Any]:
    return mutation.check(project)


def record_mutation(
    project: dict[str, Any], stage: str, report: dict[str, Any]
) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage)
    state["evidence"] = [row for row in state.get("evidence", []) if row.get("kind") != "mutation"]
    state["last_mutation"] = {
        "ok": report.get("ok"),
        "status": report.get("status"),
        "score": report.get("score"),
        "threshold": report.get("threshold"),
        "killed": report.get("killed"),
        "survived": report.get("survived"),
        "total": report.get("total"),
        "modules": report.get("critical_modules"),
        "at": now(),
    }
    if report.get("status") == "skipped":
        return []
    entry = record_evidence(
        project,
        stage,
        {
            "command": "forge mutation",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 1,
            "stdout": json.dumps(report, indent=2)[:8000],
            "stderr": "; ".join(report.get("errors") or [])[:4000],
            "kind": "mutation",
            "duration_ms": report.get("duration_ms", 0),
        },
    )
    return [entry]


def contract_scan(
    project: dict[str, Any],
    stage: str,
    spec: str | list[str] | None = None,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    spec_url: str | None = None,
    static_only: bool | None = None,
    timeout: int | None = None,
) -> dict[str, Any]:
    return contract.check(
        project,
        spec=spec,
        url=url,
        start_command=start_command,
        spec_url=spec_url,
        static_only=static_only,
        timeout=timeout,
    )


def record_contract(
    project: dict[str, Any], stage: str, report: dict[str, Any]
) -> list[dict[str, Any]]:
    return contract.record(project, stage, report)


def browser_check(
    project: dict[str, Any],
    stage: str,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
    timeout: int = 45,
    start: bool = True,
) -> dict[str, Any]:
    from . import browser

    return browser.generate(
        project,
        stage,
        url=url,
        start_command=start_command,
        journey=journey,
        timeout=timeout,
        start=start,
    )


def record_browser(project: dict[str, Any], stage: str, report: dict[str, Any]) -> dict[str, Any]:
    from . import browser

    return browser.record(project, stage, report)


def accessibility_scan(
    project: dict[str, Any],
    stage: str,
    rules_file: str | None = None,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
    timeout: int | None = None,
    start: bool = True,
    fail_on: list[str] | None = None,
    max_nodes: int | None = None,
    exclude: list[str] | None = None,
) -> dict[str, Any]:
    from . import accessibility

    return accessibility.check(
        project,
        stage,
        rules_file,
        url=url,
        start_command=start_command,
        journey=journey,
        timeout=timeout,
        start=start,
        fail_on=fail_on,
        max_nodes=max_nodes,
        exclude=exclude,
    )


def record_accessibility(
    project: dict[str, Any], stage: str, report: dict[str, Any]
) -> list[dict[str, Any]]:
    from . import accessibility

    return accessibility.record(project, stage, report)


def performance_scan(
    project: dict[str, Any],
    stage: str,
    rules_file: str | None = None,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    paths: list[str] | None = None,
    requests: int | None = None,
    concurrency: int | None = None,
    timeout: int | None = None,
    p95_ms: float | None = None,
    error_rate: float | None = None,
    start: bool = True,
) -> dict[str, Any]:
    from . import performance

    return performance.check(
        project,
        stage,
        rules_file,
        url=url,
        start_command=start_command,
        paths=paths,
        requests=requests,
        concurrency=concurrency,
        timeout=timeout,
        p95_ms=p95_ms,
        error_rate=error_rate,
        start=start,
    )


def record_performance(
    project: dict[str, Any], stage: str, report: dict[str, Any]
) -> list[dict[str, Any]]:
    from . import performance

    return performance.record(project, stage, report)


def docker_available() -> bool:
    return bool(shutil.which("docker"))
