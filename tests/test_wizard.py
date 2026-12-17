from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import Forge
from forge import autonomy, policy, security, wizard
from forge import evidence as evidence_store
from forge.core import ForgeError, read_json
from forge.state import save_project


def write_manifest(root: Path, steps: list[dict]) -> None:
    (root / "human-steps.json").write_text(
        json.dumps({"schema_version": 1, "steps": steps}, indent=2),
        encoding="utf-8",
    )


def load_project(root: Path) -> dict:
    data = read_json(root / ".forge" / "project.json", None)
    assert isinstance(data, dict)
    return data


def prepare_intake_gate(forge: Forge, root: Path) -> None:
    approved = forge.run(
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
        "tester",
    )
    assert approved["ok"] is True
    evidence_file = root / "evidence.json"
    evidence_file.write_text(
        json.dumps(
            {
                "command": "pytest",
                "exit_code": 0,
                "stdout": "ok",
                "kind": "validation",
                "artifact_hashes": [],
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


def test_wizard_catalog_manifest_status_and_runbook(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    write_manifest(
        root,
        [
            {
                "id": "github-access",
                "template": "github-auth",
                "stages": ["release"],
            },
            {
                "id": "domain-check",
                "title": "Confirm domain ownership",
                "category": "infrastructure",
                "stages": ["production"],
                "why_human": "Only the domain owner can sign in to the registrar",
                "runbook": ["Sign in to the registrar", "Confirm DNS records"],
            },
            {
                "id": "deploy-key",
                "title": "Deployment key and kubeconfig",
                "category": "credentials",
                "stages": ["release"],
                "env": ["DEPLOY_TOKEN"],
                "files": ["deploy/kubeconfig.yaml"],
            },
        ],
    )
    catalog = forge.run("wizard", "--path", str(root), "--action", "catalog")
    built_in = {row["id"] for row in catalog["built_in"]}
    assert {
        "github-auth",
        "cloud-credentials",
        "deployment-target",
        "domain-dns",
        "database",
        "payment-provider",
        "messaging-oauth",
    } <= built_in
    assert [row["id"] for row in catalog["manifest_steps"]] == [
        "github-access",
        "domain-check",
        "deploy-key",
    ]
    assert catalog["manifest_path"].endswith("human-steps.json")

    status = forge.run("wizard", "--path", str(root), "--action", "status")
    assert status["action"] == "status"
    assert status["counts"]["total"] == 3
    assert status["counts"]["pending"] == 3
    assert [row["status"] for row in status["steps"]] == ["pending"] * 3
    assert status["steps"][1]["runbook"] == [
        "Sign in to the registrar",
        "Confirm DNS records",
    ]

    runbook = forge.text(
        "wizard",
        "--path",
        str(root),
        "--action",
        "runbook",
        "--step",
        "github-access",
    )
    assert "Human-only step" in runbook.stdout
    assert "GITHUB_TOKEN" in runbook.stdout
    assert "never" in runbook.stdout.lower()
    assert "forge wizard" in runbook.stdout
    all_runbook = forge.run("wizard", "--path", str(root), "--action", "runbook")
    assert all_runbook["count"] == 3
    assert "Confirm domain ownership" in all_runbook["markdown"]

    audit = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "audit",
        "--stage",
        "release",
        ok=False,
    )
    assert audit["_returncode"] == 2
    assert audit["ok"] is False
    assert [row["step"] for row in audit["blockers"]] == [
        "github-access",
        "deploy-key",
    ]
    added = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "add",
        "--template",
        "cloud-credentials",
        "--id",
        "cloud-setup",
        "--stage",
        "release",
    )
    assert added["step"]["id"] == "cloud-setup"
    assert added["step"]["template"] == "cloud-credentials"
    assert added["step"]["source"] == "builtin"
    assert added["step"]["stages"] == ["release"]
    assert added["step"]["env"] == ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"]
    assert added["step"]["status"] == "pending"


def test_wizard_hidden_configure_writes_env_local_without_leaking_secret(
    forge: Forge, project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    write_manifest(
        root,
        [
            {
                "id": "github-access",
                "template": "github-auth",
                "stages": ["release"],
            }
        ],
    )
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    data = load_project(root)
    prompts: list[str] = []
    secret = "AKIA" + "B7K9M2Q4R8T1V3X5"

    def fake_prompt(message: str) -> str:
        prompts.append(message)
        return secret

    configured = wizard.configure(data, "github-access", prompt_func=fake_prompt, reviewer="alice")
    assert prompts == ["GITHUB_TOKEN (hidden): "]
    assert configured["captured"] == ["GITHUB_TOKEN"]
    assert configured["env_file"] == ".env.local"
    env_text = (root / ".env.local").read_text(encoding="utf-8")
    assert "GITHUB_TOKEN=" in env_text
    assert secret in env_text
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".env.local" in gitignore.splitlines()
    assert secret not in json.dumps(configured)
    assert secret not in json.dumps(data)
    assert configured["step"]["status"] == "in_progress"
    assert configured["step"]["checks"]["env"]["GITHUB_TOKEN"] is True
    assert configured["step"]["checks"]["manual_required"] is False

    completed = wizard.complete(data, "github-access", "alice")
    assert completed["step"]["status"] == "completed"
    assert completed["step"]["completed_by"] == "alice"
    assert completed["step"]["checks"]["presence_ok"] is True
    entries = wizard.record_evidence(data, completed["step"], "complete")
    assert entries and all(row["kind"] == "human-step" for row in entries)
    report = wizard.audit(data, "release", write=True)
    assert report["ok"] is True
    assert secret not in json.dumps(data)
    assert secret not in json.dumps(report)
    assert secret not in json.dumps(entries)
    assert secret not in (root / ".forge" / "wizard" / "report.json").read_text(encoding="utf-8")
    events = (root / ".forge" / "events.jsonl").read_text(encoding="utf-8")
    assert secret not in events
    secret_scan = security.scan(
        {"id": "demo", "root": str(root)}, "build", controls=("secret",), write=False
    )
    assert secret_scan["ok"] is True, secret_scan["findings"]

    noninteractive = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "configure",
        "--step",
        "github-access",
        ok=False,
        stdin="",
    )
    assert noninteractive["code"] == "wizard_interactive"


def test_wizard_manual_ack_skip_block_and_manifest_validation(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    write_manifest(
        root,
        [
            {
                "id": "owner-review",
                "title": "Confirm domain ownership",
                "category": "infrastructure",
                "stages": ["intake"],
                "why_human": "Owner must confirm the registrar account",
            }
        ],
    )
    pending = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "audit",
        "--stage",
        "intake",
        ok=False,
    )
    assert pending["_returncode"] == 2
    assert pending["blockers"][0]["code"] == "pending"

    no_reviewer = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "complete",
        "--step",
        "owner-review",
        ok=False,
    )
    assert no_reviewer["code"] == "wizard_reviewer"
    completed = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "complete",
        "--step",
        "owner-review",
        "--reviewer",
        "alice",
    )
    assert completed["step"]["status"] == "completed"
    assert completed["step"]["checks"]["manual_required"] is True
    assert completed["step"]["completed_by"] == "alice"
    assert completed["evidence"][0]["kind"] == "human-step"
    assert (
        forge.run(
            "wizard",
            "--path",
            str(root),
            "--action",
            "audit",
            "--stage",
            "intake",
        )["ok"]
        is True
    )

    for action in ("skip", "block"):
        missing_reason = forge.run(
            "wizard",
            "--path",
            str(root),
            "--action",
            action,
            "--step",
            "owner-review",
            "--reviewer",
            "alice",
            ok=False,
        )
        assert missing_reason["code"] == "wizard_reason"
    blocked = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "block",
        "--step",
        "owner-review",
        "--reviewer",
        "alice",
        "--reason",
        "Waiting for registrar support",
    )
    assert blocked["step"]["status"] == "blocked"
    blocked_audit = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "audit",
        "--stage",
        "intake",
        ok=False,
    )
    assert blocked_audit["blockers"][0]["code"] == "blocked"
    skipped = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "skip",
        "--step",
        "owner-review",
        "--reviewer",
        "alice",
        "--reason",
        "Prototype uses a documented placeholder",
    )
    assert skipped["step"]["status"] == "skipped"
    skipped_audit = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "audit",
        "--stage",
        "intake",
    )
    assert skipped_audit["ok"] is True
    assert skipped_audit["warnings"][0]["code"] == "skipped"

    write_manifest(
        root,
        [
            {
                "id": "bad",
                "template": "does-not-exist",
                "stages": ["intake"],
            }
        ],
    )
    invalid = forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "audit",
        "--stage",
        "intake",
        ok=False,
    )
    assert invalid["_returncode"] == 2
    assert invalid["ok"] is False
    assert invalid["blockers"][0]["code"] == "manifest"
    assert "unknown template" in invalid["errors"][0]


def test_wizard_checks_env_and_file_presence_without_env_file(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    write_manifest(
        root,
        [
            {
                "id": "deploy-key",
                "title": "Deployment key",
                "stages": ["release"],
                "env": ["DEPLOY_KEY"],
                "files": ["deploy/kubeconfig.yaml"],
            }
        ],
    )
    (root / "deploy").mkdir()
    (root / "deploy" / "kubeconfig.yaml").write_text("apiVersion: v1\n", encoding="utf-8")
    secret = "env-secret-value-abc"
    monkeypatch.delenv("DEPLOY_KEY", raising=False)
    data = load_project(root)
    with pytest.raises(ForgeError) as missing_env:
        wizard.complete(data, "deploy-key", "alice")
    assert missing_env.value.code == "wizard_checks"
    assert "DEPLOY_KEY" in str(missing_env.value)
    monkeypatch.setenv("DEPLOY_KEY", secret)
    result = wizard.complete(data, "deploy-key", "alice")
    assert result["step"]["status"] == "completed"
    assert result["step"]["checks"]["env"] == {"DEPLOY_KEY": True}
    assert result["step"]["checks"]["files"] == {"deploy/kubeconfig.yaml": True}
    assert not (root / ".env.local").exists()
    assert secret not in json.dumps(data)
    assert secret not in json.dumps(result)
    assert wizard.audit(data, "release")["ok"] is True

    (root / "deploy" / "kubeconfig.yaml").unlink()
    missing = wizard.audit(data, "release")
    assert missing["ok"] is False
    assert missing["blockers"][0]["code"] == "checks_failed"
    assert "deploy/kubeconfig.yaml" in missing["blockers"][0]["missing"]
    with pytest.raises(ForgeError) as exc:
        wizard.complete(data, "deploy-key", "alice")
    assert exc.value.code == "wizard_checks"


def test_wizard_blocks_gate_verify_and_autonomy_and_is_denied_to_agents(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    prepare_intake_gate(forge, root)
    write_manifest(
        root,
        [
            {
                "id": "owner-review",
                "title": "Owner confirms credentials",
                "category": "credentials",
                "stages": ["intake"],
            }
        ],
    )
    blocked = forge.run(
        "gate", "--path", str(root), "--stage", "intake", "--action", "pass", ok=False
    )
    assert blocked["code"] == "wizard_gate"
    assert "human-only steps blocked" in blocked["error"]
    forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "complete",
        "--step",
        "owner-review",
        "--reviewer",
        "alice",
    )
    passed = forge.run("gate", "--path", str(root), "--stage", "intake", "--action", "pass")
    assert passed["approval_id"]
    data = load_project(root)
    verification = evidence_store.verify_gate(data, "intake")
    assert verification["ok"] is True, verification["errors"]
    assert verification["wizard"]["ok"] is True

    forge.run(
        "wizard",
        "--path",
        str(root),
        "--action",
        "block",
        "--step",
        "owner-review",
        "--reviewer",
        "alice",
        "--reason",
        "Credential rotation in progress",
    )
    data = load_project(root)
    loop = evidence_store.verify_gate(data, "intake")
    assert loop["ok"] is False
    assert any("human-only steps blocked" in error for error in loop["errors"])
    decision = policy.check_command(data, ["forge", "wizard", "--action", "complete"])
    assert decision["allowed"] is False

    auto_root = forge.projects / "wizard_auto"
    forge.run(
        "idea",
        "A project with a human setup step",
        "--name",
        "wizard_auto",
        "--root",
        str(auto_root),
    )
    write_manifest(
        auto_root,
        [
            {
                "id": "owner-setup",
                "title": "Owner completes domain setup",
                "category": "infrastructure",
                "stages": ["intake"],
            }
        ],
    )
    auto_project = load_project(auto_root)
    auto = autonomy.sync(auto_project)
    human_steps = [row for row in auto["steps"] if row["kind"] == "human"]
    assert human_steps
    human_id = human_steps[0]["id"]
    for row in auto["steps"]:
        if row["id"] == human_id:
            break
        row["status"] = "complete"
    save_project(auto_project)
    paused = forge.run(
        "run",
        "--path",
        str(auto_root),
        "--action",
        "approve",
        "--step",
        human_id,
        "--reviewer",
        "alice",
    )
    assert paused["execution"] == "human"
    assert paused["step"]["status"] == "awaiting_human"
    assert "Human-only" in paused["message"]
    assert paused["steps"][0]["id"] == "owner-setup"
