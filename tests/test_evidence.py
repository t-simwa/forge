from __future__ import annotations

import json
import subprocess
from pathlib import Path

from conftest import Forge
from forge import evidence
from forge.core import read_json


def _project(root: Path) -> dict:
    return read_json(root / ".forge" / "project.json")


def _add_intake_artifact(forge: Forge, root: Path) -> Path:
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
    rows = forge.run("artifact", "--path", str(root), "--action", "list", "--stage", "intake")
    return Path(rows["artifacts"][0]["path"])


def _evidence(forge: Forge, root: Path) -> None:
    payload = root / "evidence.json"
    payload.write_text(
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
        str(payload),
    )


def test_gate_creates_bound_packet_and_detects_changed_artifact(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    artifact = _add_intake_artifact(forge, root)
    _evidence(forge, root)
    result = forge.run(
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
    assert result["packet_id"]
    assert result["approval_id"]
    data = _project(root)
    state = data["stages"]["intake"]
    assert state["gate"]["reviewer"] == "tester"
    assert state["gate"]["packet_id"] == result["packet_id"]
    assert evidence.verify_gate(data, "intake")["ok"] is True
    artifact.write_text(artifact.read_text(encoding="utf-8") + "\nchanged", encoding="utf-8")
    binding = evidence.verify_gate(data, "intake")
    assert binding["ok"] is False
    assert any("artifact set changed" in row for row in binding["errors"])


def test_approval_expiry_and_single_use(project: tuple[dict, Path]) -> None:
    _, root = project
    data = _project(root)
    packet = evidence.build_packet(data, "intake")
    expired = evidence.issue_approval(data, "intake", packet, "tester", "test", ttl_minutes=-1)
    assert evidence.validate_approval(data, expired["id"])["ok"] is False
    approval = evidence.issue_approval(data, "intake", packet, "tester", "test", ttl_minutes=30)
    evidence.consume_approval(data, approval["id"])
    assert evidence.validate_approval(data, approval["id"])["ok"] is False
    assert evidence.validate_approval(data, approval["id"], allow_consumed=True)["ok"] is True


def test_step_approval_creates_consumed_packet(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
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
    data = _project(root)
    step_state = next(row for row in data["autonomy"]["steps"] if row["id"] == step["id"])
    approval = next(row for row in data["approvals"] if row["id"] == step_state["approval"]["id"])
    assert approval["reviewer"] == "tester"
    assert approval["consumed_at"]
    assert Path(step_state["approval"]["packet_path"]).exists()


def test_packet_rejects_changed_check_command_and_extra_checks(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    _add_intake_artifact(forge, root)
    _evidence(forge, root)
    data = _project(root)
    packet = evidence.build_packet(data, "intake")
    assert evidence.verify_packet(data, packet)["ok"] is True
    state = data["stages"]["intake"]
    state["evidence"][0]["command"] = "forge artifact audit --stage release"
    binding = evidence.verify_packet(data, packet)
    assert binding["ok"] is False
    assert any("check command changed" in row for row in binding["errors"])

    state["evidence"].append(
        {
            "id": "chk_added",
            "command": "forge artifact audit --stage intake",
            "exit_code": 0,
            "kind": "artifact-audit",
        }
    )
    binding = evidence.verify_packet(data, packet)
    assert binding["ok"] is False
    assert any("check added after packet" in row for row in binding["errors"])


def test_packet_rejects_stale_commit(project: tuple[dict, Path]) -> None:
    _, root = project
    for command in (
        ["git", "init", "-b", "main"],
        ["git", "config", "user.name", "Forge Test"],
        ["git", "config", "user.email", "forge@example.test"],
    ):
        subprocess.run(command, cwd=root, check=True, capture_output=True)
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial", "--no-gpg-sign"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    data = _project(root)
    packet = evidence.build_packet(data, "intake")
    (root / "README.md").write_text("# Demo changed\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "change", "--no-gpg-sign"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    binding = evidence.verify_packet(data, packet)
    assert binding["ok"] is False
    assert any("commit changed" in row for row in binding["errors"])
