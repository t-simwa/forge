from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import Forge
from forge import security, toolchain, verification
from forge.core import ForgeError, read_json


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_clean_project_passes_and_writes_json_and_sarif(tmp_path: Path) -> None:
    _write(tmp_path, "LICENSE", "MIT License\n")
    _write(tmp_path, "src/app.py", "print('ok')\n")
    report = security.scan({"id": "demo", "root": str(tmp_path)}, "build")
    assert report["ok"] is True
    assert report["blocked"] is False
    assert report["counts"] == {"critical": 0, "high": 0, "medium": 0, "low": 0}
    payload = json.loads(Path(report["reports"]["json"]).read_text(encoding="utf-8"))
    assert payload["ok"] is True
    sarif = json.loads(Path(report["reports"]["sarif"]).read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "forge-security"


def test_secret_and_sast_findings_block(tmp_path: Path) -> None:
    token = "AKIA" + "A" * 16
    _write(tmp_path, "src/config.py", f"AWS_KEY = '{token}'\n")
    _write(tmp_path, "src/danger.py", "def run(value):\n    return eval(value)\n")
    report = security.scan(
        {"id": "demo", "root": str(tmp_path)}, "build", controls=("secret", "sast")
    )
    assert report["ok"] is False
    assert report["blocked"] is True
    assert {row["control"] for row in report["findings"]} == {"secret", "sast"}
    assert all(row["evidence"] != token for row in report["findings"])


def test_sca_licence_and_iac_controls(tmp_path: Path) -> None:
    _write(tmp_path, "requirements.txt", "django==2.0.0\n")
    _write(tmp_path, "LICENSE", "GNU AFFERO GENERAL PUBLIC LICENSE\n")
    _write(tmp_path, "Dockerfile", "FROM python:3.12\nUSER root\n")
    report = security.scan(
        {"id": "demo", "root": str(tmp_path)}, "build", controls=("sca", "licence", "iac")
    )
    assert report["blocked"] is True
    controls = {row["control"] for row in report["findings"]}
    assert {"sca", "licence", "iac"} <= controls
    assert any(row["severity"] == "high" for row in report["findings"])


def test_control_aliases_and_unknown_controls(tmp_path: Path) -> None:
    _write(tmp_path, "LICENSE", "MIT License\n")
    report = security.scan({"id": "demo", "root": str(tmp_path)}, "build", controls=("license",))
    assert [row["id"] for row in report["controls"]] == ["licence"]
    with pytest.raises(ForgeError):
        security.scan({"id": "demo", "root": str(tmp_path)}, "build", controls=("nope",))


def test_record_security_replaces_stale_evidence(project: tuple[dict, Path]) -> None:
    data, root = project
    _write(root, "requirements.txt", "django==2.0.0\n")
    blocked = toolchain.security_scan(data, "build")
    toolchain.record_security(data, "build", blocked)
    assert [
        row["exit_code"] for row in data["stages"]["build"]["evidence"] if row["kind"] == "security"
    ] == [
        0,
        0,
        1,
        0,
        0,
    ]
    _write(root, "requirements.txt", "django==5.0\n")
    clean = toolchain.security_scan(data, "build")
    toolchain.record_security(data, "build", clean)
    assert [
        row["exit_code"] for row in data["stages"]["build"]["evidence"] if row["kind"] == "security"
    ] == [
        0,
        0,
        0,
        0,
        0,
    ]


def test_verification_blocks_high_security_findings() -> None:
    result = {"verdict": "pass", "critical": 0, "findings": []}
    blocked = verification.validate_result(
        result,
        {
            "ok": False,
            "blocked": True,
            "findings": [{"severity": "high", "control": "sca", "message": "vuln"}],
            "counts": {"high": 1},
            "reports": {},
        },
    )
    assert blocked["ok"] is False
    assert blocked["security"]["blocking"] == 1
    clean = verification.validate_result(
        result,
        {"ok": True, "blocked": False, "findings": [], "counts": {}, "reports": {}},
    )
    assert clean["ok"] is True


def test_cli_security_records_json_and_sarif(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    data = forge.run("security", "--path", str(root), "--stage", "build", "--record")
    assert data["ok"] is True
    assert Path(data["reports"]["json"]).exists()
    assert Path(data["reports"]["sarif"]).exists()
    state = read_json(root / ".forge" / "project.json")
    security_rows = [
        row for row in state["stages"]["build"]["evidence"] if row["kind"] == "security"
    ]
    assert len(security_rows) == 5
    assert all(row["exit_code"] == 0 for row in security_rows)
