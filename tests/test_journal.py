from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import agent, autonomy, journal, signing, telemetry
from forge.core import ForgeError, read_json


def _journal_project(root: Path) -> dict[str, Any]:
    (root / ".forge").mkdir(parents=True, exist_ok=True)
    return {"id": "prj_journal", "root": str(root), "slug": "journal", "schema_version": 4}


def _full_project(root: Path) -> dict[str, Any]:
    data = read_json(root / ".forge" / "project.json", None)
    data["root"] = str(root)
    return data


def _tool_event(call_id: str, status: str, *, output: str = "", error: str = "") -> str:
    state: dict[str, Any] = {
        "status": status,
        "input": {"command": "python -m pytest -q"},
        "title": "Run checks",
        "time": {"start": 1000, "end": 1500},
    }
    if output:
        state["output"] = output
    if error:
        state["error"] = error
    return json.dumps(
        {
            "type": "tool_use",
            "timestamp": 1500,
            "part": {
                "id": "part_1",
                "callID": call_id,
                "tool": "bash",
                "state": state,
            },
        }
    )


def _step_finish_event() -> str:
    return json.dumps(
        {
            "type": "step_finish",
            "timestamp": 2000,
            "part": {
                "id": "step_1",
                "reason": "stop",
                "model": {"providerID": "wrap", "modelID": "deepseek"},
                "generationID": "gen_1",
                "time": {"start": 1000, "end": 2000},
                "cost": 0.012,
                "tokens": {
                    "input": 20,
                    "output": 30,
                    "reasoning": 5,
                    "cache": {"read": 7, "write": 3},
                    "total": 65,
                },
            },
        }
    )


def _research_payload() -> dict[str, Any]:
    return {
        "status": "complete",
        "synthesis": "Resumed research recorded.",
        "sources": [
            {
                "url": "https://example.com/research",
                "title": "Research source",
                "excerpt": "Evidence.",
                "confidence": "high",
            }
        ],
        "claims": [
            {
                "claim": "The intake scope must be explicit.",
                "sources": ["https://example.com/research"],
                "confidence": "high",
            }
        ],
    }


def _run_stream(events: list[str], on_line: Any, *, code: int = 0) -> dict[str, Any]:
    for line in events:
        on_line(line)
    return {
        "code": code,
        "stdout": "\n".join(events),
        "stderr": "",
        "timed_out": False,
    }


def test_journal_idempotency_conflicts_leases_reconcile_and_corruption(
    tmp_path: Path,
) -> None:
    project = _journal_project(tmp_path)
    action_calls: list[int] = []

    def action() -> dict[str, Any]:
        action_calls.append(1)
        return {"ok": True, "version": "1.0.0"}

    first = journal.run_activity(
        project,
        run_id="run_1",
        activity_key="publish",
        kind="side_effect",
        name="publish",
        action=action,
        args={"version": "1.0.0"},
        idempotent=False,
        owner="worker-1",
        summary="publish release",
    )
    assert first["replayed"] is False
    assert first["value"] == {"ok": True, "version": "1.0.0"}
    assert action_calls == [1]
    assert first["activity"]["status"] == "completed"
    assert first["activity"]["result_hash"]

    second = journal.run_activity(
        project,
        run_id="run_1",
        activity_key="publish",
        kind="side_effect",
        name="publish",
        action=action,
        args={"version": "1.0.0"},
        idempotent=False,
    )
    assert second["replayed"] is True
    assert second["value"] == {"ok": True, "version": "1.0.0"}
    assert action_calls == [1]
    with pytest.raises(ForgeError) as conflict:
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="publish",
            kind="side_effect",
            name="publish",
            action=action,
            args={"version": "2.0.0"},
        )
    assert conflict.value.code == "journal_conflict"

    journal.start_activity(
        project,
        run_id="run_1",
        activity_key="busy",
        kind="side_effect",
        name="busy",
        args={"x": 1},
        owner="other-worker",
        lease_seconds=300,
    )
    with pytest.raises(ForgeError) as busy:
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="busy",
            kind="side_effect",
            name="busy",
            action=lambda: {"ok": True},
            args={"x": 1},
            idempotent=True,
        )
    assert busy.value.code == "journal_busy"
    with pytest.raises(ForgeError) as wrong_owner:
        journal.heartbeat_activity(project, run_id="run_1", activity_key="busy", owner="bad")
    assert wrong_owner.value.code == "journal_busy"
    heartbeat = journal.heartbeat_activity(
        project, run_id="run_1", activity_key="busy", owner="other-worker"
    )
    assert heartbeat is not None
    assert heartbeat["status"] == "running"

    journal.start_activity(
        project,
        run_id="run_1",
        activity_key="stale",
        kind="side_effect",
        name="stale",
        args={"x": 2},
        owner="dead-worker",
        lease_seconds=1,
    )
    later = datetime.now(UTC) + timedelta(seconds=30)
    recovered = journal.recover_stale(project, run_id="run_1", now_value=later)
    assert recovered["count"] == 1
    stale = journal.get_activity(project, run_id="run_1", activity_key="stale")
    assert stale is not None
    assert stale["status"] == "uncertain"
    calls: list[str] = []
    with pytest.raises(ForgeError) as reconcile_required:
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="stale",
            kind="side_effect",
            name="stale",
            action=lambda: calls.append("retry") or {"ok": True},
            args={"x": 2},
            idempotent=False,
        )
    assert reconcile_required.value.code == "journal_reconcile"
    assert calls == []

    reconciled = journal.run_activity(
        project,
        run_id="run_1",
        activity_key="stale",
        kind="side_effect",
        name="stale",
        action=lambda: calls.append("retry") or {"ok": True},
        args={"x": 2},
        idempotent=False,
        reconcile=lambda _row: {
            "status": "completed",
            "result": {"ok": True, "reconciled": True},
            "summary": "found in provider",
        },
    )
    assert reconciled["replayed"] is True
    assert reconciled["value"] == {"ok": True, "reconciled": True}
    assert calls == []

    journal.start_activity(
        project,
        run_id="run_1",
        activity_key="blocked",
        kind="side_effect",
        name="blocked",
        args={"x": 3},
        lease_seconds=1,
    )
    later = datetime.now(UTC) + timedelta(seconds=30)
    journal.recover_stale(project, run_id="run_1", now_value=later)
    with pytest.raises(ForgeError) as blocked:
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="blocked",
            kind="side_effect",
            name="blocked",
            action=lambda: {"ok": True},
            args={"x": 3},
            reconcile=lambda _row: {"status": "blocked", "reason": "verify manually"},
        )
    assert blocked.value.code == "journal_reconcile"
    assert "verify manually" in str(blocked.value)

    journal.start_activity(
        project,
        run_id="run_1",
        activity_key="retryable",
        kind="side_effect",
        name="retryable",
        args={"x": 4},
        lease_seconds=1,
    )
    later = datetime.now(UTC) + timedelta(seconds=30)
    journal.recover_stale(project, run_id="run_1", now_value=later)
    retried = journal.run_activity(
        project,
        run_id="run_1",
        activity_key="retryable",
        kind="side_effect",
        name="retryable",
        action=lambda: calls.append("reconcile-retry") or {"ok": True},
        args={"x": 4},
        reconcile=lambda _row: {"status": "retry"},
    )
    assert retried["replayed"] is False
    assert calls == ["reconcile-retry"]

    failing_calls: list[int] = []

    def failing() -> dict[str, Any]:
        failing_calls.append(1)
        raise RuntimeError("side effect failed")

    with pytest.raises(RuntimeError):
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="failing",
            kind="side_effect",
            name="failing",
            action=failing,
            args={"x": 5},
            idempotent=False,
        )
    failed_row = journal.get_activity(project, run_id="run_1", activity_key="failing")
    assert failed_row is not None
    assert failed_row["status"] == "uncertain"
    with pytest.raises(ForgeError) as failing_reconcile:
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="failing",
            kind="side_effect",
            name="failing",
            action=failing,
            args={"x": 5},
            idempotent=False,
        )
    assert failing_reconcile.value.code == "journal_reconcile"
    assert failing_calls == [1]

    idempotent_calls: list[int] = []

    def idempotent_action() -> dict[str, Any]:
        idempotent_calls.append(1)
        if len(idempotent_calls) == 1:
            raise RuntimeError("transient")
        return {"ok": True, "attempt": len(idempotent_calls)}

    with pytest.raises(RuntimeError):
        journal.run_activity(
            project,
            run_id="run_1",
            activity_key="idempotent",
            kind="step",
            name="idempotent",
            action=idempotent_action,
            args={"x": 6},
            idempotent=True,
        )
    assert (
        journal.get_activity(project, run_id="run_1", activity_key="idempotent")["status"]
        == "failed"
    )
    retried_idempotent = journal.run_activity(
        project,
        run_id="run_1",
        activity_key="idempotent",
        kind="step",
        name="idempotent",
        action=idempotent_action,
        args={"x": 6},
        idempotent=True,
    )
    assert retried_idempotent["value"] == {"ok": True, "attempt": 2}
    assert idempotent_calls == [1, 1]

    status_data = journal.status(project)
    assert status_data["activities"] >= 6
    assert status_data["completed"] >= 3
    assert status_data["uncertain"] >= 1
    verify_data = journal.verify_journal(project)
    assert verify_data["ok"] is True
    assert verify_data["integrity"] == "ok"
    event_names = [row["event"] for row in journal.events(project, run_id="run_1")]
    assert "reopened" not in event_names
    assert "completed" in event_names
    assert "uncertain" in event_names
    assert "retried" in event_names

    corrupt_root = tmp_path / "corrupt"
    corrupt_project = _journal_project(corrupt_root)
    journal.db_path(corrupt_project).write_bytes(b"not a sqlite database")
    corrupt_verify = journal.verify_journal(corrupt_project)
    assert corrupt_verify["ok"] is False
    assert corrupt_verify["errors"]
    with pytest.raises(ForgeError) as corrupt_error:
        journal.status(corrupt_project)
    assert corrupt_error.value.code == "journal_corrupt"


def test_journal_cli_status_inspect_verify_and_recover(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = {"root": str(root), "id": "prj_cli_journal"}
    journal.run_activity(
        data,
        run_id="run_cli",
        activity_key="step:one",
        kind="step",
        name="step.research",
        action=lambda: {"ok": True},
        args={"n": 1},
        idempotent=True,
    )
    journal.start_activity(
        data,
        run_id="run_cli",
        activity_key="step:two",
        kind="step",
        name="step.artifacts",
        args={"n": 2},
    )
    status = forge.run("journal", "--path", str(root), "--action", "status")
    assert status["ok"] is True
    assert status["activities"] == 2
    assert status["completed"] == 1
    assert status["running"] == 1
    inspected = forge.run("journal", "--path", str(root), "--action", "inspect", "--run", "run_cli")
    assert len(inspected["activities"]) == 2
    assert inspected["events"]
    verified = forge.run("journal", "--path", str(root), "--action", "verify")
    assert verified["ok"] is True
    recovered = forge.run(
        "journal",
        "--path",
        str(root),
        "--action",
        "recover",
        "--run",
        "run_cli",
        "--force",
    )
    assert recovered["count"] == 1
    assert recovered["recovered"][0]["status"] == "uncertain"
    rendered = forge.text("journal", "--path", str(root), "--action", "status")
    assert rendered.returncode == 0, rendered.stderr
    assert "Run journal:" in rendered.stdout


def test_agent_streams_tool_and_model_activities_to_journal(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    state = _full_project(root)
    monkeypatch.setenv("FORGE_EXECUTOR", "kilo")
    monkeypatch.setattr(agent, "kilo_command", lambda: "kilo")
    events = [
        _tool_event("call_1", "running"),
        _tool_event("call_1", "completed", output="3 passed"),
        _step_finish_event(),
    ]

    def fake_stream(
        command: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        timeout: int,
        on_line: Any,
    ) -> dict[str, Any]:
        return _run_stream(events, on_line)

    real_stream = agent._stream_command
    monkeypatch.setattr(agent, "_stream_command", fake_stream)
    result = agent.run_prompt(
        state,
        "stp_stream",
        "Implement feature",
        "Stream",
        kind="implementation",
        trace_step_id="stp_stream",
    )
    assert result["status"] == "complete"
    assert result["ok"] is True
    run = next(row for row in state["runs"] if row["id"] == result["run_id"])
    attempt = next(row for row in state["attempts"] if row["id"] == result["attempt_id"])
    activities = journal.list_activities(state, run_id=run["id"])
    by_kind = {row["kind"]: row for row in activities}
    assert by_kind["attempt"]["status"] == "completed"
    assert by_kind["tool"]["name"] == "tool.bash"
    assert by_kind["tool"]["status"] == "completed"
    assert by_kind["tool"]["summary"] == "Run checks"
    assert by_kind["tool"]["result"]["status"] == "completed"
    assert by_kind["tool"]["result"]["output_chars"] == len("3 passed")
    assert by_kind["model"]["name"] == "model.step"
    assert by_kind["model"]["status"] == "completed"
    assert by_kind["model"]["result"]["tokens"]["input"] == 20
    assert by_kind["model"]["result"]["model"] == "deepseek"
    assert "python -m pytest" not in json.dumps(activities)
    assert attempt["status"] == "complete"
    spans = telemetry.parse_kilo_events(
        "\n".join(events),
        run_id=run["id"],
        attempt_id=attempt["id"],
        trace=run["trace_id"],
        parent=attempt["span_id"],
    )
    assert spans["tool_calls"] == 1
    span_rows = [
        json.loads(line)
        for line in (root / ".forge" / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    span_ids = [row["span_id"] for row in span_rows]
    assert len(span_ids) == len(set(span_ids))
    assert {row["kind"] for row in span_rows} >= {"attempt", "tool", "model"}
    assert sum(1 for row in span_rows if row["kind"] == "tool") == 1
    assert sum(1 for row in span_rows if row["kind"] == "model") == 1

    stream_lines: list[str] = []
    streamed = real_stream(
        [
            sys.executable,
            "-c",
            "import json; print(json.dumps({'type': 'text', 'part': {'text': 'streamed'}}), flush=True)",
        ],
        cwd=root,
        env=dict(os.environ),
        timeout=20,
        on_line=stream_lines.append,
    )
    assert streamed["code"] == 0
    assert streamed["timed_out"] is False
    assert len(stream_lines) == 1
    assert json.loads(stream_lines[0])["type"] == "text"


def _setup_crash_resume(
    forge: Forge,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    complete_tool: bool,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    monkeypatch.setenv("FORGE_EXECUTOR", "kilo")
    monkeypatch.setattr(agent, "kilo_command", lambda: "kilo")
    if not (root / ".git").exists():
        subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True, text=True)
        subprocess.run(
            ["git", "config", "user.email", "journal@example.test"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Journal Tester"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True, text=True)
        subprocess.run(
            ["git", "commit", "-m", "baseline"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
    presented = forge.run("run", "--path", str(root), "--action", "next")
    step = presented["step"]
    assert step["kind"] == "research"
    state = _full_project(root)
    tracker: dict[str, Any] = {
        "calls": 0,
        "side_effects": 0,
        "resume_prompt": "",
        "prompts": [],
    }

    def fake_stream(
        command: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        timeout: int,
        on_line: Any,
    ) -> dict[str, Any]:
        tracker["calls"] += 1
        prompt_files = sorted(
            (root / ".forge" / "autonomy").glob("*/prompt.md"),
            key=lambda path: path.stat().st_mtime,
        )
        if prompt_files:
            tracker["prompts"].append(prompt_files[-1].read_text(encoding="utf-8"))
        if tracker["calls"] == 1:
            events = [_tool_event("call_1", "running")]
            if complete_tool:
                events.append(_tool_event("call_1", "completed", output="prepared"))
                tracker["side_effects"] += 1
            _run_stream(events, on_line)
            raise SystemExit(137)
        tracker["resume_prompt"] = prompt_files[-1].read_text(encoding="utf-8")
        payload = _research_payload()
        output = root / ".forge" / "autonomy" / step["id"] / "research.json"
        output.write_text(json.dumps(payload), encoding="utf-8")
        return _run_stream([_step_finish_event()], on_line)

    monkeypatch.setattr(agent, "_stream_command", fake_stream)
    with pytest.raises(SystemExit):
        autonomy.approve(state, step["id"], reviewer="reviewer", execute=True)
    crashed = _full_project(root)
    crashed_step = next(row for row in crashed["autonomy"]["steps"] if row["id"] == step["id"])
    assert crashed_step["status"] == "running"
    assert crashed["runs"][0]["status"] == "running"
    assert crashed["attempts"][0]["status"] == "running"
    return crashed, step["id"], tracker


def test_crash_resume_replays_journal_without_duplicate_side_effects(
    forge: Forge, project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    crashed, step_id, tracker = _setup_crash_resume(forge, root, monkeypatch, complete_tool=True)
    run_id = crashed["runs"][0]["id"]
    before = journal.list_activities(crashed, run_id=run_id)
    tool_before = next(row for row in before if row["kind"] == "tool")
    assert tool_before["status"] == "completed"
    assert next(row for row in before if row["kind"] == "step")["status"] == "running"
    assert next(row for row in before if row["kind"] == "attempt")["status"] == "running"
    approval_count = len(crashed["approvals"])
    approval_id = crashed["approvals"][0]["id"]
    crashed_approval = copy.deepcopy(crashed["approvals"][0])

    resumed = autonomy.resume_interrupted(crashed, step_id)
    assert resumed["ok"] is True
    assert resumed["resumed"] is True
    assert resumed["step"]["status"] == "complete"
    assert resumed["recovery"]["approval_id"] == approval_id
    assert len(crashed["approvals"]) == approval_count
    assert crashed["approvals"][0]["id"] == approval_id
    assert crashed["approvals"][0]["consumed_at"] == crashed_approval["consumed_at"]
    assert tracker["calls"] == 2
    assert tracker["side_effects"] == 1
    assert "Durable resume context" in tracker["resume_prompt"]
    assert "Completed activities" in tracker["resume_prompt"]
    assert "Do not duplicate completed side effects" in tracker["resume_prompt"]
    assert "Run checks" in tracker["resume_prompt"]
    assert len(crashed["attempts"]) == 2
    first, second = crashed["attempts"]
    assert first["status"] == "failed"
    assert first["outcome"] == "interrupted"
    assert second["status"] == "complete"
    assert crashed["runs"][0]["status"] == "complete"
    assert crashed["runs"][0]["attempts"] == 2
    assert crashed["stages"]["intake"]["research"]["synthesis"] == "Resumed research recorded."
    completed = journal.list_activities(crashed, run_id=run_id)
    tools = [row for row in completed if row["kind"] == "tool"]
    assert len(tools) == 1
    assert tools[0]["status"] == "completed"
    assert next(row for row in completed if row["kind"] == "step")["status"] == "completed"
    assert (
        len([row for row in completed if row["kind"] == "attempt" and row["status"] == "completed"])
        == 1
    )
    events = [
        json.loads(line)
        for line in (root / ".forge" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    event_types = [row["type"] for row in events]
    assert "autonomy.step.resumed" in event_types
    assert "autonomy.run.resumed" in event_types
    assert "autonomy.step.completed" in event_types


def test_resume_after_dispatch_completion_replays_step_result_without_rerun(
    forge: Forge, project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    monkeypatch.setenv("FORGE_EXECUTOR", "kilo")
    monkeypatch.setattr(agent, "kilo_command", lambda: "kilo")
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "config", "user.email", "replay@example.test"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Replay Tester"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "commit", "-m", "baseline"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    presented = forge.run("run", "--path", str(root), "--action", "next")
    step = presented["step"]
    state = _full_project(root)
    tracker = {"calls": 0, "side_effects": 0}

    def fake_stream(
        command: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        timeout: int,
        on_line: Any,
    ) -> dict[str, Any]:
        tracker["calls"] += 1
        tracker["side_effects"] += 1
        events = [
            _tool_event("call_1", "completed", output="prepared"),
            _step_finish_event(),
        ]
        output = root / ".forge" / "autonomy" / step["id"] / "research.json"
        output.write_text(json.dumps(_research_payload()), encoding="utf-8")
        return _run_stream(events, on_line)

    real_finish_run = telemetry.finish_run
    finish_calls = {"count": 0}

    def crash_once_finish_run(
        project_data: dict[str, Any],
        run: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        finish_calls["count"] += 1
        if finish_calls["count"] == 1:
            raise SystemExit(137)
        return real_finish_run(project_data, run, **kwargs)

    monkeypatch.setattr(agent, "_stream_command", fake_stream)
    monkeypatch.setattr(telemetry, "finish_run", crash_once_finish_run)
    with pytest.raises(SystemExit):
        autonomy.approve(state, step["id"], reviewer="reviewer", execute=True)
    crashed = _full_project(root)
    crashed_step = next(row for row in crashed["autonomy"]["steps"] if row["id"] == step["id"])
    assert crashed_step["status"] == "running"
    assert crashed["runs"][0]["status"] == "running"
    assert crashed["attempts"][0]["status"] == "complete"
    run_id = crashed["runs"][0]["id"]
    step_activity = journal.get_activity(crashed, run_id=run_id, activity_key=f"step:{step['id']}")
    assert step_activity is not None
    assert step_activity["status"] == "completed"
    assert step_activity["result"]["ok"] is True

    resumed = autonomy.resume_interrupted(crashed, step["id"])
    assert resumed["ok"] is True
    assert resumed["resumed"] is True
    assert resumed["step"]["status"] == "complete"
    assert tracker == {"calls": 1, "side_effects": 1}
    assert len(crashed["attempts"]) == 1
    assert crashed["runs"][0]["status"] == "complete"
    assert crashed["stages"]["intake"]["research"]["synthesis"] == "Resumed research recorded."
    assert finish_calls["count"] == 2


def test_process_kill_while_resuming_keeps_completed_side_effects(
    forge: Forge, project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    monkeypatch.setenv("FORGE_EXECUTOR", "kilo")
    monkeypatch.setattr(agent, "kilo_command", lambda: "kilo")
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "config", "user.email", "resume@example.test"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Resume Tester"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "commit", "-m", "baseline"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    presented = forge.run("run", "--path", str(root), "--action", "next")
    step = presented["step"]
    state = _full_project(root)
    tracker = {"calls": 0, "side_effects": []}

    def fake_stream(
        command: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        timeout: int,
        on_line: Any,
    ) -> dict[str, Any]:
        tracker["calls"] += 1
        call = tracker["calls"]
        if call == 1:
            _run_stream(
                [
                    _tool_event("call_1", "running"),
                    _tool_event("call_1", "completed", output="effect one"),
                ],
                on_line,
            )
            tracker["side_effects"].append("call_1")
            raise SystemExit(137)
        if call == 2:
            _run_stream(
                [
                    _tool_event("call_2", "running"),
                    _tool_event("call_2", "completed", output="effect two"),
                ],
                on_line,
            )
            tracker["side_effects"].append("call_2")
            raise SystemExit(137)
        output = root / ".forge" / "autonomy" / step["id"] / "research.json"
        output.write_text(json.dumps(_research_payload()), encoding="utf-8")
        return _run_stream([_step_finish_event()], on_line)

    monkeypatch.setattr(agent, "_stream_command", fake_stream)
    with pytest.raises(SystemExit):
        autonomy.approve(state, step["id"], reviewer="reviewer", execute=True)
    first = _full_project(root)
    with pytest.raises(SystemExit):
        autonomy.resume_interrupted(first, step["id"])
    second = _full_project(root)
    assert second["attempts"][0]["status"] == "failed"
    assert second["attempts"][1]["status"] == "running"
    assert second["autonomy"]["steps"][0]["status"] == "running"
    resumed = autonomy.resume_interrupted(second, step["id"])
    assert resumed["ok"] is True
    assert resumed["step"]["status"] == "complete"
    assert tracker["calls"] == 3
    assert tracker["side_effects"] == ["call_1", "call_2"]
    assert [row["status"] for row in second["attempts"]] == [
        "failed",
        "failed",
        "complete",
    ]
    activities = journal.list_activities(second, run_id=second["runs"][0]["id"])
    tools = [row for row in activities if row["kind"] == "tool" and row["status"] == "completed"]
    assert len(tools) == 2
    assert {row["summary"] for row in tools} == {"Run checks"}
    assert len({row["activity_key"] for row in tools}) == 2


def test_resume_prompt_lists_uncertain_running_tool_and_preserves_uncertain_status(
    forge: Forge, project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    crashed, step_id, tracker = _setup_crash_resume(forge, root, monkeypatch, complete_tool=False)
    run_id = crashed["runs"][0]["id"]
    resumed = autonomy.resume_interrupted(crashed, step_id)
    assert resumed["ok"] is True
    assert tracker["calls"] == 2
    assert tracker["side_effects"] == 0
    assert "Uncertain interrupted activities" in tracker["resume_prompt"]
    assert "tool.bash" in tracker["resume_prompt"]
    activities = journal.list_activities(crashed, run_id=run_id)
    tool = next(row for row in activities if row["kind"] == "tool")
    assert tool["status"] == "uncertain"
    assert "process interrupted" in (tool.get("error") or "") or "lease" in (
        tool.get("error") or ""
    )
    assert resumed["step"]["status"] == "complete"


def test_resume_blocks_expired_approval_and_changed_scope(
    forge: Forge, project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    crashed, step_id, tracker = _setup_crash_resume(forge, root, monkeypatch, complete_tool=True)
    expired = copy.deepcopy(crashed)
    approval = expired["approvals"][0]
    approval["expires_at"] = "2000-01-01T00:00:00+00:00"
    signing.sign_record(approval)
    with pytest.raises(ForgeError) as expired_error:
        autonomy.resume_interrupted(expired, step_id)
    assert expired_error.value.code == "approval_expired"
    assert "expired" in str(expired_error.value).lower()
    assert tracker["calls"] == 1
    assert len(expired["attempts"]) == 1

    drifted = copy.deepcopy(crashed)
    (root / "new-file.txt").write_text("changed after approval\n", encoding="utf-8")
    with pytest.raises(ForgeError) as drift_error:
        autonomy.resume_interrupted(drifted, step_id)
    assert drift_error.value.code == "approval_resume"
    assert "changed since approval" in str(drift_error.value)
    assert tracker["calls"] == 1
    assert len(drifted["attempts"]) == 1

    no_interrupt = _full_project(root)
    no_interrupt["autonomy"]["steps"][0]["status"] = "awaiting_approval"
    with pytest.raises(ForgeError) as no_target:
        autonomy.resume_interrupted(no_interrupt, None)
    assert no_target.value.code == "journal_resume"


def test_step_dispatch_activity_replays_stored_result_without_reexecution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = {
        "id": "prj_dispatch",
        "root": str(tmp_path),
        "slug": "dispatch",
        "schema_version": 4,
    }
    calls: list[str] = []

    def fake_research(
        project_data: dict[str, Any], step: dict[str, Any], stage: Any, *, resume: bool = False
    ) -> dict[str, Any]:
        calls.append(f"{step['id']}:{resume}")
        return {"ok": True, "value": 42, "resume": resume}

    monkeypatch.setattr(autonomy, "_execute_research", fake_research)
    step = {
        "id": "stp_dispatch",
        "stage": "intake",
        "kind": "research",
        "run_id": "run_dispatch",
    }
    first = autonomy._dispatch(project, step)
    second = autonomy._dispatch(project, step)
    assert first == {"ok": True, "value": 42, "resume": False}
    assert second == first
    assert calls == ["stp_dispatch:False"]
    row = journal.get_activity(project, run_id="run_dispatch", activity_key="step:stp_dispatch")
    assert row is not None
    assert row["status"] == "completed"
    assert row["result"] == first
