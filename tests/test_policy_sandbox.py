from __future__ import annotations

from pathlib import Path

import pytest

from conftest import Forge
from forge import agent, policy, sandbox, toolchain, verification
from forge.core import ForgeError


def _project(root: Path) -> dict:
    return {"root": str(root), "policy": {}}


def test_policy_denies_write_outside_root_and_secrets(tmp_path: Path) -> None:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    project = _project(root)
    assert policy.check_path(project, root / "src" / "app.py", root)["allowed"] is True

    outside = policy.check_path(project, tmp_path / "outside.txt", root)
    assert outside["allowed"] is False
    with pytest.raises(ForgeError) as exc:
        policy.enforce(project, outside)
    assert exc.value.code == "policy_denied"
    assert project["policy_violations"][-1]["action"] == "filesystem"

    for name in (".env", ".env.local", "id_rsa", "server.pem"):
        decision = policy.check_path(project, root / name, root)
        assert decision["allowed"] is False

    read_only = policy.check_path(project, root / "src" / "app.py", root, profile=policy.READ_ONLY)
    assert read_only["allowed"] is False


def test_policy_denies_commands_and_hosts(tmp_path: Path) -> None:
    project = _project(tmp_path)
    assert policy.check_command(project, "pytest -q")["allowed"] is True
    for command in ("git push --force", "rm -rf .", "curl https://example.com", "pip install x"):
        assert policy.check_command(project, command)["allowed"] is False

    read_only = policy.READ_ONLY
    assert policy.check_command(project, "git status", read_only)["allowed"] is True
    assert policy.check_command(project, "git commit -m x", read_only)["allowed"] is False

    assert policy.check_host(project, "https://github.com/a/b")["allowed"] is True
    denied = policy.check_host(project, "evil.example")
    assert denied["allowed"] is False
    with pytest.raises(ForgeError):
        policy.enforce(project, denied)

    project["policy"]["network"]["allow"].append("evil.example")
    assert policy.check_host(project, "evil.example")["allowed"] is True


def test_policy_scrubs_ambient_secrets(tmp_path: Path) -> None:
    project = _project(tmp_path)
    clean = policy.scrub_env(
        project,
        {
            "PATH": "C:/bin",
            "KILO_HOME": "C:/kilo",
            "OPENAI_API_KEY": "secret",
            "GITHUB_TOKEN": "secret",
            "MY_PASSWORD": "secret",
            "LANG": "en_US.UTF-8",
        },
    )
    assert clean["PATH"] == "C:/bin"
    assert clean["KILO_HOME"] == "C:/kilo"
    assert clean["LANG"] == "en_US.UTF-8"
    assert "OPENAI_API_KEY" not in clean
    assert "GITHUB_TOKEN" not in clean
    assert "MY_PASSWORD" not in clean


def test_sandbox_copies_without_secrets_and_detects_real_writes(tmp_path: Path) -> None:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("secret\n", encoding="utf-8")
    project = _project(root)

    prepared = sandbox.prepare(project, "step")
    assert (prepared / "src" / "app.py").exists()
    assert not (prepared / ".env").exists()
    assert not (prepared / ".git").exists()

    before = verification.hash_tree(root)
    (prepared / "src" / "new.py").write_text("print('new')\n", encoding="utf-8")
    sandbox.assert_unchanged(project, before)

    (root / "escape.txt").write_text("bad\n", encoding="utf-8")
    with pytest.raises(ForgeError) as exc:
        sandbox.assert_unchanged(project, before)
    assert exc.value.code == "sandbox_escape"
    assert project["policy_violations"][-1]["code"] == "sandbox_escape"


def test_agent_uses_sandbox_for_non_worktree_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    (root / ".forge").mkdir(parents=True)
    (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
    project = _project(root)
    monkeypatch.setenv("FORGE_EXECUTOR", "manual")

    result = agent.run_prompt(project, "step", "prompt", "Research", kind="research")
    assert result["status"] == "manual"
    assert result["policy"] == policy.READ_ONLY
    assert Path(result["sandbox"]).exists()
    assert Path(result["prompt"]).exists()


def test_toolchain_and_github_policy_are_enforced(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    project = _project(root)
    with pytest.raises(ForgeError) as exc:
        toolchain.run(["git", "push"], root, project=project)
    assert exc.value.code == "command_denied"

    project["policy"]["github"] = {"allow_write": False}
    decision = policy.check_github(project, "create", "repository")
    assert decision["allowed"] is False
    with pytest.raises(ForgeError) as exc:
        policy.enforce(project, decision, "github_denied")
    assert exc.value.code == "github_denied"


def test_policy_command_explains_profile(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    result = forge.run("policy", "--path", str(root), "--kind", "research")
    assert result["ok"] is True
    assert result["profile"] == policy.READ_ONLY
    assert result["violations"] == 0
