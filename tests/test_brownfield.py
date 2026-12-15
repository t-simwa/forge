from __future__ import annotations

from pathlib import Path
from typing import Any

from conftest import Forge
from forge import artifacts, brownfield, context

PASS = ["python", "-c", "print('1 passed')"]
FAIL = ["python", "-c", "raise SystemExit(1)"]


def _project(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "tests" / "test_app.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    (tmp_path / "src" / "auth").mkdir(parents=True)
    (tmp_path / "src" / "auth" / "service.py").write_text("TOKEN = 1\n", encoding="utf-8")
    (tmp_path / "src" / "app.py").write_text("from auth.service import TOKEN\n", encoding="utf-8")
    return {
        "id": "prj_brown",
        "slug": "brown",
        "name": "Brownfield",
        "root": str(tmp_path),
        "profile": "brownfield",
        "current_stage": "verification",
        "stages": {"build": {"status": "active"}, "verification": {"status": "active"}},
        "delivery": {"tasks": [{"id": "task_1", "status": "complete"}]},
        "brownfield": {},
    }


def test_baseline_records_tests_and_digests(tmp_path: Path) -> None:
    project = _project(tmp_path)

    report = brownfield.baseline(project, PASS)

    assert report["ok"] is True
    assert report["counts"]["passed"] == 1
    assert report["test_files"][0]["path"] == "tests/test_app.py"
    assert (tmp_path / ".forge" / "brownfield" / "baseline.json").exists()
    assert project["brownfield"]["baseline"]["ok"] is True


def test_baseline_requires_existing_tests(tmp_path: Path) -> None:
    project = _project(tmp_path)
    (tmp_path / "tests" / "test_app.py").unlink()

    report = brownfield.baseline(project, PASS)

    assert report["ok"] is False
    assert any("no existing test files" in error for error in report["errors"])


def test_risk_map_classifies_public_interface(tmp_path: Path) -> None:
    project = _project(tmp_path)

    report = context.risk_map(project, ["src/auth/service.py", "docs/readme.md"])
    by_path = {row["path"]: row for row in report["files"]}

    assert by_path["src/auth/service.py"]["risk"] == "critical"
    assert by_path["docs/readme.md"]["risk"] == "low"
    assert report["overall"] == "critical"


def test_check_passes_with_preserved_baseline(tmp_path: Path) -> None:
    project = _project(tmp_path)
    brownfield.baseline(project, PASS)
    brownfield.risk_map(project, ["src/auth/service.py"])

    result = brownfield.check(project, PASS)

    assert result["ok"] is True
    assert result["test_drift"]["ok"] is True
    assert (tmp_path / ".forge" / "brownfield" / "compatibility.json").exists()


def test_check_blocks_changed_baseline_test(tmp_path: Path) -> None:
    project = _project(tmp_path)
    brownfield.baseline(project, PASS)
    brownfield.risk_map(project, ["src/auth/service.py"])
    (tmp_path / "tests" / "test_app.py").write_text(
        "def test_ok():\n    assert False\n", encoding="utf-8"
    )

    result = brownfield.check(project, PASS, run_tests=False)

    assert result["ok"] is False
    assert any("changed" in error for error in result["errors"])


def test_check_allows_explicit_test_change(tmp_path: Path) -> None:
    project = _project(tmp_path)
    brownfield.baseline(project, PASS)
    brownfield.risk_map(project, ["src/auth/service.py"])
    (tmp_path / "tests" / "test_app.py").write_text(
        "def test_ok():\n    assert 2 == 2\n", encoding="utf-8"
    )

    result = brownfield.check(project, PASS, allow_test_change=True)

    assert result["ok"] is True
    assert result["test_drift"]["changed"] == ["tests/test_app.py"]
    assert result["test_drift"]["allow_change"] is True


def test_gate_requires_baseline_risk_and_compatibility(tmp_path: Path) -> None:
    project = _project(tmp_path)
    monkeypatch_audit = artifacts.audit
    try:
        artifacts.audit = lambda *_args, **_kwargs: {
            "ok": True,
            "missing": 0,
            "stages": [{"stage": "verification", "ok": True, "artifacts": []}],
        }
        blocked = artifacts.gate_ready(project, "verification")
        assert blocked["ok"] is False
        assert any("baseline" in row for row in blocked["blockers"])

        brownfield.baseline(project, PASS)
        brownfield.risk_map(project, ["src/auth/service.py"])
        brownfield.check(project, PASS)
        assert artifacts.gate_ready(project, "verification")["ok"] is True
    finally:
        artifacts.audit = monkeypatch_audit


def test_failed_baseline_blocks_compatibility(tmp_path: Path) -> None:
    project = _project(tmp_path)
    brownfield.baseline(project, FAIL)

    result = brownfield.check(project, PASS, run_tests=False)

    assert result["ok"] is False
    assert any("baseline" in error for error in result["errors"])


def test_cli_baseline_risk_check_and_status(forge: Forge, tmp_path: Path) -> None:
    root = tmp_path / "projects" / "brown"
    forge.run(
        "idea",
        "Brownfield change",
        "--name",
        "Brownfield",
        "--profile",
        "brownfield",
        "--root",
        str(root),
    )
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "auth.py").write_text("TOKEN = 1\n", encoding="utf-8")
    command = "python -c \"print('1 passed')\""

    baseline = forge.run(
        "brownfield", "--path", str(root), "--action", "baseline", "--command", command
    )
    assert baseline["ok"] is True
    risk = forge.run(
        "brownfield",
        "--path",
        str(root),
        "--action",
        "risk",
        "--changed",
        "src/auth.py",
    )
    assert risk["overall"] == "critical"
    checked = forge.run(
        "brownfield",
        "--path",
        str(root),
        "--action",
        "check",
        "--command",
        command,
        "--record",
    )
    assert checked["ok"] is True
    status = forge.run("brownfield", "--path", str(root), "--action", "status")
    assert status["state"]["compatibility"]["ok"] is True
