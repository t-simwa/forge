from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from conftest import Forge
from forge import agent, card, router
from forge.core import ForgeError


def _project(tmp_path: Path, cost: float = 0.0) -> dict:
    root = tmp_path / "project"
    (root / ".forge").mkdir(parents=True)
    (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (root / ".forge" / "router.json").write_text(
        json.dumps(
            {
                "models": {
                    "fast": {
                        "provider": "test",
                        "model": "fast",
                        "tier": "fast",
                        "cost_per_1k": 0.1,
                    },
                    "standard": {
                        "provider": "test",
                        "model": "standard",
                        "tier": "standard",
                        "cost_per_1k": 1.0,
                    },
                    "reviewer": {
                        "provider": "test",
                        "model": "reviewer",
                        "tier": "review",
                        "cost_per_1k": 2.0,
                    },
                },
                "tasks": {
                    "research": ["fast", "standard"],
                    "implementation": ["standard", "reviewer"],
                    "verification": ["reviewer"],
                },
                "budgets": {
                    "project": {"cost": 10, "tokens": 100000},
                    "stage": {"cost": 5, "tokens": 50000},
                    "step": {"cost": 1, "tokens": 10000, "minutes": 5},
                    "attempt": {"cost": 0.75, "tokens": 8000, "minutes": 3},
                },
                "fallback": True,
            }
        ),
        encoding="utf-8",
    )
    runs = []
    if cost:
        runs.append(
            {
                "id": "run_1",
                "stage": "build",
                "step_kind": "build",
                "status": "complete",
                "duration_ms": 1,
                "attempts": 1,
                "cost": {
                    "amount": cost,
                    "currency": "USD",
                    "captured": True,
                    "sources": 1,
                },
                "tokens": {
                    "input": 100,
                    "output": 100,
                    "reasoning": 0,
                    "cache_read": 0,
                    "cache_write": 0,
                    "total": 200,
                },
            }
        )
    return {
        "id": "prj_router",
        "slug": "router",
        "name": "Router",
        "root": str(root),
        "status": "active",
        "profile": "product",
        "current_stage": "build",
        "stages": {"build": {"artifacts": [], "evidence": []}},
        "policy": {},
        "runs": runs,
        "attempts": [],
        "autonomy": {"steps": []},
    }


def test_task_route_uses_tier_and_fallback_order(tmp_path: Path) -> None:
    project = _project(tmp_path)

    result = router.route(project, "research")

    assert [row["id"] for row in result["models"]] == ["fast", "standard"]
    assert result["primary"]["selector"] == "test/fast"
    assert result["fallback"] is True
    assert result["timeout"] == 180
    assert router.route(project, "task-green")["primary"]["id"] == "standard"


def test_verification_rejects_cheaper_models(tmp_path: Path) -> None:
    project = _project(tmp_path)
    config = json.loads((tmp_path / "project" / ".forge" / "router.json").read_text())
    config["tasks"]["verification"] = ["fast", "standard"]
    (tmp_path / "project" / ".forge" / "router.json").write_text(json.dumps(config))

    with pytest.raises(ForgeError) as failure:
        router.route(project, "verification")

    assert failure.value.code == "router_no_model"


def test_budget_exhaustion_blocks_route(tmp_path: Path) -> None:
    project = _project(tmp_path, cost=10.0)

    result = router.route(project, "implementation")

    assert result["ok"] is False
    assert result["budget"]["allowed"] is False
    assert result["models"] == []


def test_step_budget_rejects_overspend(tmp_path: Path) -> None:
    project = _project(tmp_path)

    result = router.within_step(
        project,
        "build",
        {"amount": 2.0, "captured": True},
        {"total": 12000},
    )

    assert result["ok"] is False
    assert result["cost"] == 2.0
    assert result["tokens"] == 12000


def test_card_reports_selected_model_and_remaining_budget(tmp_path: Path) -> None:
    project = _project(tmp_path)
    step = {"id": "step_1", "stage": "build", "kind": "implementation"}

    result = card.build(project, step, [], {})

    assert result["budget"]["model"] == "test/standard"
    assert result["budget"]["tracked"] is True
    assert result["budget"]["stage_remaining"] == 5.0
    assert result["budget"]["cost_preview"] == 8.0


def test_agent_falls_back_and_passes_model_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        code = 1 if len(calls) == 1 else 0
        return subprocess.CompletedProcess(command, code, "", "primary failed" if code else "")

    monkeypatch.setenv("FORGE_EXECUTOR", "kilo")
    monkeypatch.setattr(agent, "kilo_command", lambda: "kilo")
    monkeypatch.setattr(agent.subprocess, "run", fake_run)

    result = agent.run_prompt(project, "step", "prompt", "Implement", kind="implementation")

    assert result["status"] == "complete"
    assert len(calls) == 2
    assert "--model" in calls[0]
    assert "test/standard" in calls[0]
    assert "test/reviewer" in calls[1]
    assert [row["status"] for row in result["attempts"]] == ["failed", "complete"]


def test_router_cli_status_route_and_budget(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    source = _project(tmp_path)
    _, root = project
    (root / ".forge" / "router.json").write_text(
        (Path(source["root"]) / ".forge" / "router.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    status = forge.run("router", "status", "--path", str(root))
    assert status["configured"] is True
    routed = forge.run("router", "route", "--path", str(root), "--kind", "implementation")
    assert routed["primary"]["id"] == "standard"
    budget = forge.run("router", "budget", "--path", str(root), "--stage", "build")
    assert budget["allowed"] is True
