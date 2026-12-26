from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from conftest import Forge
from forge.core import read_json, write_json


def _project_state(root: Path) -> dict:
    data = read_json(root / ".forge" / "project.json", None)
    data["root"] = str(root)
    return data


def test_session_welcome_feature_hub_and_feature_detail(forge: Forge) -> None:
    welcome = forge.run("session")
    assert welcome["session"] == "forge-session-v1"
    assert welcome["screen"] == "welcome"
    assert welcome["recommended"] == "start_idea"
    assert welcome["question"]["header"] == "Forge"
    labels = [row["label"] for row in welcome["choices"]]
    assert "Start with an idea" in labels
    assert "Start from a document" in labels
    assert "Start from a repository" in labels
    assert "Explore features" in labels
    assert "Exit Forge" in labels
    assert all(row["description"] for row in welcome["choices"])
    assert welcome["narration"]

    hub = forge.run("session", "--action", "features")
    assert hub["screen"] == "feature_hub"
    assert hub["feature_hub"]["count"] >= 30
    categories = [row["id"] for row in hub["feature_hub"]["categories"]]
    assert categories == [
        "start",
        "runbook",
        "quality",
        "code",
        "delivery",
        "ai",
        "extend",
        "insight",
    ]
    assert all(row["description"] for row in hub["choices"])

    category = forge.run("session", "--action", "features", "--category", "runbook")
    assert category["screen"] == "feature_category"
    feature_labels = [row["label"] for row in category["choices"]]
    assert "Guided approval runbook" in feature_labels
    assert "Journal and crash recovery" in feature_labels
    assert "Back to categories" in feature_labels

    detail = forge.run("session", "--action", "feature", "--feature", "runbook")
    assert detail["screen"] == "feature_detail"
    feature = detail["feature"]
    assert feature["id"] == "runbook"
    assert feature["requires_project"] is True
    assert feature["project_missing"] is True
    assert any(row["id"] == "choose_project" and row["recommended"] for row in detail["choices"])
    assert any("forge --json run" in action["command"] for action in feature["actions"])
    assert all(action["command"].startswith("forge ") for action in feature["actions"])

    text = forge.text("session")
    assert text.returncode == 0, text.stderr
    assert text.stdout.startswith("Welcome to Forge")
    assert "Choices:" in text.stdout


def test_session_approval_dashboard_questions_and_resume_screens(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    screen = forge.run("session", "--path", str(root))
    assert screen["screen"] == "approval"
    assert screen["project"]["name"] == "Demo"
    assert screen["project"]["stage"]["total"] == 17
    assert screen["progress"]["todos"]
    assert screen["card"]["hash"] == screen["card_hash"]
    assert screen["step_id"] == screen["step"]["id"]
    labels = [row["label"] for row in screen["choices"]]
    assert "Approve and run" in labels
    assert "Review diff" in labels
    assert "Review evidence" in labels
    assert "Reject step" in labels
    assert "Pause project" in labels
    assert "Explore features" in labels
    assert "Switch project" in labels
    assert "Exit Forge" in labels
    approve = next(row for row in screen["choices"] if row["id"] == "approve")
    assert screen["step_id"] in approve["command"]
    assert screen["card_hash"] in approve["command"]
    assert "--action approve" in approve["command"]
    assert approve["mutating"] is True
    assert [row["label"] for row in screen["question"]["options"]] == labels
    assert screen["narration"]
    assert screen["approval"]["needs_explicit_confirmation"] is True

    paused_view = forge.run("pause", "--path", str(root), "--reason", "lunch break")
    assert paused_view["ok"] is True
    paused = forge.run("session", "--path", str(root))
    assert paused["screen"] == "paused"
    assert "lunch break" in paused["message"]
    resume_choice = next(row for row in paused["choices"] if row["id"] == "resume")
    assert resume_choice["recommended"] is True
    assert "--json resume" in resume_choice["command"]
    forge.run("resume", "--path", str(root))

    state = _project_state(root)
    state["stages"]["intake"]["research"] = {
        "status": "complete",
        "sources": [{"url": "https://example.com", "title": "source"}],
    }
    write_json(root / ".forge" / "project.json", state)
    questions_screen = forge.run("session", "--path", str(root))
    assert questions_screen["screen"] == "questions"
    assert questions_screen["question_batches"]
    assert questions_screen["questions"]
    first_question = questions_screen["questions"][0]
    assert first_question["id"]
    assert first_question["options"]
    assert "--question" in first_question["record_command_template"]
    assert first_question["record_command_template"].startswith("forge --json answer")
    labels = [row["label"] for row in questions_screen["choices"]]
    assert "Answer questions now" in labels
    assert questions_screen["question"]["options"]
    forge.run("run", "--path", str(root), "--action", "next")

    state = _project_state(root)
    step = state["autonomy"]["steps"][0]
    step["status"] = "running"
    step["run_id"] = "run_interrupted"
    state["runs"] = [{"id": "run_interrupted", "status": "running", "step_id": step["id"]}]
    write_json(root / ".forge" / "project.json", state)
    interrupted = forge.run("session", "--path", str(root))
    assert interrupted["screen"] == "interrupted"
    resume_step = next(row for row in interrupted["choices"] if row["id"] == "resume")
    assert resume_step["recommended"] is True
    assert "--action resume" in resume_step["command"]
    assert step["id"] in resume_step["command"]
    assert interrupted["run_id"] == "run_interrupted"

    state = _project_state(root)
    step = state["autonomy"]["steps"][0]
    step["status"] = "failed"
    step["error"] = "simulated failure"
    step["attempts"] = 2
    write_json(root / ".forge" / "project.json", state)
    failed = forge.run("session", "--path", str(root))
    assert failed["screen"] == "failed"
    assert "simulated failure" in failed["message"]
    retry = next(row for row in failed["choices"] if row["id"] == "retry")
    assert retry["recommended"] is True
    assert "--json run next" in retry["command"]

    retried = forge.run("run", "--path", str(root), "--action", "next")
    assert retried["step"]["id"] == step["id"]
    assert retried["step"]["status"] == "awaiting_approval"
    assert retried["step"]["error"] is None
    assert retried["step"]["attempts"] == 2
    ready = forge.run("session", "--path", str(root))
    assert ready["screen"] in ("approval", "questions")
    assert "retry" not in {row["id"] for row in ready["choices"]}

    state = _project_state(root)
    state["status"] = "complete"
    write_json(root / ".forge" / "project.json", state)
    completed = forge.run("session", "--path", str(root))
    assert completed["screen"] == "completed"
    assert completed["choices"][0]["id"] == "docs"
    assert completed["project"]["status"] == "complete"


def test_session_manual_wait_and_project_picker(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    forge.env["FORGE_EXECUTOR"] = "manual"
    presented = forge.run("run", "--path", str(root), "--action", "next")
    step = presented["step"]
    approved = forge.run(
        "run",
        "--path",
        str(root),
        "--action",
        "approve",
        "--step",
        step["id"],
        "--card-hash",
        presented["card"]["hash"],
        "--reviewer",
        "tester",
    )
    assert approved["execution"] == "manual"
    waiting = forge.run("session", "--path", str(root))
    assert waiting["screen"] == "manual_wait"
    assert waiting["prompt_path"]
    assert waiting["step_id"] == step["id"]
    manual_done = next(row for row in waiting["choices"] if row["id"] == "manual_done")
    assert manual_done["recommended"] is True
    assert "--json run next" in manual_done["command"]

    single = forge.run("session")
    assert single["screen"] == "project_picker"
    assert any(row["label"].startswith("Continue Demo") for row in single["choices"])
    assert "Start a new project" in [row["label"] for row in single["choices"]]
    assert forge.run("session", "--path", str(root))["screen"] == "manual_wait"

    forge.run(
        "idea",
        "A second little product for testing project selection",
        "--name",
        "Second Product",
        "--profile",
        "prototype",
    )
    picker = forge.run("session")
    assert picker["screen"] == "project_picker"
    labels = [row["label"] for row in picker["choices"]]
    assert any(label.startswith("Continue ") for label in labels)
    assert "Start a new project" in labels
    assert "Explore features" in labels
    project_choices = [row for row in picker["choices"] if row["kind"] == "project"]
    assert len(project_choices) == 2
    assert sum(1 for row in project_choices if row["recommended"]) == 1
    assert picker["projects"]


def test_session_feature_projection_and_downstream_session_skill(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    detail = forge.run(
        "session",
        "--path",
        str(root),
        "--action",
        "feature",
        "--feature",
        "validate",
    )
    assert detail["screen"] == "feature_detail"
    feature = detail["feature"]
    assert feature["project_missing"] is False
    validate_actions = [row["command"] for row in feature["actions"]]
    assert any('validate "demo"' in command for command in validate_actions)
    assert any("--stage intake" in command for command in validate_actions)
    assert any("--stage intake" in command for command in validate_actions)
    assert any("--use-cache" in command for command in validate_actions)
    labels = [row["label"] for row in detail["choices"]]
    assert any("Run validation" in label for label in labels)
    assert detail["project"]["slug"] == "demo"

    repo_skill = Path(__file__).parents[1] / "kilo" / "forge" / "SKILL.md"
    assert repo_skill.is_file()
    skill_text = repo_skill.read_text(encoding="utf-8")
    assert "forge --json session" in skill_text
    assert "question tool" in skill_text
    assert "todowrite" in skill_text
    assert "explicit approval" in skill_text.lower()
    assert "card_hash" in skill_text or "card-hash" in skill_text
    assert "forge journal" in skill_text
    assert "glob" in skill_text.lower()
    assert (repo_skill.parent / "references" / "session-protocol.md").is_file()
    assert (repo_skill.parent / "references" / "examples.md").is_file()

    import shlex

    from forge import session as session_engine
    from forge.cli import parser as cli_parser

    parser = cli_parser()
    checked = 0
    for feature in session_engine.FEATURES:
        for action in feature["actions"]:
            tokens = shlex.split(action["command"])
            assert tokens[0] == "forge"
            tokens = tokens[1:]
            if "--json" in tokens:
                tokens.remove("--json")
            parser.parse_args(tokens)
            checked += 1
    assert checked >= 100


def test_install_kilo_integration_copies_skill_and_command(tmp_path: Path) -> None:
    repo = Path(__file__).parents[1]
    script = repo / "scripts" / "install_kilo_integration.py"
    kilo_home = tmp_path / ".config" / "kilo"
    result = subprocess.run(
        [sys.executable, str(script), "--kilo-home", str(kilo_home)],
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(result.stdout)
    assert summary["ok"] is True
    assert summary["dry_run"] is False
    assert summary["skill_installed"] is True
    assert summary["command_installed"] is True
    installed_skill = kilo_home / "skills" / "forge" / "SKILL.md"
    installed_ref = kilo_home / "skills" / "forge" / "references" / "session-protocol.md"
    installed_command = kilo_home / "command" / "forge.md"
    assert installed_skill.is_file()
    assert installed_ref.is_file()
    assert installed_command.is_file()
    assert installed_skill.read_bytes() == (repo / "kilo" / "forge" / "SKILL.md").read_bytes()
    assert installed_command.read_bytes() == (repo / "commands" / "forge.md").read_bytes()
    import hashlib

    assert summary["skill_sha256"] == hashlib.sha256(installed_skill.read_bytes()).hexdigest()
    assert summary["command_sha256"] == hashlib.sha256(installed_command.read_bytes()).hexdigest()

    dry_home = tmp_path / "dry"
    dry = subprocess.run(
        [sys.executable, str(script), "--kilo-home", str(dry_home), "--dry-run"],
        capture_output=True,
        text=True,
        check=True,
    )
    dry_summary = json.loads(dry.stdout)
    assert dry_summary["dry_run"] is True
    assert not (dry_home / "skills" / "forge" / "SKILL.md").exists()
