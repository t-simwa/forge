from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from conftest import Forge
from forge import deploy
from forge.core import ForgeError


class _Handler(BaseHTTPRequestHandler):
    requests: ClassVar[list[dict[str, Any]]] = []

    def do_GET(self) -> None:
        code = 503 if self.path == "/fail" else 200
        self.send_response(code)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8")
        type(self).requests.append(
            {"path": self.path, "body": json.loads(body), "auth": self.headers.get("Authorization")}
        )
        self.send_response(202)
        self.end_headers()
        self.wfile.write(b"accepted")

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture()
def service() -> str:
    _Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _project(root: Path, service: str, adapter: str = "command") -> dict[str, Any]:
    (root / ".forge").mkdir(parents=True, exist_ok=True)
    (root / "dist").mkdir()
    (root / "dist" / "app.txt").write_text("artifact", encoding="utf-8")
    base = {
        "adapter": adapter,
        "health_url": f"{service}/health",
        "health_timeout": 2,
        "artifact": {"type": "file", "path": "dist/app.txt"},
    }
    command = {**base, "command": ["python", "-c", "print('deployed')"]}
    webhook = {
        **base,
        "adapter": "webhook",
        "url": f"{service}/deploy",
        "token_env": "FORGE_TEST_DEPLOY_TOKEN",
    }
    config = {
        "default_environment": "staging",
        "environments": {"staging": command, "production": webhook},
    }
    (root / ".forge" / "deploy.json").write_text(json.dumps(config), encoding="utf-8")
    return {
        "id": "prj_remote",
        "slug": "remote",
        "name": "Remote",
        "root": str(root),
        "release": {"version": "1.2.0"},
        "deployments": [],
        "deployment_approvals": [],
    }


def test_approval_binds_environment_artifact_and_reviewer(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path, service)

    with pytest.raises(ForgeError) as missing_reviewer:
        deploy.approve(project, "staging")
    assert missing_reviewer.value.code == "deploy_approval"

    approval = deploy.approve(project, "staging", reviewer="alice")
    assert approval["environment"] == "staging"
    assert approval["artifact"]["digest"]
    assert approval["reviewer"] == "alice"

    (tmp_path / "dist" / "app.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(ForgeError) as mismatch:
        deploy.run(project, "staging")
    assert mismatch.value.code == "deploy_approval"
    assert "artifact" in str(mismatch.value)


def test_command_deploy_consumes_approval_and_records_health(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path, service)
    approval = deploy.approve(project, "staging", reviewer="alice")

    result = deploy.run(project, "staging")

    deployment = result["deployment"]
    assert deployment["status"] == "deployed"
    assert deployment["health"]["code"] == 200
    assert deployment["adapter_result"]["exit_code"] == 0
    assert project["deployment_approvals"][0]["consumed_at"]
    assert project["operations"]["environment"] == "staging"
    assert project["deployments"][-1]["id"] == deployment["id"]

    with pytest.raises(ForgeError) as replay:
        deploy.run(project, "staging", approval["id"])
    assert replay.value.code == "deploy_approval"


def test_webhook_deploy_sends_bound_artifact(
    tmp_path: Path, service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path, service)
    monkeypatch.setenv("FORGE_TEST_DEPLOY_TOKEN", "test-token")
    deploy.approve(project, "production", reviewer="alice")

    result = deploy.run(project, "production")

    assert result["deployment"]["status"] == "deployed"
    captured = _Handler.requests[-1]
    assert captured["path"] == "/deploy"
    assert captured["auth"] == "Bearer test-token"
    assert captured["body"]["environment"] == "production"
    assert captured["body"]["artifact"]["digest"] == result["artifact"]["digest"]


def test_health_failure_records_failed_deployment(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path, service)
    config_path = tmp_path / ".forge" / "deploy.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["environments"]["staging"]["health_url"] = f"{service}/fail"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    deploy.approve(project, "staging", reviewer="alice")

    with pytest.raises(ForgeError) as failure:
        deploy.run(project, "staging")

    assert failure.value.code == "deploy_health"
    assert project["deployments"][-1]["status"] == "failed"
    assert project["deployment_approvals"][0]["consumed_at"]
    assert project["operations"]["deployed"] is False


def test_environment_mismatch_is_rejected(
    tmp_path: Path, service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORGE_TEST_DEPLOY_TOKEN", "test-token")
    project = _project(tmp_path, service)
    deploy.approve(project, "staging", reviewer="alice")

    with pytest.raises(ForgeError) as mismatch:
        deploy.run(project, "production")

    assert mismatch.value.code == "deploy_approval"
    assert "environment" in str(mismatch.value)


def test_configuration_change_invalidates_approval(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path, service)
    deploy.approve(project, "staging", reviewer="alice")
    config_path = tmp_path / ".forge" / "deploy.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["environments"]["staging"]["command"] = ["python", "-c", "print('changed')"]
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(ForgeError) as mismatch:
        deploy.run(project, "staging")

    assert mismatch.value.code == "deploy_approval"
    assert "configuration" in str(mismatch.value)


def test_revoked_approval_cannot_deploy(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path, service)
    approval = deploy.approve(project, "staging", reviewer="alice")
    revoked = deploy.revoke(project, "staging", approval["id"])

    assert revoked["revoked"] == [approval["id"]]
    with pytest.raises(ForgeError) as mismatch:
        deploy.run(project, "staging")

    assert mismatch.value.code == "deploy_approval"


def test_malformed_env_allow_is_rejected(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path, service)
    config_path = tmp_path / ".forge" / "deploy.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["environments"]["staging"]["env_allow"] = "TOKEN"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(ForgeError) as failure:
        deploy.approve(project, "staging", reviewer="alice")

    assert failure.value.code == "deploy_config"


def test_empty_webhook_token_is_rejected(
    tmp_path: Path, service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORGE_TEST_DEPLOY_TOKEN", "")
    project = _project(tmp_path, service)

    with pytest.raises(ForgeError) as failure:
        deploy.approve(project, "production", reviewer="alice")

    assert failure.value.code == "deploy_credentials"


def test_cli_approve_and_run_persist(
    forge: Forge, project: tuple[dict, Path], service: str
) -> None:
    _, root = project
    (root / "dist").mkdir()
    (root / "dist" / "app.txt").write_text("artifact", encoding="utf-8")
    (root / ".forge" / "deploy.json").write_text(
        json.dumps(
            {
                "environments": {
                    "staging": {
                        "adapter": "command",
                        "command": ["python", "-c", "print('deployed')"],
                        "health_url": f"{service}/health",
                        "health_timeout": 2,
                        "artifact": {"type": "file", "path": "dist/app.txt"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    approved = forge.run(
        "deploy",
        "--path",
        str(root),
        "--action",
        "approve",
        "--environment",
        "staging",
        "--reviewer",
        "tester",
    )
    assert approved["approval"]["environment"] == "staging"

    result = forge.run("deploy", "--path", str(root), "--action", "run", "--environment", "staging")
    assert result["deployment"]["status"] == "deployed"

    status = forge.run("deploy", "--path", str(root), "--action", "status")
    assert status["environments"][0]["name"] == "staging"
    assert status["deployments"][-1]["status"] == "deployed"
