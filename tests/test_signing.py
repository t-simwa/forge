from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import artifacts, deploy, evidence, signing
from forge.core import ForgeError, digest


def _signed_project(forge: Forge, name: str = "signed", strict: bool = False) -> Path:
    forge.env["FORGE_SIGNING_KEY"] = "test-signing-key"
    if strict:
        forge.env["FORGE_SIGNING_REQUIRE"] = "1"
    root = forge.projects / name
    forge.run("idea", "A signed workspace product", "--name", name, "--root", str(root))
    return root


def _read_events(root: Path) -> list[dict[str, Any]]:
    path = root / ".forge" / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _write_events(root: Path, rows: list[dict[str, Any]]) -> None:
    path = root / ".forge" / "events.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def test_signed_event_chain_verifies_and_detects_tampering(
    forge: Forge,
) -> None:
    root = _signed_project(forge, "signed_chain")
    events = _read_events(root)
    assert events
    assert all(row["signature"]["alg"] == "hmac-sha256" for row in events)
    assert {row["signature"]["key_id"] for row in events} == {signing.key_id("test-signing-key")}

    verified = forge.run("verify", "--path", str(root))
    assert verified["ok"] is True
    assert verified["chain"]["ok"] is True
    assert verified["chain"]["signed"] == len(events)
    assert verified["chain"]["unsigned"] == 0
    assert verified["chain"]["required"] is False
    assert verified["approvals"]["ok"] is True
    assert verified["signing"]["key_configured"] is True
    assert verified["signing"]["key_id"] == signing.key_id("test-signing-key")
    assert "test-signing-key" not in json.dumps(verified)

    tampered = [dict(row) for row in events]
    tampered[0] = {**tampered[0], "signature": {**tampered[0]["signature"], "value": "0" * 64}}
    _write_events(root, tampered)
    tamper_result = forge.run("verify", "--path", str(root), ok=False)
    assert tamper_result["_returncode"] == 2
    assert tamper_result["chain"]["ok"] is False
    assert "signature" in tamper_result["chain"]["error"]

    reforged = [dict(row) for row in events]
    reforged[0] = json.loads(json.dumps(reforged[0]))
    reforged[0]["payload"]["tampered"] = True
    body = {key: value for key, value in reforged[0].items() if key not in ("hash", "signature")}
    reforged[0]["hash"] = digest(body)
    _write_events(root, reforged)
    forged_result = forge.run("verify", "--path", str(root), ok=False)
    assert forged_result["_returncode"] == 2
    assert forged_result["chain"]["ok"] is False
    assert "signature is invalid" in forged_result["chain"]["error"]


def test_signing_is_optional_for_legacy_and_strict_mode_requires_signatures(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    legacy = forge.run("verify", "--path", str(root))
    assert legacy["ok"] is True
    assert legacy["chain"]["unsigned"] > 0
    assert legacy["chain"]["signed"] == 0
    assert legacy["signing"]["key_configured"] is False

    forge.env["FORGE_SIGNING_KEY"] = "late-signing-key"
    still_valid = forge.run("verify", "--path", str(root))
    assert still_valid["ok"] is True
    assert still_valid["chain"]["unsigned"] > 0
    assert still_valid["chain"]["signed"] == 0

    flagged = forge.run("verify", "--path", str(root), "--require-signatures", ok=False)
    assert flagged["_returncode"] == 2
    assert flagged["chain"]["ok"] is False
    assert flagged["chain"]["required"] is True
    assert "signature is missing" in flagged["chain"]["error"]
    assert flagged["approvals"]["required"] is True

    forge.env["FORGE_SIGNING_REQUIRE"] = "1"
    strict_fail = forge.run("verify", "--path", str(root), ok=False)
    assert strict_fail["_returncode"] == 2
    assert strict_fail["signing"]["require_signatures"] is True

    strict_root = _signed_project(forge, "strict_clean", strict=True)
    strict_ok = forge.run("verify", "--path", str(strict_root), ok=False)
    assert strict_ok["ok"] is True
    assert strict_ok["chain"]["required"] is True
    assert strict_ok["chain"]["signed"] > 0
    assert strict_ok["chain"]["unsigned"] == 0


def test_strict_project_creation_fails_closed_without_key(forge: Forge) -> None:
    forge.env["FORGE_SIGNING_REQUIRE"] = "1"
    forge.env.pop("FORGE_SIGNING_KEY", None)
    root = forge.projects / "strict_missing_key"
    failed = forge.run(
        "idea",
        "Strict project without key",
        "--name",
        "Strict Missing Key",
        "--root",
        str(root),
        ok=False,
    )
    assert failed["_returncode"] != 0
    assert failed["code"] == "signing_key"
    assert not (root / ".forge" / "project.json").exists()


def test_strict_signing_requires_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FORGE_SIGNING_REQUIRE", "1")
    monkeypatch.delenv("FORGE_SIGNING_KEY", raising=False)
    with pytest.raises(ForgeError) as exc:
        signing.sign_record({"id": "apr_1"})
    assert exc.value.code == "signing_key"
    missing = signing.verify_record({"id": "apr_1"}, required=True)
    assert missing["ok"] is False
    assert "signature is missing" in missing["errors"][0]

    monkeypatch.delenv("FORGE_SIGNING_REQUIRE", raising=False)
    signed = signing.sign_record({"id": "apr_1"}, key="unit-key")
    assert signed["signature"]["alg"] == "hmac-sha256"
    assert signing.verify_record(signed, key="unit-key")["ok"] is True
    unavailable = signing.verify_record(signed)
    assert unavailable["ok"] is False
    assert "unavailable" in unavailable["errors"][0]
    wrong = signing.verify_record(signed, key="wrong-key")
    assert wrong["ok"] is False


def test_artifact_and_gate_approval_records_are_signed_and_tamper_checked(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORGE_SIGNING_KEY", "test-signing-key")
    root = _signed_project(forge, "signed_gate")
    created = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "intake",
        "--key",
        "project-brief",
        "--complete",
        "--register",
        "--approve",
        "--reviewer",
        "alice",
    )
    assert created["ok"] is True
    registry_path = root / ".forge" / "artifact-registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    approved = registry["artifacts"][0]["approved"]
    assert approved["signature"]["alg"] == "hmac-sha256"
    assert approved["artifact_id"] == registry["artifacts"][0]["id"]
    assert artifacts.audit({"root": str(root), "profile": "product"}, "intake")["ok"] is True

    evidence_file = root / "evidence.json"
    evidence_file.write_text(
        json.dumps(
            {
                "command": "forge artifact audit --stage intake",
                "exit_code": 0,
                "stdout": "artifact audit passed",
                "kind": "artifact-audit",
            }
        ),
        encoding="utf-8",
    )
    forge.run(
        "evidence",
        "--path",
        str(root),
        "--stage",
        "intake",
        "--file",
        str(evidence_file),
    )
    gate = forge.run(
        "gate",
        "--path",
        str(root),
        "--stage",
        "intake",
        "--action",
        "pass",
        "--reviewer",
        "tester",
    )
    approval_id = gate["approval_id"]
    project_path = root / ".forge" / "project.json"
    project_data = json.loads(project_path.read_text(encoding="utf-8"))
    approval = next(row for row in project_data["approvals"] if row["id"] == approval_id)
    assert approval["signature"]["alg"] == "hmac-sha256"
    assert evidence.validate_approval(project_data, approval_id)["ok"] is True

    original_registry = registry_path.read_text(encoding="utf-8")
    registry["artifacts"][0]["approved"]["by"] = "mallory"
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    tampered_registry = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "audit",
        "--stage",
        "intake",
        ok=False,
    )
    assert tampered_registry["stages"][0]["ok"] is False
    assert forge.run("verify", "--path", str(root), ok=False)["_returncode"] == 2
    registry_path.write_text(original_registry, encoding="utf-8")

    project_data["approvals"][0]["reviewer"] = "mallory"
    project_path.write_text(json.dumps(project_data, indent=2), encoding="utf-8")
    tampered_verify = forge.run("verify", "--path", str(root), ok=False)
    assert tampered_verify["_returncode"] == 2
    assert tampered_verify["approvals"]["ok"] is False
    assert any("signature" in error for error in tampered_verify["approvals"]["errors"])
    tampered_data = json.loads(project_path.read_text(encoding="utf-8"))
    gate_check = evidence.verify_gate(tampered_data, "intake")
    assert gate_check["ok"] is False
    assert any("signature" in error for error in gate_check["errors"])


def test_step_approval_is_signed_after_consumption_and_detects_replay_edit(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORGE_SIGNING_KEY", "test-signing-key")
    root = _signed_project(forge, "signed_step")
    step = forge.run("run", "--path", str(root), "--action", "next")["step"]
    result = forge.run(
        "run",
        "--path",
        str(root),
        "--action",
        "approve",
        "--step",
        step["id"],
        "--reviewer",
        "tester",
    )
    assert result["execution"] == "manual"
    assert result["step"]["approval"]["signature"]["alg"] == "hmac-sha256"
    project_data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    approval_id = result["step"]["approval"]["id"]
    approval = next(row for row in project_data["approvals"] if row["id"] == approval_id)
    assert approval["consumed_at"]
    assert evidence.validate_approval(project_data, approval_id, allow_consumed=True)["ok"] is True
    approval["consumed_at"] = None
    stale = evidence.validate_approval(project_data, approval_id, allow_consumed=True)
    assert stale["ok"] is False
    assert any("signature is invalid" in error for error in stale["errors"])


def _deploy_project(root: Path) -> dict[str, Any]:
    (root / ".forge").mkdir(parents=True, exist_ok=True)
    (root / "dist").mkdir(parents=True, exist_ok=True)
    (root / "dist" / "app.txt").write_text("artifact", encoding="utf-8")
    config = {
        "default_environment": "staging",
        "environments": {
            "staging": {
                "adapter": "command",
                "health_url": "http://127.0.0.1:9/health",
                "health_timeout": 1,
                "artifact": {"type": "file", "path": "dist/app.txt"},
                "command": ["python", "-c", "print('deployed')"],
            }
        },
    }
    (root / ".forge" / "deploy.json").write_text(json.dumps(config), encoding="utf-8")
    return {
        "id": "prj_signed_deploy",
        "slug": "signed-deploy",
        "name": "Signed Deploy",
        "root": str(root),
        "release": {"version": "1.0.0"},
        "deployments": [],
        "deployment_approvals": [],
    }


def test_deployment_approval_is_signed_resigned_and_tamper_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORGE_SIGNING_KEY", "deploy-signing-key")
    project = _deploy_project(tmp_path / "deploy_one")
    approval = deploy.approve(project, "staging", reviewer="alice")
    assert approval["signature"]["alg"] == "hmac-sha256"
    assert signing.verify_record(approval)["ok"] is True
    assert signing.verify_approvals(project)["ok"] is True
    approval["reviewer"] = "mallory"
    with pytest.raises(ForgeError) as tampered:
        deploy.run(project, "staging")
    assert tampered.value.code == "deploy_approval"
    assert "signature" in str(tampered.value)
    assert signing.verify_approvals(project)["ok"] is False

    revocable = _deploy_project(tmp_path / "deploy_revoke")
    approved = deploy.approve(revocable, "staging", reviewer="alice")
    deploy.revoke(revocable, "staging", approved["id"])
    assert approved["revoked_at"]
    assert signing.verify_record(approved)["ok"] is True
    assert signing.verify_approvals(revocable)["ok"] is True

    consumable = _deploy_project(tmp_path / "deploy_consume")
    consumed = deploy.approve(consumable, "staging", reviewer="alice")
    with pytest.raises(ForgeError) as failed_health:
        deploy.run(consumable, "staging")
    assert failed_health.value.code == "deploy_health"
    assert consumed["consumed_at"]
    assert consumed["deployment_id"]
    assert signing.verify_record(consumed)["ok"] is True
    assert signing.verify_approvals(consumable)["ok"] is True


def test_unsigned_approvals_fail_strict_verify(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "intake",
        "--key",
        "project-brief",
        "--complete",
        "--register",
        "--approve",
    )
    normal = forge.run("verify", "--path", str(root))
    assert normal["ok"] is True
    assert normal["approvals"]["unsigned"] >= 1
    assert normal["approvals"]["signed"] == 0
    assert normal["approvals"]["ok"] is True

    forge.env["FORGE_SIGNING_KEY"] = "strict-artifact-key"
    strict = forge.run("verify", "--path", str(root), "--require-signatures", ok=False)
    assert strict["_returncode"] == 2
    assert strict["approvals"]["ok"] is False
    assert any("signature is missing" in error for error in strict["approvals"]["errors"])
