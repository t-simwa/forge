from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge import accessibility, stacks, verification
from forge.core import ForgeError


def _project(root: Path) -> dict:
    return {
        "id": "prj_accessibility",
        "slug": "accessibility",
        "name": "Accessibility",
        "root": str(root),
    }


def _good_app(root: Path) -> None:
    (root / "index.html").write_text(
        """
<!doctype html>
<html lang="en">
<head><title>Accessible app</title></head>
<body>
<main>
<h1>Accessible app</h1>
<p style="color:#111111;background:#ffffff">Readable text.</p>
<img src="logo.png" alt="Forge logo">
<button>Continue</button>
<a href="/next">Next page</a>
<label for="name">Name</label>
<input id="name">
</main>
</body>
</html>
""",
        encoding="utf-8",
    )


def _bad_app(root: Path) -> None:
    (root / "index.html").write_text(
        """
<!doctype html>
<html>
<head><title></title></head>
<body>
<img src="logo.png">
<button></button>
<a href="/next"></a>
<input id="name">
<p style="color:#eeeeee">Low contrast text.</p>
</body>
</html>
""",
        encoding="utf-8",
    )


def test_native_audit_passes_and_records_evidence(tmp_path: Path) -> None:
    root = tmp_path / "good"
    root.mkdir()
    _good_app(root)
    project = _project(root)

    report = accessibility.generate(project, "verification")

    assert report["ok"], report["errors"]
    assert report["status"] == "passed"
    assert report["engine"] == "native"
    assert report["blocking"] == 0
    assert report["counts"]["critical"] == 0
    assert Path(report["artifacts"]["a11y_report"]).exists()
    assert accessibility.latest(project, "verification")["status"] == "passed"

    entries = accessibility.record(project, "verification", report)
    assert entries[0]["kind"] == "accessibility"
    assert entries[0]["exit_code"] == 0
    assert project["stages"]["verification"]["last_accessibility"]["ok"] is True


def test_critical_violations_block_verification_and_gate(tmp_path: Path) -> None:
    root = tmp_path / "bad"
    root.mkdir()
    _bad_app(root)
    project = _project(root)

    report = accessibility.generate(project, "verification")

    assert report["status"] == "failed"
    assert report["ok"] is False
    assert report["blocking"] >= 1
    ids = {row["id"] for row in report["violations"]}
    assert {"image-alt", "button-name", "link-name", "label"} <= ids

    checked = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []}, accessibility=report
    )
    assert checked["ok"] is False
    assert any("accessibility gate failed" in error for error in checked["errors"])

    with pytest.raises(ForgeError) as exc:
        accessibility.require(project, "verification")
    assert exc.value.code == "accessibility"


def test_fail_on_serious_promotes_noncritical_findings(tmp_path: Path) -> None:
    root = tmp_path / "serious"
    root.mkdir()
    (root / "index.html").write_text(
        """
<!doctype html>
<html lang="en">
<head><title>Serious</title></head>
<body><main><h1>Serious</h1><p style="color:#eeeeee">Low contrast.</p></main></body>
</html>
""",
        encoding="utf-8",
    )
    project = _project(root)

    default = accessibility.generate(project, "verification")
    strict = accessibility.generate(project, "verification", fail_on=["serious"])

    assert default["status"] == "passed"
    assert strict["status"] == "failed"
    assert strict["blocking"] >= 1


def test_accessibility_skips_without_app(tmp_path: Path) -> None:
    report = accessibility.generate(_project(tmp_path), "build")
    assert report["ok"] is True
    assert report["status"] == "skipped"
    assert report["blocking"] == 0


def test_accessibility_plan_detects_static_app(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = stacks.accessibility_plan(tmp_path)
    assert plan["applicable"] is True
    assert plan["standard"] == "WCAG 2.2 AA"
    assert plan["url"] == "http://127.0.0.1:4173"


def test_invalid_rules_file_returns_error(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "accessibility.json").write_text(
        json.dumps({"fail_on": ["blocker"], "engine": "unknown"}),
        encoding="utf-8",
    )
    report = accessibility.generate(_project(tmp_path), "build")
    assert report["status"] == "error"
    assert report["ok"] is False
    assert any("unknown accessibility impact" in error for error in report["errors"])
    assert any("engine must be" in error for error in report["errors"])
