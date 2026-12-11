from __future__ import annotations

import subprocess
from pathlib import Path

from conftest import Forge


def _present(forge: Forge, root: Path) -> dict:
    return forge.run("run", "--path", str(root), "--action", "next")


def test_card_present_has_scope_evidence_and_risk(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    data = _present(forge, root)
    card = data["card"]
    assert card["risk"] == "LOW"
    assert card["project"]["id"] == data["project"]
    assert card["step"]["id"] == data["step"]["id"]
    assert card["acts_on"]["root"] == str(root)
    assert card["changes"]["planned"][0]["kind"] == "action"
    assert card["runs"] == ["No shell commands."]
    assert any(row["label"].startswith("artifact ") for row in card["evidence"])
    assert card["policy"]["profile"]
    assert card["budget"]["tracked"] is False
    assert card["approval"]["scope"]["step_id"] == data["step"]["id"]
    assert card["commands"]["diff"].endswith(data["step"]["id"])
    assert card["hash"]

    rendered = forge.text("run", "next", "--path", str(root))
    assert rendered.returncode == 0, rendered.stderr
    assert "APPROVAL NEEDED" in rendered.stdout
    assert "Risk: LOW" in rendered.stdout
    assert "ACTS ON" in rendered.stdout
    assert "EVIDENCE" in rendered.stdout
    assert "BUDGET" in rendered.stdout


def test_approval_records_the_displayed_scope(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    present = _present(forge, root)
    step = present["step"]
    result = forge.run(
        "run",
        "--path",
        str(root),
        "--action",
        "approve",
        "--step",
        step["id"],
        "--card-hash",
        present["card"]["hash"],
    )
    approval = result["step"]["approval"]
    assert approval["scope"]["step_id"] == step["id"]
    assert approval["scope"]["step_kind"] == step["kind"]
    assert approval["card_hash"] == present["card"]["hash"]
    assert approval["expires_at"]


def test_approval_rejects_a_stale_card(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    step = _present(forge, root)["step"]
    result = forge.run(
        "run",
        "--path",
        str(root),
        "--action",
        "approve",
        "--step",
        step["id"],
        "--card-hash",
        "0" * 64,
        ok=False,
    )
    assert result["_returncode"] != 0
    assert result["code"] == "stale_card"


def test_review_diff_shows_working_tree_changes(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    note = root / "note.txt"
    note.write_text("old\n", encoding="utf-8")
    commands = (
        ["git", "init"],
        ["git", "config", "user.email", "dev@example.com"],
        ["git", "config", "user.name", "Dev"],
        ["git", "add", "note.txt"],
        ["git", "commit", "-m", "base"],
    )
    for command in commands:
        subprocess.run(command, cwd=root, check=True, capture_output=True, text=True)
    note.write_text("new\n", encoding="utf-8")

    step = _present(forge, root)["step"]
    result = forge.run("review", "diff", "--path", str(root), "--step", step["id"])
    assert result["view"] == "diff"
    assert result["working_tree"]["dirty"] is True
    assert "note.txt" in result["patch"]
    assert result["candidate"]["commit"]

    rendered = forge.text("review", "diff", "--path", str(root), "--step", step["id"])
    assert rendered.returncode == 0, rendered.stderr
    assert "DIFF PREVIEW" in rendered.stdout
    assert "note.txt" in rendered.stdout


def test_review_evidence_reports_artifacts_and_gate(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    step = _present(forge, root)["step"]
    result = forge.run("review", "evidence", "--path", str(root), "--step", step["id"])
    assert result["view"] == "evidence"
    assert result["artifacts"]["artifacts"]
    assert "missing" in result["security"]
    assert result["gate"]["ok"] is False

    rendered = forge.text("review", "evidence", "--path", str(root), "--step", step["id"])
    assert rendered.returncode == 0, rendered.stderr
    assert "EVIDENCE" in rendered.stdout
    assert "Gate:" in rendered.stdout
