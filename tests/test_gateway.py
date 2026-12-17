from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import gateway, telemetry
from forge.core import ForgeError, read_json


class MockGateway:
    def __init__(self) -> None:
        self.queue: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self.models_response: dict[str, Any] = {
            "data": [{"id": "provider/model-a"}, {"id": "provider/model-b"}]
        }
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, entry: dict[str, Any]) -> None:
                if entry.get("sleep"):
                    time.sleep(float(entry["sleep"]))
                body = entry.get("body", {})
                if isinstance(body, (dict, list)):
                    data = json.dumps(body).encode("utf-8")
                    content_type = "application/json"
                elif isinstance(body, str):
                    data = body.encode("utf-8")
                    content_type = "text/plain"
                else:
                    data = bytes(body)
                    content_type = "application/octet-stream"
                try:
                    self.send_response(int(entry.get("status", 200)))
                    self.send_header("Content-Type", content_type)
                    for name, value in (entry.get("headers") or {}).items():
                        self.send_header(str(name), str(value))
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                    pass

            def do_GET(self) -> None:
                owner.calls.append(
                    {
                        "method": "GET",
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                    }
                )
                if self.path.endswith("/models"):
                    self._send({"status": 200, "body": owner.models_response})
                else:
                    self._send({"status": 404, "body": {"error": "not found"}})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    parsed = json.loads(raw.decode("utf-8")) if raw else None
                except json.JSONDecodeError:
                    parsed = None
                owner.calls.append(
                    {
                        "method": "POST",
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": parsed,
                    }
                )
                entry = (
                    owner.queue.pop(0)
                    if owner.queue
                    else {"status": 500, "body": {"error": {"message": "no scripted response"}}}
                )
                self._send(entry)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def posts(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["method"] == "POST"]

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def mock_gateway():
    server = MockGateway()
    try:
        yield server
    finally:
        server.close()


def success_body(
    content: str = "hello from gateway",
    model: str = "provider/model-a",
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def write_gateway(root: Path, data: dict[str, Any]) -> None:
    (root / ".forge").mkdir(parents=True, exist_ok=True)
    (root / ".forge" / "gateway.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def write_router(root: Path, cost_limit: float = 10.0) -> None:
    (root / ".forge" / "router.json").write_text(
        json.dumps(
            {
                "models": {},
                "tasks": {},
                "budgets": {
                    "project": {"cost": cost_limit, "tokens": 100000},
                    "stage": {"cost": cost_limit, "tokens": 50000},
                    "step": {},
                    "attempt": {},
                },
                "fallback": True,
            }
        ),
        encoding="utf-8",
    )


def test_gateway_config_validation_and_unconfigured_status(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    status = forge.run("gateway", "--path", str(root), "--action", "status")
    assert status["ok"] is True
    assert status["configured"] is False
    assert status["gateways"] == []
    assert status["spend"]["attempts"] == 0

    def rejects(data: dict[str, Any], needle: str) -> None:
        write_gateway(root, data)
        with pytest.raises(ForgeError) as exc:
            gateway.load_config({"root": str(root)})
        assert exc.value.code == "gateway_config"
        assert needle in str(exc.value)

    rejects(
        {"gateways": [{"id": "g1", "url": "http://api.example.com"}]},
        "must use https",
    )
    rejects(
        {"gateways": [{"id": "g1", "url": "https://user:pass@example.com"}]},
        "credentials",
    )
    rejects(
        {"gateways": [{"id": "g1", "url": "https://example.com?x=1"}]},
        "query or fragment",
    )
    rejects(
        {"gateways": [{"id": "g1", "url": "https://example.com", "api_key_env": "bad-name"}]},
        "api_key_env",
    )
    rejects(
        {"gateways": [{"id": "g1", "url": "https://example.com", "extra": 1}]},
        "unknown setting",
    )
    rejects(
        {
            "gateways": [{"id": "g1", "url": "https://example.com"}],
            "models": {"fast": {"model": "m", "gateways": ["missing"]}},
        },
        "unknown gateway",
    )
    rejects(
        {
            "gateways": [{"id": "g1", "url": "https://example.com"}],
            "models": {"fast": {"model": "m", "cost_per_1k": {"input": -1, "output": 0}}},
        },
        "non-negative",
    )
    rejects(
        {"gateways": [{"id": "g1", "url": "http://127.0.0.1:9999"}], "timeout": 0},
        "positive",
    )
    rejects(
        {"gateways": [{"id": "g1", "url": "https://example.com"}], "fallback": "yes"},
        "boolean",
    )


def test_gateway_complete_models_ledger_spend_and_budget(
    forge: Forge, project: tuple[dict, Path], mock_gateway: MockGateway
) -> None:
    _, root = project
    forge.env["TEST_GATEWAY_KEY"] = "secret-gateway-key-value"
    write_router(root, cost_limit=1.0)
    write_gateway(
        root,
        {
            "gateways": [
                {
                    "id": "local",
                    "url": mock_gateway.url,
                    "api_key_env": "TEST_GATEWAY_KEY",
                    "timeout": 5,
                }
            ],
            "models": {
                "fast": {
                    "model": "provider/model-a",
                    "gateways": ["local"],
                    "cost_per_1k": {"input": 1.0, "output": 2.0},
                }
            },
            "default_model": "fast",
            "fallback": True,
        },
    )
    mock_gateway.queue.append(
        {
            "status": 200,
            "body": success_body("hello gateway", "provider/model-a", 10, 5),
            "headers": {"x-litellm-response-cost": "0.0012"},
        }
    )
    result = forge.run(
        "gateway",
        "--path",
        str(root),
        "--action",
        "complete",
        "--prompt",
        "hello prompt",
    )
    assert result["ok"] is True
    assert result["content"] == "hello gateway"
    assert result["model"] == "provider/model-a"
    assert result["gateway"] == "local"
    assert result["alias"] == "fast"
    assert result["tokens"] == {
        "input": 10,
        "output": 5,
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
        "total": 15,
    }
    assert result["cost"]["amount"] == 0.0012
    assert result["cost"]["captured"] is True
    assert result["cost"]["source"] == "response_header"
    assert len(result["attempts"]) == 1
    call = mock_gateway.posts[0]
    assert call["path"] == "/v1/chat/completions"
    assert call["headers"]["authorization"] == "Bearer secret-gateway-key-value"
    assert call["body"]["model"] == "provider/model-a"
    assert call["body"]["messages"] == [{"role": "user", "content": "hello prompt"}]
    assert call["body"]["stream"] is False

    models = forge.run("gateway", "--path", str(root), "--action", "models")
    assert models["ok"] is True
    assert models["gateways"][0]["models"] == ["provider/model-a", "provider/model-b"]

    mock_gateway.queue.append(
        {"status": 200, "body": success_body("second answer", "provider/model-a", 10, 5)}
    )
    second = forge.run(
        "gateway",
        "--path",
        str(root),
        "--action",
        "chat",
        "--prompt",
        "second prompt",
    )
    assert second["cost"]["amount"] == 0.02
    assert second["cost"]["source"] == "configured_pricing"

    project_data = read_json(root / ".forge" / "project.json")
    assert isinstance(project_data, dict)
    ledger = project_data["gateway_calls"]
    assert len(ledger) == 2
    assert [row["status"] for row in ledger] == ["complete", "complete"]
    assert [row["selected"] for row in ledger] == [True, True]
    serialized = json.dumps(project_data)
    assert "hello prompt" not in serialized
    assert "second prompt" not in serialized
    assert "secret-gateway-key-value" not in serialized
    events = (root / ".forge" / "events.jsonl").read_text(encoding="utf-8")
    assert "gateway.complete" in events
    assert "hello prompt" not in events

    metrics = telemetry.metrics(project_data)
    assert metrics["total"]["gateway_calls"] == 2
    assert metrics["total"]["cost"]["amount"] == 0.0212
    assert metrics["total"]["tokens"]["total"] == 30
    assert metrics["gateway"]["complete"] == 2
    assert metrics["cost_per_stage"]["intake"]["cost"]["amount"] == 0.0212
    assert metrics["cost_per_stage"]["intake"]["tokens"]["total"] == 30

    spend = forge.run("gateway", "--path", str(root), "--action", "spend")
    assert spend["gateway"]["attempts"] == 2
    assert spend["gateway"]["cost"]["amount"] == 0.0212
    assert spend["metrics_total"]["gateway_calls"] == 2

    write_router(root, cost_limit=0.02)
    before = len(mock_gateway.posts)
    blocked = forge.run(
        "gateway",
        "--path",
        str(root),
        "--action",
        "complete",
        "--prompt",
        "should not be sent",
        ok=False,
    )
    assert blocked["code"] == "gateway_budget"
    assert len(mock_gateway.posts) == before

    text = forge.text("gateway", "--path", str(root), "--action", "spend")
    assert text.returncode == 0
    assert "gateway spend" in text.stdout


def test_gateway_gateway_and_model_fallback_and_no_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_gateway: MockGateway
) -> None:
    second = MockGateway()
    try:
        root = tmp_path / "fallback"
        (root / ".forge").mkdir(parents=True)
        project = {"id": "prj_gateway", "root": str(root), "current_stage": "build"}
        write_gateway(
            root,
            {
                "gateways": [
                    {"id": "g1", "url": mock_gateway.url, "timeout": 0.08},
                    {"id": "g2", "url": second.url, "timeout": 2},
                ],
                "models": {
                    "fast": {
                        "model": "provider/model-a",
                        "fallbacks": ["backup"],
                        "gateways": ["g1", "g2"],
                    },
                    "backup": {
                        "model": "provider/model-b",
                        "gateways": ["g1", "g2"],
                    },
                },
                "default_model": "fast",
                "fallback": True,
            },
        )
        mock_gateway.queue.append({"status": 429, "body": {"error": "rate limited"}})
        second.queue.append(
            {"status": 200, "body": success_body("from backup gateway", "provider/model-a")}
        )
        result = gateway.complete(
            project, model="fast", messages=[{"role": "user", "content": "ping"}]
        )
        assert result["gateway"] == "g2"
        assert result["content"] == "from backup gateway"
        assert [row["status"] for row in result["attempts"]] == ["failed", "complete"]
        assert [row["http_status"] for row in result["attempts"]] == [429, 200]
        assert len(project["gateway_calls"]) == 2
        assert [row["selected"] for row in project["gateway_calls"]] == [False, True]
        assert project["gateway_calls"][0]["cost"]["captured"] is False
        assert project["gateway_calls"][1]["cost"]["captured"] is False

        mock_gateway.calls.clear()
        second.calls.clear()
        mock_gateway.queue.extend(
            [
                {"status": 503, "body": {"error": "unavailable"}},
                {"status": 200, "body": success_body("model fallback", "provider/model-b")},
            ]
        )
        second.queue.append({"status": 500, "body": {"error": "gateway error"}})
        fallback_model = gateway.complete(
            project, model="fast", messages=[{"role": "user", "content": "ping"}]
        )
        assert fallback_model["alias"] == "backup"
        assert fallback_model["model"] == "provider/model-b"
        assert fallback_model["gateway"] == "g1"
        assert fallback_model["content"] == "model fallback"
        assert [row["gateway"] for row in fallback_model["attempts"]] == [
            "g1",
            "g2",
            "g1",
        ]
        assert [row["model"] for row in fallback_model["attempts"]] == [
            "provider/model-a",
            "provider/model-a",
            "provider/model-b",
        ]
        assert [row["status"] for row in fallback_model["attempts"]] == [
            "failed",
            "failed",
            "complete",
        ]
        latest = project["gateway_calls"][-1]
        assert latest["alias"] == "backup"
        assert latest["requested_model"] == "provider/model-b"

        mock_gateway.calls.clear()
        second.calls.clear()
        mock_gateway.queue.append(
            {"status": 400, "body": {"error": {"message": "bad prompt-body-should-not-leak"}}}
        )
        before_ledger = len(project["gateway_calls"])
        with pytest.raises(ForgeError) as bad_request:
            gateway.complete(project, model="fast", messages=[{"role": "user", "content": "x"}])
        assert bad_request.value.code == "gateway_failed"
        assert len(mock_gateway.posts) == 1
        assert len(second.posts) == 0
        assert len(project["gateway_calls"]) == before_ledger + 1
        last = project["gateway_calls"][-1]
        assert last["http_status"] == 400
        assert "bad prompt-body-should-not-leak" not in json.dumps(last)

        mock_gateway.calls.clear()
        second.calls.clear()
        mock_gateway.queue.append({"sleep": 0.3, "status": 200, "body": success_body()})
        second.queue.append(
            {"status": 200, "body": success_body("after timeout", "provider/model-a")}
        )
        timed = gateway.complete(
            project, model="fast", messages=[{"role": "user", "content": "timeout"}]
        )
        assert timed["gateway"] == "g2"
        assert timed["content"] == "after timeout"
        assert timed["attempts"][0]["status"] == "failed"
        assert "network error" in str(timed["attempts"][0]["error"])
        assert len(project["gateway_calls"]) == before_ledger + 3

        mock_gateway.calls.clear()
        second.calls.clear()
        write_gateway(
            root,
            {
                "gateways": [
                    {"id": "g1", "url": mock_gateway.url},
                    {"id": "g2", "url": second.url},
                ],
                "models": {"fast": {"model": "provider/model-a", "gateways": ["g1", "g2"]}},
                "default_model": "fast",
                "fallback": False,
            },
        )
        mock_gateway.queue.append({"status": 500, "body": {"error": "down"}})
        second.queue.append({"status": 200, "body": success_body()})
        with pytest.raises(ForgeError) as no_fallback:
            gateway.complete(project, model="fast", messages=[{"role": "user", "content": "x"}])
        assert no_fallback.value.code == "gateway_failed"
        assert len(mock_gateway.posts) == 1
        assert len(second.posts) == 0
    finally:
        second.close()


def test_gateway_redirect_missing_key_and_redaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_gateway: MockGateway,
) -> None:
    target = MockGateway()
    try:
        root = tmp_path / "security"
        (root / ".forge").mkdir(parents=True)
        project = {"id": "prj_security", "root": str(root), "current_stage": "build"}
        write_gateway(
            root,
            {
                "gateways": [{"id": "g1", "url": mock_gateway.url}],
                "models": {"fast": {"model": "provider/model-a"}},
            },
        )
        mock_gateway.queue.append(
            {"status": 302, "headers": {"Location": target.url + "/captured"}, "body": {}}
        )
        with pytest.raises(ForgeError) as redirected:
            gateway.complete(project, model="fast", messages=[{"role": "user", "content": "x"}])
        assert redirected.value.code == "gateway_failed"
        assert len(mock_gateway.posts) == 1
        assert len(target.posts) == 0
        assert project["gateway_calls"][-1]["http_status"] == 302

        monkeypatch.delenv("MISSING_GATEWAY_KEY", raising=False)
        write_gateway(
            root,
            {
                "gateways": [
                    {
                        "id": "g1",
                        "url": mock_gateway.url,
                        "api_key_env": "MISSING_GATEWAY_KEY",
                    }
                ],
                "models": {"fast": {"model": "provider/model-a"}},
            },
        )
        before = len(mock_gateway.posts)
        with pytest.raises(ForgeError) as missing_key:
            gateway.complete(project, model="fast", messages=[{"role": "user", "content": "x"}])
        assert missing_key.value.code == "gateway_auth"
        assert len(mock_gateway.posts) == before
        skipped = project["gateway_calls"][-1]
        assert skipped["status"] == "skipped"
        assert "MISSING_GATEWAY_KEY" in str(skipped["error"])
    finally:
        target.close()
