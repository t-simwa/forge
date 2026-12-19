from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import artifacts, autonomy, card, github, supply_chain, ui
from forge.core import ForgeError, read_json
from forge.lifecycle import stage_def


def _write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _project_state(root: Path) -> dict[str, Any]:
    data = read_json(root / ".forge" / "project.json", None)
    data["root"] = str(root)
    return data


def _release_project(tmp_path: Path) -> dict[str, Any]:
    root = tmp_path / "project"
    (root / ".forge").mkdir(parents=True)
    return {
        "id": "prj_release_84",
        "slug": "release-84",
        "name": "Release 84",
        "profile": "standard",
        "root": str(root),
        "schema_version": 4,
        "current_stage": "release",
        "stages": {
            "release": {
                "status": "active",
                "research": {"status": "complete"},
                "answers": {},
                "gate_status": "open",
                "evidence": [],
            }
        },
    }


def test_84_update_settings_message_and_reserved_workers(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    state = _project_state(root)
    with pytest.raises(ForgeError) as approval_error:
        autonomy.update_settings(state, {"approval": "milestones"})
    assert approval_error.value.code == "settings"
    message = str(approval_error.value)
    assert "every_step" in message
    assert "milestones" not in message
    assert "none" not in message

    updated = autonomy.update_settings(state, {"workers": 4, "repair_attempts": 2})
    assert updated["workers"] == 4
    assert updated["repair_attempts"] == 2
    assert updated["execution"] == "serial"
    with pytest.raises(ForgeError) as worker_error:
        autonomy.update_settings(state, {"workers": 0})
    assert worker_error.value.code == "settings"
    assert "workers must be at least 1" in str(worker_error.value)

    presented = forge.run("run", "--path", str(root), "--action", "next")
    card_data = presented["card"]
    assert card_data["budget"]["workers_reserved"] is True
    assert card_data["budget"]["execution"] == "serial"
    rendered = forge.text("run", "--path", str(root), "--action", "next")
    assert rendered.returncode == 0, rendered.stderr
    assert "reserved; execution serial" in rendered.stdout


def test_84_ruleset_has_no_admin_bypass() -> None:
    payload = github._ruleset_payload()
    assert payload["bypass_actors"] == []
    rules = {row["type"]: row.get("parameters", {}) for row in payload["rules"]}
    assert "pull_request" in rules
    assert "verification_status" in rules or "required_status_checks" in rules
    assert rules["required_status_checks"]["required_status_checks"] == [{"context": "verify"}]


def test_84_publish_waits_for_gate_and_is_blocked_when_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _release_project(tmp_path)
    release = stage_def("release")

    original_verify = autonomy.evidence_store.verify_gate
    monkeypatch.setattr(
        autonomy.evidence_store,
        "verify_gate",
        lambda _project, _stage: {"ok": False, "errors": ["gate is not passed"]},
    )
    open_candidates = autonomy._candidates(project, release)
    open_keys = [row["key"] for row in open_candidates]
    assert "gate" in open_keys
    assert "publish" not in open_keys
    assert open_keys.index("gate") < open_keys.index("advance")

    monkeypatch.setattr(
        autonomy.evidence_store,
        "verify_gate",
        lambda _project, _stage: {"ok": True, "errors": []},
    )
    gated_candidates = autonomy._candidates(project, release)
    gated_keys = [row["key"] for row in gated_candidates]
    assert "publish" in gated_keys
    assert gated_keys.index("publish") < gated_keys.index("advance")
    assert "gate" not in gated_keys

    called = {"supply": 0, "publish": 0}
    monkeypatch.setattr(
        supply_chain,
        "require",
        lambda _project, _stage: called.__setitem__("supply", called["supply"] + 1) or {},
    )
    monkeypatch.setattr(
        autonomy.github,
        "publish",
        lambda *_args, **_kwargs: called.__setitem__("publish", called["publish"] + 1) or {},
    )
    monkeypatch.setattr(autonomy.evidence_store, "verify_gate", original_verify)
    monkeypatch.setattr(
        autonomy.evidence_store,
        "verify_gate",
        lambda _project, _stage: {"ok": True, "errors": []},
    )
    state = project["stages"]["release"]
    state["gate_status"] = "open"
    with pytest.raises(ForgeError) as open_gate:
        autonomy._execute_publish(project, {"id": "step_publish", "kind": "publish"}, release)
    assert open_gate.value.code == "release_gate"
    assert called == {"supply": 0, "publish": 0}

    state["gate_status"] = "pass"
    monkeypatch.setattr(
        autonomy.evidence_store,
        "verify_gate",
        lambda _project, _stage: {"ok": False, "errors": ["gate evidence packet is missing"]},
    )
    with pytest.raises(ForgeError) as stale_gate:
        autonomy._execute_publish(project, {"id": "step_publish", "kind": "publish"}, release)
    assert stale_gate.value.code == "release_gate"
    assert "not current" in str(stale_gate.value)
    assert called == {"supply": 0, "publish": 0}

    monkeypatch.setattr(
        autonomy.evidence_store,
        "verify_gate",
        lambda _project, _stage: {"ok": True, "errors": []},
    )
    monkeypatch.setattr(
        supply_chain, "require", lambda _project, _stage: {"assets": ["sbom.cdx.json"]}
    )

    def fake_publish(
        project_data: dict[str, Any],
        version: str,
        notes: str,
        assets: list[str] | None = None,
    ) -> dict[str, Any]:
        called["publish"] += 1
        assert version == "0.1.0"
        assert notes.startswith("# Release 84")
        assert assets == ["sbom.cdx.json"]
        return {"ok": True, "tag": "v0.1.0", "url": "https://github.com/acme/release-84"}

    monkeypatch.setattr(autonomy.github, "publish", fake_publish)
    result = autonomy._execute_publish(project, {"id": "step_publish", "kind": "publish"}, release)
    assert result["ok"] is True
    assert called["publish"] == 1
    assert project["release"]["published"] is True
    assert project["release"]["tag"] == "v0.1.0"


def test_84_machine_evidence_is_rejected_and_tools_stay_authoritative(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    state = _project_state(root)
    verification_keys = [row["key"] for row in artifacts.specs_for("verification", "product")]
    release_keys = [row["key"] for row in artifacts.specs_for("release", "product")]
    assert "junit" not in verification_keys
    assert "sbom" not in release_keys
    assert "verification-report" in verification_keys
    assert "release-notes" in release_keys

    for stage, key, kind in (
        ("verification", "junit", "junit"),
        ("release", "sbom", "cyclonedx"),
    ):
        with pytest.raises(ForgeError) as scaffold_error:
            artifacts.scaffold(state, stage, key, complete=True)
        assert scaffold_error.value.code == "artifact_generated"
        assert kind in str(scaffold_error.value)
        missing_source = root / f"{key}-input.txt"
        missing_source.write_text("<placeholder/>", encoding="utf-8")
        with pytest.raises(ForgeError) as add_error:
            artifacts.add_artifact(state, stage, key, missing_source)
        assert add_error.value.code == "artifact_generated"
        cli = forge.run(
            "artifact",
            "--path",
            str(root),
            "--action",
            "scaffold",
            "--stage",
            stage,
            "--key",
            key,
            ok=False,
        )
        assert cli["_returncode"] == 2
        assert cli["code"] == "artifact_generated"

    for kind, payload, filename in (
        ("junit", "<testsuites><testsuite tests='1'/></testsuites>", "fake.xml"),
        (
            "cyclonedx",
            json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "components": []}),
            "fake.json",
        ),
        (
            "sarif",
            json.dumps({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "fake"}}}]}),
            "fake.sarif",
        ),
    ):
        path = root / filename
        path.write_text(payload, encoding="utf-8")
        validation = artifacts.validate_content(path, {"kind": kind}, draft=False)
        assert validation["ok"] is False
        assert any("generated by tools" in item for item in validation["errors"])

    assert "sbom.cdx.json" in supply_chain.ARTIFACT_NAMES.values()
    assert "junit.xml" in supply_chain.ARTIFACT_NAMES.values()


def test_84_approval_card_previews_diff_commands_artifacts_and_environment(
    project: tuple[dict, Path],
) -> None:
    _, root = project
    state = _project_state(root)
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "config", "user.email", "dev@example.com"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Dev"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    (root / "note.txt").write_text("before\n", encoding="utf-8")
    subprocess.run(["git", "add", "note.txt"], cwd=root, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True, text=True
    )
    (root / "note.txt").write_text("after\n", encoding="utf-8")

    settings = autonomy.settings()
    settings["workers"] = 3
    implementation_step = {
        "id": "stp_impl",
        "stage": "build",
        "key": "implementation",
        "kind": "implementation",
        "title": "Implement tasks",
        "detail": "Build feature",
        "status": "awaiting_approval",
        "workspace": str(root / ".forge" / "autonomy" / "stp_impl"),
    }
    state["delivery"] = {
        "tasks": [
            {
                "id": "task_1",
                "title": "Build feature",
                "status": "pending",
                "validation": "python -m pytest tests/test_feature.py -q",
                "files": ["src/feature.py"],
            }
        ]
    }
    impl_card = card.build(state, implementation_step, [implementation_step], settings)
    preview = impl_card["preview"]
    assert preview["diff"]["patch"]
    assert "note.txt" in preview["diff"]["patch"]
    assert preview["diff"]["command"].endswith(implementation_step["id"])
    assert preview["commands"] == ["python -m pytest tests/test_feature.py -q"]
    assert any(
        row["path"] == "src/feature.py" and row["kind"] == "source file"
        for row in preview["artifacts"]
    )
    assert preview["environment"]["root"] == str(root)
    assert preview["environment"]["stage"] == "build"
    assert preview["environment"]["executor"] == settings["executor"]
    assert preview["environment"]["execution"] == "serial"
    assert preview["environment"]["repository"]["visibility"] == settings["github"]
    assert preview["environment"]["branch"]
    assert preview["environment"]["commit"]
    rendered_impl = card.render(impl_card)
    assert "COMMANDS" in rendered_impl
    assert "ARTIFACTS" in rendered_impl
    assert "ENVIRON" in rendered_impl
    assert "DIFF       preview" in rendered_impl

    artifact_step = {
        "id": "stp_artifacts",
        "stage": "verification",
        "key": "artifacts",
        "kind": "artifacts",
        "title": "Author Verification artifacts",
        "detail": "Write required artifact",
        "status": "awaiting_approval",
        "workspace": str(root / ".forge" / "autonomy" / "stp_artifacts"),
    }
    artifacts_card = card.build(state, artifact_step, [artifact_step], settings)
    artifact_preview = artifacts_card["preview"]["artifacts"]
    assert any(
        row["path"] == ".forge/artifacts/verification/verification-report"
        and row["action"] == "author, validate and approve"
        for row in artifact_preview
    )
    assert not any(row["kind"] in {"junit", "cyclonedx", "sarif"} for row in artifact_preview)

    publish_step = {
        "id": "stp_publish",
        "stage": "release",
        "key": "publish",
        "kind": "publish",
        "title": "Publish the gated release",
        "detail": "After gate pass",
        "status": "awaiting_approval",
        "workspace": str(root / ".forge" / "autonomy" / "stp_publish"),
    }
    publish_card = card.build(state, publish_step, [publish_step], settings)
    publish_preview = publish_card["preview"]
    assert any("gh release create" in command for command in publish_preview["commands"])
    assert any("verify release gate" in command for command in publish_preview["commands"])
    assert any(
        row["path"] == ".forge/release/evidence/sbom.cdx.json"
        and row["kind"] == "tool-generated release evidence"
        for row in publish_preview["artifacts"]
    )
    assert publish_preview["environment"]["release"]["version"] == "0.1.0"
    assert "card.preview" in ui.DASHBOARD


def test_84_sync_read_only_status_does_not_save_project(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    project_path = root / ".forge" / "project.json"
    before = project_path.read_bytes()
    view = forge.run("run", "--path", str(root), "--action", "status")
    assert project_path.read_bytes() == before
    step_id = view["current_step"]["id"]
    second = forge.run("run", "--path", str(root), "--action", "status")
    assert second["current_step"]["id"] == step_id
    assert project_path.read_bytes() == before

    loaded = _project_state(root)
    loaded_snapshot = json.loads(json.dumps(loaded))
    status = ui.status_view(loaded)
    assert status["autonomy"]["current_step"]["id"] == step_id
    assert loaded == loaded_snapshot
    assert project_path.read_bytes() == before

    view_state = _project_state(root)
    view_snapshot = json.loads(json.dumps(view_state))
    runbook = autonomy.view(view_state)
    assert runbook["current_step"]["id"] == step_id
    assert view_state == view_snapshot

    presented = forge.run("run", "--path", str(root), "--action", "next")
    assert presented["step"]["id"] == step_id
    assert project_path.read_bytes() != before
    after_next = project_path.read_bytes()
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True, text=True)
    reviewed = forge.run("review", "diff", "--path", str(root), "--step", step_id)
    assert reviewed["view"] == "diff"
    assert project_path.read_bytes() == after_next
