from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from conftest import Forge
from forge import mutation, toolchain, verification
from forge.core import ForgeError, read_json


def _project(root: Path) -> dict:
    return {"id": "prj_test", "slug": "demo", "root": str(root), "current_stage": "build"}


def _rules(root: Path, value: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / mutation.RULES_FILE).write_text(json.dumps(value), encoding="utf-8")


def _runner(original: str):
    def run(_command: list[str], cwd: Path, _timeout: int) -> dict:
        text = (cwd / "calc.py").read_text(encoding="utf-8")
        return {
            "exit_code": 0 if text == original else 1,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "duration_ms": 1,
        }

    return run


def test_mutation_is_skipped_without_rules(tmp_path: Path) -> None:
    project = _project(tmp_path / "project")
    report = mutation.check(project)
    assert report["status"] == "skipped"
    assert report["ok"] is True
    assert (
        read_json(tmp_path / "project" / ".forge" / "mutation" / "report.json")["status"]
        == "skipped"
    )


def test_mutation_score_above_threshold_passes(tmp_path: Path) -> None:
    root = tmp_path / "project"
    source = (
        "def classify(age, active):\n"
        "    if active and age >= 18:\n"
        "        return True\n"
        "    return False\n"
    )
    (root / "calc.py").parent.mkdir(parents=True, exist_ok=True)
    (root / "calc.py").write_text(source, encoding="utf-8")
    _rules(
        root,
        {
            "critical_modules": ["calc.py"],
            "threshold": 0.75,
            "max_mutants": 20,
            "test_command": ["python", "-m", "pytest", "-q"],
        },
    )
    report = mutation.check(_project(root), runner=_runner(source))
    assert report["status"] == "passed"
    assert report["ok"] is True
    assert report["score"] == 1.0
    assert report["total"] == 4
    assert (root / "calc.py").read_text(encoding="utf-8") == source
    saved = read_json(root / ".forge" / "mutation" / "report.json")
    assert saved["status"] == "passed"


def test_mutation_score_below_threshold_fails(tmp_path: Path) -> None:
    root = tmp_path / "project"
    source = "def is_adult(age):\n    return age >= 18\n"
    root.mkdir()
    (root / "calc.py").write_text(source, encoding="utf-8")
    _rules(
        root,
        {
            "critical_modules": ["calc.py"],
            "threshold": 0.75,
            "test_command": ["python", "-m", "pytest", "-q"],
        },
    )
    report = mutation.check(
        _project(root),
        runner=lambda _command, _cwd, _timeout: {
            "exit_code": 0,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "duration_ms": 1,
        },
    )
    assert report["status"] == "failed"
    assert report["score"] == 0.0
    assert "below" in report["errors"][0]
    with pytest.raises(ForgeError, match="mutation testing failed"):
        mutation.require(_project(root), "build")


def test_mutation_baseline_failure_is_reported(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text("def is_adult(age):\n    return age >= 18\n", encoding="utf-8")
    _rules(
        root, {"critical_modules": ["calc.py"], "test_command": ["python", "-m", "pytest", "-q"]}
    )
    report = mutation.check(
        _project(root),
        runner=lambda _command, _cwd, _timeout: {
            "exit_code": 1,
            "stdout": "",
            "stderr": "tests failed",
            "timed_out": False,
            "duration_ms": 1,
        },
    )
    assert report["status"] == "failed"
    assert report["baseline"]["exit_code"] == 1
    assert report["errors"] == ["the baseline test suite failed before mutation testing"]


def test_mutation_runs_a_real_test_command(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text(
        "def classify(age, active):\n    return active and age >= 18\n",
        encoding="utf-8",
    )
    (root / "test_calc.py").write_text(
        "from calc import classify\n\n"
        "def test_values():\n"
        "    assert classify(18, True) is True\n"
        "    assert classify(17, True) is False\n"
        "    assert classify(30, False) is False\n",
        encoding="utf-8",
    )
    _rules(
        root,
        {
            "critical_modules": ["calc.py"],
            "threshold": 1.0,
            "max_mutants": 2,
            "test_command": [sys.executable, "-m", "pytest", "-q", "test_calc.py"],
        },
    )
    report = mutation.check(_project(root), timeout=60)
    assert report["status"] == "passed"
    assert report["score"] == 1.0
    assert report["total"] == 2


def test_mutation_rules_reject_missing_critical_module(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    _rules(root, {"critical_modules": ["missing.py"]})
    report = mutation.check(_project(root))
    assert report["status"] == "error"
    assert report["ok"] is False
    assert "did not match" in report["errors"][0]


def test_mutation_rules_reject_malformed_json(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / mutation.RULES_FILE).write_text("{not json", encoding="utf-8")
    report = mutation.check(_project(root))
    assert report["status"] == "error"
    assert report["ok"] is False
    assert "cannot read JSON" in report["errors"][0]


def test_mutation_requires_a_test_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text("def is_adult(age):\n    return age >= 18\n", encoding="utf-8")
    _rules(root, {"critical_modules": ["calc.py"], "test_command": []})
    monkeypatch.setattr(mutation, "stack_commands", lambda _root: [])
    report = mutation.check(_project(root))
    assert report["status"] == "error"
    assert report["ok"] is False
    assert report["errors"] == ["no test command is defined for mutation testing"]


def test_command_validation_blocks_low_mutation_score() -> None:
    checked = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []},
        mutation={
            "status": "failed",
            "ok": False,
            "score": 0.5,
            "threshold": 0.75,
            "errors": ["mutation score 50.00% is below the 75% threshold"],
        },
    )
    assert checked["ok"] is False
    assert any("mutation testing failed" in error for error in checked["errors"])
    assert checked["mutation"]["score"] == 0.5


def test_telemetry_reports_mutation_score(tmp_path: Path) -> None:
    project = _project(tmp_path / "project")
    path = tmp_path / "project" / ".forge" / "mutation" / "report.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "status": "passed",
                "ok": True,
                "score": 0.9,
                "threshold": 0.75,
                "killed": 9,
                "survived": 1,
                "total": 10,
                "critical_modules": ["calc.py"],
            }
        ),
        encoding="utf-8",
    )
    from forge import telemetry

    result = telemetry.metrics(project)
    assert result["mutation_score"]["status"] == "recorded"
    assert result["mutation_score"]["value"] == 0.9
    assert result["mutation_score"]["passed"] is True


def test_cli_mutation_skips_without_rules(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    result = forge.run("mutation", "--path", str(root), "--stage", "build")
    assert result["status"] == "skipped"
    assert result["ok"] is True


def test_mutation_evidence_replaces_previous_report(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = read_json(root / ".forge" / "project.json")
    failed = {
        "status": "failed",
        "ok": False,
        "score": 0.5,
        "threshold": 0.75,
        "killed": 1,
        "survived": 1,
        "total": 2,
        "critical_modules": ["calc.py"],
        "errors": ["below threshold"],
        "duration_ms": 10,
    }
    entries = toolchain.record_mutation(data, "build", failed)
    assert len(entries) == 1
    assert entries[0]["kind"] == "mutation"
    assert entries[0]["exit_code"] == 1
    entries = toolchain.record_mutation(
        data, "build", {**failed, "status": "passed", "ok": True, "score": 1.0}
    )
    mutation_rows = [
        row for row in data["stages"]["build"]["evidence"] if row["kind"] == "mutation"
    ]
    assert len(mutation_rows) == 1
    assert mutation_rows[0]["id"] == entries[0]["id"]
