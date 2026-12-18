from __future__ import annotations

import contextlib
import fnmatch
import gzip
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from .core import (
    ForgeError,
    atomic_write,
    canonical,
    file_digest,
    is_expired,
    now,
    read_json,
    write_json,
)

SCHEMA_VERSION = 1
CONFIG_FILES = (".forge/cache.json", "cache.json")
DEFAULT_TTL = 7 * 24 * 60 * 60
DEFAULT_MAX_BYTES = 512 * 1024 * 1024
DEFAULT_MAX_ENTRY_BYTES = 128 * 1024 * 1024
DEFAULT_TIMEOUT = 15.0
REMOTE_LIST_MAX = 2_000_000
TOP_KEYS = {
    "schema_version",
    "enabled",
    "ttl_seconds",
    "max_bytes",
    "max_entry_bytes",
    "output_paths",
    "remote",
}
REMOTE_KEYS = {
    "type",
    "path",
    "url",
    "token_env",
    "timeout",
    "auto_pull",
    "auto_push",
}
NAMESPACE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
KEY = re.compile(r"^[0-9a-f]{64}$")
ROLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
IGNORE = {
    ".git",
    ".forge",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".playwright-artifacts",
    "dist",
    "build",
    ".tox",
    ".nox",
}
SENSITIVE_PARTS = {".git", ".forge", ".ssh", ".aws", ".azure", ".gnupg"}
SENSITIVE_SUFFIXES = {".pem", ".key", ".pfx", ".p12"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def _positive_int(value: Any, label: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ForgeError(f"{label} must be a positive integer", "cache_config")
    return value


def _positive_number(value: Any, label: str, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ForgeError(f"{label} must be a positive number", "cache_config")
    number = float(value)
    if not (number > 0) or number != number or number in (float("inf"), float("-inf")):
        raise ForgeError(f"{label} must be a positive number", "cache_config")
    return number


def _boolean(value: Any, label: str, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ForgeError(f"{label} must be a boolean", "cache_config")
    return value


def _safe_url(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError("cache remote url is required", "cache_config")
    text = value.strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise ForgeError("cache remote url must use http or https", "cache_config")
    if not parsed.hostname:
        raise ForgeError("cache remote url is missing a host", "cache_config")
    if parsed.username is not None or parsed.password is not None:
        raise ForgeError(
            "cache remote url must not embed credentials; use token_env",
            "cache_config",
        )
    if parsed.query or parsed.fragment:
        raise ForgeError("cache remote url must not contain a query or fragment", "cache_config")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ForgeError("cache remote url has an invalid port", "cache_config") from exc
    host = parsed.hostname.lower()
    if parsed.scheme == "http" and host not in LOCAL_HOSTS:
        raise ForgeError(
            "cache remote url must use https unless the host is localhost",
            "cache_config",
        )
    return text.rstrip("/")


def _output_paths(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ForgeError("output_paths must be a list of strings", "cache_config")
    result: list[str] = []
    for raw in value:
        text = raw.strip().replace("\\", "/")
        if not text or "\x00" in text:
            raise ForgeError("output_paths entries must be non-empty", "cache_config")
        if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
            raise ForgeError(f"output_paths entries must be relative: {raw}", "cache_config")
        parts = [part for part in text.split("/") if part not in ("", ".")]
        if any(part == ".." for part in parts):
            raise ForgeError(
                f"output_paths entries must stay inside the project: {raw}",
                "cache_config",
            )
        lowered = [part.lower() for part in parts]
        if any(part in (".git", ".forge") for part in lowered) or any(
            part.startswith(".env") for part in lowered
        ):
            raise ForgeError(
                f"output_paths must not include protected paths: {raw}", "cache_config"
            )
        normalized = "/".join(parts)
        if normalized not in result:
            result.append(normalized)
    return result


def _remote_config(project: dict[str, Any], raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ForgeError("cache remote must be an object", "cache_config")
    for key in sorted(set(raw) - REMOTE_KEYS):
        raise ForgeError(f"cache remote: unknown setting: {key}", "cache_config")
    remote_type = raw.get("type")
    if remote_type not in ("directory", "http"):
        raise ForgeError("cache remote type must be directory or http", "cache_config")
    token_env = raw.get("token_env")
    if token_env is not None and (not isinstance(token_env, str) or not ENV_NAME.match(token_env)):
        raise ForgeError(
            "cache remote token_env must be an environment variable name",
            "cache_config",
        )
    timeout = _positive_number(raw.get("timeout"), "cache remote timeout", DEFAULT_TIMEOUT)
    auto_pull = _boolean(raw.get("auto_pull"), "cache remote auto_pull", False)
    auto_push = _boolean(raw.get("auto_push"), "cache remote auto_push", False)
    result: dict[str, Any] = {
        "type": remote_type,
        "token_env": token_env,
        "timeout": timeout,
        "auto_pull": auto_pull,
        "auto_push": auto_push,
    }
    if remote_type == "directory":
        if raw.get("url") is not None:
            raise ForgeError("cache remote url is only valid for http remotes", "cache_config")
        path = raw.get("path")
        if not isinstance(path, str) or not path.strip():
            raise ForgeError("cache remote directory path is required", "cache_config")
        root = Path(project["root"]).resolve()
        candidate = Path(path).expanduser()
        resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if resolved == root or root in resolved.parents:
            raise ForgeError(
                "cache remote directory must be outside the project root",
                "cache_config",
            )
        result["path"] = str(resolved)
    else:
        if raw.get("path") is not None:
            raise ForgeError(
                "cache remote path is only valid for directory remotes",
                "cache_config",
            )
        result["url"] = _safe_url(raw.get("url"))
    return result


def load_config(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    found: dict[str, Any] | None = None
    path: Path | None = None
    for relative in CONFIG_FILES:
        candidate = root / relative
        if candidate.is_file():
            path = candidate
            try:
                found = read_json(candidate)
            except ForgeError as exc:
                raise ForgeError(f"invalid cache config: {exc}", "cache_config") from exc
            break
    if found is None:
        return {
            "configured": False,
            "path": None,
            "enabled": False,
            "ttl_seconds": DEFAULT_TTL,
            "max_bytes": DEFAULT_MAX_BYTES,
            "max_entry_bytes": DEFAULT_MAX_ENTRY_BYTES,
            "output_paths": [],
            "remote": None,
        }
    if not isinstance(found, dict):
        raise ForgeError("cache config must be a JSON object", "cache_config")
    for key in sorted(set(found) - TOP_KEYS):
        raise ForgeError(f"cache config: unknown setting: {key}", "cache_config")
    if found.get("schema_version", 1) != 1:
        raise ForgeError("cache config: schema_version must be 1", "cache_config")
    max_bytes = _positive_int(found.get("max_bytes"), "cache config max_bytes", DEFAULT_MAX_BYTES)
    max_entry_bytes = _positive_int(
        found.get("max_entry_bytes"),
        "cache config max_entry_bytes",
        DEFAULT_MAX_ENTRY_BYTES,
    )
    if max_entry_bytes > max_bytes:
        raise ForgeError(
            "cache config: max_entry_bytes must not exceed max_bytes",
            "cache_config",
        )
    return {
        "configured": True,
        "path": str(path) if path else None,
        "enabled": _boolean(found.get("enabled"), "cache config enabled", False),
        "ttl_seconds": _positive_int(
            found.get("ttl_seconds"), "cache config ttl_seconds", DEFAULT_TTL
        ),
        "max_bytes": max_bytes,
        "max_entry_bytes": max_entry_bytes,
        "output_paths": _output_paths(found.get("output_paths")),
        "remote": _remote_config(project, found.get("remote")),
    }


def active_config(project: dict[str, Any], override: bool | None = None) -> dict[str, Any] | None:
    if override is False:
        return None
    config = load_config(project)
    if override is True or config["enabled"]:
        return config
    return None


def _root(project: dict[str, Any]) -> Path:
    return Path(project["root"]) / ".forge" / "cache"


def _objects_dir(root: Path) -> Path:
    return root / "objects"


def _entries_dir(root: Path) -> Path:
    return root / "entries"


def _blob_path(root: Path, digest: str) -> Path:
    return _objects_dir(root) / digest[:2] / digest


def _entry_path(root: Path, key: str) -> Path:
    return _entries_dir(root) / key[:2] / f"{key}.json"


def _check_namespace(namespace: str) -> str:
    if not isinstance(namespace, str) or not NAMESPACE.match(namespace):
        raise ForgeError(f"invalid cache namespace: {namespace!r}", "cache_namespace")
    return namespace


def _check_key(key: str) -> str:
    if not isinstance(key, str) or not KEY.match(key):
        raise ForgeError(f"invalid cache key: {key!r}", "cache_key")
    return key


def key_for(namespace: str, inputs: Any) -> str:
    _check_namespace(namespace)
    return hashlib.sha256(canonical({"namespace": namespace, "inputs": inputs})).hexdigest()


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _empty_stats() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "hits": 0,
        "misses": 0,
        "stores": 0,
        "evictions": 0,
        "corruptions": 0,
        "remote_pushes": 0,
        "remote_pulls": 0,
        "remote_failures": 0,
        "reused_bytes": 0,
        "reused_duration_ms": 0,
        "namespaces": {},
    }


def _stats_path(project: dict[str, Any]) -> Path:
    return _root(project) / "stats.json"


def stats(project: dict[str, Any]) -> dict[str, Any]:
    try:
        data = read_json(_stats_path(project), None)
    except ForgeError:
        data = None
    result = _empty_stats()
    if not isinstance(data, dict):
        return result
    for key in result:
        if key in ("schema_version", "namespaces"):
            continue
        value = data.get(key)
        if not isinstance(value, bool) and isinstance(value, int) and value >= 0:
            result[key] = value
    namespaces = data.get("namespaces")
    if isinstance(namespaces, dict):
        for name, row in namespaces.items():
            if not isinstance(name, str) or not isinstance(row, dict):
                continue
            clean = {
                key: int(row.get(key, 0))
                for key in (
                    "hits",
                    "misses",
                    "stores",
                    "evictions",
                    "corruptions",
                    "remote_pushes",
                    "remote_pulls",
                    "remote_failures",
                    "reused_bytes",
                    "reused_duration_ms",
                )
                if not isinstance(row.get(key, 0), bool)
                and isinstance(row.get(key, 0), int)
                and int(row.get(key, 0)) >= 0
            }
            result["namespaces"][name] = clean
    return result


def _bump(
    project: dict[str, Any],
    namespace: str,
    event: str,
    *,
    size: int = 0,
    duration_ms: int = 0,
) -> None:
    mapping = {
        "hit": "hits",
        "miss": "misses",
        "store": "stores",
        "evict": "evictions",
        "corrupt": "corruptions",
        "push": "remote_pushes",
        "pull": "remote_pulls",
        "remote_failure": "remote_failures",
    }
    field = mapping.get(event)
    if not field:
        return
    with contextlib.suppress(OSError, ForgeError):
        path = _stats_path(project)
        data = read_json(path, None)
        if not isinstance(data, dict):
            data = _empty_stats()
        base = _empty_stats()
        for key in base:
            if key in ("schema_version", "namespaces"):
                continue
            value = data.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                data[key] = 0
        data["schema_version"] = 1
        data[field] = int(data.get(field, 0)) + 1
        if event == "hit":
            data["reused_bytes"] = int(data.get("reused_bytes", 0)) + max(0, size)
            data["reused_duration_ms"] = int(data.get("reused_duration_ms", 0)) + max(
                0, duration_ms
            )
        namespaces = data.setdefault("namespaces", {})
        if not isinstance(namespaces, dict):
            namespaces = {}
            data["namespaces"] = namespaces
        row = namespaces.setdefault(namespace, {})
        if not isinstance(row, dict):
            row = {}
            namespaces[namespace] = row
        for key in base:
            if key in ("schema_version", "namespaces"):
                continue
            value = row.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                row[key] = 0
        row[field] = int(row.get(field, 0)) + 1
        if event == "hit":
            row["reused_bytes"] = int(row.get("reused_bytes", 0)) + max(0, size)
            row["reused_duration_ms"] = int(row.get("reused_duration_ms", 0)) + max(0, duration_ms)
        write_json(path, data)


def _dir_bytes(path: Path) -> int:
    if not path.is_dir():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            with contextlib.suppress(OSError):
                total += item.stat().st_size
    return total


def _entry_errors(entry: Any, key: str, namespace: str | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(entry, dict):
        return ["entry must be an object"]
    if entry.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version is invalid")
    if entry.get("key") != key:
        errors.append("key does not match entry path")
    entry_namespace = entry.get("namespace")
    if not isinstance(entry_namespace, str) or not NAMESPACE.match(entry_namespace):
        errors.append("namespace is invalid")
    elif namespace is not None and entry_namespace != namespace:
        errors.append("namespace does not match request")
    if not isinstance(entry.get("metadata"), dict):
        errors.append("metadata must be an object")
    for field in ("created_at", "last_used_at"):
        if not isinstance(entry.get(field), str) or not entry.get(field):
            errors.append(f"{field} is required")
    expires = entry.get("expires_at")
    if expires is not None and not isinstance(expires, str):
        errors.append("expires_at must be a string or null")
    files = entry.get("files")
    if not isinstance(files, list) or not files:
        errors.append("files must be a non-empty list")
        return errors
    seen: set[str] = set()
    for row in files:
        if not isinstance(row, dict):
            errors.append("file entries must be objects")
            continue
        name = row.get("name")
        if not isinstance(name, str) or not ROLE.match(name):
            errors.append("file name is invalid")
        elif name in seen:
            errors.append(f"duplicate file name: {name}")
        else:
            seen.add(name)
        digest = row.get("digest")
        if not isinstance(digest, str) or not KEY.match(digest):
            errors.append("file digest is invalid")
        size = row.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            errors.append("file size is invalid")
    return errors


def _delete_entry_file(project: dict[str, Any], root: Path, key: str) -> bool:
    path = _entry_path(root, key)
    existed = path.is_file()
    with contextlib.suppress(OSError):
        path.unlink()
    return existed


def _gc_blobs(root: Path) -> int:
    referenced: set[str] = set()
    for path in _entries_dir(root).rglob("*.json"):
        try:
            entry = read_json(path, None)
        except ForgeError:
            continue
        if not isinstance(entry, dict):
            continue
        for row in entry.get("files") or []:
            if isinstance(row, dict) and isinstance(row.get("digest"), str):
                referenced.add(row["digest"])
    removed = 0
    objects = _objects_dir(root)
    if not objects.is_dir():
        return removed
    for path in sorted(p for p in objects.rglob("*") if p.is_file()):
        if path.name not in referenced:
            with contextlib.suppress(OSError):
                path.unlink()
                removed += 1
    for path in sorted(objects.rglob("*"), reverse=True):
        if path.is_dir():
            with contextlib.suppress(OSError):
                path.rmdir()
    return removed


def _evict_to_fit(project: dict[str, Any], cfg: dict[str, Any], protect: str | None = None) -> int:
    root = _root(project)
    objects = _objects_dir(root)
    if _dir_bytes(objects) <= cfg["max_bytes"]:
        return 0
    evicted = 0
    while _dir_bytes(objects) > cfg["max_bytes"]:
        candidates: list[tuple[str, str, Path]] = []
        for path in _entries_dir(root).rglob("*.json"):
            key = path.stem
            if key == protect or not KEY.match(key):
                continue
            try:
                entry = read_json(path, None)
            except ForgeError:
                entry = None
            last = ""
            if isinstance(entry, dict):
                last = str(entry.get("last_used_at") or entry.get("created_at") or "")
            candidates.append((last, key, path))
        if not candidates:
            break
        candidates.sort(key=lambda row: (row[0], row[1]))
        _last, key, path = candidates[0]
        evicted_namespace = "unknown"
        with contextlib.suppress(OSError, ForgeError):
            removed = read_json(path, None)
            if isinstance(removed, dict) and isinstance(removed.get("namespace"), str):
                evicted_namespace = str(removed["namespace"])
        with contextlib.suppress(OSError):
            path.unlink()
        _gc_blobs(root)
        _bump(project, evicted_namespace, "evict")
        evicted += 1
    _gc_blobs(root)
    return evicted


def _write_blob(root: Path, raw: bytes, digest: str) -> None:
    path = _blob_path(root, digest)
    if path.is_file():
        with contextlib.suppress(OSError):
            if path.stat().st_size == len(raw) and file_digest(path) == digest:
                return
    atomic_write(path, raw)


def _write_local(
    project: dict[str, Any],
    key: str,
    namespace: str,
    files: dict[str, bytes],
    metadata: dict[str, Any],
    expires_at: str,
    cfg: dict[str, Any],
    *,
    created_at: str | None = None,
    last_used_at: str | None = None,
    bump_store: bool = True,
    auto_push: bool = True,
) -> dict[str, Any]:
    root = _root(project)
    total = sum(len(raw) for raw in files.values())
    if total > cfg["max_entry_bytes"]:
        raise ForgeError(
            f"cache entry is {total} bytes and exceeds max_entry_bytes {cfg['max_entry_bytes']}",
            "cache_entry_too_large",
        )
    file_rows = []
    for name in sorted(files):
        raw = files[name]
        digest = digest_bytes(raw)
        _write_blob(root, raw, digest)
        file_rows.append({"name": name, "digest": digest, "size": len(raw)})
    stamp = now()
    entry = {
        "schema_version": SCHEMA_VERSION,
        "key": key,
        "namespace": namespace,
        "created_at": created_at or stamp,
        "last_used_at": last_used_at or stamp,
        "expires_at": expires_at,
        "files": file_rows,
        "metadata": metadata,
    }
    write_json(_entry_path(root, key), entry)
    _evict_to_fit(project, cfg, protect=key)
    if bump_store:
        _bump(project, namespace, "store")
    remote_result: dict[str, Any] | None = None
    if auto_push and cfg.get("remote") and cfg["remote"].get("auto_push"):
        try:
            remote_result = _push_local(project, cfg, key, namespace)
        except ForgeError as exc:
            _bump(project, namespace, "remote_failure")
            remote_result = {"ok": False, "pushed": False, "error": str(exc)}
    return {
        "ok": True,
        "key": key,
        "namespace": namespace,
        "entry": entry,
        "files": [row["name"] for row in file_rows],
        "bytes": total,
        "remote": remote_result,
    }


def _read_local(
    project: dict[str, Any],
    key: str,
    namespace: str,
    *,
    touch: bool = True,
) -> dict[str, Any] | None:
    root = _root(project)
    path = _entry_path(root, key)
    if not path.is_file():
        return None
    try:
        entry = read_json(path, None)
    except ForgeError:
        _delete_entry_file(project, root, key)
        _gc_blobs(root)
        _bump(project, namespace, "corrupt")
        return None
    errors = _entry_errors(entry, key, namespace)
    if errors:
        _delete_entry_file(project, root, key)
        _gc_blobs(root)
        _bump(project, namespace, "corrupt")
        return None
    if is_expired(entry.get("expires_at")):
        _delete_entry_file(project, root, key)
        _gc_blobs(root)
        return None
    files: dict[str, bytes] = {}
    for row in entry["files"]:
        blob = _blob_path(root, row["digest"])
        try:
            raw = blob.read_bytes()
        except OSError:
            _delete_entry_file(project, root, key)
            _gc_blobs(root)
            _bump(project, namespace, "corrupt")
            return None
        if len(raw) != row["size"] or digest_bytes(raw) != row["digest"]:
            _delete_entry_file(project, root, key)
            _gc_blobs(root)
            _bump(project, namespace, "corrupt")
            return None
        files[row["name"]] = raw
    if touch:
        entry["last_used_at"] = now()
        with contextlib.suppress(OSError, ForgeError):
            write_json(path, entry)
    return {
        "entry": entry,
        "metadata": entry.get("metadata") or {},
        "files": files,
        "source": "local",
        "key": key,
        "namespace": namespace,
        "bytes": sum(row["size"] for row in entry["files"]),
    }


def put_entry(
    project: dict[str, Any],
    namespace: str,
    key: str,
    files: dict[str, bytes],
    metadata: dict[str, Any] | None = None,
    *,
    ttl_seconds: int | None = None,
) -> dict[str, Any]:
    _check_namespace(namespace)
    _check_key(key)
    if not isinstance(files, dict) or not files:
        raise ForgeError("cache entry files must be a non-empty object", "cache_entry")
    for name, raw in files.items():
        if not isinstance(name, str) or not ROLE.match(name):
            raise ForgeError(f"invalid cache file role: {name!r}", "cache_entry")
        if not isinstance(raw, bytes):
            raise ForgeError(f"cache file {name!r} must be bytes", "cache_entry")
    if metadata is not None and not isinstance(metadata, dict):
        raise ForgeError("cache metadata must be an object", "cache_entry")
    cfg = load_config(project)
    ttl = cfg["ttl_seconds"] if ttl_seconds is None else ttl_seconds
    if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl <= 0:
        raise ForgeError("cache ttl_seconds must be a positive integer", "cache_ttl")
    expires = (datetime.now(UTC) + timedelta(seconds=ttl)).isoformat(timespec="seconds")
    return _write_local(
        project,
        key,
        namespace,
        files,
        metadata or {},
        expires,
        cfg,
    )


def put_json(
    project: dict[str, Any],
    namespace: str,
    key: str,
    value: Any,
    metadata: dict[str, Any] | None = None,
    *,
    ttl_seconds: int | None = None,
) -> dict[str, Any]:
    raw = json.dumps(value, indent=2, ensure_ascii=False).encode("utf-8")
    return put_entry(project, namespace, key, {"data": raw}, metadata, ttl_seconds=ttl_seconds)


def _pull_remote(
    project: dict[str, Any],
    cfg: dict[str, Any],
    key: str,
    *,
    namespace: str | None = None,
    bump: bool = True,
) -> dict[str, Any]:
    remote = cfg.get("remote")
    if not remote:
        raise ForgeError("cache remote is not configured", "cache_remote")
    entry = _read_remote_entry(project, cfg, key, namespace)
    if entry is None:
        return {
            "ok": False,
            "pulled": False,
            "key": key,
            "reason": "not found in remote cache",
        }
    if is_expired(entry.get("expires_at")):
        return {
            "ok": False,
            "pulled": False,
            "key": key,
            "reason": "remote cache entry is expired",
        }
    entry_namespace = str(entry["namespace"])
    root = _root(project)
    files: dict[str, bytes] = {}
    for row in entry["files"]:
        blob = _blob_path(root, row["digest"])
        raw: bytes | None = None
        if blob.is_file():
            with contextlib.suppress(OSError):
                candidate = blob.read_bytes()
                if len(candidate) == row["size"] and digest_bytes(candidate) == row["digest"]:
                    raw = candidate
        if raw is None:
            raw = _remote_get_bytes(
                project,
                cfg,
                f"objects/{row['digest']}",
                max_bytes=cfg["max_entry_bytes"],
            )
            if raw is None:
                raise ForgeError(f"remote cache blob is missing: {row['digest']}", "cache_remote")
            if len(raw) != row["size"] or digest_bytes(raw) != row["digest"]:
                raise ForgeError(
                    f"remote cache blob failed integrity check: {row['digest']}",
                    "cache_remote",
                )
        files[row["name"]] = raw
    expires = entry.get("expires_at")
    if not isinstance(expires, str) or not expires:
        expires = (datetime.now(UTC) + timedelta(seconds=int(cfg["ttl_seconds"]))).isoformat(
            timespec="seconds"
        )
    result = _write_local(
        project,
        key,
        entry_namespace,
        files,
        entry.get("metadata") or {},
        expires,
        cfg,
        created_at=entry.get("created_at"),
        last_used_at=entry.get("last_used_at"),
        bump_store=False,
        auto_push=False,
    )
    if bump:
        _bump(project, entry_namespace, "pull")
    return {
        "ok": True,
        "pulled": True,
        "key": key,
        "namespace": entry_namespace,
        "entry": entry,
        "bytes": result["bytes"],
        "files": result["files"],
    }


def get_entry(
    project: dict[str, Any],
    namespace: str,
    key: str,
    *,
    allow_remote: bool = True,
    touch: bool = True,
) -> dict[str, Any] | None:
    _check_namespace(namespace)
    _check_key(key)
    cfg = load_config(project)
    hit = _read_local(project, key, namespace, touch=touch)
    if hit is not None:
        _bump(
            project,
            namespace,
            "hit",
            size=int(hit["bytes"]),
            duration_ms=int(hit["metadata"].get("duration_ms") or 0),
        )
        return hit
    remote = cfg.get("remote")
    if allow_remote and remote and remote.get("auto_pull"):
        try:
            pulled = _pull_remote(project, cfg, key, namespace=namespace, bump=True)
        except ForgeError:
            _bump(project, namespace, "remote_failure")
            pulled = {"ok": False}
        if pulled.get("ok"):
            local = _read_local(project, key, namespace, touch=False)
            if local is not None:
                local["source"] = "remote"
                _bump(
                    project,
                    namespace,
                    "hit",
                    size=int(local["bytes"]),
                    duration_ms=int(local["metadata"].get("duration_ms") or 0),
                )
                return local
    _bump(project, namespace, "miss")
    return None


def get_json(
    project: dict[str, Any],
    namespace: str,
    key: str,
    *,
    allow_remote: bool = True,
) -> dict[str, Any] | None:
    hit = get_entry(project, namespace, key, allow_remote=allow_remote)
    if hit is None:
        return None
    raw = hit["files"].get("data")
    if raw is None:
        delete_entry(project, key)
        _bump(project, namespace, "corrupt")
        return None
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        delete_entry(project, key)
        _bump(project, namespace, "corrupt")
        return None
    return {
        "entry": hit["entry"],
        "metadata": hit["metadata"],
        "value": value,
        "source": hit["source"],
        "key": key,
        "bytes": hit["bytes"],
    }


def delete_entry(project: dict[str, Any], key: str) -> dict[str, Any]:
    _check_key(key)
    root = _root(project)
    existed = _delete_entry_file(project, root, key)
    _gc_blobs(root)
    return {"ok": True, "key": key, "deleted": existed}


def list_entries(project: dict[str, Any], namespace: str | None = None) -> list[dict[str, Any]]:
    root = _root(project)
    rows: list[dict[str, Any]] = []
    for path in sorted(_entries_dir(root).rglob("*.json")):
        key = path.stem
        if not KEY.match(key):
            continue
        try:
            entry = read_json(path, None)
        except ForgeError:
            continue
        if not isinstance(entry, dict):
            continue
        entry_namespace = entry.get("namespace")
        if not isinstance(entry_namespace, str) or not NAMESPACE.match(entry_namespace):
            continue
        if namespace and entry_namespace != namespace:
            continue
        raw_files = entry.get("files")
        files: list[Any] = raw_files if isinstance(raw_files, list) else []
        size = sum(
            row.get("size", 0)
            for row in files
            if isinstance(row, dict)
            and isinstance(row.get("size"), int)
            and not isinstance(row.get("size"), bool)
        )
        rows.append(
            {
                "key": key,
                "namespace": entry_namespace,
                "bytes": size,
                "files": len(files),
                "created_at": entry.get("created_at"),
                "last_used_at": entry.get("last_used_at"),
                "expires_at": entry.get("expires_at"),
                "expired": is_expired(entry.get("expires_at")),
                "metadata": entry.get("metadata") or {},
            }
        )
    rows.sort(key=lambda row: (str(row.get("last_used_at") or ""), row["key"]), reverse=True)
    return rows


def inspect_entry(
    project: dict[str, Any], key: str, namespace: str | None = None
) -> dict[str, Any]:
    _check_key(key)
    root = _root(project)
    path = _entry_path(root, key)
    if not path.is_file():
        raise ForgeError(f"cache entry not found: {key}", "cache_miss")
    try:
        entry = read_json(path, None)
    except ForgeError as exc:
        raise ForgeError(f"cache entry is unreadable: {key}", "cache_corrupt") from exc
    errors = _entry_errors(entry, key, namespace)
    if errors:
        raise ForgeError(f"cache entry is invalid: {key}: {'; '.join(errors)}", "cache_corrupt")
    blob_errors = []
    for row in entry["files"]:
        blob = _blob_path(root, row["digest"])
        if not blob.is_file():
            blob_errors.append(f"missing blob: {row['name']}")
        elif blob.stat().st_size != row["size"] or file_digest(blob) != row["digest"]:
            blob_errors.append(f"corrupt blob: {row['name']}")
    return {
        "ok": not blob_errors,
        "key": key,
        "entry": entry,
        "errors": blob_errors,
        "expired": is_expired(entry.get("expires_at")),
    }


def _verify_store(project: dict[str, Any]) -> dict[str, Any]:
    root = _root(project)
    errors: list[str] = []
    warnings: list[str] = []
    referenced: set[str] = set()
    checked = 0
    entries = sorted(_entries_dir(root).rglob("*.json"))
    for path in entries:
        key = path.stem
        if not KEY.match(key):
            errors.append(f"invalid entry filename: {path.name}")
            continue
        try:
            entry = read_json(path, None)
        except ForgeError:
            errors.append(f"entry is unreadable: {key}")
            continue
        problems = _entry_errors(entry, key)
        if problems:
            errors.append(f"entry {key}: {'; '.join(problems)}")
            continue
        if is_expired(entry.get("expires_at")):
            warnings.append(f"entry {key} is expired")
        for row in entry["files"]:
            referenced.add(row["digest"])
            checked += 1
            blob = _blob_path(root, row["digest"])
            if not blob.is_file():
                errors.append(f"entry {key} is missing blob {row['name']}")
            elif blob.stat().st_size != row["size"] or file_digest(blob) != row["digest"]:
                errors.append(f"entry {key} has corrupt blob {row['name']}")
    blobs = (
        [path for path in _objects_dir(root).rglob("*") if path.is_file()]
        if _objects_dir(root).is_dir()
        else []
    )
    for blob in blobs:
        if blob.name not in referenced:
            warnings.append(f"orphan blob: {blob.name}")
    return {
        "ok": not errors,
        "entries": len(entries),
        "blobs": len(blobs),
        "checked_files": checked,
        "bytes": _dir_bytes(_objects_dir(root)),
        "errors": errors,
        "warnings": warnings,
    }


def verify_store(project: dict[str, Any]) -> dict[str, Any]:
    return _verify_store(project)


def prune_store(project: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config(project)
    root = _root(project)
    removed_entries = 0
    for path in sorted(_entries_dir(root).rglob("*.json")):
        key = path.stem
        entry: Any = None
        remove = not KEY.match(key)
        problems: list[str] = []
        if not remove:
            try:
                entry = read_json(path, None)
            except ForgeError:
                entry = None
                remove = True
            if not remove:
                problems = _entry_errors(entry, key)
                remove = bool(problems)
            if not remove and isinstance(entry, dict) and is_expired(entry.get("expires_at")):
                remove = True
            if not remove and isinstance(entry, dict):
                for row in entry["files"]:
                    blob = _blob_path(root, row["digest"])
                    if (
                        not blob.is_file()
                        or blob.stat().st_size != row["size"]
                        or file_digest(blob) != row["digest"]
                    ):
                        remove = True
                        break
        if remove:
            existed = _delete_entry_file(project, root, key)
            if existed:
                removed_entries += 1
    removed_blobs = _gc_blobs(root)
    evicted = _evict_to_fit(project, cfg)
    return {
        "ok": True,
        "entries_removed": removed_entries,
        "orphan_blobs_removed": removed_blobs,
        "evicted": evicted,
        "entries": len(list_entries(project)),
        "bytes": _dir_bytes(_objects_dir(root)),
    }


def clear_store(project: dict[str, Any]) -> dict[str, Any]:
    root = _root(project)
    entries = len(list(_entries_dir(root).rglob("*.json"))) if _entries_dir(root).is_dir() else 0
    objects = _objects_dir(root)
    blobs = len([path for path in objects.rglob("*") if path.is_file()]) if objects.is_dir() else 0
    size = _dir_bytes(objects)
    for directory in (_entries_dir(root), objects):
        if directory.is_dir():
            shutil.rmtree(directory)
    return {
        "ok": True,
        "entries_removed": entries,
        "blobs_removed": blobs,
        "bytes_removed": size,
        "entries": 0,
        "bytes": 0,
    }


def _remote_summary(cfg: dict[str, Any]) -> dict[str, Any]:
    remote = cfg.get("remote")
    if not remote:
        return {"configured": False}
    summary: dict[str, Any] = {
        "configured": True,
        "type": remote["type"],
        "timeout": remote["timeout"],
        "auto_pull": remote["auto_pull"],
        "auto_push": remote["auto_push"],
        "token_env": remote.get("token_env"),
        "token_required": bool(remote.get("token_env")),
        "token_present": bool(os.environ.get(str(remote["token_env"])))
        if remote.get("token_env")
        else False,
    }
    if remote["type"] == "directory":
        summary["path"] = remote["path"]
    else:
        summary["url"] = remote["url"]
    return summary


def status(project: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config(project)
    rows = list_entries(project)
    namespaces: dict[str, int] = {}
    for row in rows:
        namespaces[row["namespace"]] = namespaces.get(row["namespace"], 0) + 1
    root = _root(project)
    objects = _objects_dir(root)
    blobs = len([path for path in objects.rglob("*") if path.is_file()]) if objects.is_dir() else 0
    return {
        "ok": True,
        "configured": cfg["configured"],
        "enabled": cfg["enabled"],
        "config_path": cfg.get("path"),
        "local": {
            "root": str(root),
            "entries": len(rows),
            "blobs": blobs,
            "bytes": _dir_bytes(objects),
            "max_bytes": cfg["max_bytes"],
            "max_entry_bytes": cfg["max_entry_bytes"],
            "ttl_seconds": cfg["ttl_seconds"],
        },
        "output_paths": cfg["output_paths"],
        "remote": _remote_summary(cfg),
        "namespaces": namespaces,
        "stats": stats(project),
    }


def _remote_token(remote: dict[str, Any]) -> str | None:
    env_name = remote.get("token_env")
    if not env_name:
        return None
    value = os.environ.get(str(env_name))
    if not value or not value.strip():
        raise ForgeError(f"cache token environment variable is not set: {env_name}", "cache_remote")
    return value


def _remote_required(cfg: dict[str, Any]) -> dict[str, Any]:
    remote = cfg.get("remote")
    if not remote:
        raise ForgeError("cache remote is not configured", "cache_remote")
    return remote


def _remote_http(
    remote: dict[str, Any],
    method: str,
    url: str,
    *,
    data: bytes | None = None,
    content_type: str | None = None,
    max_bytes: int = 0,
) -> dict[str, Any]:
    headers = {"User-Agent": "forge-cache/1"}
    auth_value = _remote_token(remote)
    if auth_value:
        headers["Authorization"] = f"Bearer {auth_value}"
    if content_type:
        headers["Content-Type"] = content_type
    if method == "GET":
        headers["Accept"] = "*/*"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    result: dict[str, Any] = {
        "ok": False,
        "status": None,
        "data": b"",
        "error": "",
    }
    try:
        with opener.open(
            request, timeout=float(remote.get("timeout") or DEFAULT_TIMEOUT)
        ) as response:
            status = response.status
            result["status"] = status
            if max_bytes:
                raw = response.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    result["error"] = "cache remote response exceeded size limit"
                    return result
                result["data"] = raw
            else:
                with contextlib.suppress(OSError):
                    response.read(4096)
            result["ok"] = 200 <= status < 300
            if not result["ok"]:
                result["error"] = f"cache remote returned HTTP {status}"
            return result
    except urllib.error.HTTPError as exc:
        result["status"] = exc.code
        with contextlib.suppress(OSError):
            exc.read(4096)
        result["error"] = f"cache remote returned HTTP {exc.code}"
        return result
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        result["error"] = f"cache remote network error: {str(reason)[:200]}"
        return result


def _remote_get_bytes(
    project: dict[str, Any],
    cfg: dict[str, Any],
    relative: str,
    *,
    max_bytes: int,
) -> bytes | None:
    remote = _remote_required(cfg)
    if remote["type"] == "directory":
        path = Path(remote["path"]) / relative
        if not path.is_file():
            return None
        raw = path.read_bytes()
        if len(raw) > max_bytes:
            raise ForgeError(f"remote cache object exceeds size limit: {relative}", "cache_remote")
        return raw
    response = _remote_http(
        remote,
        "GET",
        f"{remote['url']}/{relative}",
        max_bytes=max_bytes,
    )
    if response.get("status") == 404:
        return None
    if not response.get("ok"):
        raise ForgeError(
            str(response.get("error") or "cache remote request failed"), "cache_remote"
        )
    return bytes(response.get("data") or b"")


def _remote_put_bytes(
    project: dict[str, Any],
    cfg: dict[str, Any],
    relative: str,
    data: bytes,
    *,
    content_type: str,
) -> None:
    remote = _remote_required(cfg)
    if remote["type"] == "directory":
        path = Path(remote["path"]) / relative
        atomic_write(path, data)
        return
    response = _remote_http(
        remote,
        "PUT",
        f"{remote['url']}/{relative}",
        data=data,
        content_type=content_type,
    )
    if not response.get("ok"):
        raise ForgeError(
            str(response.get("error") or "cache remote request failed"), "cache_remote"
        )


def _read_remote_entry(
    project: dict[str, Any],
    cfg: dict[str, Any],
    key: str,
    namespace: str | None,
) -> dict[str, Any] | None:
    _remote_required(cfg)
    max_bytes = int(cfg["max_entry_bytes"])
    raw = _remote_get_bytes(project, cfg, f"entries/{key}.json", max_bytes=max_bytes)
    if raw is None:
        return None
    try:
        entry = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ForgeError(f"remote cache entry is not valid JSON: {key}", "cache_remote") from exc
    errors = _entry_errors(entry, key, namespace)
    if errors:
        raise ForgeError(
            f"remote cache entry is invalid: {key}: {'; '.join(errors)}",
            "cache_remote",
        )
    return entry if isinstance(entry, dict) else None


def _list_remote(project: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    remote = _remote_required(cfg)
    if remote["type"] == "directory":
        base = Path(remote["path"]) / "entries"
        rows: list[dict[str, Any]] = []
        if not base.is_dir():
            return rows
        for path in sorted(base.rglob("*.json")):
            key = path.stem
            if not KEY.match(key):
                continue
            try:
                entry = read_json(path, None)
            except ForgeError:
                continue
            if not isinstance(entry, dict):
                continue
            if not _entry_errors(entry, key):
                rows.append(
                    {
                        "key": key,
                        "namespace": entry.get("namespace"),
                    }
                )
        return rows
    response = _remote_http(
        remote,
        "GET",
        f"{remote['url']}/entries",
        max_bytes=REMOTE_LIST_MAX,
    )
    if response.get("status") == 404:
        raise ForgeError("remote cache listing is not supported; use --key", "cache_remote")
    if not response.get("ok"):
        raise ForgeError(
            str(response.get("error") or "cache remote listing failed"), "cache_remote"
        )
    try:
        data = json.loads(bytes(response.get("data") or b"{}").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ForgeError("remote cache listing is not valid JSON", "cache_remote") from exc
    raw_rows = data.get("entries") if isinstance(data, dict) else data
    if not isinstance(raw_rows, list):
        raise ForgeError("remote cache listing has an invalid shape", "cache_remote")
    rows = []
    for item in raw_rows:
        if isinstance(item, str) and KEY.match(item):
            rows.append({"key": item, "namespace": None})
        elif isinstance(item, dict) and isinstance(item.get("key"), str) and KEY.match(item["key"]):
            namespace = item.get("namespace")
            rows.append(
                {
                    "key": item["key"],
                    "namespace": namespace if isinstance(namespace, str) else None,
                }
            )
    return rows


def _push_local(
    project: dict[str, Any],
    cfg: dict[str, Any],
    key: str,
    namespace: str,
) -> dict[str, Any]:
    _remote_required(cfg)
    local = _read_local(project, key, namespace, touch=False)
    if local is None:
        raise ForgeError(f"cache entry not found locally: {key}", "cache_miss")
    entry = local["entry"]
    for row in entry["files"]:
        _remote_put_bytes(
            project,
            cfg,
            f"objects/{row['digest']}",
            local["files"][row["name"]],
            content_type="application/octet-stream",
        )
    payload = json.dumps(entry, indent=2, ensure_ascii=False).encode("utf-8")
    _remote_put_bytes(project, cfg, f"entries/{key}.json", payload, content_type="application/json")
    _bump(project, namespace, "push")
    return {
        "ok": True,
        "pushed": True,
        "key": key,
        "namespace": namespace,
        "bytes": int(local["bytes"]),
        "files": len(entry["files"]),
    }


def push_entry(project: dict[str, Any], key: str, namespace: str | None = None) -> dict[str, Any]:
    _check_key(key)
    cfg = load_config(project)
    _remote_required(cfg)
    entry_path = _entry_path(_root(project), key)
    if not entry_path.is_file():
        raise ForgeError(f"cache entry not found locally: {key}", "cache_miss")
    try:
        entry = read_json(entry_path, None)
    except ForgeError as exc:
        raise ForgeError(f"cache entry is unreadable: {key}", "cache_corrupt") from exc
    errors = _entry_errors(entry, key, namespace)
    if errors:
        raise ForgeError(f"cache entry is invalid: {key}: {'; '.join(errors)}", "cache_corrupt")
    resolved_namespace = str(entry["namespace"])
    try:
        return _push_local(project, cfg, key, resolved_namespace)
    except ForgeError:
        _bump(project, resolved_namespace, "remote_failure")
        raise


def push_all(project: dict[str, Any], namespace: str | None = None) -> dict[str, Any]:
    cfg = load_config(project)
    _remote_required(cfg)
    rows = list_entries(project, namespace)
    pushed: list[str] = []
    failed: list[dict[str, Any]] = []
    for row in rows:
        try:
            result = push_entry(project, row["key"], row["namespace"])
            if result.get("ok"):
                pushed.append(row["key"])
            else:
                failed.append({"key": row["key"], "error": "push failed"})
        except ForgeError as exc:
            failed.append({"key": row["key"], "error": str(exc), "code": exc.code})
    return {
        "ok": not failed,
        "pushed": len(pushed),
        "failed": failed,
        "keys": pushed,
    }


def pull_entry(project: dict[str, Any], key: str, namespace: str | None = None) -> dict[str, Any]:
    _check_key(key)
    cfg = load_config(project)
    _remote_required(cfg)
    try:
        return _pull_remote(project, cfg, key, namespace=namespace, bump=True)
    except ForgeError:
        _bump(project, namespace or "unknown", "remote_failure")
        raise


def pull_all(project: dict[str, Any], namespace: str | None = None) -> dict[str, Any]:
    cfg = load_config(project)
    _remote_required(cfg)
    rows = _list_remote(project, cfg)
    pulled: list[str] = []
    failed: list[dict[str, Any]] = []
    for row in rows:
        if namespace and row.get("namespace") not in (None, namespace):
            continue
        try:
            result = pull_entry(project, row["key"], namespace=namespace)
            if result.get("ok"):
                pulled.append(row["key"])
            else:
                failed.append({"key": row["key"], "error": result.get("reason", "pull failed")})
        except ForgeError as exc:
            failed.append({"key": row["key"], "error": str(exc), "code": exc.code})
    return {
        "ok": not failed,
        "pulled": len(pulled),
        "failed": failed,
        "keys": pulled,
    }


def _ignored_output(rel: str) -> bool:
    parts = [part.lower() for part in rel.split("/") if part]
    if any(part in IGNORE or part.startswith(".env") for part in parts):
        return True
    if any(part in SENSITIVE_PARTS for part in parts):
        return True
    return Path(rel).suffix.lower() in SENSITIVE_SUFFIXES


def _protected_output(rel: str) -> bool:
    parts = [part.lower() for part in rel.split("/") if part]
    if any(part in SENSITIVE_PARTS or part.startswith(".env") for part in parts):
        return True
    return Path(rel).suffix.lower() in SENSITIVE_SUFFIXES


def _matches(patterns: list[str], rel: str) -> bool:
    return any(fnmatch.fnmatchcase(rel, pattern) for pattern in patterns)


def tree_digest(root: Path, exclude_patterns: list[str] | None = None) -> str:
    root = root.resolve()
    patterns = exclude_patterns or []
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            continue
        if _ignored_output(rel) or _matches(patterns, rel):
            continue
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        try:
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError:
            digest.update(b"unreadable")
    return digest.hexdigest()


def _tool_version(executable: str) -> str:
    return _tool_version_cached(executable)


@lru_cache(maxsize=64)
def _tool_version_cached(executable: str) -> str:
    path = shutil.which(executable)
    if not path:
        return ""
    command = [path, "--version"]
    if os.name == "nt" and Path(path).suffix.lower() in (".cmd", ".bat"):
        command = ["cmd", "/c", path, "--version"]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    text = (result.stdout or result.stderr or "").strip().splitlines()
    return text[0][:200] if result.returncode == 0 and text else ""


def verification_key(
    project: dict[str, Any],
    stage: str,
    label: str,
    command: list[str],
    selection: dict[str, Any] | None,
    root: Path,
    output_paths: list[str] | None = None,
) -> str:
    patterns = output_paths or []
    platform_info = {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "os": os.name,
    }
    selection_summary: dict[str, Any] | None = None
    if isinstance(selection, dict):
        selection_summary = {
            "full": bool(selection.get("full")),
            "strategy": selection.get("strategy"),
            "selected": sorted(str(item) for item in selection.get("selected") or []),
        }
    inputs: dict[str, Any] = {
        "schema_version": 1,
        "stage": stage,
        "profile": project.get("profile"),
        "label": label,
        "command": [str(part) for part in command],
        "selection": selection_summary,
        "tree_hash": tree_digest(root, patterns if label in ("build", "package") else []),
        "platform": platform_info,
        "tool_version": _tool_version(command[0]) if command else "",
    }
    if label in ("build", "package"):
        inputs["output_paths"] = sorted(patterns)
    return key_for("verification", inputs)


def research_key(project: dict[str, Any], stage: Any) -> str:
    brief = project.get("brief") or {}
    decisions = [
        {
            "type": row.get("type"),
            "value": row.get("value"),
            "reason": row.get("reason"),
        }
        for row in project.get("decisions") or []
        if isinstance(row, dict)
    ]
    return key_for(
        "research",
        {
            "schema_version": 1,
            "stage": str(getattr(stage, "id", stage)),
            "objective": str(getattr(stage, "purpose", "")),
            "queries": list(getattr(stage, "queries", []) or []),
            "profile": project.get("profile"),
            "idea": brief.get("idea", ""),
            "decisions": decisions,
        },
    )


def archive_outputs(root: Path, patterns: list[str], *, max_bytes: int) -> dict[str, Any]:
    root = root.resolve()
    selected: dict[str, Path] = {}
    for pattern in patterns:
        candidates: list[Path] = []
        for match in root.glob(pattern):
            if match.is_symlink():
                continue
            if match.is_file():
                candidates.append(match)
            elif match.is_dir():
                candidates.extend(
                    item for item in match.rglob("*") if item.is_file() and not item.is_symlink()
                )
        for candidate in candidates:
            try:
                resolved = candidate.resolve()
                rel = resolved.relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            if _protected_output(rel) or not _matches(patterns, rel):
                continue
            selected[rel] = resolved
    if not selected:
        return {"files": [], "bytes": 0, "archive": b""}
    buffer = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as archive,
    ):
        for rel in sorted(selected):
            path = selected[rel]
            info = archive.gettarinfo(str(path), arcname=rel)
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            with path.open("rb") as fh:
                archive.addfile(info, fh)
            if buffer.tell() > max_bytes:
                raise ForgeError(
                    "build outputs exceed cache max_entry_bytes", "cache_outputs_too_large"
                )
    raw = buffer.getvalue()
    if len(raw) > max_bytes:
        raise ForgeError("build outputs exceed cache max_entry_bytes", "cache_outputs_too_large")
    files = [
        {
            "path": rel,
            "sha256": file_digest(selected[rel]),
            "bytes": selected[rel].stat().st_size,
        }
        for rel in sorted(selected)
    ]
    return {
        "files": files,
        "bytes": sum(row["bytes"] for row in files),
        "archive": raw,
    }


def restore_outputs(
    root: Path, archive_bytes: bytes, patterns: list[str], *, max_bytes: int
) -> dict[str, Any]:
    root = root.resolve()
    restored: list[str] = []
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
            for member in archive.getmembers():
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ForgeError(
                        f"cache output archive contains unsupported member: {member.name}",
                        "cache_corrupt_outputs",
                    )
                name = member.name.replace("\\", "/")
                if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                    raise ForgeError(
                        f"cache output path is absolute: {member.name}",
                        "cache_corrupt_outputs",
                    )
                parts = [part for part in name.split("/") if part not in ("", ".")]
                if not parts or any(part == ".." for part in parts):
                    raise ForgeError(
                        f"cache output path escapes the project: {member.name}",
                        "cache_corrupt_outputs",
                    )
                rel = "/".join(parts)
                if _protected_output(rel) or not _matches(patterns, rel):
                    raise ForgeError(
                        f"cache output path is not allowed: {rel}", "cache_corrupt_outputs"
                    )
                target = (root / rel).resolve()
                if target != root and root not in target.parents:
                    raise ForgeError(
                        f"cache output path escapes the project: {rel}",
                        "cache_corrupt_outputs",
                    )
                if member.size < 0 or total + member.size > max_bytes:
                    raise ForgeError(
                        "cache output archive exceeds max_entry_bytes",
                        "cache_corrupt_outputs",
                    )
                fh = archive.extractfile(member)
                if fh is None:
                    raise ForgeError(
                        f"cache output member is unreadable: {rel}", "cache_corrupt_outputs"
                    )
                raw = fh.read()
                total += len(raw)
                atomic_write(target, raw)
                if member.mode & 0o111 and os.name != "nt":
                    with contextlib.suppress(OSError):
                        target.chmod(target.stat().st_mode | 0o111)
                restored.append(rel)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ForgeError(
            f"cache output archive is corrupt: {exc}", "cache_corrupt_outputs"
        ) from exc
    return {"restored": restored, "bytes": total}


def render(result: dict[str, Any], action: str) -> str:
    if action == "status":
        local = result.get("local") or {}
        stats_row = result.get("stats") or {}
        lines = [
            f"cache configured: {'yes' if result.get('configured') else 'no'} "
            f"({'enabled' if result.get('enabled') else 'disabled'})",
            f"- local: {local.get('entries', 0)} entries, {local.get('blobs', 0)} blobs, "
            f"{local.get('bytes', 0)} bytes (max {local.get('max_bytes', 0)})",
            f"- stats: {stats_row.get('hits', 0)} hits, {stats_row.get('misses', 0)} misses, "
            f"{stats_row.get('stores', 0)} stores, {stats_row.get('evictions', 0)} evictions, "
            f"{stats_row.get('corruptions', 0)} corruptions",
        ]
        remote = result.get("remote") or {}
        if remote.get("configured"):
            target = remote.get("url") or remote.get("path")
            lines.append(
                f"- remote: {remote.get('type')} {target} "
                f"(auto_pull={remote.get('auto_pull')}, auto_push={remote.get('auto_push')})"
            )
        else:
            lines.append("- remote: not configured")
        return "\n".join(lines)
    if action == "list":
        lines = [f"cache entries: {result.get('count', 0)}"]
        for row in result.get("entries") or []:
            lines.append(
                f"- {row.get('key')} [{row.get('namespace')}] {row.get('bytes', 0)} bytes "
                f"last used {row.get('last_used_at')}"
            )
        return "\n".join(lines)
    if action == "inspect":
        entry = result.get("entry") or {}
        return "\n".join(
            [
                f"cache entry {result.get('key')} [{entry.get('namespace')}]",
                f"- valid: {'yes' if result.get('ok') else 'no'}",
                f"- files: {', '.join(row.get('name', '?') for row in entry.get('files') or [])}",
                f"- expires: {entry.get('expires_at')}",
            ]
        )
    if action == "verify":
        return (
            f"cache verify: {result.get('entries', 0)} entries, {result.get('blobs', 0)} blobs, "
            f"{len(result.get('errors') or [])} errors, {len(result.get('warnings') or [])} warnings "
            f"- {'passed' if result.get('ok') else 'failed'}"
        )
    if action == "prune":
        return (
            f"cache prune: removed {result.get('entries_removed', 0)} entries, "
            f"{result.get('orphan_blobs_removed', 0)} orphan blobs, "
            f"{result.get('evicted', 0)} evicted; {result.get('bytes', 0)} bytes remain"
        )
    if action == "clear":
        return (
            f"cache clear: removed {result.get('entries_removed', 0)} entries and "
            f"{result.get('blobs_removed', 0)} blobs ({result.get('bytes_removed', 0)} bytes)"
        )
    if action in ("push", "pull"):
        count = result.get("pushed", result.get("pulled", 0))
        lines = [f"cache {action}: {count} entries, {len(result.get('failed') or [])} failed"]
        for row in result.get("failed") or []:
            lines.append(f"- {row.get('key')}: {row.get('error')}")
        if result.get("key"):
            lines.insert(0, f"cache {action}: {result.get('key')}")
        return "\n".join(lines)
    if action == "get":
        return f"cache get: {result.get('bytes', 0)} bytes written to {result.get('output')}"
    if action == "put":
        return f"cache put: stored {result.get('key')} ({result.get('bytes', 0)} bytes)"
    return str(result)
