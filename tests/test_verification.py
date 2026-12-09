from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import autonomy, verification
from forge.core import read_json
from forge.lifecycle import stage_def


def _project(root: Path) -> dict:
    return read_json(root / ".forge" / "project.json")


def test_build_runbook_includes_independent_verification(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = _project(root)
    keys = [row["key"] for row in autonomy._candidates(data, stage_def("build"))]
    assert "verification" in keys
    assert keys.index("verification") > keys.index("artifacts")


def test_verifier_result_blocks_critical_findings() -> None:
    blocked = verification.validate_result(
        {
            "verdict": "pass",
            "critical": 1,
            "findings": [
                {
                    "severity": "critical",
                    "file": "src/app.py",
                    "issue": "authorization bypass",
                    "evidence": "route accepts any tenant id",
                }
            ],
        }
    )
    assert blocked["ok"] is False
    assert blocked["critical"] == 1
    clean = verification.validate_result({"verdict": "pass", "critical": 0, "findings": []})
    assert clean["ok"] is True


def test_review_copy_is_isolated_and_detects_changes(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = _project(root)
    source = root / "src"
    source.mkdir()
    (source / "app.py").write_text("print('ok')\n", encoding="utf-8")
    before = verification.hash_tree(root)
    copy = verification.review_root(data, "stp_test")
    assert (copy / "src" / "app.py").exists()
    assert verification.hash_tree(copy) == before
    (copy / "src" / "app.py").write_text("print('changed')\n", encoding="utf-8")
    assert verification.hash_tree(copy) != before


def test_manual_verification_records_pass_evidence(
    forge: Forge, project: tuple[dict, Path], monkeypatch
) -> None:
    monkeypatch.setenv("FORGE_EXECUTOR", "manual")
    _, root = project
    data = _project(root)
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    data["current_stage"] = "build"
    data["delivery"] = {
        "tasks": [{"id": "tsk_1", "title": "Implement", "status": "complete", "evidence": []}]
    }
    stage = stage_def("build")
    step = {
        "id": "stp_verify",
        "stage": "build",
        "key": "verification",
        "kind": "verification",
        "title": "Run independent verification",
        "workspace": str(root / ".forge" / "autonomy" / "stp_verify"),
        "approved_by": "tester",
    }
    Path(step["workspace"]).mkdir(parents=True)
    first = autonomy._execute_verification(data, step, stage)
    assert first["status"] == "manual"
    (Path(step["workspace"]) / "verification.json").write_text(
        json.dumps(
            {
                "verdict": "pass",
                "critical": 0,
                "findings": [],
                "spec_coverage": [],
                "reviewer": "independent-verifier",
            }
        ),
        encoding="utf-8",
    )
    second = autonomy._execute_verification(data, step, stage)
    assert second["ok"] is True
    assert data["stages"]["build"]["verification"]["verdict"] == "pass"
    assert data["stages"]["build"]["verification"]["critical"] == 0
    assert any(row["kind"] == "verification" for row in data["stages"]["build"]["evidence"])


def test_manual_verifier_modification_is_rejected(
    forge: Forge, project: tuple[dict, Path], monkeypatch
) -> None:
    monkeypatch.setenv("FORGE_EXECUTOR", "manual")
    _, root = project
    data = _project(root)
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    data["current_stage"] = "build"
    data["delivery"] = {
        "tasks": [{"id": "tsk_1", "title": "Implement", "status": "complete", "evidence": []}]
    }
    stage = stage_def("build")
    step = {
        "id": "stp_verify_bad",
        "stage": "build",
        "key": "verification",
        "kind": "verification",
        "title": "Run independent verification",
        "workspace": str(root / ".forge" / "autonomy" / "stp_verify_bad"),
        "approved_by": "tester",
    }
    Path(step["workspace"]).mkdir(parents=True)
    autonomy._execute_verification(data, step, stage)
    (Path(step["review_root"]) / "src" / "app.py").write_text(
        "print('tampered')\n", encoding="utf-8"
    )
    (Path(step["workspace"]) / "verification.json").write_text(
        json.dumps({"verdict": "pass", "critical": 0, "findings": []}), encoding="utf-8"
    )
    try:
        autonomy._execute_verification(data, step, stage)
    except Exception as exc:
        assert "read-only" in str(exc)
    else:
        raise AssertionError("verification should reject a modified review copy")
