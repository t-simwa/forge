from __future__ import annotations

from pathlib import Path

from conftest import Forge


def test_eval_list_reports_golden_suite(forge: Forge) -> None:
    result = forge.run("eval", "list")
    assert result["ok"] is True
    assert result["count"] == 5
    kinds = {row["kind"] for row in result["cases"]}
    assert {"api", "fullstack", "brownfield", "security", "ui"} <= kinds


def test_eval_reference_suite_passes_and_reports_metrics(forge: Forge, tmp_path: Path) -> None:
    output = tmp_path / "eval"
    result = forge.run("eval", "run", "--output", str(output))
    assert result["ok"] is True
    assert result["summary"]["cases"] == 5
    assert result["summary"]["passed"] == 5
    assert result["summary"]["hidden_tests"]["passed"] == 36
    assert result["summary"]["requirement_coverage"] == 1.0
    assert result["summary"]["artifact_quality"] == 1.0
    assert result["gate"] is None
    assert result["not_recorded"]["mutation_score"]["status"] == "not_recorded"
    assert result["not_recorded"]["escaped_defects"]["status"] == "not_recorded"
    assert Path(result["report_path"]).is_file()
    assert Path(result["latest_path"]).is_file()
    latest = forge.run("eval", "report", "--output", str(output))
    assert latest["run_id"] == result["run_id"]


def test_eval_gate_fails_on_empty_workspace(forge: Forge, tmp_path: Path) -> None:
    workspace = tmp_path / "empty"
    workspace.mkdir()
    result = forge.run(
        "eval",
        "gate",
        "api-auth-tenancy",
        "--workspace",
        str(workspace),
        "--output",
        str(tmp_path / "gate"),
        ok=False,
    )
    assert result["_returncode"] == 2
    assert result["ok"] is False
    assert result["gate"]["enabled"] is True
    assert result["gate"]["ok"] is False
    assert result["summary"]["passed"] == 0
    assert result["cases"][0]["human_interventions"]["value"] is None
    assert "pass_rate" in result["gate"]["cases"]["api-auth-tenancy"]["regressions"]
    assert result["regression_candidates"]


def test_eval_gate_allow_regression_exits_zero(forge: Forge, tmp_path: Path) -> None:
    workspace = tmp_path / "empty"
    workspace.mkdir()
    result = forge.run(
        "eval",
        "gate",
        "api-auth-tenancy",
        "--workspace",
        str(workspace),
        "--allow-regression",
        "--repeat",
        "2",
        "--output",
        str(tmp_path / "gate"),
    )
    assert result["_returncode"] == 0
    assert result["gate"]["ok"] is False
    assert result["regression_candidates"][0]["occurrences"] == 2
    assert result["regression_candidates"][0]["repeated"] is True


def test_eval_repeat_records_variance(forge: Forge, tmp_path: Path) -> None:
    result = forge.run(
        "eval",
        "run",
        "brownfield-change",
        "--repeat",
        "2",
        "--output",
        str(tmp_path / "eval"),
    )
    case = result["cases"][0]
    assert len(case["repeats"]) == 2
    assert case["pass_rate"]["mean"] == 1.0
    assert case["pass_rate"]["stdev"] == 0.0
    assert case["gate_metrics"]["hidden_tests"] == 7
