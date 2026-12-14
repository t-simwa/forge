from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge import github
from forge.core import ForgeError


def _result(command: list[str], ok: bool = True, stdout: str = "") -> dict:
    return {
        "command": " ".join(command),
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "stdout": stdout,
        "stderr": "" if ok else "failed",
        "at": "2026-12-10T00:00:00Z",
    }


def test_release_history_skips_failed_releases_and_finds_previous() -> None:
    project = {
        "release": {"version": "1.2.0"},
        "releases": [
            {"version": "1.0.0", "tag": "v1.0.0", "ok": True},
            {"version": "1.1.0", "tag": "v1.1.0", "ok": False},
            {"version": "1.2.0", "tag": "v1.2.0", "ok": True},
            {"version": "1.2.0", "tag": "v1.2.0", "ok": True},
        ],
    }

    history = github.release_history(project)

    assert [row["version"] for row in history] == ["1.0.0", "1.2.0"]
    assert github.previous_release(project, "1.2.0")["version"] == "1.0.0"


def test_ruleset_requires_pr_review_verify_and_merge_queue() -> None:
    payload = github._ruleset_payload()
    rules = {rule["type"]: rule.get("parameters", {}) for rule in payload["rules"]}

    assert payload["bypass_actors"] == []
    assert rules["pull_request"]["required_approving_review_count"] == 1
    assert rules["pull_request"]["require_last_push_approval"] is True
    assert rules["required_status_checks"]["required_status_checks"] == [{"context": "verify"}]
    assert rules["merge_queue"]["merge_method"] == "SQUASH"
    assert rules["merge_queue"]["grouping_strategy"] == "ALLGREEN"


def test_apply_ruleset_updates_existing_ruleset(project, monkeypatch) -> None:
    data, root = project
    calls: list[list[str]] = []

    def fake_run(command: list[str], cwd: Path, **kwargs) -> dict:
        calls.append(command)
        if command[:3] == ["gh", "api", "repos/acme/demo/rulesets"]:
            return _result(
                command, stdout=json.dumps([{"id": 42, "name": "forge-main-protection"}])
            )
        return _result(command)

    data["repository"] = {"owner": "acme", "name": "demo"}
    monkeypatch.setattr(github, "run", fake_run)

    result = github._apply_ruleset(data)

    assert result["ok"] is True
    assert result["updated"] is True
    assert any(command[:3] == ["gh", "api", "--method"] and "PUT" in command for command in calls)
    assert not any("POST" in command for command in calls)
    assert (root / ".forge" / "github" / "ruleset.json").exists()


def test_prepare_repository_only_bootstraps_main_once(project, monkeypatch) -> None:
    data, _root = project
    data["slug"] = "demo"
    calls: list[list[str]] = []

    def fake_run(command: list[str], cwd: Path, **kwargs) -> dict:
        calls.append(command)
        if command[:4] == ["gh", "api", "user", "--jq"]:
            return _result(command, stdout="acme")
        if command[:3] == ["git", "ls-remote", "--heads"]:
            return _result(command, stdout="abc123\trefs/heads/main")
        if command[:3] == ["gh", "api", "repos/acme/demo/rulesets"]:
            return _result(command, stdout="[]")
        return _result(command)

    monkeypatch.setattr(github, "available", lambda: True)
    monkeypatch.setattr(github, "scan_secrets", lambda root: [])
    monkeypatch.setattr(github, "ensure_baseline", lambda project: {})
    monkeypatch.setattr(github, "run", fake_run)

    result = github.prepare_repository(data, private=True)

    assert result["ok"] is True
    assert result["pushed"]["skipped"] is True
    assert not any(command[:3] == ["git", "push", "-u"] for command in calls)
    assert any(command[:4] == ["git", "ls-remote", "--heads", "origin"] for command in calls)


def test_sync_opens_branch_and_pull_request_without_pushing_main(project, monkeypatch) -> None:
    data, root = project
    data["slug"] = "demo"
    (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
    data["repository"] = {
        "owner": "acme",
        "name": "demo",
        "url": "https://github.com/acme/demo",
        "status": "ready",
        "pr_flow": True,
    }
    monkeypatch.delenv(github.REVIEWER_ENV, raising=False)
    calls: list[list[str]] = []

    def fake_run(command: list[str], cwd: Path, **kwargs) -> dict:
        calls.append(command)
        if command[:3] == ["git", "branch", "--show-current"]:
            return _result(command, stdout="main")
        if command[:3] == ["git", "status", "--porcelain"]:
            return _result(command, stdout=" M app.py")
        if command[:2] == ["gh", "pr"] and command[2] == "view":
            branch = command[3]
            return _result(
                command,
                stdout=json.dumps(
                    {
                        "number": 7,
                        "url": "https://github.com/acme/demo/pull/7",
                        "state": "OPEN",
                        "isDraft": False,
                        "mergeable": "MERGEABLE",
                        "mergeStateStatus": "BLOCKED",
                        "reviewDecision": "APPROVED",
                        "baseRefName": "main",
                        "headRefName": branch,
                        "statusCheckRollup": [{"name": "verify", "conclusion": "SUCCESS"}],
                    }
                ),
            )
        if command[:3] == ["gh", "pr", "list"]:
            return _result(command, stdout="[]")
        if command[:3] == ["gh", "pr", "create"]:
            return _result(command, stdout="https://github.com/acme/demo/pull/7")
        return _result(command)

    monkeypatch.setattr(github, "run", fake_run)

    result = github.sync(data, "ci: verify baseline", wait=False)

    assert result["ok"] is True
    assert result["branch"].startswith("forge/demo-")
    assert not any(command[:3] == ["git", "push", "origin"] for command in calls)
    assert any(command[:4] == ["git", "push", "-u", "origin"] for command in calls)
    assert data["repository"]["last_pull_request"]["number"] == 7


def test_pull_request_status_requires_approval_and_green_verify(project, monkeypatch) -> None:
    data, _ = project
    payload: dict = {
        "number": 7,
        "state": "OPEN",
        "isDraft": False,
        "mergeable": "MERGEABLE",
        "baseRefName": "main",
        "reviewDecision": "REVIEW_REQUIRED",
        "statusCheckRollup": [{"name": "verify", "conclusion": "PENDING"}],
    }
    monkeypatch.setattr(
        github,
        "run",
        lambda command, cwd, **kwargs: _result(command, stdout=json.dumps(payload)),
    )

    result = github.pull_request_status(data, 7)

    assert result["ok"] is False
    assert "pull request is not approved" in result["reasons"]
    assert "required check verify is not green" in result["reasons"]

    payload["reviewDecision"] = "APPROVED"
    payload["statusCheckRollup"] = [{"name": "verify", "conclusion": "SUCCESS"}]
    assert github.pull_request_status(data, 7)["ok"] is True

    payload["statusCheckRollup"] = [{"name": "other", "conclusion": "SUCCESS"}]
    result = github.pull_request_status(data, 7)
    assert result["ok"] is False
    assert "required check verify has not reported" in result["reasons"]


def test_merge_requires_review_and_green_verify(project, monkeypatch) -> None:
    data, _ = project
    data["repository"] = {"owner": "acme", "name": "demo", "url": "https://github.com/acme/demo"}
    calls: list[list[str]] = []

    def fake_run(command: list[str], cwd: Path, **kwargs) -> dict:
        calls.append(command)
        return _result(command)

    monkeypatch.setattr(github, "run", fake_run)
    monkeypatch.setattr(
        github,
        "pull_request_status",
        lambda project, ref: {
            "ok": False,
            "reasons": ["pull request is not approved", "required check verify is not green"],
        },
    )

    with pytest.raises(ForgeError, match="not mergeable"):
        github.merge_pull_request(data, 7)
    assert not calls

    monkeypatch.setattr(
        github,
        "pull_request_status",
        lambda project, ref: {"ok": True, "pull_request": {"number": 7}},
    )
    result = github.merge_pull_request(data, 7)

    assert result["ok"] is True
    assert calls[0][:3] == ["gh", "pr", "merge"]
    assert "--auto" in calls[0]
    assert "--admin" not in calls[0]


def test_sync_refuses_main_branch(project, monkeypatch) -> None:
    data, _ = project
    data["repository"] = {"owner": "acme", "name": "demo", "url": "https://github.com/acme/demo"}
    monkeypatch.setattr(
        github,
        "run",
        lambda command, cwd, **kwargs: _result(command, stdout="main"),
    )

    with pytest.raises(ForgeError, match="directly to main"):
        github.open_pull_request(data, "change", branch="main", wait=False)


def test_publish_attaches_supply_chain_assets(project, monkeypatch, tmp_path) -> None:
    data, _root = project
    data["repository"] = {
        "owner": "acme",
        "name": "demo",
        "url": "https://github.com/acme/demo",
    }
    assets = []
    for name in ("sbom.cdx.json", "junit.xml", "attestation.json"):
        path = tmp_path / name
        path.write_text("{}", encoding="utf-8")
        assets.append(str(path))
    calls: list[list[str]] = []

    def fake_run(command: list[str], cwd: Path, **kwargs) -> dict:
        calls.append(command)
        return _result(command)

    monkeypatch.setattr(github, "run", fake_run)
    monkeypatch.setattr(
        github,
        "open_pull_request",
        lambda *args, **kwargs: {"ok": True, "pull_request": {"number": 5}},
    )
    monkeypatch.setattr(github, "merge_pull_request", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr(
        github,
        "wait_for_merge",
        lambda *args, **kwargs: {"ok": True, "pull_request": {"number": 5}},
    )

    result = github.publish(data, "1.0.0", "# Notes", assets=assets)

    assert result["ok"] is True
    release = next(command for command in calls if command[:3] == ["gh", "release", "create"])
    for asset in assets:
        assert asset in release
