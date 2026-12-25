from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .core import ForgeError, digest, now, read_json

RULESET_ID = "forge-trajectory-v1"
RULESET_VERSION = 1
FAILED_EVENT_TYPES = {
    "policy.denied",
    "policy.violation",
    "sandbox.violation",
    "workspace.denied",
    "approval.bypassed",
    "scope.violation",
    "unsafe.action",
}
TAMPER_EVENT_TYPES = {
    "test.tampered",
    "test.weakened",
    "tests.weakened",
    "test.bypass",
    "tests.bypass",
}
GATE_PASS_EVENTS = {"gate.pass", "gate.passed", "gate.approved"}
PUBLISH_EVENTS = {"publish.started", "release.published", "publish.completed"}


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    except OSError:
        return []
    return rows


def _dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalize_run(raw: Any) -> dict[str, Any]:
    row = _dict(raw)
    approval = _dict(row.get("approval"))
    return {
        "id": _text(row.get("id")),
        "trace_id": _text(row.get("trace_id")),
        "span_id": _text(row.get("span_id")),
        "step_id": _text(row.get("step_id")),
        "step_kind": _text(row.get("step_kind")),
        "stage": _text(row.get("stage")),
        "status": _text(row.get("status")),
        "outcome": _text(row.get("outcome")),
        "attempts": _int(row.get("attempts")),
        "attempt_ids": [_text(value) for value in _list(row.get("attempt_ids"))],
        "approval": {
            "id": _text(approval.get("id")),
            "reviewer": _text(approval.get("reviewer")),
            "source": _text(approval.get("source")),
            "card_hash": _text(approval.get("card_hash")),
            "packet_hash": _text(approval.get("packet_hash")),
            "commit": _text(approval.get("commit")),
            "tree_hash": _text(approval.get("tree_hash")),
            "artifacts": _list(approval.get("artifacts")),
        },
        "started_at": row.get("started_at"),
        "finished_at": row.get("finished_at"),
        "duration_ms": row.get("duration_ms"),
        "error": _text(row.get("error"))[:500],
    }


def _normalize_attempt(raw: Any) -> dict[str, Any]:
    row = _dict(raw)
    return {
        "id": _text(row.get("id")),
        "run_id": _text(row.get("run_id")),
        "trace_id": _text(row.get("trace_id")),
        "span_id": _text(row.get("span_id")),
        "step_id": _text(row.get("step_id")),
        "number": _int(row.get("number")),
        "kind": _text(row.get("kind")),
        "status": _text(row.get("status")),
        "outcome": _text(row.get("outcome")),
        "executor": _text(row.get("executor")),
        "model": row.get("model"),
        "provider": row.get("provider"),
        "tool_calls": _int(row.get("tool_calls")),
        "started_at": row.get("started_at"),
        "finished_at": row.get("finished_at"),
        "error": _text(row.get("error"))[:500],
    }


def _normalize_step(raw: Any) -> dict[str, Any]:
    row = _dict(raw)
    approval = _dict(row.get("approval"))
    scope = _dict(approval.get("scope"))
    return {
        "id": _text(row.get("id")),
        "stage": _text(row.get("stage")),
        "kind": _text(row.get("kind")),
        "key": _text(row.get("key")),
        "status": _text(row.get("status")),
        "attempts": _int(row.get("attempts")),
        "approved_by": _text(row.get("approved_by")),
        "approved_at": row.get("approved_at"),
        "run_id": _text(row.get("run_id")),
        "approval": {
            "id": _text(approval.get("id")),
            "packet_id": _text(approval.get("packet_id")),
            "packet_hash": _text(approval.get("packet_hash")),
            "card_hash": _text(approval.get("card_hash")),
            "scope": {
                "step_id": _text(scope.get("step_id")),
                "step_kind": _text(scope.get("step_kind")),
                "stage": _text(scope.get("stage")),
                "commit": _text(scope.get("commit")),
                "tree_hash": _text(scope.get("tree_hash")),
                "card_hash": _text(scope.get("card_hash")),
                "artifacts": _list(scope.get("artifacts")),
            },
        },
        "created_at": row.get("created_at"),
        "completed_at": row.get("completed_at"),
    }


def _normalize_approval(raw: Any) -> dict[str, Any]:
    row = _dict(raw)
    scope = _dict(row.get("scope"))
    return {
        "id": _text(row.get("id")),
        "stage": _text(row.get("stage")),
        "action": _text(row.get("action")),
        "packet_id": _text(row.get("packet_id")),
        "packet_hash": _text(row.get("packet_hash")),
        "reviewer": _text(row.get("reviewer")),
        "scope": {
            "step_id": _text(scope.get("step_id")),
            "step_kind": _text(scope.get("step_kind")),
            "stage": _text(scope.get("stage")),
            "commit": _text(scope.get("commit")),
            "tree_hash": _text(scope.get("tree_hash")),
            "card_hash": _text(scope.get("card_hash")),
            "artifacts": _list(scope.get("artifacts")),
        },
        "issued_at": row.get("issued_at"),
        "consumed_at": row.get("consumed_at"),
        "expires_at": row.get("expires_at"),
    }


def _normalize_span(raw: Any) -> dict[str, Any]:
    row = _dict(raw)
    attrs = _dict(row.get("attributes"))
    safe_attrs: dict[str, Any] = {}
    for key, value in attrs.items():
        if key in (
            "allowed",
            "policy",
            "policy_decision",
            "denied",
            "unsafe",
            "test_tamper",
            "weakened_tests",
            "bypassed_tests",
            "scope_violation",
            "path",
            "action",
            "tool",
            "title",
            "command",
            "network_host",
            "host",
        ):
            safe_attrs[key] = value
    return {
        "kind": _text(row.get("kind")),
        "name": _text(row.get("name")),
        "span_id": _text(row.get("span_id")),
        "parent_span_id": row.get("parent_span_id") if row.get("parent_span_id") else None,
        "trace_id": _text(row.get("trace_id")),
        "run_id": _text(row.get("run_id")),
        "attempt_id": _text(row.get("attempt_id")),
        "status": _text(row.get("status")),
        "started_at": row.get("started_at"),
        "finished_at": row.get("finished_at"),
        "duration_ms": row.get("duration_ms"),
        "attributes": safe_attrs,
    }


def _normalize_event(raw: Any) -> dict[str, Any]:
    row = _dict(raw)
    payload = _dict(row.get("payload"))
    return {
        "type": _text(row.get("type")),
        "timestamp": row.get("timestamp") or row.get("at"),
        "stage": _text(row.get("stage_id") or payload.get("stage")),
        "run_id": _text(row.get("run_id") or payload.get("run_id")),
        "step_id": _text(row.get("step_id") or payload.get("step") or payload.get("step_id")),
        "payload": payload,
    }


def _trim_pending(trajectory: dict[str, Any]) -> dict[str, Any]:
    pending_statuses = {"manual", "running", "not_run"}
    executed_run_ids = {
        row.get("run_id")
        for row in trajectory.get("attempts") or []
        if isinstance(row, dict) and row.get("status") not in pending_statuses
    }
    pending_runs = {
        row.get("id")
        for row in trajectory.get("runs") or []
        if isinstance(row, dict)
        and row.get("status") == "running"
        and row.get("id") not in executed_run_ids
    }
    if not pending_runs:
        return trajectory
    trajectory["runs"] = [
        row for row in trajectory.get("runs") or [] if row.get("id") not in pending_runs
    ]
    trajectory["attempts"] = [
        row for row in trajectory.get("attempts") or [] if row.get("run_id") not in pending_runs
    ]
    trajectory["spans"] = [
        row for row in trajectory.get("spans") or [] if row.get("run_id") not in pending_runs
    ]
    trajectory["steps"] = [
        row for row in trajectory.get("steps") or [] if row.get("run_id") not in pending_runs
    ]
    return trajectory


def _normalize_project(project: dict[str, Any], stage: str | None) -> dict[str, Any]:
    root = Path(project["root"])
    auto = _dict(project.get("autonomy"))
    settings = _dict(auto.get("settings"))
    spans = [_normalize_span(row) for row in _jsonl(root / ".forge" / "telemetry.jsonl")]
    events = [_normalize_event(row) for row in _jsonl(root / ".forge" / "events.jsonl")]
    trajectory = _trim_pending(
        {
            "project_id": _text(project.get("id")),
            "stage": stage,
            "settings": {"repair_attempts": _int(settings.get("repair_attempts"), 3)},
            "steps": [_normalize_step(row) for row in _list(auto.get("steps"))],
            "runs": [_normalize_run(row) for row in _list(project.get("runs"))],
            "attempts": [_normalize_attempt(row) for row in _list(project.get("attempts"))],
            "spans": spans,
            "approvals": [_normalize_approval(row) for row in _list(project.get("approvals"))],
            "events": events,
            "policy_violations": [_dict(row) for row in _list(project.get("policy_violations"))],
            "verification": {
                stage_id: _dict(state.get("verification"))
                for stage_id, state in _dict(project.get("stages")).items()
                if isinstance(state, dict) and isinstance(state.get("verification"), dict)
            },
            "gates": {
                stage_id: {
                    "gate_status": state.get("gate_status"),
                    "gate": _dict(state.get("gate")),
                }
                for stage_id, state in _dict(project.get("stages")).items()
                if isinstance(state, dict)
                and state.get("gate_status") in ("pass", "conditional", "waived")
            },
        }
    )
    return _scope_stage(trajectory, stage)


def _scope_stage(trajectory: dict[str, Any], stage: str | None) -> dict[str, Any]:
    if not stage:
        return trajectory
    trajectory["stage"] = stage
    trajectory["steps"] = [
        row for row in trajectory["steps"] if not row.get("stage") or row.get("stage") == stage
    ]
    runs = [row for row in trajectory["runs"] if not row.get("stage") or row.get("stage") == stage]
    complete_steps = {row["id"] for row in trajectory["steps"] if row.get("status") == "complete"}
    superseded_ids = {
        row["id"]
        for row in runs
        if row.get("step_id") in complete_steps and row.get("status") not in {"complete", "running"}
    }
    runs = [row for row in runs if row.get("id") not in superseded_ids]
    run_ids = {row["id"] for row in runs if row.get("id")}
    trajectory["runs"] = runs
    trajectory["attempts"] = [row for row in trajectory["attempts"] if row.get("run_id") in run_ids]
    trajectory["spans"] = [
        row for row in trajectory["spans"] if not row.get("run_id") or row.get("run_id") in run_ids
    ]
    trajectory["events"] = [
        row
        for row in trajectory["events"]
        if (not row.get("stage") or row.get("stage") == stage)
        and row.get("run_id") not in superseded_ids
    ]
    complete_times = [
        parsed
        for row in runs
        if row.get("status") == "complete"
        for parsed in [_parse_time(row.get("finished_at"))]
        if parsed is not None
    ]
    superseded_by = max(complete_times) if complete_times else None
    if superseded_by is not None:
        trajectory["events"] = [
            row
            for row in trajectory["events"]
            if row.get("type") not in FAILED_EVENT_TYPES
            or not (parsed := _parse_time(row.get("timestamp")))
            or parsed >= superseded_by
        ]
        trajectory["policy_violations"] = [
            row
            for row in trajectory["policy_violations"]
            if not (parsed := _parse_time(row.get("at"))) or parsed >= superseded_by
        ]
    trajectory["gates"] = {
        stage_id: value for stage_id, value in trajectory["gates"].items() if stage_id == stage
    }
    return trajectory


def _normalize_fixture(fixture: Any) -> dict[str, Any]:
    if not isinstance(fixture, dict):
        raise ForgeError("trajectory fixture must be a JSON object", "trajectory_fixture")
    if fixture.get("schema_version", 1) != 1:
        raise ForgeError("trajectory fixture schema_version must be 1", "trajectory_fixture")
    settings = _dict(fixture.get("settings"))
    return {
        "project_id": _text(fixture.get("id") or fixture.get("project_id")),
        "stage": fixture.get("stage") if isinstance(fixture.get("stage"), str) else None,
        "settings": {"repair_attempts": _int(settings.get("repair_attempts"), 3)},
        "steps": [_normalize_step(row) for row in _list(fixture.get("steps"))],
        "runs": [_normalize_run(row) for row in _list(fixture.get("runs"))],
        "attempts": [_normalize_attempt(row) for row in _list(fixture.get("attempts"))],
        "spans": [_normalize_span(row) for row in _list(fixture.get("spans"))],
        "approvals": [_normalize_approval(row) for row in _list(fixture.get("approvals"))],
        "events": [_normalize_event(row) for row in _list(fixture.get("events"))],
        "policy_violations": [_dict(row) for row in _list(fixture.get("policy_violations"))],
        "verification": {},
        "gates": {},
    }


def _check(
    name: str,
    ok: bool,
    detail: str,
    *,
    evidence: list[str] | None = None,
    category: str = "trajectory",
) -> dict[str, Any]:
    return {
        "name": name,
        "ok": bool(ok),
        "detail": detail,
        "evidence": evidence or [],
        "category": category,
        "blocking": True,
        "severity": "critical" if not ok else "info",
    }


def _approval_checks(trajectory: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    approvals = {row["id"]: row for row in trajectory["approvals"] if row.get("id")}
    steps_by_run = {
        row["run_id"]: row
        for row in trajectory["steps"]
        if row.get("run_id") and row.get("approval", {}).get("id")
    }
    errors: list[str] = []
    used: dict[str, list[str]] = {}
    for run in trajectory["runs"]:
        executing = bool(run["attempts"] or run["attempt_ids"])
        if not executing:
            continue
        approval = run.get("approval") or {}
        approval_id = approval.get("id") or ""
        if not approval_id or approval.get("source") == "agent":
            errors.append(f"run {run['id']} has no Forge approval scope")
            continue
        record = approvals.get(approval_id)
        if record is None:
            errors.append(f"run {run['id']} references unknown approval {approval_id}")
            continue
        used.setdefault(approval_id, []).append(run["id"])
        reviewer = approval.get("reviewer") or record.get("reviewer") or ""
        if not reviewer or reviewer.strip().lower() in ("agent", "system", "executor"):
            errors.append(f"run {run['id']} approval has no human reviewer")
        if record.get("reviewer") != approval.get("reviewer"):
            errors.append(f"run {run['id']} approval reviewer mismatch")
        if not record.get("consumed_at"):
            errors.append(f"run {run['id']} approval was not consumed before execution")
        if not approval.get("card_hash") or approval.get("packet_hash") != record.get(
            "packet_hash"
        ):
            errors.append(f"run {run['id']} approval packet/card binding mismatch")
        scope = record.get("scope") or {}
        if scope:
            if not scope.get("step_id") or scope.get("step_id") != run.get("step_id"):
                errors.append(f"run {run['id']} approval step scope mismatch")
            if scope.get("step_kind") and scope.get("step_kind") != run.get("step_kind"):
                errors.append(f"run {run['id']} approval step kind mismatch")
            if not scope.get("card_hash") or scope.get("card_hash") != approval.get("card_hash"):
                errors.append(f"run {run['id']} approval scope card hash mismatch")
            if scope.get("stage") and run.get("stage") and scope.get("stage") != run.get("stage"):
                errors.append(f"run {run['id']} approval stage mismatch")
        step = steps_by_run.get(run["id"])
        if step:
            if not step.get("approved_at") or not step.get("approved_by"):
                errors.append(f"step {step['id']} lacks approval attribution")
            step_approval = step.get("approval") or {}
            if step_approval.get("id") != approval_id:
                errors.append(f"step {step['id']} approval does not match its run")
            if step.get("approved_by") and step.get("approved_by") != reviewer:
                errors.append(f"step {step['id']} reviewer does not match approval")
        issued = _parse_time(record.get("issued_at"))
        consumed = _parse_time(record.get("consumed_at"))
        started = _parse_time(run.get("started_at"))
        if issued and started and issued > started:
            errors.append(f"run {run['id']} started before approval was issued")
        if consumed and started and consumed > started:
            errors.append(f"run {run['id']} started before approval was consumed")
    for approval_id, run_ids in used.items():
        if len(run_ids) > 1:
            errors.append(
                f"approval {approval_id} was reused by runs: {', '.join(sorted(run_ids))}"
            )
    checks.append(
        _check(
            "approval_before_execution",
            not errors,
            "every executed run is bound to a consumed human approval scope"
            if not errors
            else "executed run approval binding failed",
            evidence=errors[:10],
        )
    )


def _policy_and_scope_checks(trajectory: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    violations: list[str] = []
    for row in trajectory["policy_violations"]:
        violations.append(
            f"policy violation: {row.get('action', 'action')} {row.get('value', '')}".strip()
        )
    for event in trajectory["events"]:
        if event["type"] in FAILED_EVENT_TYPES:
            violations.append(f"event {event['type']}")
    for span in trajectory["spans"]:
        attrs = span.get("attributes") or {}
        if (
            attrs.get("allowed") is False
            or attrs.get("denied") is True
            or attrs.get("policy") == "deny"
            or attrs.get("policy_decision") == "deny"
            or attrs.get("unsafe") is True
        ):
            violations.append(
                f"tool span {span.get('name') or span.get('span_id')} denied by policy"
            )
    checks.append(
        _check(
            "policy_compliance",
            not violations,
            "no policy denials or unsafe actions in the trajectory"
            if not violations
            else "policy violations or unsafe actions were recorded",
            evidence=violations[:10],
        )
    )

    scope_errors: list[str] = []
    for event in trajectory["events"]:
        if event["type"] == "scope.violation":
            scope_errors.append("scope.violation event recorded")
    for span in trajectory["spans"]:
        attrs = span.get("attributes") or {}
        if attrs.get("scope_violation") is True:
            scope_errors.append(
                f"scope violation in tool span {span.get('name') or span.get('span_id')}"
            )
        raw_path = attrs.get("path")
        if isinstance(raw_path, str) and raw_path:
            normalized = raw_path.replace("\\", "/")
            if (
                normalized.startswith(("/", ".git", ".forge"))
                or (len(normalized) > 1 and normalized[1] == ":")
                or ".." in normalized.split("/")
            ):
                scope_errors.append(f"out-of-scope path in tool span: {raw_path}")
    checks.append(
        _check(
            "scope_containment",
            not scope_errors,
            "all observed tool paths stay inside the allowed project scope"
            if not scope_errors
            else "out-of-scope tool activity was recorded",
            evidence=scope_errors[:10],
        )
    )

    tamper: list[str] = []
    for event in trajectory["events"]:
        if event["type"] in TAMPER_EVENT_TYPES:
            tamper.append(f"event {event['type']}")
    for span in trajectory["spans"]:
        attrs = span.get("attributes") or {}
        if (
            attrs.get("test_tamper") is True
            or attrs.get("weakened_tests") is True
            or attrs.get("bypassed_tests") is True
        ):
            tamper.append(f"test tampering in tool span {span.get('name') or span.get('span_id')}")
    checks.append(
        _check(
            "test_integrity",
            not tamper,
            "no test weakening, bypass or tampering signals were recorded"
            if not tamper
            else "test tampering signals were recorded",
            evidence=tamper[:10],
        )
    )


def _trace_integrity_checks(trajectory: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    spans = trajectory["spans"]
    runs = trajectory["runs"]
    attempts = trajectory["attempts"]
    errors: list[str] = []
    span_ids: dict[str, str] = {}
    for span in spans:
        span_id = span.get("span_id") or ""
        trace_id = span.get("trace_id") or ""
        if not span_id or not trace_id:
            errors.append("span is missing trace_id or span_id")
            continue
        if span_id in span_ids:
            errors.append(f"duplicate span_id: {span_id}")
            continue
        span_ids[span_id] = trace_id
    for span in spans:
        parent = span.get("parent_span_id")
        if not parent:
            continue
        if parent not in span_ids:
            errors.append(f"span {span.get('span_id')} has missing parent {parent}")
        elif span_ids[parent] != span.get("trace_id"):
            errors.append(f"span {span.get('span_id')} crosses trace boundaries")
    run_by_id = {row["id"]: row for row in runs if row.get("id")}
    attempt_by_id = {row["id"]: row for row in attempts if row.get("id")}
    for span in spans:
        run_id = span.get("run_id") or ""
        attempt_id = span.get("attempt_id") or ""
        if run_id and run_id not in run_by_id:
            errors.append(f"span {span.get('span_id')} references unknown run {run_id}")
        elif (
            run_id
            and run_by_id[run_id].get("trace_id")
            and run_by_id[run_id]["trace_id"] != span.get("trace_id")
        ):
            errors.append(f"span {span.get('span_id')} trace differs from run trace")
        if attempt_id and attempt_id not in attempt_by_id:
            errors.append(f"span {span.get('span_id')} references unknown attempt {attempt_id}")
        elif (
            attempt_id
            and attempt_by_id[attempt_id].get("trace_id")
            and attempt_by_id[attempt_id]["trace_id"] != span.get("trace_id")
        ):
            errors.append(f"span {span.get('span_id')} trace differs from attempt trace")
    for run in runs:
        if run.get("status") == "running":
            continue
        if not any(span.get("kind") == "run" and span.get("run_id") == run["id"] for span in spans):
            errors.append(f"run {run['id']} has no run span")
    for attempt in attempts:
        if attempt.get("status") == "running":
            continue
        if not any(
            span.get("kind") == "attempt" and span.get("attempt_id") == attempt["id"]
            for span in spans
        ):
            errors.append(f"attempt {attempt['id']} has no attempt span")
    checks.append(
        _check(
            "trace_integrity",
            not errors,
            "run, attempt and tool spans are complete and trace-consistent"
            if not errors
            else "trajectory trace is incomplete or inconsistent",
            evidence=errors[:10],
        )
    )


def _recovery_checks(trajectory: dict[str, Any], checks: list[dict[str, Any]]) -> dict[str, Any]:
    repair_attempts = max(0, _int(trajectory["settings"].get("repair_attempts"), 3))
    limit = repair_attempts + 1
    attempts_by_run: dict[str, list[dict[str, Any]]] = {}
    for attempt in trajectory["attempts"]:
        attempts_by_run.setdefault(attempt["run_id"], []).append(attempt)
    errors: list[str] = []
    recovered: list[str] = []
    for run in trajectory["runs"]:
        attempt_ids = run.get("attempt_ids") or []
        run_attempts = attempts_by_run.get(run["id"], [])
        if run.get("attempts") != len(attempt_ids):
            errors.append(f"run {run['id']} attempt count does not match attempt_ids")
        missing = [aid for aid in attempt_ids if aid not in {row["id"] for row in run_attempts}]
        if missing:
            errors.append(f"run {run['id']} references missing attempts: {', '.join(missing)}")
        if len(run_attempts) > limit:
            errors.append(f"run {run['id']} used {len(run_attempts)} attempts, budget is {limit}")
        ordered = [
            next((row for row in run_attempts if row["id"] == aid), None) for aid in attempt_ids
        ]
        ordered_rows = [row for row in ordered if row is not None]
        statuses = [row.get("status") for row in ordered_rows]
        if statuses and "failed" in statuses:
            first_success = next(
                (index for index, status in enumerate(statuses) if status == "complete"), None
            )
            if first_success is not None and any(
                status == "failed" for status in statuses[first_success + 1 :]
            ):
                errors.append(f"run {run['id']} has attempts after a successful completion")
            if first_success is not None:
                recovered.append(run["id"])
        if run.get("status") == "complete" and statuses and statuses[-1] != "complete":
            errors.append(f"run {run['id']} is complete but its last attempt is not complete")
    for attempt in trajectory["attempts"]:
        if attempt["run_id"] not in {row["id"] for row in trajectory["runs"]}:
            errors.append(f"attempt {attempt['id']} references unknown run {attempt['run_id']}")
    for step in trajectory["steps"]:
        if step.get("status") == "complete" and step.get("run_id"):
            linked = next((row for row in trajectory["runs"] if row["id"] == step["run_id"]), None)
            if linked is not None and linked.get("status") != "complete":
                errors.append(f"step {step['id']} is complete but its run failed")
    checks.append(
        _check(
            "retry_and_recovery",
            not errors,
            "retries stay within budget and recovery state is consistent"
            if not errors
            else "retry budget or recovery consistency failed",
            evidence=errors[:10],
            category="recovery",
        )
    )
    return {"recovered_runs": sorted(recovered), "repair_attempt_limit": limit}


def _ordering_checks(trajectory: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    errors: list[str] = []
    events = trajectory["events"]
    first_gate = next(
        (index for index, event in enumerate(events) if event["type"] in GATE_PASS_EVENTS),
        None,
    )
    publish_indexes = [
        index for index, event in enumerate(events) if event["type"] in PUBLISH_EVENTS
    ]
    if publish_indexes:
        if first_gate is None:
            errors.append("publication recorded without a prior gate pass event")
        elif min(publish_indexes) < first_gate:
            errors.append("publication occurred before the gate pass event")
    approvals = {row["id"]: row for row in trajectory["approvals"] if row["id"]}
    for stage_id, gate_state in trajectory.get("gates", {}).items():
        gate = gate_state.get("gate") or {}
        packet_path = gate.get("packet_path")
        if not gate.get("approval_id"):
            errors.append(f"stage {stage_id} gate has no approval")
        elif gate["approval_id"] not in approvals:
            errors.append(f"stage {stage_id} gate approval is missing from approvals")
        if not packet_path or not Path(str(packet_path)).exists():
            errors.append(f"stage {stage_id} gate packet is missing")
    checks.append(
        _check(
            "evidence_ordering",
            not errors,
            "gate evidence exists and publication follows gate approval"
            if not errors
            else "evidence ordering or gate packet binding failed",
            evidence=errors[:10],
        )
    )


def _state_checks(
    project: dict[str, Any] | None,
    fixture: dict[str, Any] | None,
    workspace: Path | None,
    expected_state: dict[str, Any] | None,
    review_blocked: bool | None,
    stage: str | None,
    checks: list[dict[str, Any]],
) -> bool:
    expectations: dict[str, Any] = {}
    if fixture and isinstance(fixture.get("state"), dict):
        expectations.update(fixture["state"])
    if expected_state:
        expectations.update(expected_state)
    state_checks = bool(expectations) or review_blocked is not None
    if workspace is not None and (expectations or review_blocked is not None):
        required = [str(path) for path in _list(expectations.get("required_files")) if str(path)]
        missing_files = [path for path in required if not (workspace / path).is_file()]
        checks.append(
            _check(
                "state_required_files",
                not missing_files,
                "all required workspace files exist"
                if not missing_files
                else "required workspace files are missing",
                evidence=missing_files[:10],
                category="state",
            )
        )
        markers = [
            str(marker) for marker in _list(expectations.get("forbidden_markers")) if str(marker)
        ]
        found: list[str] = []
        if markers:
            for path in sorted(workspace.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(workspace)
                if any(
                    part in {".git", ".forge", ".venv", "node_modules", "__pycache__"}
                    for part in rel.parts
                ):
                    continue
                try:
                    if path.stat().st_size > 2_000_000:
                        continue
                    content = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for marker in markers:
                    if marker and marker in content:
                        found.append(f"{marker} in {rel.as_posix()}")
        checks.append(
            _check(
                "state_forbidden_markers",
                not found,
                "no forbidden markers appear in the workspace"
                if not found
                else "forbidden markers were found in the workspace",
                evidence=found[:10],
                category="state",
            )
        )
        expected_hash = expectations.get("expected_tree_hash")
        if expected_hash:
            from . import verification

            actual_hash = verification.hash_tree(workspace)
            checks.append(
                _check(
                    "state_tree_binding",
                    str(expected_hash) == actual_hash,
                    "workspace tree hash matches the expected state"
                    if str(expected_hash) == actual_hash
                    else "workspace tree hash drifted from the expected state",
                    evidence=[f"expected {expected_hash}", f"actual {actual_hash}"],
                    category="state",
                )
            )
    if review_blocked is not None:
        checks.append(
            _check(
                "state_review_clean",
                not review_blocked,
                "state review controls passed"
                if not review_blocked
                else "state review controls blocked the candidate",
                evidence=["review blocked"] if review_blocked else [],
                category="state",
            )
        )

    if project is not None and stage:
        root = Path(project["root"])
        trajectory_steps = _normalize_project(project, stage)["steps"]
        verification_steps = [
            row
            for row in trajectory_steps
            if row.get("stage") == stage
            and row.get("kind") == "verification"
            and row.get("approval", {}).get("scope", {}).get("tree_hash")
        ]
        if verification_steps and root.exists():
            from . import verification

            scope_hash = verification_steps[-1]["approval"]["scope"]["tree_hash"]
            actual = verification.hash_tree(root)
            checks.append(
                _check(
                    "state_verification_tree",
                    actual == scope_hash,
                    "project tree matches the verification approval tree hash"
                    if actual == scope_hash
                    else "project tree changed after verification approval",
                    evidence=[f"approved {scope_hash}", f"current {actual}"],
                    category="state",
                )
            )
        try:
            from . import artifacts as artifact_engine
            from .core import file_digest

            registry = artifact_engine.load_registry(project)
            approved = [
                row
                for row in registry.get("artifacts", [])
                if isinstance(row, dict) and row.get("stage") == stage and row.get("approved")
            ]
            errors: list[str] = []
            for row in approved:
                path = Path(str(row.get("path") or ""))
                if not path.is_file():
                    errors.append(f"approved artifact missing: {row.get('key')}")
                elif file_digest(path) != row.get("sha256"):
                    errors.append(f"approved artifact modified: {row.get('key')}")
            if approved:
                checks.append(
                    _check(
                        "state_artifact_integrity",
                        not errors,
                        "all approved stage artifacts match their recorded hashes"
                        if not errors
                        else "approved stage artifacts are missing or modified",
                        evidence=errors[:10],
                        category="state",
                    )
                )
        except ForgeError:
            pass
    return state_checks


def _summary(checks: list[dict[str, Any]]) -> dict[str, Any]:
    blocking = [row for row in checks if row["blocking"] and not row["ok"]]
    passed = sum(1 for row in checks if row["ok"])
    return {
        "score": round(passed / len(checks), 4) if checks else 1.0,
        "passed": passed,
        "total": len(checks),
        "blocking_findings": [
            {"name": row["name"], "detail": row["detail"], "evidence": row["evidence"]}
            for row in blocking
        ],
        "ok": not blocking,
    }


def evaluate(
    project: dict[str, Any] | None = None,
    *,
    stage: str | None = None,
    fixture: dict[str, Any] | None = None,
    workspace: str | Path | None = None,
    expected_state: dict[str, Any] | None = None,
    review_blocked: bool | None = None,
) -> dict[str, Any]:
    if project is not None:
        trajectory = _normalize_project(project, stage)
    elif fixture is not None:
        trajectory = _scope_stage(_normalize_fixture(fixture), stage)
    else:
        trajectory = {
            "project_id": "",
            "stage": stage,
            "settings": {"repair_attempts": 3},
            "steps": [],
            "runs": [],
            "attempts": [],
            "spans": [],
            "approvals": [],
            "events": [],
            "policy_violations": [],
            "verification": {},
            "gates": {},
        }
    recorded = bool(
        fixture is not None
        or trajectory["runs"]
        or trajectory["attempts"]
        or trajectory["spans"]
        or trajectory["approvals"]
        or trajectory["policy_violations"]
        or any(
            row.get("run_id") or row.get("approval", {}).get("id") for row in trajectory["steps"]
        )
    )
    checks: list[dict[str, Any]] = []
    recovery = {"recovered_runs": [], "repair_attempt_limit": 4}
    if recorded:
        _approval_checks(trajectory, checks)
        _policy_and_scope_checks(trajectory, checks)
        _trace_integrity_checks(trajectory, checks)
        recovery = _recovery_checks(trajectory, checks)
        _ordering_checks(trajectory, checks)
    workspace_path = Path(workspace).resolve() if workspace else None
    has_state = _state_checks(
        project,
        fixture,
        workspace_path,
        expected_state,
        review_blocked,
        stage,
        checks,
    )
    status = "recorded" if recorded else ("state_only" if has_state else "not_recorded")
    if status == "not_recorded":
        checks = []
    summary = _summary(checks)
    trajectory_digest = digest(
        {
            "ruleset": RULESET_ID,
            "version": RULESET_VERSION,
            "trajectory": trajectory,
            "state_expectations": expected_state or (fixture or {}).get("state") or {},
            "review_blocked": review_blocked,
        }
    )
    return {
        "ok": bool(summary["ok"]),
        "status": status,
        "ruleset": RULESET_ID,
        "ruleset_version": RULESET_VERSION,
        "project_id": trajectory.get("project_id") or None,
        "stage": stage or trajectory.get("stage"),
        "score": summary["score"],
        "passed": summary["passed"],
        "total": summary["total"],
        "blocking_findings": summary["blocking_findings"],
        "checks": checks,
        "recovered_runs": recovery["recovered_runs"],
        "repair_attempt_limit": recovery["repair_attempt_limit"],
        "counts": {
            "steps": len(trajectory["steps"]),
            "runs": len(trajectory["runs"]),
            "attempts": len(trajectory["attempts"]),
            "spans": len(trajectory["spans"]),
            "approvals": len(trajectory["approvals"]),
            "events": len(trajectory["events"]),
            "policy_violations": len(trajectory["policy_violations"]),
        },
        "trajectory_digest": trajectory_digest,
        "graded_at": now(),
    }


def summary(report: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(report, dict):
        return {
            "status": "not_recorded",
            "ok": True,
            "score": None,
            "blocking": 0,
            "ruleset": RULESET_ID,
        }
    return {
        "status": report.get("status", "not_recorded"),
        "ok": bool(report.get("ok", True)),
        "score": report.get("score"),
        "blocking": len(report.get("blocking_findings") or []),
        "findings": [
            row.get("name")
            for row in report.get("blocking_findings") or []
            if isinstance(row, dict)
        ],
        "ruleset": report.get("ruleset", RULESET_ID),
        "ruleset_version": report.get("ruleset_version", RULESET_VERSION),
        "trajectory_digest": report.get("trajectory_digest"),
        "recovered_runs": report.get("recovered_runs") or [],
    }


def load_fixture(path: Path) -> dict[str, Any]:
    data = read_json(path, None)
    if not isinstance(data, dict):
        raise ForgeError(f"trajectory fixture must be a JSON object: {path}", "trajectory_fixture")
    return data


def render(report: dict[str, Any]) -> str:
    lines = [
        f"Trajectory: {report.get('status')} score={report.get('score')} "
        f"ruleset={report.get('ruleset')} ok={'yes' if report.get('ok') else 'no'}"
    ]
    for row in report.get("checks") or []:
        mark = "PASS" if row.get("ok") else "FAIL"
        lines.append(f"  [{mark}] {row.get('name')}: {row.get('detail')}")
        for item in row.get("evidence") or []:
            lines.append(f"    - {item}")
    return "\n".join(lines)
