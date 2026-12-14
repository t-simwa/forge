from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from forge import performance, stacks, verification
from forge.core import ForgeError


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        if self.path == "/slow":
            time.sleep(0.05)
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture()
def service() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _project(root: Path) -> dict:
    return {
        "id": "prj_performance",
        "slug": "performance",
        "name": "Performance",
        "root": str(root),
    }


def test_smoke_load_passes_and_records_evidence(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path)

    report = performance.generate(
        project,
        "verification",
        url=service,
        paths=["/ok"],
        requests=6,
        concurrency=3,
        p95_ms=5000,
        error_rate=0,
    )

    assert report["status"] == "passed", report["errors"]
    assert report["ok"] is True
    assert report["requests"] == 6
    assert report["concurrency"] == 3
    assert report["counts"]["2xx"] == 6
    assert report["metrics"]["p95"] <= 5000
    assert report["metrics"]["error_rate"] == 0
    report_path = tmp_path / ".forge" / "performance" / "report.json"
    assert report_path.exists()
    assert performance.latest(project, "verification")["status"] == "passed"

    entries = performance.record(project, "verification", report)
    assert entries[0]["kind"] == "performance"
    assert entries[0]["exit_code"] == 0
    assert project["stages"]["verification"]["last_performance"]["ok"] is True


def test_latency_budget_failure_blocks_verification(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path)

    report = performance.generate(
        project,
        "verification",
        url=service,
        paths=["/slow"],
        requests=4,
        concurrency=2,
        p95_ms=1,
    )

    assert report["status"] == "failed"
    assert report["ok"] is False
    assert any("p95 latency" in error for error in report["errors"])

    checked = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []}, performance=report
    )
    assert checked["ok"] is False
    assert any("performance gate failed" in error for error in checked["errors"])

    (tmp_path / "performance.json").write_text(
        json.dumps(
            {
                "url": service,
                "paths": ["/slow"],
                "requests": 4,
                "concurrency": 2,
                "p95_ms": 1,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ForgeError) as exc:
        performance.require(project, "verification")
    assert exc.value.code == "performance"


def test_error_rate_failure_blocks_gate(tmp_path: Path, service: str) -> None:
    project = _project(tmp_path)

    report = performance.generate(
        project,
        "verification",
        url=service,
        paths=["/missing"],
        requests=4,
        concurrency=2,
        error_rate=0.01,
    )

    assert report["status"] == "failed"
    assert report["counts"]["4xx"] == 4
    assert report["metrics"]["error_rate"] == 1
    assert any("error rate" in error for error in report["errors"])


def test_performance_skips_without_budget(tmp_path: Path) -> None:
    report = performance.generate(_project(tmp_path), "build")
    assert report["ok"] is True
    assert report["status"] == "skipped"
    assert report["reason"] == "no performance budget declared"
    assert performance.record(_project(tmp_path), "build", report) == []


def test_disabled_config_skips(tmp_path: Path) -> None:
    (tmp_path / "performance.json").write_text(
        json.dumps({"enabled": False, "url": "http://127.0.0.1:9"}),
        encoding="utf-8",
    )
    report = performance.generate(_project(tmp_path), "build")
    assert report["ok"] is True
    assert report["status"] == "skipped"
    assert report["reason"] == "performance checks are disabled"


def test_invalid_config_returns_error(tmp_path: Path) -> None:
    (tmp_path / "performance.json").write_text(
        json.dumps({"requests": 2, "concurrency": 5, "method": "POST"}),
        encoding="utf-8",
    )
    report = performance.generate(_project(tmp_path), "build")

    assert report["status"] == "error"
    assert report["ok"] is False
    assert any("concurrency cannot exceed requests" in error for error in report["errors"])
    assert any("method must be GET or HEAD" in error for error in report["errors"])


def test_performance_plan_detects_static_app(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = stacks.performance_plan(tmp_path)
    assert plan["applicable"] is True
    assert plan["standard"] == "p95 latency and error rate"
    assert plan["url"] == "http://127.0.0.1:4173"


def test_cli_performance_records_evidence(forge, project, service: str) -> None:
    _data, root = project
    result = forge.run(
        "performance",
        "--path",
        str(root),
        "--stage",
        "build",
        "--url",
        service,
        "--request-path",
        "/ok",
        "--requests",
        "3",
        "--concurrency",
        "1",
        "--p95-ms",
        "5000",
        "--error-rate",
        "0",
        "--record",
    )
    assert result["ok"] is True, result
    assert result["status"] == "passed"
    assert result["evidence"][0]["kind"] == "performance"
