from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import telemetry


def _project(root: Path, name: str, duration: int, cost: float, defects: int) -> dict:
    root.mkdir(parents=True)
    (root / ".forge").mkdir()
    (root / ".forge" / "defects.json").write_text(
        json.dumps({"escaped": defects}), encoding="utf-8"
    )
    return {
        "id": f"prj_{name}",
        "slug": name,
        "name": name.title(),
        "root": str(root),
        "profile": "product",
        "status": "active",
        "current_stage": "build",
        "runs": [
            {
                "id": "run_1",
                "stage": "build",
                "step_kind": "build",
                "status": "complete",
                "duration_ms": duration,
                "attempts": 1,
                "cost": {"amount": cost, "currency": "USD", "captured": True, "sources": 1},
                "tokens": {
                    "input": 10,
                    "output": 5,
                    "reasoning": 0,
                    "cache_read": 0,
                    "cache_write": 0,
                    "total": 15,
                },
            }
        ],
        "attempts": [],
        "autonomy": {"steps": []},
    }


def test_escaped_defects_are_recorded_from_project_evidence(tmp_path: Path) -> None:
    project = _project(tmp_path / "one", "one", 100, 1.0, 2)

    metrics = telemetry.metrics(project)

    assert metrics["escaped_defects"]["status"] == "recorded"
    assert metrics["escaped_defects"]["value"] == 2


def test_portfolio_compares_stage_duration_cost_and_defects(tmp_path: Path) -> None:
    first = _project(tmp_path / "one", "one", 100, 1.0, 2)
    second = _project(tmp_path / "two", "two", 300, 3.0, 1)

    report = telemetry.portfolio([first, second])

    assert report["totals"]["projects"] == 2
    assert report["totals"]["runs"] == 2
    assert report["totals"]["escaped_defects"] == 3
    assert round(report["totals"]["cost"]["amount"], 6) == 4.0
    stage = report["stages"][0]
    assert stage["stage"] == "build"
    assert stage["duration_ms"] == 400
    assert stage["avg_duration_ms"] == 200
    assert stage["escaped_defects"] == 3
    assert len(stage["projects"]) == 2
    rendered = telemetry.render_portfolio(report)
    assert "Portfolio:" in rendered
    assert "Stage comparison:" in rendered


def test_missing_defect_evidence_is_not_recorded(tmp_path: Path) -> None:
    project = _project(tmp_path / "one", "one", 100, 1.0, 0)
    (tmp_path / "one" / ".forge" / "defects.json").unlink()

    report = telemetry.portfolio([project])

    assert report["projects"][0]["escaped_defects"]["status"] == "not_recorded"
    assert report["totals"]["escaped_defects"] == 0


def test_portfolio_cli(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    state = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    (root / ".forge" / "defects.json").write_text(json.dumps({"escaped": 1}), encoding="utf-8")

    result = forge.run("portfolio")

    assert result["ok"] is True
    assert any(row["id"] == state["id"] for row in result["projects"])
