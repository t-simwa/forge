from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from conftest import Forge
from forge import contract, verification
from forge.core import ForgeError, read_json


def _project(root: Path) -> dict:
    return {
        "id": "prj_test",
        "slug": "demo",
        "name": "Demo",
        "profile": "product",
        "root": str(root),
        "current_stage": "build",
    }


def _rules(root: Path, value: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / contract.RULES_FILE).write_text(json.dumps(value), encoding="utf-8")


def _openapi(paths: dict | None = None) -> dict:
    return {
        "openapi": "3.2.1",
        "info": {"title": "Demo API", "version": "1.0.0"},
        "paths": paths
        or {
            "/health": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status"],
                                        "properties": {"status": {"type": "string"}},
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
    }


def _write_spec(root: Path, value: dict, name: str = "openapi.json") -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(json.dumps(value), encoding="utf-8")


class _Handler(BaseHTTPRequestHandler):
    spec: ClassVar[dict] = {}
    health: ClassVar[dict] = {"status": "ok"}

    def do_GET(self) -> None:
        if self.path == "/openapi.json":
            self._send(200, self.spec)
        elif self.path == "/health":
            self._send(200, self.health)
        else:
            self._send(404, {"error": "not found"})

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture()
def api() -> Iterator[dict]:
    handler = type("Handler", (_Handler,), {"spec": _openapi()})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {"url": f"http://127.0.0.1:{server.server_port}", "handler": handler}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_contract_is_skipped_without_rules(tmp_path: Path) -> None:
    project = _project(tmp_path / "project")
    report = contract.check(project)
    assert report["status"] == "skipped"
    assert report["ok"] is True
    assert (
        read_json(tmp_path / "project" / ".forge" / "contract" / "report.json")["status"]
        == "skipped"
    )


def test_contract_static_validation_passes(tmp_path: Path) -> None:
    root = tmp_path / "project"
    _write_spec(root, _openapi())
    _rules(root, {"spec": "openapi.json", "static_only": True})
    report = contract.check(_project(root))
    assert report["status"] == "passed"
    assert report["ok"] is True
    assert len(report["specs"]) == 1
    assert report["specs"][0]["operations"] == ["GET /health"]


def test_contract_uses_generated_artifact_when_discovered(tmp_path: Path) -> None:
    root = tmp_path / "project"
    artifact = root / ".forge" / "artifacts" / "build" / "api" / "v1" / "openapi.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(json.dumps(_openapi()), encoding="utf-8")
    registry = root / ".forge" / "artifact-registry.json"
    registry.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "artifacts": [
                    {
                        "id": "art_1",
                        "stage": "build",
                        "key": "openapi",
                        "version": 1,
                        "path": str(artifact),
                        "status": "validated",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    _rules(root, {"static_only": True})
    report = contract.check(_project(root))
    assert report["status"] == "passed"
    assert report["specs"][0]["path"] == str(artifact)


def test_contract_rejects_invalid_openapi(tmp_path: Path) -> None:
    root = tmp_path / "project"
    _write_spec(root, {"openapi": "3.2.1", "info": {"title": "Demo"}})
    _rules(root, {"spec": "openapi.json", "static_only": True})
    report = contract.check(_project(root))
    assert report["status"] == "failed"
    assert report["ok"] is False
    assert "paths" in report["errors"][0]


def test_contract_rejects_malformed_spec(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "openapi.json").write_text("{not json", encoding="utf-8")
    _rules(root, {"spec": "openapi.json", "static_only": True})
    report = contract.check(_project(root))
    assert report["status"] == "failed"
    assert report["ok"] is False
    assert "not valid JSON" in report["errors"][0]


def test_contract_requires_runtime_url_for_openapi(tmp_path: Path) -> None:
    root = tmp_path / "project"
    _write_spec(root, _openapi())
    _rules(root, {"spec": "openapi.json"})
    report = contract.check(_project(root))
    assert report["status"] == "failed"
    assert report["ok"] is False
    assert report["errors"]


def test_contract_compares_live_spec_and_probes_responses(tmp_path: Path, api: dict) -> None:
    root = tmp_path / "project"
    _write_spec(root, _openapi())
    _rules(root, {"spec": "openapi.json", "url": api["url"]})
    report = contract.check(_project(root))
    assert report["status"] == "passed"
    assert report["ok"] is True
    row = report["specs"][0]
    assert row["runtime"]["status"] == "checked"
    assert row["probes"][0]["operation"] == "GET /health"
    assert row["probes"][0]["ok"] is True


def test_contract_detects_live_operation_drift(tmp_path: Path, api: dict) -> None:
    root = tmp_path / "project"
    declared = _openapi()
    declared["paths"]["/missing"] = declared["paths"]["/health"]
    _write_spec(root, declared)
    _rules(root, {"spec": "openapi.json", "url": api["url"]})
    report = contract.check(_project(root))
    assert report["status"] == "failed"
    assert report["ok"] is False
    assert any("missing operations" in error for error in report["errors"])


def test_contract_detects_response_schema_drift(tmp_path: Path, api: dict) -> None:
    root = tmp_path / "project"
    api["handler"].health = {"status": 3}
    _write_spec(root, _openapi())
    _rules(root, {"spec": "openapi.json", "url": api["url"]})
    report = contract.check(_project(root))
    assert report["status"] == "failed"
    assert report["ok"] is False
    assert any("expected string" in error for error in report["errors"])


def test_asyncapi_is_validated_statically(tmp_path: Path) -> None:
    root = tmp_path / "project"
    spec = {
        "asyncapi": "3.0.0",
        "info": {"title": "Events", "version": "1.0.0"},
        "channels": {"orders": {"address": "orders", "messages": {}}},
    }
    _write_spec(root, spec, "asyncapi.json")
    _rules(root, {"spec": "asyncapi.json"})
    report = contract.check(_project(root))
    assert report["status"] == "passed"
    assert report["specs"][0]["channels"] == ["orders"]


def test_contract_require_blocks_failed_report(tmp_path: Path) -> None:
    root = tmp_path / "project"
    _write_spec(root, {"openapi": "3.2.1", "info": {"title": "Demo"}})
    _rules(root, {"spec": "openapi.json", "static_only": True})
    with pytest.raises(ForgeError, match="contract testing failed"):
        contract.require(_project(root), "build")


def test_contract_result_blocks_verification() -> None:
    checked = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []},
        contract={
            "status": "failed",
            "ok": False,
            "specs": [{"path": "openapi.json"}],
            "runtime": {"status": "checked"},
            "errors": ["live specification is missing operations: GET /health"],
        },
    )
    assert checked["ok"] is False
    assert any("contract testing failed" in error for error in checked["errors"])
    assert checked["contract"]["status"] == "failed"


def test_contract_evidence_replaces_previous_report(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = read_json(root / ".forge" / "project.json")
    failed = {
        "status": "failed",
        "ok": False,
        "specs": [{"path": "openapi.json"}],
        "runtime": {"status": "checked"},
        "errors": ["drift"],
        "duration_ms": 10,
    }
    entries = contract.record(data, "build", failed)
    assert len(entries) == 1
    assert entries[0]["kind"] == "contract"
    assert entries[0]["exit_code"] == 1
    entries = contract.record(data, "build", {**failed, "status": "passed", "ok": True})
    rows = [row for row in data["stages"]["build"]["evidence"] if row["kind"] == "contract"]
    assert len(rows) == 1
    assert rows[0]["id"] == entries[0]["id"]


def test_cli_contract_skips_without_rules(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    result = forge.run("contract", "--path", str(root), "--stage", "build")
    assert result["status"] == "skipped"
    assert result["ok"] is True
