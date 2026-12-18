from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import artifacts, autonomy, cache, docs, telemetry, toolchain
from forge.agent import workspace as agent_workspace
from forge.core import ForgeError
from forge.lifecycle import stage_def


def write_cache_config(root: Path, data: dict[str, Any]) -> None:
    (root / ".forge").mkdir(parents=True, exist_ok=True)
    (root / ".forge" / "cache.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def base_config(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "enabled": True,
        "ttl_seconds": 3600,
        "max_bytes": 1024 * 1024,
        "max_entry_bytes": 512 * 1024,
        "output_paths": [],
        "remote": None,
    }
    data.update(overrides)
    return data


def put_manual(project: dict[str, Any], label: str, value: Any) -> str:
    key = cache.key_for("manual", {"label": label})
    cache.put_json(project, "manual", key, value, {"label": label, "duration_ms": 123})
    return key


def project_state(root: Path) -> dict[str, Any]:
    data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    data["root"] = str(root)
    return data


class MockCacheServer:
    def __init__(self, *, token: str | None = None, list_enabled: bool = True) -> None:
        self.token = token
        self.list_enabled = list_enabled
        self.objects: dict[str, bytes] = {}
        self.entries: dict[str, bytes] = {}
        self.calls: list[dict[str, Any]] = []
        self.redirect_once: set[str] = set()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _authorized(self) -> bool:
                if owner.token is None:
                    return True
                return self.headers.get("Authorization") == f"Bearer {owner.token}"

            def _send(
                self, status: int, body: bytes = b"", content_type: str = "text/plain"
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def _record(self, method: str, body: bytes = b"") -> None:
                owner.calls.append(
                    {
                        "method": method,
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": body,
                    }
                )

            def do_GET(self) -> None:
                self._record("GET")
                if not self._authorized():
                    self._send(401, b"unauthorized")
                    return
                if self.path in owner.redirect_once:
                    self.send_response(302)
                    self.send_header("Location", owner.url + "/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/entries":
                    if not owner.list_enabled:
                        self._send(404, b"not found")
                        return
                    rows = []
                    for key, raw in owner.entries.items():
                        try:
                            entry = json.loads(raw.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            continue
                        rows.append({"key": key, "namespace": entry.get("namespace")})
                    self._send(
                        200,
                        json.dumps({"entries": rows}).encode("utf-8"),
                        "application/json",
                    )
                    return
                if self.path.startswith("/entries/") and self.path.endswith(".json"):
                    key = self.path[len("/entries/") : -len(".json")]
                    raw = owner.entries.get(key)
                    if raw is None:
                        self._send(404, b"not found")
                    else:
                        self._send(200, raw, "application/json")
                    return
                if self.path.startswith("/objects/"):
                    digest = self.path[len("/objects/") :]
                    raw = owner.objects.get(digest)
                    if raw is None:
                        self._send(404, b"not found")
                    else:
                        self._send(200, raw, "application/octet-stream")
                    return
                self._send(404, b"not found")

            def do_PUT(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                self._record("PUT", raw)
                if not self._authorized():
                    self._send(401, b"unauthorized")
                    return
                if self.path.startswith("/entries/") and self.path.endswith(".json"):
                    key = self.path[len("/entries/") : -len(".json")]
                    owner.entries[key] = raw
                    self._send(201)
                    return
                if self.path.startswith("/objects/"):
                    digest = self.path[len("/objects/") :]
                    owner.objects[digest] = raw
                    self._send(201)
                    return
                self._send(404, b"not found")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def mock_cache_server():
    server = MockCacheServer(token="secret-cache-token")
    try:
        yield server
    finally:
        server.close()


def test_cache_config_validation_status_and_disabled_default(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    status = forge.run("cache", "--path", str(root), "--action", "status")
    assert status["ok"] is True
    assert status["configured"] is False
    assert status["enabled"] is False
    assert status["local"]["entries"] == 0
    assert status["remote"]["configured"] is False
    assert status["stats"]["hits"] == 0

    def rejects(data: dict[str, Any], needle: str) -> None:
        write_cache_config(root, data)
        with pytest.raises(ForgeError) as exc:
            cache.load_config({"root": str(root)})
        assert exc.value.code == "cache_config"
        assert needle in str(exc.value)

    rejects({"enabled": "yes"}, "boolean")
    rejects({"ttl_seconds": 0}, "positive")
    rejects({"max_bytes": 100, "max_entry_bytes": 200}, "must not exceed")
    rejects({"output_paths": ["../escape"]}, "stay inside")
    rejects({"output_paths": ["/absolute"]}, "relative")
    rejects({"output_paths": [".forge/data"]}, "protected")
    rejects({"output_paths": [".env"]}, "protected")
    rejects({"remote": {"type": "ftp"}}, "directory or http")
    rejects({"remote": {"type": "http", "url": "http://example.com"}}, "must use https")
    rejects({"remote": {"type": "http", "url": "https://u:p@example.com"}}, "credentials")
    rejects({"remote": {"type": "http", "url": "https://example.com?x=1"}}, "query or fragment")
    rejects(
        {"remote": {"type": "http", "url": "https://example.com", "token_env": "bad-name"}},
        "token_env",
    )
    rejects(
        {"remote": {"type": "http", "url": "https://example.com", "extra": 1}},
        "unknown setting",
    )
    rejects({"remote": {"type": "directory", "path": str(root / "remote")}}, "outside")
    rejects({"remote": {"type": "directory", "path": "remote"}}, "outside")
    rejects(
        {"remote": {"type": "directory", "path": str(tmp_path / "remote"), "auto_pull": "yes"}},
        "boolean",
    )
    rejects({"unknown": True}, "unknown setting")

    remote = tmp_path / "shared"
    write_cache_config(
        root,
        base_config(
            remote={
                "type": "directory",
                "path": str(remote),
                "auto_pull": True,
                "auto_push": False,
                "timeout": 5,
            }
        ),
    )
    cfg = cache.load_config({"root": str(root)})
    assert cfg["enabled"] is True
    assert cfg["remote"]["type"] == "directory"
    assert cfg["remote"]["path"] == str(remote.resolve())
    assert cfg["remote"]["auto_pull"] is True
    assert cfg["remote"]["auto_push"] is False


def test_local_cache_roundtrip_integrity_expiry_limits_and_eviction(
    project: tuple[dict, Path],
) -> None:
    _data, root = project
    project_data = {"root": str(root)}
    write_cache_config(root, base_config(max_bytes=1000, max_entry_bytes=1000))

    key = cache.key_for("manual", {"label": "one"})
    stored = cache.put_json(project_data, "manual", key, {"value": "hello"}, {"duration_ms": 250})
    assert stored["ok"] is True
    assert stored["entry"]["key"] == key
    hit = cache.get_json(project_data, "manual", key)
    assert hit is not None
    assert hit["value"] == {"value": "hello"}
    assert hit["source"] == "local"
    status = cache.status(project_data)
    assert status["local"]["entries"] == 1
    assert status["stats"]["hits"] == 1
    assert status["stats"]["misses"] == 0
    assert status["stats"]["reused_duration_ms"] == 250
    assert status["stats"]["reused_bytes"] > 0

    missing = cache.key_for("manual", {"label": "missing"})
    assert cache.get_json(project_data, "manual", missing) is None
    assert cache.stats(project_data)["misses"] == 1

    blob = cache._blob_path(cache._root(project_data), stored["entry"]["files"][0]["digest"])
    blob.write_bytes(b"tampered")
    assert cache.get_json(project_data, "manual", key) is None
    assert cache.stats(project_data)["corruptions"] == 1
    assert cache.list_entries(project_data) == []

    first = put_manual(project_data, "entry-one", {"content": "a" * 600})
    assert cache.list_entries(project_data)[0]["key"] == first
    entry_path = cache._entry_path(cache._root(project_data), first)
    old_entry = json.loads(entry_path.read_text(encoding="utf-8"))
    old_entry["last_used_at"] = "2000-01-01T00:00:00+00:00"
    entry_path.write_text(json.dumps(old_entry), encoding="utf-8")
    second = put_manual(project_data, "entry-two", {"content": "b" * 600})
    entries = {row["key"] for row in cache.list_entries(project_data)}
    assert entries == {second}
    assert cache.stats(project_data)["evictions"] >= 1

    expired_key = put_manual(project_data, "expire", {"value": "soon"})
    entry_path = cache._entry_path(cache._root(project_data), expired_key)
    entry = json.loads(entry_path.read_text(encoding="utf-8"))
    entry["expires_at"] = "2000-01-01T00:00:00+00:00"
    entry_path.write_text(json.dumps(entry), encoding="utf-8")
    assert cache.get_json(project_data, "manual", expired_key) is None
    assert expired_key not in {row["key"] for row in cache.list_entries(project_data)}

    bad_json_key = cache.key_for("manual", {"label": "bad-json"})
    cache.put_entry(project_data, "manual", bad_json_key, {"data": b"not json"})
    assert cache.get_json(project_data, "manual", bad_json_key) is None
    assert bad_json_key not in {row["key"] for row in cache.list_entries(project_data)}

    with pytest.raises(ForgeError) as exc:
        cache.put_entry(
            project_data, "manual", cache.key_for("manual", {"label": "big"}), {"data": b"x" * 1200}
        )
    assert exc.value.code == "cache_entry_too_large"
    with pytest.raises(ForgeError) as ns_exc:
        cache.key_for("Bad Namespace", {"x": 1})
    assert ns_exc.value.code == "cache_namespace"
    with pytest.raises(ForgeError) as key_exc:
        cache.get_entry(project_data, "manual", "not-a-key")
    assert key_exc.value.code == "cache_key"


def test_cache_verify_prune_clear_and_cli_manual_roundtrip(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    write_cache_config(root, base_config())
    source = root / "input.bin"
    source.write_bytes(b"manual cache payload")
    output = root / "output.bin"

    put = forge.run(
        "cache",
        "--path",
        str(root),
        "--action",
        "put",
        "--namespace",
        "manual",
        "--label",
        "demo",
        "--file",
        str(source),
    )
    assert put["ok"] is True
    key = put["key"]
    listed = forge.run("cache", "--path", str(root), "--action", "list", "--namespace", "manual")
    assert listed["count"] == 1
    assert listed["entries"][0]["key"] == key
    inspected = forge.run("cache", "--path", str(root), "--action", "inspect", "--key", key)
    assert inspected["ok"] is True
    assert inspected["entry"]["metadata"]["kind"] == "manual"
    fetched = forge.run(
        "cache",
        "--path",
        str(root),
        "--action",
        "get",
        "--namespace",
        "manual",
        "--label",
        "demo",
        "--output",
        str(output),
    )
    assert fetched["ok"] is True
    assert output.read_bytes() == b"manual cache payload"
    text_fetched = forge.run(
        "cache",
        "--path",
        str(root),
        "--action",
        "get",
        "--namespace",
        "manual",
        "--label",
        "demo",
    )
    assert text_fetched["content"] == "manual cache payload"
    missing = forge.run(
        "cache",
        "--path",
        str(root),
        "--action",
        "get",
        "--namespace",
        "manual",
        "--label",
        "missing",
        ok=False,
    )
    assert missing["_returncode"] == 2
    assert missing["code"] == "cache_miss"

    entry_path = cache._entry_path(cache._root({"root": str(root)}), key)
    entry = json.loads(entry_path.read_text(encoding="utf-8"))
    blob = cache._blob_path(cache._root({"root": str(root)}), entry["files"][0]["digest"])
    blob.write_bytes(b"corrupt")
    failed_verify = forge.run("cache", "--path", str(root), "--action", "verify", ok=False)
    assert failed_verify["_returncode"] == 2
    assert failed_verify["ok"] is False
    assert any("corrupt blob" in error for error in failed_verify["errors"])
    orphan = cache._blob_path(cache._root({"root": str(root)}), "a" * 64)
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"orphan")
    pruned = forge.run("cache", "--path", str(root), "--action", "prune")
    assert pruned["ok"] is True
    assert pruned["entries_removed"] >= 1
    assert pruned["orphan_blobs_removed"] >= 1
    verified = forge.run("cache", "--path", str(root), "--action", "verify")
    assert verified["ok"] is True
    refused = forge.run("cache", "--path", str(root), "--action", "clear", ok=False)
    assert refused["_returncode"] == 2
    assert refused["code"] == "cache_clear"
    cleared = forge.run("cache", "--path", str(root), "--action", "clear", "--yes")
    assert cleared["ok"] is True
    assert cleared["entries_removed"] == 0
    assert cache.list_entries({"root": str(root)}) == []


def test_remote_directory_push_pull_auto_sync_and_corruption(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _data, root = project
    project_data = {"root": str(root)}
    remote = tmp_path / "shared-cache"
    write_cache_config(
        root,
        base_config(remote={"type": "directory", "path": str(remote)}),
    )

    first = put_manual(project_data, "first", {"value": 1})
    second = put_manual(project_data, "second", {"value": 2})
    pushed = forge.run("cache", "--path", str(root), "--action", "push", "--all")
    assert pushed["ok"] is True
    assert pushed["pushed"] == 2
    assert pushed["failed"] == []
    assert (remote / "entries" / f"{first}.json").is_file()

    cache.clear_store(project_data)
    assert cache.get_json(project_data, "manual", first) is None
    assert cache.stats(project_data)["misses"] >= 1
    assert not (root / ".forge" / "cache" / "entries").exists()

    pulled = forge.run("cache", "--path", str(root), "--action", "pull", "--key", first)
    assert pulled["ok"] is True
    assert pulled["pulled"] is True
    assert cache.get_json(project_data, "manual", first)["value"] == {"value": 1}

    pulled_all = forge.run(
        "cache", "--path", str(root), "--action", "pull", "--all", "--namespace", "manual"
    )
    assert pulled_all["ok"] is True
    assert set(pulled_all["keys"]) == {first, second}
    missing_key = cache.key_for("manual", {"label": "absent"})
    absent = forge.run(
        "cache",
        "--path",
        str(root),
        "--action",
        "pull",
        "--key",
        missing_key,
        ok=False,
    )
    assert absent["_returncode"] == 2
    assert absent["reason"] == "not found in remote cache"

    write_cache_config(
        root,
        base_config(
            remote={
                "type": "directory",
                "path": str(remote),
                "auto_pull": True,
                "auto_push": True,
            }
        ),
    )
    auto_key = put_manual(project_data, "auto", {"value": 3})
    auto_stored = cache.get_json(project_data, "manual", auto_key)
    assert auto_stored is not None
    cache.clear_store(project_data)
    auto_hit = cache.get_json(project_data, "manual", auto_key)
    assert auto_hit is not None
    assert auto_hit["value"] == {"value": 3}
    assert auto_hit["source"] == "remote"
    assert (root / ".forge" / "cache" / "entries").is_dir()

    remote_entry_path = remote / "entries" / f"{first}.json"
    remote_entry = json.loads(remote_entry_path.read_text(encoding="utf-8"))
    remote_blob = remote / "objects" / remote_entry["files"][0]["digest"]
    remote_blob.write_bytes(b"corrupted-remote")
    cache.clear_store(project_data)
    write_cache_config(root, base_config(remote={"type": "directory", "path": str(remote)}))
    with pytest.raises(ForgeError) as exc:
        cache.pull_entry(project_data, first)
    assert exc.value.code == "cache_remote"
    assert "failed integrity check" in str(exc.value)

    write_cache_config(root, base_config())
    with pytest.raises(ForgeError) as no_remote:
        cache.push_entry(project_data, first)
    assert no_remote.value.code == "cache_remote"


def test_remote_http_push_pull_auth_redirect_listing_and_errors(
    project: tuple[dict, Path], mock_cache_server: MockCacheServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    project_data = {"root": str(root)}
    write_cache_config(
        root,
        base_config(
            remote={
                "type": "http",
                "url": mock_cache_server.url,
                "token_env": "TEST_CACHE_TOKEN",
                "timeout": 5,
            }
        ),
    )
    key = cache.key_for("manual", {"label": "http"})
    cache.put_json(project_data, "manual", key, {"value": "http"}, {"duration_ms": 40})

    monkeypatch.delenv("TEST_CACHE_TOKEN", raising=False)
    with pytest.raises(ForgeError) as missing_token:
        cache.push_entry(project_data, key)
    assert missing_token.value.code == "cache_remote"
    assert "TEST_CACHE_TOKEN" in str(missing_token.value)
    assert mock_cache_server.calls == []

    monkeypatch.setenv("TEST_CACHE_TOKEN", "secret-cache-token")
    pushed = cache.push_entry(project_data, key)
    assert pushed["ok"] is True
    assert pushed["pushed"] is True
    assert mock_cache_server.calls
    assert all(
        call["headers"].get("authorization") == "Bearer secret-cache-token"
        for call in mock_cache_server.calls
    )
    status = cache.status(project_data)
    assert status["remote"]["token_present"] is True
    assert "secret-cache-token" not in json.dumps(status)

    cache.clear_store(project_data)
    assert cache.get_entry(project_data, "manual", key) is None
    pulled = cache.pull_entry(project_data, key)
    assert pulled["ok"] is True
    assert cache.get_json(project_data, "manual", key)["value"] == {"value": "http"}

    second = cache.key_for("manual", {"label": "http-two"})
    cache.put_json(project_data, "manual", second, {"value": "two"})
    cache.push_entry(project_data, second)
    cache.clear_store(project_data)
    listed = cache.pull_all(project_data, "manual")
    assert listed["ok"] is True
    assert set(listed["keys"]) == {key, second}

    missing_entry = cache.pull_entry(project_data, cache.key_for("manual", {"label": "absent"}))
    assert missing_entry["ok"] is False
    assert "not found" in missing_entry["reason"]

    mock_cache_server.redirect_once.add(f"/entries/{key}.json")
    cache.clear_store(project_data)
    with pytest.raises(ForgeError) as redirected:
        cache.pull_entry(project_data, key)
    assert redirected.value.code == "cache_remote"
    assert "302" in str(redirected.value)


def test_verification_cache_reuses_success_restores_outputs_and_records_evidence(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    data = project_state(root)
    source = root / "src" / "app.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("print('v1')\n", encoding="utf-8")
    write_cache_config(root, base_config(output_paths=["dist/**"]))

    calls: list[list[str]] = []
    failing_build = {"value": False}

    def fake_available(_root: Path) -> list[dict[str, Any]]:
        return [
            {"label": "test", "command": ["python", "-m", "pytest", "-q"], "available": True},
            {"label": "build", "command": ["python", "-m", "build"], "available": True},
        ]

    def fake_run(
        command: list[str],
        cwd: Path,
        timeout: int = 900,
        env: dict[str, str] | None = None,
        check: bool = False,
        project: dict[str, Any] | None = None,
        profile: str = "implement",
    ) -> dict[str, Any]:
        calls.append(list(command))
        if command[0] == "python" and "pytest" in command:
            return {
                "command": " ".join(command),
                "exit_code": 0,
                "stdout": "2 passed",
                "stderr": "",
                "duration_ms": 100,
                "cwd": str(cwd),
                "timestamp": "2026-01-01T00:00:00+00:00",
                "ok": True,
            }
        if failing_build["value"]:
            return {
                "command": " ".join(command),
                "exit_code": 1,
                "stdout": "",
                "stderr": "build failed",
                "duration_ms": 50,
                "cwd": str(cwd),
                "timestamp": "2026-01-01T00:00:00+00:00",
                "ok": False,
            }
        output = cwd / "dist" / "app.txt"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("bundle", encoding="utf-8")
        return {
            "command": " ".join(command),
            "exit_code": 0,
            "stdout": "built",
            "stderr": "",
            "duration_ms": 200,
            "cwd": str(cwd),
            "timestamp": "2026-01-01T00:00:00+00:00",
            "ok": True,
        }

    monkeypatch.setattr(toolchain, "available_commands", fake_available)
    monkeypatch.setattr(toolchain, "run", fake_run)

    first = toolchain.validate(data, "build", labels=("test", "build"))
    assert first["ok"] is True
    assert len(calls) == 2
    test_row = next(row for row in first["commands"] if row["label"] == "test")
    build_row = next(row for row in first["commands"] if row["label"] == "build")
    assert test_row["cache"]["hit"] is False
    assert test_row["cache"]["stored"] is True
    assert build_row["cache"]["outputs"]["captured"] is True
    assert build_row["cache"]["outputs"]["files"] == ["dist/app.txt"]
    assert (root / "dist" / "app.txt").read_text(encoding="utf-8") == "bundle"

    (root / "dist" / "app.txt").unlink()
    second = toolchain.validate(data, "build", labels=("test", "build"))
    assert second["ok"] is True
    assert len(calls) == 2
    test_row = next(row for row in second["commands"] if row["label"] == "test")
    build_row = next(row for row in second["commands"] if row["label"] == "build")
    assert test_row["cache"]["hit"] is True
    assert test_row["cache"]["source"] == "local"
    assert test_row["cache"]["key"] == first["commands"][0]["cache"]["key"]
    assert build_row["cache"]["hit"] is True
    assert build_row["cache"]["outputs_restored"] == ["dist/app.txt"]
    assert (root / "dist" / "app.txt").read_text(encoding="utf-8") == "bundle"
    assert second["commands"][0]["duration_ms"] == 100

    entries = toolchain.record_validation(data, "build", second)
    assert len(entries) == 2
    assert all(row["cache"]["hit"] is True for row in entries)
    evidence_file = root / ".forge" / "evidence" / f"{entries[0]['id']}.json"
    stored_evidence = json.loads(evidence_file.read_text(encoding="utf-8"))
    assert stored_evidence["cache"]["key"] == entries[0]["cache"]["key"]

    source.write_text("print('v2')\n", encoding="utf-8")
    third = toolchain.validate(data, "build", labels=("test", "build"))
    assert third["ok"] is True
    assert len(calls) == 4
    assert all(row["cache"]["hit"] is False for row in third["commands"])

    source.write_text("print('v3')\n", encoding="utf-8")
    failing_build["value"] = True
    failed = toolchain.validate(data, "build", labels=("test", "build"))
    assert failed["ok"] is False
    failed_build = next(row for row in failed["commands"] if row["label"] == "build")
    assert failed_build["ok"] is False
    assert "cache" not in failed_build
    before_retry = len(calls)
    retried = toolchain.validate(data, "build", labels=("test", "build"))
    assert retried["ok"] is False
    assert len(calls) == before_retry + 1
    retried_test = next(row for row in retried["commands"] if row["label"] == "test")
    retried_build = next(row for row in retried["commands"] if row["label"] == "build")
    assert retried_test["cache"]["hit"] is True
    assert "cache" not in retried_build

    monkeypatch.setattr(toolchain, "available_commands", fake_available)
    no_cache = toolchain.validate(data, "build", labels=("test",), use_cache=False)
    assert no_cache["ok"] is True
    assert "cache" not in no_cache["commands"][0]


def test_uncaptured_build_outputs_are_not_served_from_cache(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    data = project_state(root)
    write_cache_config(
        root,
        base_config(max_bytes=1500, max_entry_bytes=1500, output_paths=["dist/**"]),
    )
    calls: list[list[str]] = []

    def fake_available(_root: Path) -> list[dict[str, Any]]:
        return [{"label": "build", "command": ["python", "-m", "build"], "available": True}]

    def fake_run(
        command: list[str],
        cwd: Path,
        timeout: int = 900,
        env: dict[str, str] | None = None,
        check: bool = False,
        project: dict[str, Any] | None = None,
        profile: str = "implement",
    ) -> dict[str, Any]:
        calls.append(list(command))
        output = cwd / "dist" / "bundle.bin"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"".join(hashlib.sha256(str(i).encode()).digest() for i in range(120)))
        return {
            "command": " ".join(command),
            "exit_code": 0,
            "stdout": "built",
            "stderr": "",
            "duration_ms": 10,
            "cwd": str(cwd),
            "timestamp": "2026-01-01T00:00:00+00:00",
            "ok": True,
        }

    monkeypatch.setattr(toolchain, "available_commands", fake_available)
    monkeypatch.setattr(toolchain, "run", fake_run)
    first = toolchain.validate(data, "build", labels=("build",))
    assert first["commands"][0]["cache"]["outputs"]["captured"] is False
    second = toolchain.validate(data, "build", labels=("build",))
    assert second["commands"][0]["cache"]["hit"] is False
    assert len(calls) == 2


def test_verification_cache_can_be_forced_and_trees_change_with_inputs(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    data = project_state(root)
    calls: list[list[str]] = []

    def fake_available(_root: Path) -> list[dict[str, Any]]:
        return [{"label": "test", "command": ["python", "-m", "pytest", "-q"], "available": True}]

    def fake_run(
        command: list[str],
        cwd: Path,
        timeout: int = 900,
        env: dict[str, str] | None = None,
        check: bool = False,
        project: dict[str, Any] | None = None,
        profile: str = "implement",
    ) -> dict[str, Any]:
        calls.append(list(command))
        return {
            "command": " ".join(command),
            "exit_code": 0,
            "stdout": "4 passed",
            "stderr": "",
            "duration_ms": 75,
            "cwd": str(cwd),
            "timestamp": "2026-01-01T00:00:00+00:00",
            "ok": True,
        }

    monkeypatch.setattr(toolchain, "available_commands", fake_available)
    monkeypatch.setattr(toolchain, "run", fake_run)

    first = toolchain.validate(data, "build", use_cache=True)
    assert first["ok"] is True
    assert first["commands"][0]["cache"]["stored"] is True
    assert len(calls) == 1

    second = toolchain.validate(data, "build", use_cache=True)
    assert second["ok"] is True
    assert second["commands"][0]["cache"]["hit"] is True
    assert len(calls) == 1

    default = toolchain.validate(data, "build")
    assert default["ok"] is True
    assert "cache" not in default["commands"][0]
    assert len(calls) == 2

    source = root / "src" / "app.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("print('changed')\n", encoding="utf-8")
    third = toolchain.validate(data, "build", use_cache=True)
    assert third["commands"][0]["cache"]["hit"] is False
    assert len(calls) == 3


def test_run_tests_uses_verification_cache(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    data = project_state(root)
    tests = root / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "test_sample.py").write_text("def test_sample():\n    assert True\n", encoding="utf-8")
    write_cache_config(root, base_config())
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        cwd: Path,
        timeout: int = 900,
        env: dict[str, str] | None = None,
        check: bool = False,
        project: dict[str, Any] | None = None,
        profile: str = "implement",
    ) -> dict[str, Any]:
        calls.append(list(command))
        return {
            "command": " ".join(command),
            "exit_code": 0,
            "stdout": "1 passed",
            "stderr": "",
            "duration_ms": 80,
            "cwd": str(cwd),
            "timestamp": "2026-01-01T00:00:00+00:00",
            "ok": True,
        }

    monkeypatch.setattr(toolchain, "run", fake_run)
    first = toolchain.run_tests(data, "build", full=True)
    assert first["ok"] is True
    assert first["selection"]["full"] is True
    assert first["stage"] == "build"
    assert first["cache"]["stored"] is True
    assert len(calls) == 1
    second = toolchain.run_tests(data, "build", full=True)
    assert second["ok"] is True
    assert second["cache"]["hit"] is True
    assert second["selection"]["full"] is True
    assert second["stage"] == "build"
    assert len(calls) == 1


def test_build_output_archive_excludes_protected_paths_and_blocks_traversal(
    project: tuple[dict, Path],
) -> None:
    _, root = project
    (root / "dist").mkdir(parents=True, exist_ok=True)
    (root / "dist" / "app.js").write_text("console.log(1)\n", encoding="utf-8")
    (root / "dist" / "secret.pem").write_text("key", encoding="utf-8")
    (root / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    archive = cache.archive_outputs(root, ["dist/**"], max_bytes=1024 * 1024)
    assert [row["path"] for row in archive["files"]] == ["dist/app.js"]
    assert archive["archive"]
    (root / "dist" / "app.js").unlink()
    restored = cache.restore_outputs(root, archive["archive"], ["dist/**"], max_bytes=1024 * 1024)
    assert restored["restored"] == ["dist/app.js"]
    assert (root / "dist" / "app.js").read_text(encoding="utf-8") == "console.log(1)\n"

    buffer = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        info = tarfile.TarInfo("../escape.txt")
        payload = b"bad"
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    with pytest.raises(ForgeError) as exc:
        cache.restore_outputs(root, buffer.getvalue(), ["dist/**"], max_bytes=1024)
    assert exc.value.code == "cache_corrupt_outputs"
    assert not (root.parent / "escape.txt").exists()

    with pytest.raises(ForgeError) as too_large:
        cache.archive_outputs(root, ["dist/**"], max_bytes=1)
    assert too_large.value.code == "cache_outputs_too_large"


def test_docs_cache_reuses_rendered_documents_and_respects_overrides(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    data = project_state(root)
    write_cache_config(root, base_config())
    first = docs.build(data, ("md", "html"))
    assert first["cache"]["hit"] is False
    assert first["cache"]["stored"] is True
    md_path = Path(first["files"]["md"])
    html_path = Path(first["files"]["html"])
    md_bytes = md_path.read_bytes()
    html_bytes = html_path.read_bytes()
    assert md_path.is_file() and html_path.is_file()

    second = docs.build(data, ("md", "html"))
    assert second["cache"]["hit"] is True
    assert second["cache"]["key"] == first["cache"]["key"]
    assert md_path.read_bytes() == md_bytes
    assert html_path.read_bytes() == html_bytes
    meta = json.loads((root / ".forge" / "docs" / "docs.json").read_text(encoding="utf-8"))
    assert meta["cache"]["hit"] is True

    cli = forge.run("docs", "--path", str(root), "--format", "md,html")
    assert cli["ok"] is True
    assert cli["cache"]["hit"] is True
    no_cache = forge.run("docs", "--path", str(root), "--format", "md,html", "--no-cache")
    assert no_cache["ok"] is True
    assert "cache" not in no_cache

    data["brief"]["idea"] = "A changed product brief"
    changed = docs.build(data, ("md", "html"))
    assert changed["cache"]["hit"] is False
    assert changed["cache"]["stored"] is True
    assert Path(changed["files"]["html"]).read_bytes() != html_bytes


def test_artifact_cache_reuses_validation_and_rendered_html(
    project: tuple[dict, Path],
) -> None:
    _, root = project
    data = project_state(root)
    write_cache_config(root, base_config())
    source = root / "brief.md"
    text = "\n".join(
        [
            "# Project Brief",
            "",
            "## Problem",
            ""
            + "A long enough description of the invoicing problem for the product brief and customer workflow.",
            "",
            "## Scope",
            "",
            "A long enough description of the delivery scope, interfaces and boundaries for this product.",
            "",
            "## Non-goals",
            "",
            "A long enough description of what this project deliberately excludes from the first release.",
            "",
            "## Sources",
            "",
            "Reference: https://example.com/brief",
            "",
        ]
    )
    source.write_text(text, encoding="utf-8")

    first = artifacts.add_artifact(data, "intake", "project-brief", source)
    assert first["status"] == "validated"
    assert first["cache"]["hit"] is False
    assert first["cache"]["stored"] is True
    html_path = Path(first["rendered"]["html"])
    assert html_path.is_file()
    html_text = html_path.read_text(encoding="utf-8")
    assert "Project Brief" in html_text

    html_path.unlink()
    second = artifacts.add_artifact(data, "intake", "project-brief", source)
    assert second["version"] == first["version"] + 1
    assert second["cache"]["hit"] is True
    assert Path(second["rendered"]["html"]).read_text(encoding="utf-8") == html_text
    assert second["status"] == "validated"

    source.write_text("# Project Brief\n\nToo short.", encoding="utf-8")
    invalid = artifacts.add_artifact(data, "intake", "project-brief", source)
    assert invalid["status"] == "draft"
    assert invalid["cache"]["hit"] is False
    assert invalid["cache"]["stored"] is False
    assert invalid["cache"]["reason"] == "validation failed"
    assert len(cache.list_entries({"root": str(root)}, "artifact")) == 1


def test_research_cache_skips_agent_and_charges_no_budget_on_hit(
    project: tuple[dict, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = project
    data = project_state(root)
    write_cache_config(root, base_config())
    stage = stage_def("intake")
    calls: list[str] = []
    payload = {
        "status": "complete",
        "synthesis": "Cached research.",
        "budget_units": 3,
        "sources": [
            {
                "url": "https://example.com/source",
                "title": "Source",
                "excerpt": "Evidence.",
                "confidence": "high",
            }
        ],
        "claims": [{"claim": "Scope must be explicit.", "sources": ["https://example.com/source"]}],
    }

    def fake_agent(
        project_data: dict[str, Any], step: dict[str, Any], stage_defn: Any, prompt: str
    ) -> dict[str, Any]:
        calls.append(step["id"])
        path = agent_workspace(project_data, step["id"]) / "research.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return {"status": "complete", "ok": True}

    monkeypatch.setattr(autonomy, "_run_agent", fake_agent)
    first = autonomy._execute_research(data, {"id": "step-one"}, stage)
    assert first["ok"] is True
    assert first["cache"]["stored"] is True
    assert calls == ["step-one"]
    assert data["research_budget"]["used"] == 3

    second = autonomy._execute_research(data, {"id": "step-two"}, stage)
    assert second["ok"] is True
    assert second["cache"]["hit"] is True
    assert second["agent"]["status"] == "cache"
    assert calls == ["step-one"]
    assert data["research_budget"]["used"] == 3
    assert agent_workspace(data, "step-two").joinpath("research.json").is_file()
    assert data["stages"]["intake"]["research"]["synthesis"] == "Cached research."

    data["brief"]["idea"] = "A different idea"
    third = autonomy._execute_research(data, {"id": "step-three"}, stage)
    assert third["ok"] is True
    assert third["cache"]["hit"] is False
    assert calls == ["step-one", "step-three"]
    assert data["research_budget"]["used"] == 6


def test_cache_metrics_in_telemetry_and_portfolio(
    project: tuple[dict, Path],
) -> None:
    _, root = project
    data = project_state(root)
    project_data = {"root": str(root)}
    write_cache_config(root, base_config())
    key = put_manual(project_data, "metrics", {"value": "ok"})
    hit = cache.get_json(project_data, "manual", key)
    assert hit is not None
    cache.get_entry(project_data, "manual", cache.key_for("manual", {"label": "miss"}))

    metrics = telemetry.metrics(data)
    assert metrics["cache"]["status"] == "recorded"
    assert metrics["cache"]["enabled"] is True
    assert metrics["cache"]["hits"] >= 1
    assert metrics["cache"]["misses"] >= 1
    assert metrics["cache"]["reused_bytes"] > 0
    assert metrics["cache"]["reused_duration_ms"] >= 123
    assert metrics["cache"]["hit_rate"]["status"] == "recorded"
    portfolio = telemetry.portfolio([data])
    assert portfolio["totals"]["cache"]["hits"] == metrics["cache"]["hits"]
    assert portfolio["projects"][0]["cache"]["reused_bytes"] > 0
    assert any(row.get("cache", {}).get("hits", 0) >= 1 for row in [portfolio["projects"][0]])
