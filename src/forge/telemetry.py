from __future__ import annotations

import hashlib
import json
import math
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .core import ForgeError, append_jsonl, digest, now, read_json, read_jsonl, redact

SCHEMA_VERSION = 1
FILE_NAME = "telemetry.jsonl"


def _hex(value: str, size: int) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:size]


def trace_id(seed: str | None = None) -> str:
    return _hex(seed, 32) if seed else secrets.token_hex(16)


def span_id(seed: str | None = None) -> str:
    return _hex(seed, 16) if seed else secrets.token_hex(8)


def telemetry_file(project: dict[str, Any]) -> Path:
    return Path(project["root"]) / ".forge" / FILE_NAME


def empty_tokens() -> dict[str, int]:
    return {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0, "total": 0}


def empty_cost() -> dict[str, Any]:
    return {"amount": 0.0, "currency": "USD", "captured": False, "sources": 0}


def _number(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _int(value: Any) -> int:
    return round(_number(value))


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _tokens(value: Any) -> dict[str, int]:
    source = value if isinstance(value, dict) else {}
    cache = source.get("cache") if isinstance(source.get("cache"), dict) else {}
    input_tokens = _int(source.get("input"))
    output_tokens = _int(source.get("output"))
    reasoning = _int(source.get("reasoning"))
    cache_read = _int(cache.get("read") if cache else source.get("cache_read"))
    cache_write = _int(cache.get("write") if cache else source.get("cache_write"))
    total = _int(source.get("total"))
    if not total:
        total = input_tokens + output_tokens + reasoning + cache_read + cache_write
    return {
        "input": input_tokens,
        "output": output_tokens,
        "reasoning": reasoning,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "total": total,
    }


def merge_tokens(left: Any, right: Any) -> dict[str, int]:
    a, b = _tokens(left), _tokens(right)
    return {key: a[key] + b[key] for key in a}


def merge_cost(left: Any, right: Any) -> dict[str, Any]:
    a = left if isinstance(left, dict) else {}
    b = right if isinstance(right, dict) else {}
    captured = bool(a.get("captured")) or bool(b.get("captured"))
    return {
        "amount": round(_number(a.get("amount")) + _number(b.get("amount")), 8),
        "currency": a.get("currency") or b.get("currency") or "USD",
        "captured": captured,
        "sources": _int(a.get("sources")) + _int(b.get("sources")),
    }


def _iso(ms: Any) -> str | None:
    value = _number(ms)
    if not value:
        return None
    return datetime.fromtimestamp(value / 1000, UTC).isoformat(timespec="milliseconds")


def _duration(start: Any, end: Any, fallback: Any = None) -> int:
    if fallback is not None:
        return max(0, _int(fallback))
    if start and end:
        return max(0, _int(_number(end) - _number(start)))
    return 0


def _elapsed(started: float) -> int:
    return max(0, int((datetime.now(UTC).timestamp() - started) * 1000))


def _prompt_version(prompt: str) -> str:
    return "sha256:" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _persist(project: dict[str, Any]) -> None:
    if not project.get("id"):
        return
    from .state import save_project

    save_project(project)


def _event(project: dict[str, Any], event_type: str, payload: dict[str, Any]) -> None:
    if not project.get("id"):
        return
    from .state import append_event

    append_event(Path(project["root"]), project, event_type, payload)


def _find_run(project: dict[str, Any], run_id: str) -> dict[str, Any] | None:
    return next((row for row in project.get("runs", []) if row.get("id") == run_id), None)


def _summary_run(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": run.get("id"),
        "trace_id": run.get("trace_id"),
        "step_id": run.get("step_id"),
        "step_kind": run.get("step_kind"),
        "stage": run.get("stage"),
        "status": run.get("status"),
        "outcome": run.get("outcome"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "duration_ms": run.get("duration_ms"),
        "attempts": run.get("attempts", 0),
        "tokens": run.get("tokens", empty_tokens()),
        "cost": run.get("cost", empty_cost()),
        "error": run.get("error"),
    }


def run_summary(run: dict[str, Any] | None) -> dict[str, Any] | None:
    return _summary_run(run) if run else None


def _summary_attempt(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "run_id": row.get("run_id"),
        "trace_id": row.get("trace_id"),
        "number": row.get("number"),
        "kind": row.get("kind"),
        "executor": row.get("executor"),
        "status": row.get("status"),
        "outcome": row.get("outcome"),
        "started_at": row.get("started_at"),
        "finished_at": row.get("finished_at"),
        "duration_ms": row.get("duration_ms"),
        "model": row.get("model"),
        "provider": row.get("provider"),
        "tokens": row.get("tokens", empty_tokens()),
        "cost": row.get("cost", empty_cost()),
        "tool_calls": row.get("tool_calls", 0),
        "error": row.get("error"),
    }


def append_span(project: dict[str, Any], span: dict[str, Any]) -> dict[str, Any]:
    record = {"schema_version": SCHEMA_VERSION, **span}
    append_jsonl(telemetry_file(project), record)
    return record


def start_run(
    project: dict[str, Any],
    step: dict[str, Any],
    *,
    approval: dict[str, Any] | None = None,
) -> dict[str, Any]:
    run_id = f"run_{secrets.token_hex(8).upper()}"
    run = {
        "id": run_id,
        "span_id": span_id(run_id),
        "trace_id": trace_id(run_id),
        "project_id": project.get("id", "unknown"),
        "step_id": step["id"],
        "step_kind": step.get("kind"),
        "stage": step.get("stage"),
        "title": step.get("title"),
        "status": "running",
        "outcome": None,
        "started_at": now(),
        "finished_at": None,
        "duration_ms": None,
        "attempts": 0,
        "attempt_ids": [],
        "tokens": empty_tokens(),
        "cost": empty_cost(),
        "approval": approval or {},
        "error": None,
    }
    project.setdefault("runs", []).append(run)
    step["run_id"] = run_id
    step["trace_id"] = run["trace_id"]
    _event(
        project,
        "autonomy.run.started",
        {
            "run_id": run_id,
            "trace_id": run["trace_id"],
            "step": step["id"],
            "kind": step.get("kind"),
            "stage": step.get("stage"),
        },
    )
    _persist(project)
    return run


def resume_run(
    project: dict[str, Any], run: dict[str, Any], *, reason: str = "approval resumed"
) -> dict[str, Any]:
    if run.get("status") in ("awaiting_execution", "awaiting_answers", "running", "interrupted"):
        previous = run.get("status")
        run["status"] = "running"
        run["outcome"] = None
        run["error"] = None
        _event(
            project,
            "autonomy.run.resumed",
            {
                "run_id": run["id"],
                "trace_id": run["trace_id"],
                "step": run["step_id"],
                "previous_status": previous,
                "reason": reason,
            },
        )
        _persist(project)
    return run


def start_attempt(
    project: dict[str, Any],
    run: dict[str, Any],
    *,
    step_id: str,
    kind: str,
    executor: str,
    prompt: str,
    title: str,
    cwd: str | None,
) -> dict[str, Any]:
    attempt_id = f"att_{secrets.token_hex(8).upper()}"
    attempt = {
        "id": attempt_id,
        "span_id": span_id(attempt_id),
        "trace_id": run["trace_id"],
        "run_id": run["id"],
        "project_id": project.get("id", "unknown"),
        "step_id": step_id,
        "number": len(run.get("attempt_ids", [])) + 1,
        "kind": kind,
        "title": title,
        "executor": executor,
        "cwd": cwd,
        "status": "running",
        "outcome": None,
        "started_at": now(),
        "finished_at": None,
        "duration_ms": None,
        "model": None,
        "provider": None,
        "prompt_version": _prompt_version(prompt),
        "prompt_chars": len(prompt),
        "tokens": empty_tokens(),
        "cost": empty_cost(),
        "tool_calls": 0,
        "spans": 0,
        "exit_code": None,
        "error": None,
    }
    project.setdefault("attempts", []).append(attempt)
    run.setdefault("attempt_ids", []).append(attempt_id)
    run["attempts"] = len(run["attempt_ids"])
    _event(
        project,
        "autonomy.attempt.started",
        {
            "run_id": run["id"],
            "attempt_id": attempt_id,
            "trace_id": attempt["trace_id"],
            "step": step_id,
            "kind": kind,
            "number": attempt["number"],
        },
    )
    _persist(project)
    return attempt


def _attempt_span(
    attempt: dict[str, Any],
    run: dict[str, Any],
    started_at: str,
    status: str,
    *,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": "attempt",
        "name": f"agent.{attempt['kind']}",
        "span_id": attempt["span_id"],
        "parent_span_id": run.get("span_id"),
        "trace_id": attempt["trace_id"],
        "run_id": run["id"],
        "attempt_id": attempt["id"],
        "started_at": started_at,
        "finished_at": attempt["finished_at"],
        "duration_ms": attempt["duration_ms"],
        "status": status,
        "attributes": {
            "executor": attempt["executor"],
            "model": attempt.get("model"),
            "provider": attempt.get("provider"),
            "prompt_version": attempt["prompt_version"],
            "prompt_chars": attempt["prompt_chars"],
            "tokens": attempt["tokens"],
            "cost": attempt["cost"],
            "tool_calls": attempt["tool_calls"],
            "exit_code": attempt.get("exit_code"),
            "outcome": attempt.get("outcome"),
            "error": redact(error)[:1000] if error else None,
        },
    }


def finish_attempt(
    project: dict[str, Any],
    run: dict[str, Any],
    attempt: dict[str, Any],
    *,
    status: str,
    outcome: str,
    duration_ms: int,
    tokens: dict[str, Any] | None = None,
    cost: dict[str, Any] | None = None,
    model: str | None = None,
    provider: str | None = None,
    exit_code: int | None = None,
    error: str | None = None,
    tool_calls: int = 0,
    span_count: int = 0,
) -> dict[str, Any]:
    started_at = attempt["started_at"]
    attempt["status"] = status
    attempt["outcome"] = outcome
    attempt["finished_at"] = now()
    attempt["duration_ms"] = max(0, duration_ms)
    attempt["tokens"] = _tokens(tokens)
    attempt["cost"] = cost or empty_cost()
    attempt["model"] = model
    attempt["provider"] = provider
    attempt["exit_code"] = exit_code
    attempt["error"] = redact(error)[-4000:] if error else None
    attempt["tool_calls"] = tool_calls
    attempt["spans"] = span_count
    run["tokens"] = merge_tokens(run.get("tokens"), attempt["tokens"])
    run["cost"] = merge_cost(run.get("cost"), attempt["cost"])
    span = _attempt_span(attempt, run, started_at, status, error=error)
    append_span(project, span)
    _event(
        project,
        "autonomy.attempt.completed"
        if status in ("complete", "manual", "not_run")
        else "autonomy.attempt.failed",
        {
            "run_id": run["id"],
            "attempt_id": attempt["id"],
            "trace_id": attempt["trace_id"],
            "step": attempt["step_id"],
            "kind": attempt["kind"],
            "status": status,
            "outcome": outcome,
            "duration_ms": attempt["duration_ms"],
            "tokens": attempt["tokens"],
            "cost": attempt["cost"],
            "error": attempt["error"],
        },
    )
    _persist(project)
    return attempt


def finish_run(
    project: dict[str, Any],
    run: dict[str, Any],
    *,
    status: str,
    outcome: str,
    duration_ms: int | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    started_at = run["started_at"]
    run["status"] = status
    run["outcome"] = outcome
    run["finished_at"] = now()
    if duration_ms is not None:
        run["duration_ms"] = max(0, duration_ms)
    elif run.get("duration_ms") is None:
        try:
            began = datetime.fromisoformat(started_at)
            run["duration_ms"] = max(0, int((datetime.now(UTC) - began).total_seconds() * 1000))
        except ValueError:
            run["duration_ms"] = 0
    run["error"] = redact(error)[-4000:] if error else None
    span = {
        "kind": "run",
        "name": "autonomy.run",
        "span_id": run["span_id"],
        "parent_span_id": None,
        "trace_id": run["trace_id"],
        "run_id": run["id"],
        "attempt_id": None,
        "started_at": started_at,
        "finished_at": run["finished_at"],
        "duration_ms": run["duration_ms"],
        "status": status,
        "attributes": {
            "step_id": run["step_id"],
            "step_kind": run["step_kind"],
            "stage": run["stage"],
            "outcome": outcome,
            "attempts": run.get("attempts", 0),
            "tokens": run.get("tokens", empty_tokens()),
            "cost": run.get("cost", empty_cost()),
            "error": run.get("error"),
        },
    }
    append_span(project, span)
    _event(
        project,
        "autonomy.run.completed"
        if status in ("complete", "awaiting_execution", "awaiting_answers")
        else "autonomy.run.failed",
        {
            "run_id": run["id"],
            "trace_id": run["trace_id"],
            "step": run["step_id"],
            "kind": run["step_kind"],
            "stage": run["stage"],
            "status": status,
            "outcome": outcome,
            "duration_ms": run["duration_ms"],
            "tokens": run.get("tokens"),
            "cost": run.get("cost"),
            "error": run.get("error"),
        },
    )
    _persist(project)
    return run


def _tool_span(
    event: dict[str, Any], run_id: str, attempt_id: str, trace: str, parent: str
) -> dict[str, Any] | None:
    part = _dict(event.get("part"))
    state = _dict(part.get("state"))
    call_id = str(part.get("callID") or part.get("id") or "")
    tool = str(part.get("tool") or "unknown")
    if not call_id:
        return None
    status = str(state.get("status") or "running")
    times = _dict(state.get("time"))
    start_ms = times.get("start") or event.get("timestamp")
    end_ms = times.get("end")
    started_at = _iso(start_ms) or now()
    finished_at = _iso(end_ms) or (now() if status in ("completed", "error") else None)
    duration = _duration(start_ms, end_ms, times.get("elapsed"))
    arguments = _dict(state.get("input"))
    output = _text(state.get("output"))
    error = _text(state.get("error"))
    attributes: dict[str, Any] = {
        "tool": tool,
        "call_id": call_id,
        "arguments_hash": digest(arguments) if arguments else None,
        "arguments_keys": sorted(arguments)[:40],
        "title": redact(str(state.get("title") or part.get("title") or ""))[:300],
        "output_hash": hashlib.sha256(output.encode("utf-8")).hexdigest() if output else None,
        "output_chars": len(output),
        "output_excerpt": redact(output)[:600],
        "error": redact(error)[:600] if error else None,
    }
    return {
        "kind": "tool",
        "name": f"tool.{tool}",
        "span_id": span_id(f"{attempt_id}:{call_id}"),
        "parent_span_id": parent,
        "trace_id": trace,
        "run_id": run_id,
        "attempt_id": attempt_id,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": duration,
        "status": "error" if status == "error" else status,
        "attributes": attributes,
    }


def parse_kilo_events(
    stdout: str, *, run_id: str, attempt_id: str, trace: str, parent: str
) -> dict[str, Any]:
    tokens = empty_tokens()
    cost = empty_cost()
    model: str | None = None
    provider: str | None = None
    finish_reason: str | None = None
    spans: list[dict[str, Any]] = []
    tools: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "step_finish":
            part = _dict(event.get("part"))
            part_tokens = _tokens(part.get("tokens"))
            tokens = merge_tokens(tokens, part_tokens)
            amount = _number(part.get("cost"))
            if part.get("cost") is not None:
                cost = merge_cost(
                    cost, {"amount": amount, "currency": "USD", "captured": True, "sources": 1}
                )
            model_info = _dict(part.get("model"))
            if model_info.get("modelID"):
                model = str(model_info.get("modelID"))
            if model_info.get("providerID"):
                provider = str(model_info.get("providerID"))
            finish_reason = str(part.get("reason") or finish_reason or "")
            times = _dict(part.get("time"))
            start_ms = times.get("start") or event.get("timestamp")
            end_ms = times.get("end")
            duration = _duration(start_ms, end_ms, times.get("elapsed"))
            spans.append(
                {
                    "kind": "model",
                    "name": "model.step",
                    "span_id": span_id(f"{attempt_id}:model:{part.get('id') or len(spans) + 1}"),
                    "parent_span_id": parent,
                    "trace_id": trace,
                    "run_id": run_id,
                    "attempt_id": attempt_id,
                    "started_at": _iso(start_ms) or now(),
                    "finished_at": _iso(end_ms) or now(),
                    "duration_ms": duration,
                    "status": "ok",
                    "attributes": {
                        "provider": str(model_info.get("providerID") or ""),
                        "model": str(model_info.get("modelID") or ""),
                        "finish_reason": str(part.get("reason") or ""),
                        "tokens": part_tokens,
                        "cost": {
                            "amount": amount,
                            "currency": "USD",
                            "captured": part.get("cost") is not None,
                        },
                        "generation_id": part.get("generationID"),
                    },
                }
            )
        elif kind == "tool_use":
            span = _tool_span(event, run_id, attempt_id, trace, parent)
            if span:
                call_id = span["attributes"]["call_id"]
                previous = tools.get(call_id)
                if (
                    previous is None
                    or span["attributes"].get("output_hash")
                    or span["status"] == "error"
                ):
                    tools[call_id] = span
        elif kind == "error":
            error = event.get("error")
            if isinstance(error, dict):
                error = error.get("message") or json.dumps(error)
            errors.append(redact(str(error))[:1000])
    spans.extend(tools.values())
    return {
        "tokens": tokens,
        "cost": cost,
        "model": model,
        "provider": provider,
        "finish_reason": finish_reason,
        "spans": spans,
        "tool_calls": len(tools),
        "errors": errors,
    }


def record_spans(project: dict[str, Any], spans: list[dict[str, Any]]) -> int:
    for span in spans:
        append_span(project, span)
    return len(spans)


def _pct(value: float | None, numerator: int, denominator: int) -> dict[str, Any]:
    if not denominator:
        return {"value": None, "numerator": 0, "denominator": 0, "status": "not_recorded"}
    return {
        "value": round(float(value or 0), 4),
        "numerator": numerator,
        "denominator": denominator,
        "status": "recorded",
    }


def _not_recorded(reason: str) -> dict[str, Any]:
    return {"value": None, "status": "not_recorded", "reason": reason}


def _escaped_defects(project: dict[str, Any]) -> dict[str, Any]:
    path = Path(project["root"]) / ".forge" / "defects.json"
    if not path.exists():
        return _not_recorded("requires post-release defect data")
    data = read_json(path, None)
    count: int | None = None
    if isinstance(data, list):
        count = len(data)
    elif isinstance(data, dict):
        for key in ("escaped", "count", "total"):
            raw = data.get(key)
            if raw is None:
                continue
            if isinstance(raw, bool):
                return _not_recorded("defects.json count is not numeric")
            if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip().isdigit()):
                count = int(raw)
            else:
                return _not_recorded("defects.json count is not numeric")
            break
        if count is None:
            rows = data.get("defects")
            if isinstance(rows, list):
                count = len(rows)
    if count is None:
        return _not_recorded("defects.json does not declare a defect count")
    return {"value": max(0, count), "status": "recorded", "source": str(path)}


def _mutation_score(project: dict[str, Any]) -> dict[str, Any]:
    from . import mutation

    report = mutation.latest(project)
    if not report:
        return _not_recorded("requires mutation-testing evidence")
    if report.get("status") == "skipped":
        return _not_recorded(str(report.get("reason") or "mutation rules are not declared"))
    if report.get("status") == "error":
        return {
            "value": None,
            "status": "error",
            "reason": "; ".join(str(row) for row in (report.get("errors") or [])[:5]),
        }
    return {
        "value": report.get("score"),
        "status": "recorded",
        "threshold": report.get("threshold"),
        "killed": report.get("killed"),
        "survived": report.get("survived"),
        "total": report.get("total"),
        "passed": bool(report.get("ok")),
        "modules": report.get("critical_modules") or [],
    }


def _contract_status(project: dict[str, Any]) -> dict[str, Any]:
    from . import contract

    report = contract.latest(project)
    if not report:
        return _not_recorded("requires contract-testing evidence")
    if report.get("status") == "skipped":
        return _not_recorded(str(report.get("reason") or "contract rules are not declared"))
    return {
        "status": "recorded",
        "passed": bool(report.get("ok")),
        "report_status": report.get("status"),
        "specs": len(report.get("specs") or []),
        "runtime": (report.get("runtime") or {}).get("status"),
        "errors": report.get("errors") or [],
    }


def _accessibility_status(project: dict[str, Any]) -> dict[str, Any]:
    from . import accessibility

    report = accessibility.latest(project)
    if not report:
        return _not_recorded("requires accessibility evidence")
    if report.get("status") == "skipped":
        return _not_recorded(str(report.get("reason") or "accessibility checks are disabled"))
    return {
        "status": "recorded",
        "passed": bool(report.get("ok")),
        "report_status": report.get("status"),
        "engine": report.get("engine"),
        "blocking": report.get("blocking", 0),
        "fail_on": report.get("fail_on") or [],
        "counts": report.get("counts") or {},
        "errors": report.get("errors") or [],
    }


def _performance_status(project: dict[str, Any]) -> dict[str, Any]:
    from . import performance

    report = performance.latest(project)
    if not report:
        return _not_recorded("requires performance evidence")
    if report.get("status") == "skipped":
        return _not_recorded(str(report.get("reason") or "no performance budget declared"))
    metrics = report.get("metrics") or {}
    return {
        "status": "recorded",
        "passed": bool(report.get("ok")),
        "report_status": report.get("status"),
        "p95_ms": metrics.get("p95"),
        "error_rate": metrics.get("error_rate"),
        "thresholds": report.get("thresholds") or {},
        "requests": report.get("requests", 0),
        "concurrency": report.get("concurrency", 0),
        "errors": report.get("errors") or [],
    }


def _stage_totals(
    runs: list[dict[str, Any]], gateway_calls: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    rows: dict[str, dict[str, Any]] = {}
    for run in runs:
        stage = str(run.get("stage") or "unknown")
        row = rows.setdefault(
            stage,
            {"runs": 0, "duration_ms": 0, "tokens": empty_tokens(), "cost": empty_cost()},
        )
        row["runs"] += 1
        row["duration_ms"] += _int(run.get("duration_ms"))
        row["tokens"] = merge_tokens(row["tokens"], run.get("tokens"))
        row["cost"] = merge_cost(row["cost"], run.get("cost"))
    for call in gateway_calls or []:
        stage = str(call.get("stage") or "unknown")
        row = rows.setdefault(
            stage,
            {"runs": 0, "duration_ms": 0, "tokens": empty_tokens(), "cost": empty_cost()},
        )
        row["duration_ms"] += _int(call.get("duration_ms"))
        row["tokens"] = merge_tokens(row["tokens"], call.get("tokens"))
        row["cost"] = merge_cost(row["cost"], call.get("cost"))
    return dict(sorted(rows.items()))


def _model_totals(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    rows: dict[str, dict[str, Any]] = {}
    for attempt in attempts:
        key = f"{attempt.get('provider') or 'unknown'}/{attempt.get('model') or 'unknown'}"
        row = rows.setdefault(key, {"attempts": 0, "tokens": empty_tokens(), "cost": empty_cost()})
        row["attempts"] += 1
        row["tokens"] = merge_tokens(row["tokens"], attempt.get("tokens"))
        row["cost"] = merge_cost(row["cost"], attempt.get("cost"))
    return dict(sorted(rows.items()))


def _gateway_totals(gateway_calls: list[dict[str, Any]]) -> dict[str, Any]:
    tokens = empty_tokens()
    cost = empty_cost()
    by_gateway: dict[str, dict[str, Any]] = {}
    for call in gateway_calls:
        tokens = merge_tokens(tokens, call.get("tokens"))
        cost = merge_cost(cost, call.get("cost"))
        name = str(call.get("gateway") or "unknown")
        row = by_gateway.setdefault(
            name,
            {
                "attempts": 0,
                "complete": 0,
                "failed": 0,
                "tokens": empty_tokens(),
                "cost": empty_cost(),
            },
        )
        row["attempts"] += 1
        if call.get("status") == "complete":
            row["complete"] += 1
        else:
            row["failed"] += 1
        row["tokens"] = merge_tokens(row["tokens"], call.get("tokens"))
        row["cost"] = merge_cost(row["cost"], call.get("cost"))
    return {
        "attempts": len(gateway_calls),
        "complete": sum(1 for call in gateway_calls if call.get("status") == "complete"),
        "failed": sum(1 for call in gateway_calls if call.get("status") != "complete"),
        "tokens": tokens,
        "cost": cost,
        "by_gateway": dict(sorted(by_gateway.items())),
    }


def _cache_status(project: dict[str, Any]) -> dict[str, Any]:
    from . import cache

    try:
        status = cache.status(project)
    except ForgeError as exc:
        return {
            "status": "error",
            "reason": str(exc),
            "hits": 0,
            "misses": 0,
            "stores": 0,
            "entries": 0,
            "bytes": 0,
            "reused_bytes": 0,
            "reused_duration_ms": 0,
            "remote_pulls": 0,
            "remote_pushes": 0,
        }
    row = status.get("stats") or {}
    local = status.get("local") or {}
    hits = _int(row.get("hits"))
    misses = _int(row.get("misses"))
    return {
        "status": "recorded" if status.get("configured") else "not_configured",
        "enabled": bool(status.get("enabled")),
        "entries": _int(local.get("entries")),
        "bytes": _int(local.get("bytes")),
        "hits": hits,
        "misses": misses,
        "stores": _int(row.get("stores")),
        "hit_rate": _pct(hits / (hits + misses) if hits + misses else None, hits, hits + misses),
        "reused_bytes": _int(row.get("reused_bytes")),
        "reused_duration_ms": _int(row.get("reused_duration_ms")),
        "remote_pulls": _int(row.get("remote_pulls")),
        "remote_pushes": _int(row.get("remote_pushes")),
    }


def _trace_completeness(project: dict[str, Any]) -> dict[str, Any]:
    try:
        spans = read_jsonl(telemetry_file(project))
    except ForgeError:
        spans = []
    runs = [row for row in project.get("runs") or [] if isinstance(row, dict)]
    attempts = [row for row in project.get("attempts") or [] if isinstance(row, dict)]
    span_ids: set[str] = set()
    duplicate_ids = 0
    for span in spans:
        span_id = str(span.get("span_id") or "")
        if not span_id:
            continue
        if span_id in span_ids:
            duplicate_ids += 1
        span_ids.add(span_id)
    orphan_spans = sum(
        1
        for span in spans
        if span.get("parent_span_id") and str(span.get("parent_span_id")) not in span_ids
    )
    finished_runs = [row for row in runs if row.get("status") != "running"]
    finished_attempts = [row for row in attempts if row.get("status") != "running"]
    if not finished_runs and not finished_attempts:
        return _not_recorded("no finished runs or attempts recorded")
    run_present = 0
    for run in finished_runs:
        if any(
            span.get("kind") == "run"
            and (
                (run.get("id") and span.get("run_id") == run.get("id"))
                or (run.get("span_id") and span.get("span_id") == run.get("span_id"))
            )
            for span in spans
        ):
            run_present += 1
    attempt_present = 0
    for attempt in finished_attempts:
        if any(
            span.get("kind") == "attempt"
            and (
                (attempt.get("id") and span.get("attempt_id") == attempt.get("id"))
                or (attempt.get("span_id") and span.get("span_id") == attempt.get("span_id"))
            )
            for span in spans
        ):
            attempt_present += 1
    expected = len(finished_runs) + len(finished_attempts)
    present = run_present + attempt_present
    result = _pct(present / expected if expected else None, present, expected)
    result.update(
        {
            "run_spans": run_present,
            "attempt_spans": attempt_present,
            "orphan_spans": orphan_spans,
            "duplicate_span_ids": duplicate_ids,
        }
    )
    return result


def _policy_denial_rate(project: dict[str, Any]) -> dict[str, Any]:
    violations = [row for row in project.get("policy_violations") or [] if isinstance(row, dict)]
    tool_calls = sum(
        _int(row.get("tool_calls"))
        for row in project.get("attempts") or []
        if isinstance(row, dict)
    )
    denials = len(violations)
    denominator = tool_calls + denials
    if not denominator:
        return _not_recorded("no policy decisions recorded")
    result = _pct(denials / denominator, denials, denominator)
    result.update({"policy_violations": denials, "tool_calls": tool_calls})
    return result


def metrics(project: dict[str, Any]) -> dict[str, Any]:
    runs = list(project.get("runs", []))
    attempts = list(project.get("attempts", []))
    gateway_calls = [row for row in project.get("gateway_calls", []) if isinstance(row, dict)]
    steps = list((project.get("autonomy") or {}).get("steps", []))
    finished = [step for step in steps if step.get("status") in ("complete", "failed")]
    succeeded = [step for step in finished if step.get("status") == "complete"]
    verification = [run for run in runs if run.get("step_kind") == "verification"]
    first_pass = [
        run
        for run in verification
        if run.get("status") == "complete" and _int(run.get("attempts")) == 1
    ]
    attempted = [run for run in runs if _int(run.get("attempts")) > 0]
    rework = [run for run in attempted if _int(run.get("attempts")) > 1]
    latencies: list[float] = []
    for step in steps:
        if not step.get("approved_at") or not step.get("created_at"):
            continue
        try:
            created = datetime.fromisoformat(str(step["created_at"]))
            approved_at = datetime.fromisoformat(str(step["approved_at"]))
        except ValueError:
            continue
        latencies.append(max(0.0, (approved_at - created).total_seconds()))
    events = []
    try:
        events = read_jsonl(Path(project["root"]) / ".forge" / "events.jsonl")
    except ForgeError:
        events = []
    rejected = sum(1 for event in events if event.get("type") == "autonomy.step.rejected")
    approved = sum(1 for step in steps if step.get("approved_at"))
    decisions = approved + rejected
    cost_total = empty_cost()
    tokens_total = empty_tokens()
    for run in runs:
        cost_total = merge_cost(cost_total, run.get("cost"))
        tokens_total = merge_tokens(tokens_total, run.get("tokens"))
    for call in gateway_calls:
        cost_total = merge_cost(cost_total, call.get("cost"))
        tokens_total = merge_tokens(tokens_total, call.get("tokens"))
    stages = _stage_totals(runs, gateway_calls)
    return {
        "step_success_rate": _pct(
            len(succeeded) / len(finished) if finished else None, len(succeeded), len(finished)
        ),
        "first_pass_verification_rate": _pct(
            len(first_pass) / len(verification) if verification else None,
            len(first_pass),
            len(verification),
        ),
        "rework_rate": _pct(
            len(rework) / len(attempted) if attempted else None, len(rework), len(attempted)
        ),
        "cost_per_stage": stages,
        "time_per_stage": {stage: row["duration_ms"] for stage, row in stages.items()},
        "approval_latency_seconds": _pct(
            sum(latencies) / len(latencies) if latencies else None, len(latencies), len(latencies)
        ),
        "approval_reversal_rate": _pct(
            rejected / decisions if decisions else None, rejected, decisions
        ),
        "escaped_defects": _escaped_defects(project),
        "spec_coverage": _not_recorded("requires requirement-to-test mapping"),
        "mutation_score": _mutation_score(project),
        "contract_status": _contract_status(project),
        "accessibility_status": _accessibility_status(project),
        "performance_status": _performance_status(project),
        "cache": _cache_status(project),
        "trace_completeness": _trace_completeness(project),
        "policy_denial_rate": _policy_denial_rate(project),
        "total": {
            "runs": len(runs),
            "attempts": len(attempts),
            "gateway_calls": len(gateway_calls),
            "tokens": tokens_total,
            "cost": cost_total,
        },
        "gateway": _gateway_totals(gateway_calls),
    }


def summary(project: dict[str, Any], limit: int = 8) -> dict[str, Any]:
    runs = list(project.get("runs", []))
    active = [run for run in runs if run.get("status") == "running"]
    result = metrics(project)
    result.update(
        {
            "ok": True,
            "active_run": active[-1]["id"] if active else None,
            "recent_runs": [_summary_run(run) for run in runs[-limit:]],
        }
    )
    return result


def view(
    project: dict[str, Any],
    *,
    show_cost: bool = False,
    show_traces: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    runs = list(project.get("runs", []))[-limit:]
    attempts = list(project.get("attempts", []))[-limit:]
    result = {
        "ok": True,
        "project_id": project.get("id", "unknown"),
        "project": project["name"],
        "schema_version": project.get("schema_version"),
        "telemetry": str(telemetry_file(project)),
        "summary": {
            "runs": len(project.get("runs", [])),
            "attempts": len(project.get("attempts", [])),
            "spans": len(read_jsonl(telemetry_file(project))),
        },
        "runs": [_summary_run(run) for run in runs],
        "attempts": [_summary_attempt(row) for row in attempts],
        "metrics": metrics(project),
    }
    if show_cost:
        result["cost"] = {
            "by_stage": _stage_totals(runs),
            "by_model": _model_totals(attempts),
        }
    if show_traces:
        result["traces"] = read_jsonl(telemetry_file(project))[-limit:]
    return result


def render(data: dict[str, Any]) -> str:
    summary_row = data.get("summary") or {}
    metrics_row = data.get("metrics") or {}
    lines = [
        f"Telemetry: {summary_row.get('runs', 0)} runs, {summary_row.get('attempts', 0)} attempts, "
        f"{summary_row.get('spans', 0)} spans",
    ]
    total = metrics_row.get("total") or {}
    tokens = total.get("tokens") or empty_tokens()
    cost = total.get("cost") or empty_cost()
    lines.append(
        f"Tokens: {tokens.get('input', 0)} in / {tokens.get('output', 0)} out / "
        f"{tokens.get('reasoning', 0)} reasoning / {tokens.get('cache_read', 0)} cached"
    )
    lines.append(
        f"Cost: ${float(cost.get('amount') or 0):.6f} "
        f"({'captured' if cost.get('captured') else 'not captured'})"
    )
    lines.append("Metrics:")
    for key in (
        "step_success_rate",
        "first_pass_verification_rate",
        "rework_rate",
        "approval_latency_seconds",
        "approval_reversal_rate",
    ):
        row = metrics_row.get(key) or {}
        value = row.get("value")
        lines.append(
            f"  {key}: {value if value is not None else row.get('reason', 'not recorded')}"
        )
    for key in ("trace_completeness", "policy_denial_rate"):
        row = metrics_row.get(key) or {}
        value = row.get("value")
        lines.append(
            f"  {key}: {value if value is not None else row.get('reason', 'not recorded')}"
        )
    cache_row = metrics_row.get("cache") or {}
    if cache_row.get("hits") or cache_row.get("entries"):
        lines.append(
            f"  cache: {cache_row.get('hits', 0)} hits / {cache_row.get('misses', 0)} misses, "
            f"{cache_row.get('reused_bytes', 0)} bytes reused, "
            f"{cache_row.get('reused_duration_ms', 0)}ms saved"
        )
    otel_result = data.get("otel") or {}
    if otel_result:
        target = (
            (otel_result.get("file") or {}).get("path")
            or (otel_result.get("http") or {}).get("endpoint")
            or ""
        )
        lines.append(
            f"OTel export: {otel_result.get('spans', 0)} spans / "
            f"{otel_result.get('traces', 0)} traces -> {target}"
        )
    lines.append("Recent runs:")
    rows = data.get("runs") or []
    if not rows:
        lines.append("  no runs recorded")
    for row in rows:
        lines.append(
            f"  {row.get('id')} {row.get('stage')}/{row.get('step_kind')} "
            f"{row.get('status')} {row.get('duration_ms') or 0}ms "
            f"{row.get('attempts') or 0} attempts trace={row.get('trace_id')}"
        )
    cost_rows = (data.get("cost") or {}).get("by_stage") or {}
    if cost_rows:
        lines.append("Cost by stage:")
        for stage, row in cost_rows.items():
            lines.append(
                f"  {stage}: ${float((row.get('cost') or {}).get('amount') or 0):.6f}, "
                f"{row.get('duration_ms') or 0}ms"
            )
    traces = data.get("traces") or []
    if traces:
        lines.append("Traces:")
        for span in traces[-20:]:
            lines.append(
                f"  {span.get('trace_id')} {span.get('name')} {span.get('status')} "
                f"{span.get('duration_ms') or 0}ms"
            )
    return "\n".join(lines)


def portfolio(projects: list[dict[str, Any]]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    stages: dict[str, dict[str, Any]] = {}
    totals: dict[str, Any] = {
        "projects": len(projects),
        "runs": 0,
        "attempts": 0,
        "cost": empty_cost(),
        "tokens": empty_tokens(),
        "escaped_defects": 0,
        "cache": {
            "hits": 0,
            "misses": 0,
            "reused_bytes": 0,
            "reused_duration_ms": 0,
        },
    }
    for project in projects:
        data = metrics(project)
        total = data.get("total") or {}
        escaped = data.get("escaped_defects") or {}
        escaped_value = escaped.get("value") if escaped.get("status") == "recorded" else None
        time_per_stage: dict[str, Any] = data.get("time_per_stage") or {}
        cost_per_stage: dict[str, Any] = data.get("cost_per_stage") or {}
        row: dict[str, Any] = {
            "id": project.get("id"),
            "slug": project.get("slug"),
            "name": project.get("name"),
            "profile": project.get("profile"),
            "status": project.get("status"),
            "current_stage": project.get("current_stage"),
            "runs": _int(total.get("runs")),
            "attempts": _int(total.get("attempts")),
            "cost": total.get("cost") or empty_cost(),
            "tokens": total.get("tokens") or empty_tokens(),
            "escaped_defects": escaped,
            "time_per_stage": time_per_stage,
            "cost_per_stage": cost_per_stage,
            "cache": data.get("cache") or {},
        }
        rows.append(row)
        totals["runs"] += row["runs"]
        totals["attempts"] += row["attempts"]
        totals["cost"] = merge_cost(totals["cost"], row["cost"])
        totals["tokens"] = merge_tokens(totals["tokens"], row["tokens"])
        cache_row = row.get("cache") or {}
        totals["cache"]["hits"] += _int(cache_row.get("hits"))
        totals["cache"]["misses"] += _int(cache_row.get("misses"))
        totals["cache"]["reused_bytes"] += _int(cache_row.get("reused_bytes"))
        totals["cache"]["reused_duration_ms"] += _int(cache_row.get("reused_duration_ms"))
        if escaped_value is not None:
            totals["escaped_defects"] += _int(escaped_value)
        for stage, duration in (row["time_per_stage"] or {}).items():
            cost_row = (row["cost_per_stage"] or {}).get(stage) or {}
            bucket = stages.setdefault(
                stage,
                {
                    "stage": stage,
                    "projects": [],
                    "duration_ms": 0,
                    "cost": empty_cost(),
                    "escaped_defects": 0,
                },
            )
            project_cost = cost_row.get("cost") or empty_cost()
            bucket["duration_ms"] += _int(duration)
            bucket["cost"] = merge_cost(bucket["cost"], project_cost)
            if escaped_value is not None:
                bucket["escaped_defects"] += _int(escaped_value)
            bucket["projects"].append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "duration_ms": _int(duration),
                    "cost": project_cost,
                    "escaped_defects": escaped_value,
                }
            )
    stage_rows: list[dict[str, Any]] = []
    for bucket in stages.values():
        count = len(bucket["projects"]) or 1
        bucket["avg_duration_ms"] = round(bucket["duration_ms"] / count)
        bucket["avg_cost"] = round(float(bucket["cost"].get("amount") or 0) / count, 8)
        stage_rows.append(bucket)
    return {
        "ok": True,
        "generated_at": now(),
        "projects": rows,
        "stages": sorted(stage_rows, key=lambda row: row["stage"]),
        "totals": totals,
    }


def render_portfolio(data: dict[str, Any]) -> str:
    totals = data.get("totals") or {}
    cost = totals.get("cost") or empty_cost()
    lines = [
        f"Portfolio: {totals.get('projects', 0)} projects, {totals.get('runs', 0)} runs, "
        f"{totals.get('attempts', 0)} attempts",
        f"Total cost: ${float(cost.get('amount') or 0):.6f} "
        f"({'captured' if cost.get('captured') else 'not captured'})",
        f"Escaped defects: {totals.get('escaped_defects', 0)} recorded",
        "",
        "Project                        Stage          Runs   Time       Cost       Defects",
    ]
    for row in data.get("projects") or []:
        total_time = sum(int(value) for value in (row.get("time_per_stage") or {}).values())
        project_cost = row.get("cost") or {}
        escaped = row.get("escaped_defects") or {}
        value = escaped.get("value") if escaped.get("status") == "recorded" else "n/r"
        lines.append(
            f"{str(row.get('name'))[:30]:30} {str(row.get('current_stage'))[:13]:13} "
            f"{row.get('runs', 0):>4}   {total_time:>8}ms  "
            f"${float(project_cost.get('amount') or 0):>8.6f}  {value:>7}"
        )
    if data.get("stages"):
        lines.extend(
            [
                "",
                "Stage comparison:",
                "Stage          Average time   Total cost   Defects   Projects",
            ]
        )
        for row in data["stages"]:
            lines.append(
                f"{row['stage'][:13]:13} {row.get('avg_duration_ms', 0):>9}ms  "
                f"${float((row.get('cost') or {}).get('amount') or 0):>8.6f}  "
                f"{row.get('escaped_defects', 0):>7}  {len(row.get('projects') or [])}"
            )
    return "\n".join(lines)


def migrate_defaults(project: dict[str, Any]) -> None:
    project.setdefault("runs", [])
    project.setdefault("attempts", [])
    project.setdefault("approvals", [])
    project.setdefault("evidence_packets", [])
    project.setdefault("releases", [])
    project.setdefault("deployments", [])
