from __future__ import annotations

import json
from pathlib import Path

from forge import browser, stacks, verification


def _project(root: Path) -> dict:
    return {
        "id": "prj_browser",
        "slug": "browser",
        "name": "Browser",
        "root": str(root),
    }


def _static_app(root: Path) -> None:
    (root / "index.html").write_text(
        """
<!doctype html>
<html><body>
<h1>Forge browser check</h1>
<button id="go" onclick="document.getElementById('out').textContent='Clicked'">Go</button>
<div id="out">Ready</div>
</body></html>
""",
        encoding="utf-8",
    )


def test_static_app_journey_records_evidence(tmp_path: Path) -> None:
    root = tmp_path / "static"
    root.mkdir()
    _static_app(root)
    journey = tmp_path / "journey.json"
    journey.write_text(
        json.dumps(
            {
                "steps": [
                    {"goto": "/"},
                    {"click": "#go"},
                    {"expect_text": "Clicked"},
                    {"screenshot": "main.png"},
                ]
            }
        ),
        encoding="utf-8",
    )
    project = _project(root)

    report = browser.generate(project, "verification", journey=str(journey))

    assert report["ok"], report["errors"]
    assert report["status"] == "passed"
    assert report["stack"] == "static"
    for key in ("trace", "console", "accessibility", "screenshot"):
        path = Path(report["artifacts"][key])
        assert path.exists(), key
        assert path.stat().st_size > 0, key
    console = json.loads(Path(report["artifacts"]["console"]).read_text(encoding="utf-8"))
    assert isinstance(console, list)
    assert report["console_errors"] == 0
    snapshot = json.loads(Path(report["artifacts"]["accessibility"]).read_text(encoding="utf-8"))
    assert "Forge browser check" in snapshot["snapshot"]

    entry = browser.record(project, "verification", report)
    assert entry["kind"] == "browser"
    assert entry["exit_code"] == 0
    assert browser.latest(project, "verification")["status"] == "passed"


def test_failed_assertion_blocks_verification(tmp_path: Path) -> None:
    root = tmp_path / "static"
    root.mkdir()
    _static_app(root)
    journey = tmp_path / "journey.json"
    journey.write_text(
        json.dumps({"steps": [{"goto": "/"}, {"expect_text": "Never rendered"}]}),
        encoding="utf-8",
    )
    project = _project(root)

    report = browser.generate(project, "verification", journey=str(journey))
    assert report["ok"] is False
    assert report["status"] == "failed"
    assert report["errors"]
    assert Path(report["artifacts"]["trace"]).exists()

    result = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []}, browser=report
    )
    assert result["ok"] is False
    assert any("browser verification failed" in error for error in result["errors"])


def test_browser_plan_detects_vite(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "scripts": {"dev": "vite"},
                "devDependencies": {"vite": "^5.0.0"},
            }
        ),
        encoding="utf-8",
    )
    plan = stacks.browser_plan(tmp_path)
    assert plan["stack"] == "node"
    assert plan["url"] == "http://127.0.0.1:5173"
    assert "--strictPort" in plan["start"]


def test_browser_skips_when_no_app(tmp_path: Path) -> None:
    report = browser.generate(_project(tmp_path), "build")
    assert report["ok"] is True
    assert report["status"] == "skipped"
    assert report["artifacts"] == {}
