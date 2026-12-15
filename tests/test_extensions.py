from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import artifacts, extensions
from forge.core import ForgeError


def _manifest(
    identifier: str = "acme.performance",
    kind: str = "extension",
    **overrides: Any,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": identifier,
        "name": "Performance pack",
        "version": "1.0.0",
        "kind": kind,
        "description": "Adds performance evidence to the build gate.",
        "requires": [],
        "tools": [],
        "permissions": {"commands": []},
        "artifacts": [{"stage": "build", "path": ".forge/performance/report.json"}],
        "evidence": [{"stage": "build", "kind": "performance"}],
        "gates": [],
        "settings": {},
    }
    manifest.update(overrides)
    return manifest


def _project(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / ".forge" / "extensions" / "catalog").mkdir(parents=True)
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    return {
        "id": "prj_ext",
        "slug": "ext",
        "name": "Extensions",
        "root": str(tmp_path),
        "current_stage": "build",
        "stage": "build",
        "stages": {"build": {"status": "active", "evidence": []}},
        "delivery": {"tasks": [{"id": "task_1", "status": "complete"}]},
        "extensions": {"installed": [], "requirements": {}, "settings": {}, "history": []},
    }


def _write(tmp_path: Path, manifest: dict[str, Any], name: str = "manifest.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_install_applies_requirements_and_audit(tmp_path: Path) -> None:
    project = _project(tmp_path)
    path = _write(tmp_path, _manifest())

    result = extensions.install(project, str(path))

    assert result["record"]["id"] == "acme.performance"
    requirements = extensions.status(project)["requirements"]["build"]
    assert requirements == {
        "required_artifacts": [".forge/performance/report.json"],
        "required_evidence": ["performance"],
    }
    blocked = extensions.audit(project, "build")
    assert not blocked["ok"]
    assert "extension requires artifact" in blocked["blockers"][0]

    (tmp_path / ".forge" / "performance").mkdir(parents=True)
    (tmp_path / ".forge" / "performance" / "report.json").write_text("{}", encoding="utf-8")
    project["stages"]["build"]["evidence"].append(
        {"kind": "performance", "exit_code": 0, "command": "forge performance"}
    )
    assert extensions.audit(project, "build")["ok"] is True


def test_gate_weakening_is_blocked(tmp_path: Path) -> None:
    project = _project(tmp_path)
    weakening = _manifest(gates=[{"stage": "build", "remove": ["security"]}])

    with pytest.raises(ForgeError) as failure:
        extensions.install(project, str(_write(tmp_path, weakening)))

    assert failure.value.code == "gate_weakening"
    assert not extensions.status(project)["installed"]


def test_upgrade_cannot_remove_existing_requirements(tmp_path: Path) -> None:
    project = _project(tmp_path)
    extensions.install(project, str(_write(tmp_path, _manifest(), "one.json")))
    weaker = _manifest(version="1.1.0", evidence=[], artifacts=[], gates=[])

    with pytest.raises(ForgeError) as failure:
        extensions.install(project, str(_write(tmp_path, weaker, "two.json")))

    assert failure.value.code == "gate_weakening"
    assert extensions.status(project)["installed"][0]["version"] == "1.0.0"


def test_remove_requires_force_and_blocks_dependents(tmp_path: Path) -> None:
    project = _project(tmp_path)
    base = _manifest("acme.base")
    child = _manifest("acme.child", requires=["acme.base"])
    extensions.install(project, str(_write(tmp_path, base, "base.json")))
    extensions.install(project, str(_write(tmp_path, child, "child.json")))

    with pytest.raises(ForgeError) as unforced:
        extensions.remove(project, "acme.base")
    assert unforced.value.code == "gate_weakening"

    with pytest.raises(ForgeError) as dependent:
        extensions.remove(project, "acme.base", force=True)
    assert dependent.value.code == "extension_dependency"


def test_composition_preserves_preset_and_overlay_requirements(tmp_path: Path) -> None:
    project = _project(tmp_path)
    preset = _manifest(
        "acme.regulated",
        kind="preset",
        evidence=[{"stage": "build", "kind": "security"}],
        artifacts=[],
        settings={"review": {"required": True}},
    )
    overlay = _manifest(
        "acme.project-overlay",
        kind="overlay",
        evidence=[],
        artifacts=[{"stage": "build", "path": "compliance/evidence.json"}],
        settings={"review": {"days": 30}},
    )
    extensions.install(project, str(_write(tmp_path, preset, "preset.json")))
    extensions.install(project, str(_write(tmp_path, overlay, "overlay.json")))

    requirements = extensions.status(project)["requirements"]["build"]
    assert requirements["required_evidence"] == ["security"]
    assert requirements["required_artifacts"] == ["compliance/evidence.json"]
    assert extensions.status(project)["settings"] == {"review": {"required": True, "days": 30}}


def test_missing_dependency_and_self_dependency_fail(tmp_path: Path) -> None:
    project = _project(tmp_path)
    missing = _manifest("acme.child", requires=["acme.missing"])
    with pytest.raises(ForgeError) as absent:
        extensions.install(project, str(_write(tmp_path, missing)))
    assert absent.value.code == "extension_dependency"

    itself = _manifest("acme.loop", requires=["acme.loop"])
    with pytest.raises(ForgeError) as loop:
        extensions.install(project, str(_write(tmp_path, itself, "loop.json")))
    assert loop.value.code == "extension_dependency"


def test_signature_roundtrip_and_tamper_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORGE_EXTENSION_KEY", "test-key")
    path = _write(tmp_path, _manifest())

    signed = extensions.sign_file(path)
    manifest, info = extensions.load_manifest(path, require_signature=True)
    assert signed["signature"]["alg"] == "hmac-sha256"
    assert info["signed"] is True

    manifest["name"] = "Tampered"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ForgeError) as failure:
        extensions.load_manifest(path, require_signature=True)
    assert failure.value.code == "extension_signature"


def test_catalog_reports_valid_and_invalid_entries(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    (catalog / "valid.json").write_text(json.dumps(_manifest()), encoding="utf-8")
    broken = _manifest("acme.broken")
    broken.pop("permissions")
    (catalog / "broken.json").write_text(json.dumps(broken), encoding="utf-8")

    result = extensions.catalog(None, catalog)

    assert result["ok"] is False
    assert any(row.get("ok") and row["id"] == "acme.performance" for row in result["entries"])
    assert any(
        (not row.get("ok")) and row["code"] == "extension_config" for row in result["entries"]
    )


def test_gate_ready_includes_extension_blockers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    extensions.install(project, str(_write(tmp_path, _manifest())))
    monkeypatch.setattr(
        artifacts,
        "audit",
        lambda *_args, **_kwargs: {
            "ok": True,
            "missing": 0,
            "stages": [{"stage": "build", "ok": True, "artifacts": []}],
        },
    )

    blocked = artifacts.gate_ready(project, "build")
    assert blocked["ok"] is False
    assert any("extension requires evidence" in row for row in blocked["blockers"])

    project["stages"]["build"]["evidence"].append(
        {"kind": "performance", "exit_code": 0, "command": "forge performance"}
    )
    (tmp_path / ".forge" / "performance").mkdir(parents=True)
    (tmp_path / ".forge" / "performance" / "report.json").write_text("{}", encoding="utf-8")
    assert artifacts.gate_ready(project, "build")["ok"] is True


def test_cli_install_and_list(forge: Forge, project: tuple[dict, Path], tmp_path: Path) -> None:
    _, root = project
    manifest = _write(tmp_path, _manifest())

    installed = forge.run(
        "extension",
        "install",
        "--path",
        str(root),
        "--source",
        str(manifest),
    )
    assert installed["record"]["id"] == "acme.performance"

    listed = forge.run("extension", "list", "--path", str(root))
    assert listed["installed"][0]["id"] == "acme.performance"
