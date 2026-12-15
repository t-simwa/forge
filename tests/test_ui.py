from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from conftest import Forge
from forge.ui import Handler, active_project, status_view


def test_status_view_is_derived_and_revisioned(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    forge.run("active", "--path", str(root))
    p, _ = active_project(forge_config(forge), None)
    view = status_view(p)
    assert view["ok"] is True
    assert view["stage"]["id"] == "intake"
    assert view["progress"]["total"] == 17
    assert view["todos"]
    assert view["next_action"]
    assert view["autonomy"]["current_step"]["kind"] == "research"
    assert view["autonomy"]["card"]["risk"] == "LOW"
    assert view["autonomy"]["card"]["approval"]["scope"]["step_id"]


def test_server_status_and_projects(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    forge.run("active", "--path", str(root))
    forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "intake",
        "--complete",
        "--register",
        "--approve",
    )
    Handler.config = forge_config(forge)
    Handler.initial = None
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=5) as response:
            data = json.loads(response.read())
        assert data["ok"] is True
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/projects", timeout=5) as response:
            projects = json.loads(response.read())
        assert len(projects) == 1
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/portfolio", timeout=5
        ) as response:
            portfolio = json.loads(response.read())
        assert portfolio["ok"] is True
        assert portfolio["totals"]["projects"] == 1
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/artifacts", timeout=5
        ) as response:
            artifacts = json.loads(response.read())
        assert artifacts["ok"] is True
        assert len(artifacts["artifacts"]) == 1
        preview = artifacts["artifacts"][0]["preview_url"]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{preview}", timeout=5) as response:
            assert response.status == 200
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/telemetry?project={data['project']['id']}&cost=1",
            timeout=5,
        ) as response:
            telemetry = json.loads(response.read())
        assert telemetry["ok"] is True
        assert telemetry["summary"]["runs"] == 0
        assert "step_success_rate" in telemetry["metrics"]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
            page = response.read().decode("utf-8")
        assert "tabTelemetry" in page
        assert "/api/telemetry" in page
        assert "tabPortfolio" in page
        assert "/api/portfolio" in page
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=json.dumps({"action": "next"}).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            run = json.loads(response.read())
        assert run["ok"] is True
        assert run["result"]["step"]["kind"] == "research"
        assert run["result"]["card"]["risk"] == "LOW"
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=json.dumps(
                {
                    "action": "review",
                    "view": "evidence",
                    "step": run["result"]["step"]["id"],
                }
            ).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            review = json.loads(response.read())
        assert review["ok"] is True
        assert review["result"]["view"] == "evidence"
        assert review["result"]["artifacts"]["artifacts"]
    finally:
        server.shutdown()
        server.server_close()


def forge_config(forge: Forge):
    from forge.config import load_config

    old = dict(__import__("os").environ)
    __import__("os").environ.update(forge.env)
    try:
        return load_config()
    finally:
        __import__("os").environ.clear()
        __import__("os").environ.update(old)
