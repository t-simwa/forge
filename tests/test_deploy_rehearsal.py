from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from forge import autonomy, toolchain
from forge.core import ForgeError


class DockerCalls:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.fail_migration = False
        self.missing_previous = False

    def run(
        self,
        command: list[str] | str,
        cwd: Path,
        timeout: int = 900,
        env: dict[str, str] | None = None,
        check: bool = False,
        project: dict[str, Any] | None = None,
        profile: str = "implement",
    ) -> dict[str, Any]:
        assert isinstance(command, list)
        self.commands.append(command)
        head = command[:2]
        if head == ["docker", "build"]:
            return _result(command, 0)
        if command[:3] == ["docker", "image", "inspect"]:
            image = command[-1]
            if self.missing_previous and image == "demo:1.0.0":
                return _result(command, 1, stderr="no such image")
            return _result(command, 0, stdout="sha256:candidate\n")
        if head == ["docker", "run"] and "-d" in command:
            return _result(command, 0, stdout="container\n")
        if head == ["docker", "run"]:
            code = 1 if self.fail_migration else 0
            return _result(command, code, stderr="migration failed" if code else "")
        if head == ["docker", "port"]:
            return _result(command, 0, stdout="127.0.0.1:54321\n")
        if head in (["docker", "stop"], ["docker", "rm"]):
            return _result(command, 0)
        return _result(command, 0)


def _result(command: list[str], code: int, stdout: str = "", stderr: str = "") -> dict[str, Any]:
    return {
        "command": " ".join(command),
        "exit_code": code,
        "stdout": stdout,
        "stderr": stderr,
        "ok": code == 0,
        "duration_ms": 1,
        "cwd": ".",
        "timestamp": "2026-12-14T00:00:00+00:00",
    }


def _project(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (tmp_path / ".forge").mkdir()
    (tmp_path / ".forge" / "deploy.json").write_text(
        '{"port": 8080, "smoke_paths": ["/ok"], "migrate_command": ["python", "migrate"]}',
        encoding="utf-8",
    )
    return {
        "id": "prj_demo",
        "slug": "demo",
        "name": "Demo",
        "root": str(tmp_path),
        "schema_version": 4,
        "release": {"version": "1.1.0"},
        "releases": [
            {"version": "1.0.0", "tag": "v1.0.0"},
            {"version": "1.1.0", "tag": "v1.1.0"},
        ],
        "deployments": [
            {
                "id": "dep_previous",
                "version": "1.0.0",
                "image": "demo:1.0.0",
                "status": "deployed",
            }
        ],
    }


def _wire(monkeypatch: pytest.MonkeyPatch, calls: DockerCalls, codes: list[int]) -> None:
    monkeypatch.setattr(toolchain, "docker_available", lambda: True)
    monkeypatch.setattr(toolchain, "run", calls.run)
    remaining = list(codes)

    def probe(url: str, timeout: int = 5) -> dict[str, Any]:
        code = remaining.pop(0) if remaining else 200
        return {"code": code, "url": url}

    monkeypatch.setattr(autonomy, "_probe", probe)


def test_deploy_rehearses_candidate_and_previous_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    calls = DockerCalls()
    _wire(monkeypatch, calls, [200, 200, 200, 200])

    result = autonomy._execute_deploy(project, {}, None)  # type: ignore[arg-type]

    deployment = result["deployment"]
    assert deployment["status"] == "deployed"
    assert deployment["migration"]["status"] == "passed"
    assert deployment["rollback"]["status"] == "passed"
    assert deployment["rollback"]["deployment"] == "dep_previous"
    assert deployment["rollback"]["previous_release"]["version"] == "1.0.0"
    assert deployment["image_id"] == "sha256:candidate"
    assert project["operations"]["rehearsed"] is True
    assert project["deployments"][-1]["id"] == deployment["id"]
    starts = [row for row in calls.commands if row[:2] == ["docker", "run"] and "-d" in row]
    assert len(starts) == 2
    assert any("demo:1.0.0" in row for row in starts)
    stops = [row for row in calls.commands if row[:2] == ["docker", "stop"]]
    assert len(stops) == 2


def test_first_deployment_records_skipped_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    project["deployments"] = []
    project["releases"] = [{"version": "1.1.0", "tag": "v1.1.0"}]
    calls = DockerCalls()
    _wire(monkeypatch, calls, [200, 200])

    result = autonomy._execute_deploy(project, {}, None)  # type: ignore[arg-type]

    assert result["deployment"]["rollback"]["status"] == "skipped"
    assert "first deployment" in result["deployment"]["rollback"]["reason"]
    assert result["deployment"]["status"] == "deployed"


def test_previous_release_without_local_image_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    project["deployments"] = []
    calls = DockerCalls()
    _wire(monkeypatch, calls, [200, 200])

    with pytest.raises(ForgeError) as failure:
        autonomy._execute_deploy(project, {}, None)  # type: ignore[arg-type]

    assert failure.value.code == "rollback_rehearsal"
    assert not any(row.get("id") != "dep_previous" for row in project["deployments"])


def test_missing_previous_image_blocks_rollback_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    calls = DockerCalls()
    calls.missing_previous = True
    _wire(monkeypatch, calls, [200, 200])

    with pytest.raises(ForgeError) as failure:
        autonomy._execute_deploy(project, {}, None)  # type: ignore[arg-type]

    assert failure.value.code == "rollback_rehearsal"
    assert project["deployments"][-1]["id"] == "dep_previous"


def test_health_failure_stops_candidate_without_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    (tmp_path / ".forge" / "deploy.json").write_text(
        '{"startup_timeout": 1, "smoke_paths": ["/ok"]}', encoding="utf-8"
    )
    calls = DockerCalls()
    _wire(monkeypatch, calls, [503])

    with pytest.raises(ForgeError) as failure:
        autonomy._execute_deploy(project, {}, None)  # type: ignore[arg-type]

    assert failure.value.code == "deploy_health"
    assert not any(row.get("status") == "deployed" for row in project["deployments"][1:])
    assert any(row[:2] == ["docker", "stop"] for row in calls.commands)


def test_migration_failure_blocks_before_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    calls = DockerCalls()
    calls.fail_migration = True
    _wire(monkeypatch, calls, [200])

    with pytest.raises(ForgeError) as failure:
        autonomy._execute_deploy(project, {}, None)  # type: ignore[arg-type]

    assert failure.value.code == "deploy_migration"
    assert not any(row[:2] == ["docker", "run"] and "-d" in row for row in calls.commands)
