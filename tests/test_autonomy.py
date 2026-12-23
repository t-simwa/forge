from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge


def _present(forge: Forge, root: Path) -> dict:
    return forge.run("run", "--path", str(root), "--action", "next")


def _approve(forge: Forge, root: Path, step: str, ok: bool = True) -> dict:
    return forge.run("run", "--path", str(root), "--action", "approve", "--step", step, ok=ok)


def test_runbook_presents_and_persists_first_step(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    first = _present(forge, root)
    assert first["ok"] is True
    assert first["step"]["kind"] == "research"
    assert first["step"]["status"] == "awaiting_approval"
    step_id = first["step"]["id"]
    again = forge.run("run", "--path", str(root), "--action", "status")
    assert any(row["id"] == step_id for row in again["steps"])


def test_manual_executor_writes_prompt_then_accepts_output(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    step = _present(forge, root)["step"]
    result = _approve(forge, root, step["id"])
    assert result["execution"] == "manual"
    assert Path(result["prompt"]).exists()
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
    completed = _approve(forge, root, step["id"])
    assert completed["step"]["status"] == "complete"
    assert completed["next"]["kind"] == "questions"


def test_research_validation_names_claim_without_source(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    step = _present(forge, root)["step"]
    _approve(forge, root, step["id"])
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
                        "claim": "Supported claim.",
                        "sources": ["https://example.com/research"],
                        "confidence": "high",
                    },
                    {
                        "claim": "Unsupported assumption.",
                        "sources": [],
                        "confidence": "low",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    failed = _approve(forge, root, step["id"], ok=False)
    assert failed["code"] == "step_failed"
    assert "claim 2" in failed["error"]
    assert "Unsupported assumption" in failed["error"]
    evidence = forge.run("review", "evidence", "--path", str(root), "--step", step["id"])
    assert evidence["failure"]["error"] == failed["error"]
    assert evidence["step"]["status"] == "failed"
    assert evidence["step"]["error"] == failed["error"]


def test_questions_step_requires_answers(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    step = _present(forge, root)["step"]
    (Path(step["workspace"]) / "research.json").write_text(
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
    _approve(forge, root, step["id"])
    next_step = _present(forge, root)["step"]
    assert next_step["kind"] == "questions"
    awaiting = _approve(forge, root, next_step["id"])
    assert awaiting["execution"] == "awaiting_answers"
    assert awaiting["pending"]


def test_stack_detection_and_baseline(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    (root / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
    )
    detected = forge.run("stack", "--path", str(root), "--action", "detect")
    assert detected["stack"]["id"] == "python"
    baseline = forge.run("stack", "--path", str(root), "--action", "baseline")
    assert baseline["ok"] is True
    assert (root / ".github" / "workflows" / "forge-ci.yml").exists()
    assert (root / "Dockerfile").exists()


def test_desktop_check_is_non_fatal(forge: Forge) -> None:
    result = forge.run("desktop", "--check")
    assert result["ok"] is True
    assert "available" in result


def test_github_status_reports_without_network_failure(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    result = forge.run("github", "--path", str(root), "--action", "status")
    assert result["ok"] is True
    assert "auth" in result
