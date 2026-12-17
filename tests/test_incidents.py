from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import autonomy, incidents
from forge import evidence as evidence_store


def write_evidence(root: Path, name: str = "evidence.json") -> Path:
    path = root / name
    path.write_text(
        json.dumps(
            {
                "command": "pytest",
                "exit_code": 0,
                "stdout": "ok",
                "kind": "validation",
                "artifact_hashes": [],
            }
        ),
        encoding="utf-8",
    )
    return path


def prepare_operate_gate(forge: Forge, root: Path) -> None:
    approved = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "operate",
        "--key",
        "operations-review",
        "--complete",
        "--register",
        "--approve",
        "--reviewer",
        "tester",
    )
    assert approved["ok"] is True
    evidence_file = write_evidence(root)
    forge.run(
        "evidence",
        "--path",
        str(root),
        "--stage",
        "operate",
        "--file",
        str(evidence_file),
    )


def test_incident_full_lifecycle_postmortem_actions_evidence_and_files(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    opened = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "open",
        "--stage",
        "operate",
        "--title",
        "Checkout outage",
        "--severity",
        "sev1",
        "--owner",
        "alice",
        "--impact",
        "Checkout unavailable for 20 minutes",
        "--summary",
        "Payment provider timeout caused checkout errors",
        "--environment",
        "production",
        "--service",
        "checkout",
        "--service",
        "payments",
    )
    incident_id = opened["incident"]["id"]
    incident = opened["incident"]
    assert incident["status"] == "open"
    assert incident["severity"] == "sev1"
    assert incident["services"] == ["checkout", "payments"]
    assert incident["timeline"][0]["type"] == "opened"
    assert opened["audit"]["ok"] is False
    assert opened["audit"]["blockers"][0]["code"] == "unresolved"
    assert opened["evidence"]["kind"] == "incident"
    directory = root / ".forge" / "incidents" / incident_id
    assert (directory / "incident.json").is_file()
    incident_md = (directory / "incident.md").read_text(encoding="utf-8")
    assert "# Incident" in incident_md
    assert "## Timeline" in incident_md
    assert "## Corrective actions" in incident_md

    listed = forge.run("incident", "--path", str(root), "--action", "list", "--stage", "operate")
    assert listed["count"] == 1
    assert listed["incidents"][0]["id"] == incident_id

    updated = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "update",
        "--incident",
        incident_id,
        "--note",
        "Error budget burn confirmed",
        "--owner",
        "bob",
        "--actor",
        "alice",
    )
    assert updated["incident"]["owner"] == "bob"
    assert updated["incident"]["timeline"][-1]["type"] == "updated"

    investigated = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "investigate",
        "--incident",
        incident_id,
    )
    assert investigated["incident"]["status"] == "investigating"
    mitigated = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "mitigate",
        "--incident",
        incident_id,
        "--note",
        "Provider failover enabled",
    )
    assert mitigated["incident"]["status"] == "mitigated"
    assert mitigated["incident"]["mitigated_at"]
    resolved = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "resolve",
        "--incident",
        incident_id,
        "--note",
        "Failover restored checkout",
    )
    assert resolved["incident"]["status"] == "resolved"
    assert resolved["incident"]["resolved_at"]
    assert {row["code"] for row in resolved["audit"]["blockers"]} == {"postmortem"}

    premature = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "postmortem",
        "--incident",
        incident_id,
        "--finalize",
        ok=False,
    )
    assert premature["code"] == "incident_postmortem"
    draft = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "postmortem",
        "--incident",
        incident_id,
        "--root-cause",
        "No timeout budget on provider calls",
        "--factor",
        "Retries amplified load",
        "--lesson",
        "Add provider timeout budgets",
        "--summary",
        "Checkout outage postmortem",
        "--author",
        "bob",
    )
    assert draft["incident"]["postmortem"]["status"] == "draft"
    finalized = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "postmortem",
        "--incident",
        incident_id,
        "--finalize",
    )
    assert finalized["incident"]["postmortem"]["status"] == "finalized"
    assert finalized["incident"]["postmortem"]["finalized_at"]
    assert finalized["evidence"]["kind"] == "postmortem"

    with_action = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-add",
        "--incident",
        incident_id,
        "--title",
        "Add provider timeout budget",
        "--owner",
        "bob",
        "--due",
        "2099-01-01",
    )
    action_id = with_action["incident"]["actions"][0]["id"]
    assert with_action["incident"]["actions"][0]["status"] == "open"
    assert {row["code"] for row in with_action["audit"]["blockers"]} == {"actions_open"}
    blocked_close = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "close",
        "--incident",
        incident_id,
        ok=False,
    )
    assert blocked_close["code"] == "incident_actions"

    done = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-update",
        "--incident",
        incident_id,
        "--item",
        action_id,
        "--status",
        "done",
        "--note",
        "Timeout budget deployed",
    )
    assert done["incident"]["actions"][0]["status"] == "done"
    assert done["incident"]["actions"][0]["completed_at"]
    assert done["audit"]["ok"] is True
    closed = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "close",
        "--incident",
        incident_id,
    )
    assert closed["incident"]["status"] == "closed"
    assert closed["incident"]["closed_at"]
    assert closed["audit"]["ok"] is True

    postmortem_md = (directory / "postmortem.md").read_text(encoding="utf-8")
    assert "## Root cause" in postmortem_md
    assert "## Contributing factors" in postmortem_md
    assert "## Lessons" in postmortem_md
    assert "## Incident timeline" in postmortem_md
    assert "## Action items" in postmortem_md
    assert "No timeout budget" in postmortem_md
    assert "Retries amplified load" in postmortem_md
    assert "Add provider timeout budget" in postmortem_md

    shown = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "show",
        "--incident",
        incident_id,
    )
    assert shown["incident"]["id"] == incident_id
    assert Path(shown["files"]["postmortem_markdown"]).is_file()

    status = forge.run("status", "--path", str(root))
    assert status["incidents"]["counts"]["total"] == 1
    assert status["incidents"]["counts"]["closed"] == 1
    verified = forge.run("verify", "--path", str(root))
    assert verified["ok"] is True
    assert verified["incidents"]["counts"]["total"] == 1
    project_data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    stage_evidence = project_data["stages"]["operate"]["evidence"]
    assert any(row["kind"] == "incident" for row in stage_evidence)
    assert any(row["kind"] == "postmortem" for row in stage_evidence)


def test_incident_gate_blocks_unresolved_postmortem_and_actions_and_loops_operate(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    prepare_operate_gate(forge, root)
    opened = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "open",
        "--stage",
        "operate",
        "--title",
        "Deploy regression",
        "--severity",
        "sev2",
        "--owner",
        "alice",
        "--environment",
        "production",
    )
    incident_id = opened["incident"]["id"]
    blocked_gate = forge.run(
        "gate", "--path", str(root), "--stage", "operate", "--action", "pass", ok=False
    )
    assert blocked_gate["code"] == "incident_gate"
    assert "incident workflow blocked" in blocked_gate["error"]

    forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "resolve",
        "--incident",
        incident_id,
    )
    missing_postmortem = forge.run(
        "gate", "--path", str(root), "--stage", "operate", "--action", "pass", ok=False
    )
    assert missing_postmortem["code"] == "incident_gate"
    assert "postmortem" in missing_postmortem["error"]
    forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "postmortem",
        "--incident",
        incident_id,
        "--root-cause",
        "Bad configuration rollout",
        "--factor",
        "Config lacked validation",
        "--finalize",
    )
    with_action = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-add",
        "--incident",
        incident_id,
        "--title",
        "Validate configuration before rollout",
        "--owner",
        "bob",
        "--due",
        "2099-01-01",
    )
    action_id = with_action["incident"]["actions"][0]["id"]
    blocked_actions = forge.run(
        "gate", "--path", str(root), "--stage", "operate", "--action", "pass", ok=False
    )
    assert blocked_actions["code"] == "incident_gate"
    assert "open corrective actions" in blocked_actions["error"]

    waived_missing_reason = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-update",
        "--incident",
        incident_id,
        "--item",
        action_id,
        "--status",
        "waived",
        ok=False,
    )
    assert waived_missing_reason["code"] == "incident_action"
    waived = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-update",
        "--incident",
        incident_id,
        "--item",
        action_id,
        "--status",
        "waived",
        "--waiver-reason",
        "Superseded by platform validation",
    )
    assert waived["audit"]["ok"] is True

    production = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "open",
        "--stage",
        "production",
        "--title",
        "Preview issue",
        "--severity",
        "sev3",
        "--owner",
        "carol",
        "--environment",
        "staging",
    )
    gate_passed = forge.run("gate", "--path", str(root), "--stage", "operate", "--action", "pass")
    assert gate_passed["approval_id"]
    project_data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    verification = evidence_store.verify_gate(project_data, "operate")
    assert verification["ok"] is True, verification["errors"]
    assert verification["incidents"]["ok"] is True

    reopened = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "reopen",
        "--incident",
        incident_id,
        "--note",
        "Monitoring saw recurrence",
    )
    assert reopened["incident"]["status"] == "investigating"
    assert reopened["incident"]["postmortem"]["status"] == "draft"
    assert reopened["incident"]["reopen_count"] == 1
    data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    loop_check = evidence_store.verify_gate(data, "operate")
    assert loop_check["ok"] is False
    assert any("incident workflow blocked" in error for error in loop_check["errors"])
    assert loop_check["incidents"]["ok"] is False

    data["current_stage"] = "operate"
    auto = autonomy.sync(data)
    incident_steps = [row for row in auto["steps"] if row["kind"] == "incidents"]
    assert incident_steps
    assert incident_steps[0]["stage"] == "operate"
    audit = forge.run(
        "incident", "--path", str(root), "--action", "audit", "--stage", "operate", ok=False
    )
    assert audit["_returncode"] == 2
    assert audit["ok"] is False
    assert production["incident"]["status"] == "open"


def test_incident_audit_low_severity_waiver_overdue_and_validation(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    low = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "open",
        "--stage",
        "operate",
        "--title",
        "Minor UI glitch",
        "--severity",
        "sev3",
        "--owner",
        "alice",
    )
    low_id = low["incident"]["id"]
    resolved_low = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "resolve",
        "--incident",
        low_id,
    )
    assert resolved_low["audit"]["ok"] is True
    forged = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "open",
        "--stage",
        "operate",
        "--title",
        "Minor glitch two",
        "--severity",
        "sev4",
        "--owner",
        "alice",
    )
    bad_due = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-add",
        "--incident",
        forged["incident"]["id"],
        "--title",
        "Fix it",
        "--owner",
        "alice",
        "--due",
        "not-a-date",
        ok=False,
    )
    assert bad_due["code"] == "incident_due"
    overdue = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-add",
        "--incident",
        forged["incident"]["id"],
        "--title",
        "Fix it soon",
        "--owner",
        "alice",
        "--due",
        "2000-01-01",
    )
    report = incidents.audit(
        json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8")),
        "operate",
    )
    assert report["counts"]["actions_open"] == 1
    assert report["open_actions"][0]["overdue"] is True
    assert overdue["audit"]["ok"] is False
    missing_owner = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "open",
        "--stage",
        "operate",
        "--title",
        "No owner",
        "--severity",
        "sev2",
        ok=False,
    )
    assert missing_owner["code"] == "incident_owner"
    bad_update = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "update",
        "--incident",
        forged["incident"]["id"],
        ok=False,
    )
    assert bad_update["code"] == "incident_update"
    bad_action = forge.run(
        "incident",
        "--path",
        str(root),
        "--action",
        "action-update",
        "--incident",
        forged["incident"]["id"],
        "--item",
        "missing",
        "--status",
        "done",
        ok=False,
    )
    assert bad_action["code"] == "incident_action"


def test_incident_links_matching_deployment_and_release_metadata(tmp_path: Path) -> None:
    root = tmp_path / "incident_links"
    root.mkdir()
    project = {
        "id": "prj_links",
        "root": str(root),
        "current_stage": "operate",
        "release": {"version": "1.2.0", "commit": "release-sha"},
        "deployments": [
            {
                "id": "dep_staging",
                "environment": "staging",
                "version": "1.1.0",
                "commit": "staging-sha",
                "artifact": {"id": "app", "digest": "staging-digest"},
            },
            {
                "id": "dep_prod",
                "environment": "production",
                "version": "1.2.0",
                "commit": "prod-sha",
                "artifact": {"id": "app", "digest": "prod-digest"},
            },
        ],
    }
    record = incidents.open_incident(
        project,
        "Checkout outage",
        "sev1",
        "alice",
        environment="production",
        stage="operate",
    )
    assert record["links"] == {
        "deployment_id": "dep_prod",
        "environment": "production",
        "version": "1.2.0",
        "commit": "prod-sha",
        "artifact_id": "app",
        "artifact_digest": "prod-digest",
    }
    no_deploy = incidents.open_incident(
        project,
        "Staging-like issue",
        "sev3",
        "alice",
        environment="development",
        stage="operate",
    )
    assert no_deploy["links"]["deployment_id"] is None
    assert no_deploy["links"]["environment"] == "development"
    assert no_deploy["links"]["version"] == "1.2.0"
    explicit = incidents.open_incident(
        project,
        "Staging issue",
        "sev3",
        "alice",
        environment="production",
        stage="operate",
        deployment_id="dep_staging",
    )
    assert explicit["links"]["deployment_id"] == "dep_staging"
    assert explicit["links"]["artifact_digest"] == "staging-digest"
