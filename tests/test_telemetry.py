from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import telemetry


def _present(forge: Forge, root: Path) -> dict:
    return forge.run("run", "--path", str(root), "--action", "next")


def _approve(forge: Forge, root: Path, step: str) -> dict:
    return forge.run("run", "--path", str(root), "--action", "approve", "--step", step)


def _state(root: Path) -> dict:
    return json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))


def test_parse_kilo_events_captures_model_tokens_cost_and_tools() -> None:
    stdout = "\n".join(
        [
            json.dumps({"type": "text", "timestamp": 1000, "part": {"text": "hello"}}),
            json.dumps(
                {
                    "type": "tool_use",
                    "timestamp": 1100,
                    "part": {
                        "id": "part_1",
                        "callID": "call_1",
                        "tool": "bash",
                        "state": {
                            "status": "running",
                            "input": {"command": "pytest"},
                            "time": {"start": 1100},
                        },
                    },
                }
            ),
            json.dumps(
                {
                    "type": "tool_use",
                    "timestamp": 1400,
                    "part": {
                        "id": "part_1",
                        "callID": "call_1",
                        "tool": "bash",
                        "state": {
                            "status": "completed",
                            "input": {"command": "pytest"},
                            "output": "3 passed",
                            "title": "Run tests",
                            "time": {"start": 1100, "end": 1400},
                        },
                    },
                }
            ),
            json.dumps(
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
            ),
            json.dumps({"type": "error", "timestamp": 2100, "error": {"message": "boom"}}),
        ]
    )
    parsed = telemetry.parse_kilo_events(
        stdout, run_id="run_1", attempt_id="att_1", trace="trace_1", parent="span_parent"
    )
    assert parsed["tokens"] == {
        "input": 20,
        "output": 30,
        "reasoning": 5,
        "cache_read": 7,
        "cache_write": 3,
        "total": 65,
    }
    assert parsed["cost"]["amount"] == 0.012
    assert parsed["cost"]["captured"] is True
    assert parsed["model"] == "deepseek"
    assert parsed["provider"] == "wrap"
    assert parsed["finish_reason"] == "stop"
    assert parsed["tool_calls"] == 1
    assert parsed["errors"] == ["boom"]
    assert len(parsed["spans"]) == 2
    model_span = next(span for span in parsed["spans"] if span["kind"] == "model")
    assert model_span["duration_ms"] == 1000
    assert model_span["attributes"]["tokens"]["input"] == 20
    tool_span = next(span for span in parsed["spans"] if span["kind"] == "tool")
    assert tool_span["status"] == "completed"
    assert tool_span["duration_ms"] == 300
    assert tool_span["attributes"]["tool"] == "bash"
    assert tool_span["attributes"]["output_excerpt"] == "3 passed"
    assert tool_span["attributes"]["arguments_hash"]


def test_manual_approval_records_run_attempt_and_trace(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    step = _present(forge, root)["step"]
    first = _approve(forge, root, step["id"])
    assert first["execution"] == "manual"
    assert first["run"]["status"] == "awaiting_execution"
    assert first["run"]["attempts"] == 1
    assert first["run"]["cost"]["captured"] is False
    state = _state(root)
    assert state["schema_version"] == 4
    run = state["runs"][0]
    attempt = state["attempts"][0]
    assert run["trace_id"] == attempt["trace_id"]
    assert attempt["status"] == "manual"
    assert attempt["prompt_version"].startswith("sha256:")
    spans = [
        json.loads(line)
        for line in (root / ".forge" / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert {span["kind"] for span in spans} == {"run", "attempt"}
    assert all(span["trace_id"] == run["trace_id"] for span in spans)
    telemetry_view = forge.run("telemetry", "--path", str(root), "--cost", "--traces")
    assert telemetry_view["summary"]["runs"] == 1
    assert telemetry_view["runs"][0]["id"] == run["id"]
    assert telemetry_view["traces"]
    assert telemetry_view["cost"]["by_stage"]

    output = Path(step["workspace"]) / "research.json"
    output.write_text(
        json.dumps(
            {
                "status": "complete",
                "synthesis": "Recorded research.",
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
        ),
        encoding="utf-8",
    )
    second = _approve(forge, root, step["id"])
    assert second["run"]["status"] == "complete"
    assert second["run"]["attempts"] == 1
    spans = (root / ".forge" / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(spans) == 3


def test_migrate_dry_run_and_apply(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    state_file = root / ".forge" / "project.json"
    data = _state(root)
    data["schema_version"] = 1
    for key in ("runs", "attempts", "approvals", "evidence_packets", "releases", "deployments"):
        data.pop(key, None)
    state_file.write_text(json.dumps(data), encoding="utf-8")
    plan = forge.run("migrate", "--path", str(root), "--dry-run")
    assert plan["from"] == 1
    assert plan["to"] == 4
    assert plan["would_change"] is True
    assert "runs" in plan["missing"]
    assert _state(root)["schema_version"] == 1
    applied = forge.run("migrate", "--path", str(root))
    assert applied["schema_version"] == 4
    assert Path(applied["backup"]).exists()
    assert _state(root)["runs"] == []

    data = _state(root)
    data.pop("runs")
    state_file.write_text(json.dumps(data), encoding="utf-8")
    repaired = forge.run("migrate", "--path", str(root), "--dry-run")
    assert repaired["from"] == 4
    assert repaired["would_change"] is True
    assert repaired["missing"] == ["runs"]
    applied = forge.run("migrate", "--path", str(root))
    assert Path(applied["backup"]).exists()
    assert _state(root)["runs"] == []
