from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

from .core import ForgeError, file_digest, new_id, now, write_json
from .lifecycle import STAGE_BY_ID

ROOT = Path(".forge") / "incidents"
SEVERITIES = ("sev1", "sev2", "sev3", "sev4")
SEVERITY_ALIASES = {
    "critical": "sev1",
    "high": "sev2",
    "medium": "sev3",
    "low": "sev4",
}
HIGH_SEVERITY = {"sev1", "sev2"}
STATUSES = ("open", "investigating", "mitigated", "resolved", "closed")
UNRESOLVED = {"open", "investigating", "mitigated"}
ACTION_STATUSES = ("open", "in_progress", "done", "waived")
ACTIVE_ACTIONS = {"open", "in_progress"}


def _store(project: dict[str, Any]) -> list[dict[str, Any]]:
    rows = project.setdefault("incidents", [])
    if not isinstance(rows, list):
        raise ForgeError("project incidents state is corrupt", "incident_state")
    return rows


def _find(project: dict[str, Any], incident_id: str) -> dict[str, Any]:
    row = next(
        (item for item in _store(project) if item.get("id") == incident_id),
        None,
    )
    if row is None:
        raise ForgeError(f"unknown incident: {incident_id}", "incident")
    return row


def _severity(value: str | None) -> str:
    text = str(value or "").strip().lower()
    text = SEVERITY_ALIASES.get(text, text)
    if text not in SEVERITIES:
        raise ForgeError("severity must be sev1, sev2, sev3 or sev4", "incident_severity")
    return text


def _due(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    try:
        datetime.date.fromisoformat(text)
    except ValueError as exc:
        raise ForgeError("due date must use YYYY-MM-DD", "incident_due") from exc
    return text


def _stage(project: dict[str, Any], stage: str | None) -> str:
    selected = (stage or project.get("current_stage") or "operate").strip()
    if selected not in STAGE_BY_ID:
        raise ForgeError(f"unknown stage: {selected}", "unknown_stage")
    return selected


def _text(value: Any) -> str:
    return str(value or "").strip()


def _lines(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        rows = [str(item).strip() for item in value if str(item).strip()]
        return rows
    raise ForgeError(f"{field} must be a list of strings", "incident_config")


def _default_actor(record: dict[str, Any], actor: str | None) -> str:
    return _text(actor) or _text(record.get("owner")) or "user"


def _touch(record: dict[str, Any], actor: str, kind: str, message: str) -> None:
    stamp = now()
    record.setdefault("timeline", []).append(
        {"at": stamp, "actor": actor, "type": kind, "message": message}
    )
    record["updated_at"] = stamp


def _deployment_links(
    project: dict[str, Any], environment: str, deployment_id: str | None
) -> dict[str, Any]:
    deployments = [row for row in project.get("deployments") or [] if isinstance(row, dict)]
    deployment: dict[str, Any] | None = None
    if deployment_id:
        deployment = next((row for row in deployments if row.get("id") == deployment_id), None)
        if deployment is None:
            raise ForgeError(f"unknown deployment: {deployment_id}", "incident_deployment")
    elif deployments:
        matching = [row for row in deployments if row.get("environment") == environment]
        deployment = matching[-1] if matching else None
    release = project.get("release") or {}
    links: dict[str, Any] = {
        "deployment_id": deployment.get("id") if deployment else None,
        "environment": (deployment.get("environment") if deployment else environment),
        "version": (deployment.get("version") if deployment else release.get("version")),
        "commit": deployment.get("commit") if deployment else release.get("commit"),
        "artifact_id": ((deployment.get("artifact") or {}).get("id") if deployment else None),
        "artifact_digest": (
            (deployment.get("artifact") or {}).get("digest") if deployment else None
        ),
    }
    return links


def _write_files(project: dict[str, Any], record: dict[str, Any]) -> dict[str, str]:
    base = Path(project["root"]) / ROOT
    directory = base / record["id"]
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "incident.json", record)
    incident_md = directory / "incident.md"
    incident_md.write_text(render_incident(record), encoding="utf-8")
    postmortem_md: Path | None = None
    if record.get("postmortem"):
        write_json(directory / "postmortem.json", record["postmortem"])
        postmortem_md = directory / "postmortem.md"
        postmortem_md.write_text(render_postmortem(record), encoding="utf-8")
    write_json(
        base / "index.json",
        {
            "generated_at": now(),
            "incidents": [_row(item) for item in _store(project) if isinstance(item, dict)],
        },
    )
    paths = {
        "directory": str(directory),
        "incident_json": str(directory / "incident.json"),
        "incident_markdown": str(incident_md),
    }
    if postmortem_md is not None:
        paths["postmortem_markdown"] = str(postmortem_md)
        paths["postmortem_json"] = str(directory / "postmortem.json")
    return paths


def _row(record: dict[str, Any]) -> dict[str, Any]:
    actions = record.get("actions") or []
    postmortem = record.get("postmortem") or {}
    return {
        "id": record.get("id"),
        "title": record.get("title"),
        "severity": record.get("severity"),
        "status": record.get("status"),
        "stage": record.get("stage"),
        "environment": record.get("environment"),
        "owner": record.get("owner"),
        "opened_at": record.get("opened_at"),
        "updated_at": record.get("updated_at"),
        "mitigated_at": record.get("mitigated_at"),
        "resolved_at": record.get("resolved_at"),
        "closed_at": record.get("closed_at"),
        "postmortem_status": postmortem.get("status") if postmortem else None,
        "actions_total": len(actions),
        "actions_open": sum(1 for item in actions if item.get("status") in ACTIVE_ACTIONS),
        "actions_overdue": sum(1 for item in actions if _overdue(item)),
    }


def _overdue(action: dict[str, Any]) -> bool:
    due = action.get("due")
    if not due or action.get("status") not in ACTIVE_ACTIONS:
        return False
    try:
        return datetime.date.fromisoformat(str(due)) < datetime.date.today()
    except ValueError:
        return False


def _md(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def render_incident(record: dict[str, Any]) -> str:
    links = record.get("links") or {}
    postmortem = record.get("postmortem") or {}
    lines = [
        f"# Incident {record['id']}: {record['title']}",
        "",
        f"- Severity: {record['severity']}",
        f"- Status: {record['status']}",
        f"- Stage: {record['stage']}",
        f"- Environment: {record['environment']}",
        f"- Owner: {record['owner']}",
        f"- Opened: {record['opened_at']}",
        f"- Updated: {record['updated_at']}",
        f"- Mitigated: {record.get('mitigated_at') or 'none'}",
        f"- Resolved: {record.get('resolved_at') or 'none'}",
        f"- Closed: {record.get('closed_at') or 'none'}",
        f"- Deployment: {links.get('deployment_id') or 'none'}",
        f"- Version: {links.get('version') or 'none'}",
        f"- Commit: {links.get('commit') or 'none'}",
        f"- Artifact digest: {links.get('artifact_digest') or 'none'}",
        f"- Postmortem: {postmortem.get('status') or 'missing'}",
        "",
        "## Summary",
        "",
        record.get("summary") or "_No summary recorded._",
        "",
        "## Impact",
        "",
        record.get("impact") or "_No impact recorded._",
        "",
        "## Services",
        "",
    ]
    services = record.get("services") or []
    lines.extend([f"- {item}" for item in services] or ["_None recorded._"])
    lines += ["", "## Timeline", ""]
    for entry in record.get("timeline") or []:
        lines.append(
            f"- {entry.get('at')} [{entry.get('type')}] {entry.get('actor')}: "
            f"{entry.get('message')}"
        )
    lines += ["", "## Corrective actions", ""]
    actions = record.get("actions") or []
    if actions:
        lines += [
            "| ID | Action | Owner | Due | Status | Waiver |",
            "|---|---|---|---|---|---|",
        ]
        for action in actions:
            lines.append(
                f"| {action.get('id')} | {_md(action.get('title'))} | "
                f"{_md(action.get('owner'))} | {action.get('due') or ''} | "
                f"{action.get('status')} | {_md(action.get('waiver_reason'))} |"
            )
    else:
        lines.append("_No corrective actions recorded._")
    lines.append("")
    return "\n".join(lines)


def render_postmortem(record: dict[str, Any]) -> str:
    postmortem = record.get("postmortem") or {}
    contributors = postmortem.get("contributing_factors") or []
    lessons = postmortem.get("lessons") or []
    lines = [
        f"# Postmortem: {record['title']}",
        "",
        f"- Incident: {record['id']}",
        f"- Severity: {record['severity']}",
        f"- Status: {postmortem.get('status')}",
        f"- Author: {postmortem.get('author')}",
        f"- Created: {postmortem.get('created_at')}",
        f"- Updated: {postmortem.get('updated_at')}",
        f"- Finalized: {postmortem.get('finalized_at') or 'none'}",
        "",
        "## Summary",
        "",
        postmortem.get("summary") or "_No summary recorded._",
        "",
        "## Root cause",
        "",
        postmortem.get("root_cause") or "_Not recorded._",
        "",
        "## Contributing factors",
        "",
    ]
    lines.extend([f"- {item}" for item in contributors] or ["_None recorded._"])
    lines += ["", "## Lessons", ""]
    lines.extend([f"- {item}" for item in lessons] or ["_None recorded._"])
    lines += ["", "## Incident timeline", ""]
    for entry in record.get("timeline") or []:
        lines.append(
            f"- {entry.get('at')} [{entry.get('type')}] {entry.get('actor')}: "
            f"{entry.get('message')}"
        )
    lines += ["", "## Action items", ""]
    actions = record.get("actions") or []
    if actions:
        lines += [
            "| ID | Action | Owner | Due | Status | Waiver |",
            "|---|---|---|---|---|---|",
        ]
        for action in actions:
            lines.append(
                f"| {action.get('id')} | {_md(action.get('title'))} | "
                f"{_md(action.get('owner'))} | {action.get('due') or ''} | "
                f"{action.get('status')} | {_md(action.get('waiver_reason'))} |"
            )
    else:
        lines.append("_No corrective actions recorded._")
    lines.append("")
    return "\n".join(lines)


def open_incident(
    project: dict[str, Any],
    title: str,
    severity: str,
    owner: str,
    impact: str = "",
    summary: str = "",
    environment: str = "production",
    stage: str | None = None,
    deployment_id: str | None = None,
    services: list[str] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    title_text = _text(title)
    owner_text = _text(owner)
    if not title_text:
        raise ForgeError("incident title is required", "incident_title")
    if not owner_text:
        raise ForgeError("incident owner is required", "incident_owner")
    env = _text(environment) or "production"
    stage_id = _stage(project, stage)
    links = _deployment_links(project, env, deployment_id)
    stamp = now()
    actor_name = _text(actor) or owner_text
    record: dict[str, Any] = {
        "schema_version": 1,
        "id": new_id("inc"),
        "project_id": project.get("id"),
        "title": title_text,
        "summary": _text(summary),
        "severity": _severity(severity),
        "status": "open",
        "stage": stage_id,
        "environment": links.get("environment") or env,
        "owner": owner_text,
        "impact": _text(impact),
        "services": _lines(services, "services"),
        "links": links,
        "opened_at": stamp,
        "updated_at": stamp,
        "mitigated_at": None,
        "resolved_at": None,
        "closed_at": None,
        "reopen_count": 0,
        "timeline": [
            {
                "at": stamp,
                "actor": actor_name,
                "type": "opened",
                "message": _text(summary) or f"{_severity(severity)} incident opened in {env}",
            }
        ],
        "postmortem": None,
        "actions": [],
    }
    _store(project).append(record)
    record["files"] = _write_files(project, record)
    return record


def update_incident(
    project: dict[str, Any],
    incident_id: str,
    note: str | None = None,
    actor: str | None = None,
    owner: str | None = None,
    severity: str | None = None,
    impact: str | None = None,
    summary: str | None = None,
    services: list[str] | None = None,
) -> dict[str, Any]:
    record = _find(project, incident_id)
    changes: list[str] = []
    if owner is not None:
        value = _text(owner)
        if not value:
            raise ForgeError("incident owner cannot be empty", "incident_owner")
        record["owner"] = value
        changes.append("owner")
    if severity is not None:
        record["severity"] = _severity(severity)
        changes.append("severity")
    if impact is not None:
        record["impact"] = _text(impact)
        changes.append("impact")
    if summary is not None:
        record["summary"] = _text(summary)
        changes.append("summary")
    if services is not None:
        record["services"] = _lines(services, "services")
        changes.append("services")
    note_text = _text(note)
    if not changes and not note_text:
        raise ForgeError("incident update requires a field change or note", "incident_update")
    message = note_text or ("updated " + ", ".join(changes))
    _touch(record, _default_actor(record, actor), "updated", message)
    record["files"] = _write_files(project, record)
    return record


def investigate(
    project: dict[str, Any], incident_id: str, note: str = "", actor: str | None = None
) -> dict[str, Any]:
    record = _find(project, incident_id)
    if record["status"] in ("resolved", "closed"):
        raise ForgeError("resolved or closed incident must be reopened first", "incident_state")
    record["status"] = "investigating"
    _touch(
        record,
        _default_actor(record, actor),
        "investigating",
        _text(note) or "investigation started",
    )
    record["files"] = _write_files(project, record)
    return record


def mitigate(
    project: dict[str, Any], incident_id: str, note: str = "", actor: str | None = None
) -> dict[str, Any]:
    record = _find(project, incident_id)
    if record["status"] in ("resolved", "closed"):
        raise ForgeError("resolved or closed incident cannot be mitigated", "incident_state")
    record["status"] = "mitigated"
    record["mitigated_at"] = record.get("mitigated_at") or now()
    _touch(
        record,
        _default_actor(record, actor),
        "mitigated",
        _text(note) or "service impact mitigated",
    )
    record["files"] = _write_files(project, record)
    return record


def resolve(
    project: dict[str, Any], incident_id: str, note: str = "", actor: str | None = None
) -> dict[str, Any]:
    record = _find(project, incident_id)
    if record["status"] == "closed":
        raise ForgeError("closed incident cannot be resolved", "incident_state")
    if record["status"] != "resolved":
        record["status"] = "resolved"
        record["resolved_at"] = now()
    _touch(record, _default_actor(record, actor), "resolved", _text(note) or "incident resolved")
    record["files"] = _write_files(project, record)
    return record


def _active_actions(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        action for action in record.get("actions") or [] if action.get("status") in ACTIVE_ACTIONS
    ]


def close_incident(
    project: dict[str, Any], incident_id: str, note: str = "", actor: str | None = None
) -> dict[str, Any]:
    record = _find(project, incident_id)
    if record["status"] != "resolved":
        raise ForgeError("incident must be resolved before closing", "incident_state")
    if record["severity"] in HIGH_SEVERITY:
        postmortem = record.get("postmortem") or {}
        if postmortem.get("status") != "finalized":
            raise ForgeError(
                "sev1/sev2 incident requires a finalized postmortem before closing",
                "incident_postmortem",
            )
        active = _active_actions(record)
        if active:
            raise ForgeError(
                "sev1/sev2 incident has open corrective actions: "
                + ", ".join(str(item.get("id")) for item in active),
                "incident_actions",
            )
    record["status"] = "closed"
    record["closed_at"] = now()
    _touch(record, _default_actor(record, actor), "closed", _text(note) or "incident closed")
    record["files"] = _write_files(project, record)
    return record


def reopen(
    project: dict[str, Any], incident_id: str, note: str = "", actor: str | None = None
) -> dict[str, Any]:
    record = _find(project, incident_id)
    if record["status"] not in ("mitigated", "resolved", "closed"):
        raise ForgeError(
            "only mitigated, resolved or closed incidents can be reopened", "incident_state"
        )
    record["status"] = "investigating"
    record["mitigated_at"] = None
    record["resolved_at"] = None
    record["closed_at"] = None
    record["reopen_count"] = int(record.get("reopen_count") or 0) + 1
    postmortem = record.get("postmortem")
    if isinstance(postmortem, dict):
        postmortem["status"] = "draft"
        postmortem["finalized_at"] = None
        postmortem["updated_at"] = now()
    _touch(record, _default_actor(record, actor), "reopened", _text(note) or "incident reopened")
    record["files"] = _write_files(project, record)
    return record


def postmortem(
    project: dict[str, Any],
    incident_id: str,
    root_cause: str | None = None,
    contributing_factors: list[str] | None = None,
    lessons: list[str] | None = None,
    summary: str | None = None,
    author: str | None = None,
    finalize: bool = False,
    actor: str | None = None,
) -> dict[str, Any]:
    record = _find(project, incident_id)
    current = record.get("postmortem")
    if isinstance(current, dict) and current.get("status") == "finalized":
        raise ForgeError(
            "finalized postmortem is immutable; reopen the incident to revise it",
            "incident_postmortem",
        )
    stamp = now()
    postmortem_data = (
        dict(current)
        if isinstance(current, dict)
        else {
            "status": "draft",
            "author": _text(author) or _text(actor) or _text(record.get("owner")) or "user",
            "created_at": stamp,
            "updated_at": stamp,
            "finalized_at": None,
            "summary": "",
            "root_cause": "",
            "contributing_factors": [],
            "lessons": [],
        }
    )
    if author is not None:
        postmortem_data["author"] = _text(author) or postmortem_data["author"]
    if summary is not None:
        postmortem_data["summary"] = _text(summary)
    if root_cause is not None:
        postmortem_data["root_cause"] = _text(root_cause)
    if contributing_factors is not None:
        postmortem_data["contributing_factors"] = _lines(
            contributing_factors, "contributing_factors"
        )
    if lessons is not None:
        postmortem_data["lessons"] = _lines(lessons, "lessons")
    postmortem_data["updated_at"] = stamp
    if finalize:
        if not postmortem_data.get("root_cause"):
            raise ForgeError(
                "a postmortem needs a root cause before it can be finalized",
                "incident_postmortem",
            )
        if not postmortem_data.get("contributing_factors"):
            raise ForgeError(
                "a postmortem needs at least one contributing factor before it can be finalized",
                "incident_postmortem",
            )
        postmortem_data["status"] = "finalized"
        postmortem_data["finalized_at"] = stamp
        kind = "postmortem_finalized"
        message = "postmortem finalized"
    else:
        postmortem_data["status"] = "draft"
        kind = "postmortem_updated"
        message = "postmortem draft updated"
    record["postmortem"] = postmortem_data
    _touch(record, _default_actor(record, actor), kind, message)
    record["files"] = _write_files(project, record)
    return record


def action_add(
    project: dict[str, Any],
    incident_id: str,
    title: str,
    owner: str,
    due: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    record = _find(project, incident_id)
    title_text = _text(title)
    owner_text = _text(owner)
    if not title_text:
        raise ForgeError("action title is required", "incident_action")
    if not owner_text:
        raise ForgeError("action owner is required", "incident_action")
    due_text = _due(due)
    stamp = now()
    action = {
        "id": new_id("act"),
        "title": title_text,
        "owner": owner_text,
        "due": due_text,
        "status": "open",
        "created_at": stamp,
        "updated_at": stamp,
        "completed_at": None,
        "waiver_reason": None,
    }
    record.setdefault("actions", []).append(action)
    _touch(
        record,
        _default_actor(record, actor),
        "action_added",
        f"action {action['id']} added: {title_text} ({owner_text})",
    )
    record["files"] = _write_files(project, record)
    return record


def action_update(
    project: dict[str, Any],
    incident_id: str,
    action_id: str,
    status: str | None = None,
    owner: str | None = None,
    due: str | None = None,
    note: str | None = None,
    waiver_reason: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    record = _find(project, incident_id)
    action = next(
        (item for item in record.get("actions") or [] if item.get("id") == action_id),
        None,
    )
    if action is None:
        raise ForgeError(f"unknown incident action: {action_id}", "incident_action")
    changes: list[str] = []
    if owner is not None:
        value = _text(owner)
        if not value:
            raise ForgeError("action owner cannot be empty", "incident_action")
        action["owner"] = value
        changes.append("owner")
    if due is not None:
        action["due"] = _due(due)
        changes.append("due")
    if status is not None:
        next_status = _text(status).lower()
        if next_status not in ACTION_STATUSES:
            raise ForgeError(
                "action status must be open, in_progress, done or waived",
                "incident_action",
            )
        if next_status == "waived":
            reason = _text(waiver_reason)
            if not reason:
                raise ForgeError("waiving an action requires a reason", "incident_action")
            action["waiver_reason"] = reason
        elif next_status in ACTIVE_ACTIONS:
            action["completed_at"] = None
            action["waiver_reason"] = None
        else:
            action["completed_at"] = now()
        action["status"] = next_status
        changes.append("status")
    if waiver_reason is not None:
        reason = _text(waiver_reason)
        if action.get("status") == "waived" and not reason:
            raise ForgeError("waiving an action requires a reason", "incident_action")
        if action.get("status") == "waived":
            action["waiver_reason"] = reason
            changes.append("waiver")
    note_text = _text(note)
    if not changes and not note_text:
        raise ForgeError("action update requires a field change or note", "incident_action")
    action["updated_at"] = now()
    _touch(
        record,
        _default_actor(record, actor),
        "action_updated",
        note_text or f"action {action_id} updated: {', '.join(changes)}",
    )
    record["files"] = _write_files(project, record)
    return record


def list_incidents(
    project: dict[str, Any],
    stage: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    rows = [row for row in _store(project) if isinstance(row, dict)]
    if stage:
        rows = [row for row in rows if row.get("stage") == stage]
    if status:
        rows = [row for row in rows if row.get("status") == status]
    return {
        "ok": True,
        "count": len(rows),
        "incidents": [_row(row) for row in rows],
    }


def show(project: dict[str, Any], incident_id: str) -> dict[str, Any]:
    record = _find(project, incident_id)
    files = _write_files(project, record)
    return {"ok": True, "incident": record, "files": files}


def _blockers_for(record: dict[str, Any]) -> list[dict[str, Any]]:
    blockers: list[dict[str, Any]] = []
    incident_id = str(record.get("id"))
    status = record.get("status")
    if status in UNRESOLVED:
        blockers.append(
            {
                "incident": incident_id,
                "code": "unresolved",
                "status": status,
                "severity": record.get("severity"),
                "message": f"{incident_id} is {status}",
            }
        )
    if record.get("severity") in HIGH_SEVERITY and status in ("resolved", "closed"):
        postmortem_data = record.get("postmortem")
        if not isinstance(postmortem_data, dict) or postmortem_data.get("status") != "finalized":
            blockers.append(
                {
                    "incident": incident_id,
                    "code": "postmortem",
                    "severity": record.get("severity"),
                    "message": f"{incident_id} requires a finalized postmortem",
                }
            )
        active = _active_actions(record)
        if active:
            blockers.append(
                {
                    "incident": incident_id,
                    "code": "actions_open",
                    "severity": record.get("severity"),
                    "action_ids": [str(item.get("id")) for item in active],
                    "message": (
                        f"{incident_id} has open corrective actions: "
                        + ", ".join(str(item.get("id")) for item in active)
                    ),
                }
            )
    return blockers


def audit(
    project: dict[str, Any],
    stage: str | None = None,
    write: bool = False,
) -> dict[str, Any]:
    all_rows = [row for row in _store(project) if isinstance(row, dict)]
    rows = [row for row in all_rows if row.get("stage") == stage] if stage else all_rows
    blockers: list[dict[str, Any]] = []
    open_actions: list[dict[str, Any]] = []
    for record in rows:
        blockers.extend(_blockers_for(record))
        for action in record.get("actions") or []:
            if action.get("status") in ACTIVE_ACTIONS:
                open_actions.append(
                    {
                        "incident": record.get("id"),
                        "severity": record.get("severity"),
                        "id": action.get("id"),
                        "title": action.get("title"),
                        "owner": action.get("owner"),
                        "due": action.get("due"),
                        "status": action.get("status"),
                        "overdue": _overdue(action),
                    }
                )
    counts = {
        "total": len(rows),
        "unresolved": sum(1 for row in rows if row.get("status") in UNRESOLVED),
        "open": sum(1 for row in rows if row.get("status") == "open"),
        "investigating": sum(1 for row in rows if row.get("status") == "investigating"),
        "mitigated": sum(1 for row in rows if row.get("status") == "mitigated"),
        "resolved": sum(1 for row in rows if row.get("status") == "resolved"),
        "closed": sum(1 for row in rows if row.get("status") == "closed"),
        "high_severity": sum(1 for row in rows if row.get("severity") in HIGH_SEVERITY),
        "actions_open": len(open_actions),
        "postmortems_finalized": sum(
            1
            for row in rows
            if isinstance(row.get("postmortem"), dict)
            and row["postmortem"].get("status") == "finalized"
        ),
    }
    report: dict[str, Any] = {
        "schema_version": 1,
        "checked_at": now(),
        "ok": not blockers,
        "stage": stage,
        "counts": counts,
        "blockers": blockers,
        "open_actions": open_actions,
        "incidents": [_row(row) for row in rows],
    }
    if write:
        base = Path(project["root"]) / ROOT
        write_json(base / "report.json", report)
        write_json(
            base / "index.json",
            {
                "generated_at": now(),
                "incidents": [_row(row) for row in all_rows],
            },
        )
    return report


def require(project: dict[str, Any], stage: str = "operate") -> dict[str, Any]:
    report = audit(project, stage)
    if not report["ok"]:
        raise ForgeError(
            "incident workflow blocked: "
            + "; ".join(str(item.get("message")) for item in report["blockers"]),
            "incident_gate",
        )
    return report


def summary(project: dict[str, Any]) -> dict[str, Any]:
    report = audit(project)
    active = [
        _row(row)
        for row in _store(project)
        if isinstance(row, dict) and (row.get("status") in UNRESOLVED or _blockers_for(row))
    ]
    return {
        "ok": report["ok"],
        "counts": report["counts"],
        "blockers": report["blockers"],
        "active": active,
    }


def record_evidence(
    project: dict[str, Any], incident: dict[str, Any], action: str
) -> dict[str, Any]:
    from .delivery import record_evidence as delivery_record

    files = _write_files(project, incident)
    artifacts = []
    for key in ("incident_json", "incident_markdown", "postmortem_markdown"):
        path = files.get(key)
        if path and Path(path).exists():
            artifacts.append(
                {
                    "path": str(Path(path).relative_to(Path(project["root"]))).replace("\\", "/"),
                    "sha256": file_digest(Path(path)),
                }
            )
    payload = {
        "command": f"forge incident {action} {incident['id']}",
        "cwd": project["root"],
        "exit_code": 0,
        "stdout": json.dumps(
            {
                "incident": incident["id"],
                "action": action,
                "status": incident.get("status"),
                "postmortem": (incident.get("postmortem") or {}).get("status"),
            }
        ),
        "stderr": "",
        "artifact_hashes": artifacts,
        "kind": "postmortem" if action == "postmortem" else "incident",
    }
    return delivery_record(project, str(incident.get("stage") or "operate"), payload)
