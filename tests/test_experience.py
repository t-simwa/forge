from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import artifacts
from forge.lifecycle import STAGE_INDEX, STAGES, stage_def
from forge.migrations import migrate_project, migration_plan
from forge.state import load_project


def test_experience_stage_follows_users_with_its_own_gate() -> None:
    stage = stage_def("experience")
    assert stage.name == "Experience and service design"
    assert stage.artifacts == ("experience-design.md",)
    assert stage.gate == "G2.5"
    assert STAGE_INDEX["users"] < STAGE_INDEX["experience"] < STAGE_INDEX["feasibility"]
    assert stage_def("3").id == "experience"
    assert len(STAGES) == 17


def test_complete_experience_scaffold_validates(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    data = load_project(root)
    path = artifacts.scaffold(data, "experience", "experience-design", complete=True)
    spec = artifacts.spec_for("experience", "experience-design", data["profile"])
    result = artifacts.validate_content(path, spec)
    assert result["ok"], result
    text = path.read_text(encoding="utf-8")
    assert "WCAG 2.2 AA" in text
    assert "Human handoff" in text


def test_experience_scaffold_rejects_missing_states(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = load_project(root)
    path = artifacts.scaffold(data, "experience", "experience-design", complete=True)
    path.write_text(
        path.read_text(encoding="utf-8").replace("| Recovery |", "| Later |"),
        encoding="utf-8",
    )
    spec = artifacts.spec_for("experience", "experience-design", data["profile"])
    result = artifacts.validate_content(path, spec)
    assert result["ok"] is False
    assert any("recovery" in error for error in result["errors"])


def test_experience_gate_requires_validated_approved_artifact(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    blocked = forge.run(
        "gate", "--path", str(root), "--stage", "experience", "--action", "pass", ok=False
    )
    assert blocked["_returncode"] != 0

    created = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "experience",
        "--complete",
        "--register",
        "--approve",
    )
    assert created["ok"] is True

    evidence = tmp_path / "experience-evidence.json"
    evidence.write_text(
        json.dumps({"command": "usability-test", "exit_code": 0, "stdout": "five users passed"}),
        encoding="utf-8",
    )
    forge.run("evidence", "--path", str(root), "--stage", "experience", "--file", str(evidence))
    gate = forge.run("gate", "--path", str(root), "--stage", "experience", "--action", "pass")
    assert gate["status"] == "pass"


def test_migration_adds_experience_stage_to_existing_project(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = load_project(root)
    data["stages"].pop("experience")
    plan = migration_plan(data)
    assert plan["would_change"] is True
    assert plan["missing_stages"] == ["experience"]

    migrated, changed = migrate_project(data)
    assert changed is True
    assert "experience" in migrated["stages"]
    assert migrated["stages"]["experience"]["status"] == "pending"
