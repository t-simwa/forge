from __future__ import annotations

import json
import os
import shlex
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml

from . import policy, stacks
from .browser import _command, _null, _ready, _Server
from .core import ForgeError, now, read_json, write_json
from .delivery import record_evidence
from .lifecycle import ensure_stage_state

RULES_FILE = "contract.json"
REPORT_DIR = Path(".forge") / "contract"
DEFAULT_TIMEOUT = 45
DEFAULT_READY_TIMEOUT = 40
MAX_SPEC_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_PROBES = 20
CHECK_STAGES = {"build", "verification", "production", "release", "operate"}
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
SPEC_NAMES = (
    "openapi.json",
    "openapi.yaml",
    "openapi.yml",
    "swagger.json",
    "swagger.yaml",
    "swagger.yml",
    "asyncapi.json",
    "asyncapi.yaml",
    "asyncapi.yml",
)


def _rules_path(project: dict[str, Any], value: str | Path | None = None) -> Path | None:
    root = Path(project["root"])
    if value:
        path = Path(value)
        return path if path.is_absolute() else root / path
    for candidate in (root / RULES_FILE, root / ".forge" / RULES_FILE):
        if candidate.exists():
            return candidate
    return None


def _project_path(root: Path, value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    try:
        resolved = path.resolve()
        resolved.relative_to(root.resolve())
    except (OSError, ValueError) as exc:
        raise ForgeError(
            f"contract specification is outside the project: {value}", "contract"
        ) from exc
    return resolved


def _discover(project: dict[str, Any]) -> list[str]:
    root = Path(project["root"])
    found: list[str] = []
    try:
        from .artifacts import list_artifacts

        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for row in list_artifacts(project):
            if row.get("key") not in ("openapi", "asyncapi"):
                continue
            key = (str(row.get("stage") or ""), str(row.get("key") or ""))
            current = latest.get(key)
            if not current or int(row.get("version") or 0) > int(current.get("version") or 0):
                latest[key] = row
        for row in latest.values():
            path = Path(str(row.get("path") or ""))
            if path.is_file():
                found.append(str(path))
    except (ForgeError, OSError, ValueError):
        pass
    for base in (root, root / "api", root / "docs", root / "spec", root / "contract"):
        for name in SPEC_NAMES:
            path = base / name
            if path.is_file():
                found.append(str(path))
    unique: list[str] = []
    seen: set[str] = set()
    for value in found:
        dedupe = str(Path(value).resolve()).lower()
        if dedupe in seen:
            continue
        seen.add(dedupe)
        unique.append(value)
    return unique


def _entry(
    raw: Any,
    root: Path,
    config: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    if isinstance(raw, str):
        path = raw
        options: dict[str, Any] = {}
    elif isinstance(raw, dict):
        options = raw
        path = str(options.get("path") or options.get("spec") or options.get("file") or "")
    else:
        return None, ["specs entries must be strings or objects"]
    if not path:
        return None, ["contract specification path is required"]
    try:
        resolved = _project_path(root, path)
    except ForgeError as exc:
        return None, [str(exc)]
    live = str(options.get("spec_url") or options.get("url") or config.get("spec_url") or "")
    kind = str(options.get("kind") or "").lower()
    if kind and kind not in ("openapi", "asyncapi"):
        errors.append(f"unknown contract kind: {kind}")
    return (
        {
            "path": str(resolved),
            "spec_url": live,
            "kind": kind,
            "static_only": bool(options.get("static_only", config.get("static_only", False))),
            "probe": bool(options.get("probe", config.get("probe", True))),
        },
        errors,
    )


def _load(
    project: dict[str, Any],
    value: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(project["root"])
    path = _rules_path(project, value)
    config: dict[str, Any] = {
        "configured": path is not None,
        "path": str(path) if path else None,
        "entries": [],
        "url": "",
        "start": [],
        "spec_url": "",
        "timeout": DEFAULT_TIMEOUT,
        "max_probes": DEFAULT_MAX_PROBES,
        "static_only": False,
        "probe": True,
        "errors": [],
    }
    if path is None:
        return config
    if not path.exists():
        config["errors"].append(f"contract rules file does not exist: {path}")
        return config
    try:
        data = read_json(path)
    except ForgeError as exc:
        config["errors"].append(str(exc))
        return config
    if not isinstance(data, dict):
        config["errors"].append("contract rules must be a JSON object")
        return config
    raw = data.get("specs", data.get("spec"))
    if raw is not None and not isinstance(raw, (str, dict, list)):
        config["errors"].append("specs must be a string, object or list")
        raw = None
    raws = [raw] if isinstance(raw, (str, dict)) else list(raw or [])
    config["url"] = str(data.get("url") or "").rstrip("/")
    config["spec_url"] = str(data.get("spec_url") or "")
    start = data.get("start_command") or []
    if isinstance(start, str):
        start = shlex.split(start, posix=(os.name != "nt"))
    if start and not isinstance(start, list):
        config["errors"].append("start_command must be a string or list")
        start = []
    config["start"] = [str(value) for value in start]
    config["static_only"] = bool(data.get("static_only", False))
    config["probe"] = bool(data.get("probe", True))
    try:
        config["timeout"] = int(data.get("timeout", DEFAULT_TIMEOUT))
    except (TypeError, ValueError):
        config["errors"].append("timeout must be an integer")
        config["timeout"] = DEFAULT_TIMEOUT
    if not 1 <= int(config["timeout"]) <= 3600:
        config["errors"].append("timeout must be between 1 and 3600 seconds")
    try:
        config["max_probes"] = int(data.get("max_probes", DEFAULT_MAX_PROBES))
    except (TypeError, ValueError):
        config["errors"].append("max_probes must be an integer")
        config["max_probes"] = DEFAULT_MAX_PROBES
    if not 0 <= int(config["max_probes"]) <= 200:
        config["errors"].append("max_probes must be between 0 and 200")
    for item in raws:
        entry, errors = _entry(item, root, config)
        config["errors"].extend(errors)
        if entry:
            config["entries"].append(entry)
    if not config["entries"]:
        discovered = _discover(project)
        if not discovered:
            config["errors"].append("no OpenAPI or AsyncAPI specification found")
        for item in discovered:
            entry, errors = _entry(item, root, config)
            config["errors"].extend(errors)
            if entry:
                config["entries"].append(entry)
    if not config["url"] and not config["start"] and not config["static_only"]:
        plan = stacks.browser_plan(root)
        config["url"] = str(plan.get("url") or "").rstrip("/")
        config["start"] = [str(value) for value in plan.get("start") or []]
    return config


def _parse_spec(text: str, suffix: str = "") -> dict[str, Any]:
    stripped = text.lstrip("\ufeff \t\r\n")
    try:
        if suffix.lower() == ".json" or stripped.startswith(("{", "[")):
            data = json.loads(text)
        else:
            data = yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ForgeError(
            f"contract specification is not valid JSON or YAML: {exc}", "contract"
        ) from exc
    if not isinstance(data, dict):
        raise ForgeError("contract specification must be an object", "contract")
    return data


def _read_spec(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ForgeError(f"cannot read contract specification {path}: {exc}", "contract") from exc
    if len(text.encode("utf-8")) > MAX_SPEC_BYTES:
        raise ForgeError(
            f"contract specification is larger than {MAX_SPEC_BYTES} bytes", "contract"
        )
    return _parse_spec(text, path.suffix)


def _resolve_ref(doc: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        return None
    value: Any = doc
    for raw in ref[2:].split("/"):
        part = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _refs(value: Any) -> list[str]:
    refs: list[str] = []
    if isinstance(value, dict):
        ref = value.get("$ref")
        if isinstance(ref, str):
            refs.append(ref)
        for item in value.values():
            refs.extend(_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_refs(item))
    return refs


def _check_refs(doc: dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    for ref in _refs(doc):
        if ref.startswith("#"):
            if _resolve_ref(doc, ref) is None:
                errors.append(f"unresolved local reference: {ref}")
        elif ref.startswith(("http://", "https://")):
            warnings.append(f"external reference is not fetched: {ref}")
        else:
            errors.append(f"unsupported reference: {ref}")
    return errors, warnings


def _openapi(doc: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    version = str(doc.get("openapi") or "")
    if not version.startswith("3."):
        errors.append("OpenAPI specification must use version 3.x")
    info = doc.get("info")
    if not isinstance(info, dict):
        errors.append("OpenAPI specification requires an info object")
    else:
        if not info.get("title"):
            warnings.append("OpenAPI info has no title")
        if not info.get("version"):
            warnings.append("OpenAPI info has no version")
    paths = doc.get("paths")
    if not isinstance(paths, dict) or not paths:
        errors.append("OpenAPI specification requires a non-empty paths object")
        paths = {}
    operations: list[str] = []
    for path, item in paths.items():
        if not isinstance(path, str) or not path.startswith("/"):
            errors.append(f"OpenAPI path must start with '/': {path}")
            continue
        if not isinstance(item, dict):
            errors.append(f"OpenAPI path item must be an object: {path}")
            continue
        if "$ref" in item:
            continue
        methods = [method for method in item if method in HTTP_METHODS]
        if not methods:
            errors.append(f"OpenAPI path has no operation: {path}")
            continue
        for method in methods:
            operation = item[method]
            if not isinstance(operation, dict):
                errors.append(f"OpenAPI operation must be an object: {method.upper()} {path}")
                continue
            operations.append(f"{method.upper()} {path}")
            responses = operation.get("responses")
            if not isinstance(responses, dict) or not responses:
                errors.append(f"OpenAPI operation has no responses: {method.upper()} {path}")
                continue
            for code, response in responses.items():
                if not isinstance(response, dict):
                    errors.append(
                        f"OpenAPI response must be an object: {method.upper()} {path} {code}"
                    )
                    continue
                content = response.get("content")
                if content is not None and not isinstance(content, dict):
                    errors.append(
                        f"OpenAPI response content must be an object: {method.upper()} {path} {code}"
                    )
                    continue
                for media, media_value in (content or {}).items():
                    if not isinstance(media_value, dict):
                        errors.append(
                            f"OpenAPI media type must be an object: {method.upper()} {path} {media}"
                        )
    ref_errors, ref_warnings = _check_refs(doc)
    errors.extend(ref_errors)
    warnings.extend(ref_warnings)
    return {
        "ok": not errors,
        "kind": "openapi",
        "version": version,
        "title": str((info or {}).get("title") or ""),
        "operations": sorted(operations),
        "channels": [],
        "errors": errors,
        "warnings": warnings,
    }


def _asyncapi(doc: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    version = str(doc.get("asyncapi") or "")
    if not version.startswith(("2.", "3.")):
        errors.append("AsyncAPI specification must use version 2.x or 3.x")
    info = doc.get("info")
    if not isinstance(info, dict):
        errors.append("AsyncAPI specification requires an info object")
    else:
        if not info.get("title"):
            warnings.append("AsyncAPI info has no title")
        if not info.get("version"):
            warnings.append("AsyncAPI info has no version")
    channels = doc.get("channels")
    if not isinstance(channels, dict) or not channels:
        errors.append("AsyncAPI specification requires a non-empty channels object")
        channels = {}
    for name, channel in channels.items():
        if not isinstance(channel, dict):
            errors.append(f"AsyncAPI channel must be an object: {name}")
            continue
        if "$ref" in channel:
            continue
        if not any(key in channel for key in ("publish", "subscribe", "messages", "address")):
            errors.append(f"AsyncAPI channel has no publish, subscribe or messages: {name}")
    ref_errors, ref_warnings = _check_refs(doc)
    errors.extend(ref_errors)
    warnings.extend(ref_warnings)
    return {
        "ok": not errors,
        "kind": "asyncapi",
        "version": version,
        "title": str((info or {}).get("title") or ""),
        "operations": [],
        "channels": sorted(str(name) for name in channels),
        "errors": errors,
        "warnings": warnings,
    }


def _validate(doc: dict[str, Any]) -> dict[str, Any]:
    if "openapi" in doc:
        return _openapi(doc)
    if "asyncapi" in doc:
        return _asyncapi(doc)
    if "swagger" in doc:
        return {
            "ok": False,
            "kind": "swagger",
            "version": str(doc.get("swagger") or ""),
            "title": "",
            "operations": [],
            "channels": [],
            "errors": ["Swagger 2.0 is not supported; provide an OpenAPI 3.x specification"],
            "warnings": [],
        }
    return {
        "ok": False,
        "kind": "unknown",
        "version": "",
        "title": "",
        "operations": [],
        "channels": [],
        "errors": ["specification is neither OpenAPI nor AsyncAPI"],
        "warnings": [],
    }


def _fetch(url: str, timeout: int) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    meta: dict[str, Any] = {"url": url, "http_status": None, "content_type": "", "error": ""}
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json, application/yaml, text/yaml, */*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=min(timeout, 15)) as response:
            meta["http_status"] = response.status
            meta["content_type"] = response.headers.get_content_type()
            body = response.read(MAX_SPEC_BYTES + 1)
    except urllib.error.HTTPError as exc:
        meta["http_status"] = exc.code
        meta["error"] = f"HTTP {exc.code}"
        return None, meta
    except (urllib.error.URLError, OSError, ValueError) as exc:
        meta["error"] = str(exc)
        return None, meta
    if len(body) > MAX_SPEC_BYTES:
        meta["error"] = f"specification is larger than {MAX_SPEC_BYTES} bytes"
        return None, meta
    text = body.decode("utf-8", errors="replace")
    suffix = ".json" if "json" in meta["content_type"] else ".yaml"
    try:
        return _parse_spec(text, suffix), meta
    except ForgeError as exc:
        meta["error"] = str(exc)
        return None, meta


def _live_url(base: str, spec_url: str) -> str:
    if spec_url.startswith(("http://", "https://")):
        return spec_url
    if not base:
        return ""
    return urllib.parse.urljoin(base.rstrip("/") + "/", spec_url.lstrip("/"))


def _compare(declared: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if declared["kind"] != live["kind"]:
        errors.append(
            f"live specification kind {live['kind']} does not match declared {declared['kind']}"
        )
        return {"ok": False, "errors": errors, "warnings": warnings, "missing": [], "extra": []}
    if declared["kind"] == "openapi":
        declared_ops = set(declared["operations"])
        live_ops = set(live["operations"])
        missing = sorted(declared_ops - live_ops)
        extra = sorted(live_ops - declared_ops)
        if missing:
            errors.append("live specification is missing operations: " + ", ".join(missing[:10]))
        if extra:
            warnings.append("live specification has extra operations: " + ", ".join(extra[:10]))
        return {
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
            "missing": missing,
            "extra": extra,
        }
    declared_channels = set(declared["channels"])
    live_channels = set(live["channels"])
    missing = sorted(declared_channels - live_channels)
    extra = sorted(live_channels - declared_channels)
    if missing:
        errors.append("live specification is missing channels: " + ", ".join(missing[:10]))
    if extra:
        warnings.append("live specification has extra channels: " + ", ".join(extra[:10]))
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "missing": missing,
        "extra": extra,
    }


def _instance_errors(
    schema: Any,
    value: Any,
    doc: dict[str, Any],
    path: str = "$",
) -> list[str]:
    if isinstance(schema, dict) and isinstance(schema.get("$ref"), str):
        resolved = _resolve_ref(doc, schema["$ref"])
        if resolved is None:
            return [f"{path}: unresolved reference {schema['$ref']}"]
        return _instance_errors(resolved, value, doc, path)
    if not isinstance(schema, dict):
        return []
    errors: list[str] = []
    if value is None and (schema.get("nullable") is True or schema.get("type") == "null"):
        return errors
    for key in ("allOf",):
        for item in schema.get(key) or []:
            errors.extend(_instance_errors(item, value, doc, path))
    for key in ("anyOf", "oneOf"):
        variants = schema.get(key) or []
        if variants:
            matches = [not _instance_errors(item, value, doc, path) for item in variants]
            needed = sum(matches)
            if (key == "anyOf" and needed < 1) or (key == "oneOf" and needed != 1):
                errors.append(f"{path}: value does not match {key}")
    expected = schema.get("type")
    if isinstance(expected, str):
        valid = {
            "object": isinstance(value, dict),
            "array": isinstance(value, list),
            "string": isinstance(value, str),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "boolean": isinstance(value, bool),
            "null": value is None,
        }.get(expected, True)
        if not valid:
            errors.append(f"{path}: expected {expected}")
    if isinstance(value, dict):
        required = schema.get("required") or []
        if isinstance(required, list):
            for key in required:
                if key not in value:
                    errors.append(f"{path}: missing required property {key}")
        properties = schema.get("properties") or {}
        if isinstance(properties, dict):
            for key, child in properties.items():
                if key in value:
                    errors.extend(_instance_errors(child, value[key], doc, f"{path}.{key}"))
        if schema.get("additionalProperties") is False and isinstance(properties, dict):
            extra = set(value) - set(properties)
            if extra:
                errors.append(f"{path}: unexpected properties {', '.join(sorted(extra))}")
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                errors.extend(_instance_errors(items, item, doc, f"{path}[{index}]"))
    enum = schema.get("enum")
    if isinstance(enum, list) and value not in enum:
        errors.append(f"{path}: value is not in the enum")
    return errors


def _probe(
    base: str,
    doc: dict[str, Any],
    timeout: int,
    max_probes: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if max_probes < 1:
        return rows
    paths = doc.get("paths") or {}
    for path, item in paths.items():
        if len(rows) >= max_probes:
            break
        if not isinstance(item, dict) or "$ref" in item:
            continue
        operation = item.get("get")
        if not isinstance(operation, dict) or "{" in path:
            continue
        security = operation.get("security", doc.get("security") or [])
        if security:
            continue
        parameters = operation.get("parameters") or []
        if any(isinstance(row, dict) and row.get("required") for row in parameters):
            continue
        url = base.rstrip("/") + path
        status = None
        body = b""
        content_type = ""
        error = ""
        try:
            with urllib.request.urlopen(url, timeout=min(timeout, 10)) as response:
                status = response.status
                body = response.read(MAX_SPEC_BYTES + 1)
                content_type = response.headers.get_content_type()
        except urllib.error.HTTPError as exc:
            status = exc.code
            body = exc.read(MAX_SPEC_BYTES + 1)
            content_type = exc.headers.get_content_type() if exc.headers else ""
        except (urllib.error.URLError, OSError, ValueError) as exc:
            error = str(exc)
        row: dict[str, Any] = {
            "operation": f"GET {path}",
            "status": status,
            "content_type": content_type,
            "ok": False,
            "errors": [],
        }
        if error:
            row["errors"].append(error)
            rows.append(row)
            continue
        responses = operation.get("responses") or {}
        response = responses.get(str(status)) or responses.get(f"{str(status)[0]}XX")
        if response is None:
            response = responses.get("default")
        if not isinstance(response, dict):
            row["errors"].append(f"HTTP {status} is not a declared response")
            rows.append(row)
            continue
        content = response.get("content") or {}
        if body and "json" in content_type:
            try:
                payload = json.loads(body.decode("utf-8", errors="replace"))
            except json.JSONDecodeError as exc:
                row["errors"].append(f"response is not valid JSON: {exc}")
                rows.append(row)
                continue
            media = content.get("application/json") or content.get("application/*+json")
            if isinstance(media, dict) and isinstance(media.get("schema"), dict):
                row["errors"].extend(_instance_errors(media["schema"], payload, doc, "$"))
        if not row["errors"]:
            row["ok"] = True
        rows.append(row)
    return rows


def _report(project: dict[str, Any], config: dict[str, Any], status: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "checked_at": now(),
        "root": project["root"],
        "rules_path": config.get("path"),
        "configured": bool(config.get("configured")),
        "status": status,
        "ok": status in ("passed", "skipped"),
        "url": config.get("url", ""),
        "start": config.get("start", []),
        "timeout": config.get("timeout", DEFAULT_TIMEOUT),
        "static_only": bool(config.get("static_only", False)),
        "specs": [],
        "runtime": {"status": "skipped", "url": ""},
        "errors": list(config.get("errors") or []),
        "warnings": [],
        "duration_ms": 0,
    }


def _finish(report: dict[str, Any], root: Path, write: bool, started: float) -> dict[str, Any]:
    report["duration_ms"] = round((time.monotonic() - started) * 1000)
    if write:
        write_json(root / REPORT_DIR / "report.json", report)
    return report


def _apply_overrides(
    project: dict[str, Any],
    config: dict[str, Any],
    spec: str | list[str] | None,
    url: str | None,
    start_command: list[str] | str | None,
    spec_url: str | None,
    static_only: bool | None,
    timeout: int | None,
) -> dict[str, Any]:
    root = Path(project["root"])
    values = [spec] if isinstance(spec, str) else list(spec or [])
    if values:
        config["configured"] = True
        config["entries"] = []
        for value in values:
            entry, errors = _entry(value, root, config)
            config["errors"].extend(errors)
            if entry:
                config["entries"].append(entry)
    if url is not None:
        config["url"] = url.rstrip("/")
    if start_command is not None:
        config["start"] = _command(start_command)
    if spec_url is not None:
        config["spec_url"] = spec_url
        for entry in config["entries"]:
            entry["spec_url"] = spec_url
    if static_only is not None:
        config["static_only"] = static_only
        for entry in config["entries"]:
            entry["static_only"] = static_only
    if timeout is not None:
        config["timeout"] = timeout
    return config


def check(
    project: dict[str, Any],
    rules_file: str | Path | None = None,
    write: bool = True,
    spec: str | list[str] | None = None,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    spec_url: str | None = None,
    static_only: bool | None = None,
    timeout: int | None = None,
) -> dict[str, Any]:
    started = time.monotonic()
    config = _apply_overrides(
        project,
        _load(project, rules_file),
        spec,
        url,
        start_command,
        spec_url,
        static_only,
        timeout,
    )
    report = _report(project, config, "skipped")
    if not config["configured"]:
        report["reason"] = "no contract rules declared"
        return _finish(report, Path(project["root"]), write, started)
    if config["errors"]:
        report["status"] = "error"
        report["ok"] = False
        return _finish(report, Path(project["root"]), write, started)
    if config["timeout"] < 1 or config["timeout"] > 3600:
        report["status"] = "error"
        report["ok"] = False
        report["errors"].append("timeout must be between 1 and 3600 seconds")
        return _finish(report, Path(project["root"]), write, started)

    base = str(config.get("url") or "").rstrip("/")
    start = list(config.get("start") or [])
    if base:
        policy.enforce(project, policy.check_host(project, base))
    live_specs = {str(config.get("spec_url") or "")}
    live_specs.update(str(entry.get("spec_url") or "") for entry in config["entries"])
    for live_spec in live_specs:
        if live_spec.startswith(("http://", "https://")):
            policy.enforce(project, policy.check_host(project, live_spec))
    if start:
        policy.enforce(project, policy.check_command(project, start))
    needs_runtime = any(
        not entry["static_only"] and (base or entry.get("spec_url") or config.get("spec_url"))
        for entry in config["entries"]
    )
    if (
        needs_runtime
        and not base
        and not config.get("spec_url")
        and not any(entry.get("spec_url") for entry in config["entries"])
    ):
        report["status"] = "failed"
        report["ok"] = False
        report["errors"].append("no running service URL is configured")
        return _finish(report, Path(project["root"]), write, started)

    ctx = (
        _Server(
            start,
            Path(project["root"]),
            base,
            Path(project["root"]) / ".forge" / "contract" / "server.log",
        )
        if start
        else _null()
    )
    with ctx:
        if needs_runtime and base:
            ready, detail = _ready(base, min(DEFAULT_READY_TIMEOUT, int(config["timeout"])))
            report["runtime"] = {"status": "ready" if ready else "unreachable", "url": base}
            if not ready:
                report["status"] = "failed"
                report["ok"] = False
                report["errors"].append(f"service did not become ready: {detail}")
                return _finish(report, Path(project["root"]), write, started)
        for entry in config["entries"]:
            row: dict[str, Any] = {
                "path": entry["path"],
                "kind": entry.get("kind") or "",
                "status": "error",
                "ok": False,
                "errors": [],
                "warnings": [],
                "runtime": {"status": "skipped", "url": ""},
            }
            try:
                doc = _read_spec(Path(entry["path"]))
            except ForgeError as exc:
                row["errors"].append(str(exc))
                report["specs"].append(row)
                continue
            validation = _validate(doc)
            row["kind"] = validation["kind"]
            row["version"] = validation["version"]
            row["title"] = validation["title"]
            row["operations"] = validation["operations"]
            row["channels"] = validation["channels"]
            row["warnings"].extend(validation["warnings"])
            if not validation["ok"]:
                row["errors"].extend(validation["errors"])
                report["specs"].append(row)
                continue
            if entry["static_only"] or config.get("static_only"):
                row["status"] = "passed"
                row["ok"] = True
                row["runtime"] = {"status": "skipped", "url": ""}
                report["specs"].append(row)
                continue
            live_url = _live_url(
                base,
                entry.get("spec_url") or config.get("spec_url") or f"/{validation['kind']}.json",
            )
            if not live_url:
                if validation["kind"] == "asyncapi":
                    row["status"] = "passed"
                    row["ok"] = True
                    row["runtime"] = {
                        "status": "skipped",
                        "url": "",
                        "reason": "AsyncAPI has no network specification endpoint",
                    }
                    report["specs"].append(row)
                    continue
                row["errors"].append("no live specification URL is available")
                report["specs"].append(row)
                continue
            live_doc, meta = _fetch(live_url, int(config["timeout"]))
            row["runtime"] = {"status": "failed" if live_doc is None else "checked", **meta}
            if live_doc is None:
                row["errors"].append(meta.get("error") or "live specification fetch failed")
                report["specs"].append(row)
                continue
            live_validation = _validate(live_doc)
            row["runtime"]["version"] = live_validation["version"]
            row["runtime"]["operations"] = live_validation["operations"]
            row["runtime"]["channels"] = live_validation["channels"]
            if not live_validation["ok"]:
                row["errors"].extend(
                    [f"live specification: {error}" for error in live_validation["errors"]]
                )
                report["specs"].append(row)
                continue
            comparison = _compare(validation, live_validation)
            row["errors"].extend(comparison["errors"])
            row["warnings"].extend(comparison["warnings"])
            row["missing"] = comparison["missing"]
            row["extra"] = comparison["extra"]
            if validation["kind"] == "openapi" and entry.get("probe", True):
                probes = _probe(
                    base,
                    live_doc,
                    int(config["timeout"]),
                    int(config.get("max_probes", DEFAULT_MAX_PROBES)),
                )
                row["probes"] = probes
                for probe in probes:
                    row["errors"].extend(
                        [f"{probe['operation']}: {error}" for error in probe["errors"]]
                    )
            row["status"] = "passed" if not row["errors"] else "failed"
            row["ok"] = row["status"] == "passed"
            report["specs"].append(row)
    errors = [f"{row['path']}: {error}" for row in report["specs"] for error in row["errors"]]
    report["errors"] = errors or list(report["errors"])
    report["warnings"] = [warning for row in report["specs"] for warning in row["warnings"]]
    report["status"] = "passed" if report["specs"] and not report["errors"] else "failed"
    report["ok"] = report["status"] == "passed"
    return _finish(report, Path(project["root"]), write, started)


def require(
    project: dict[str, Any], stage: str | None = None, rules_file: str | Path | None = None
) -> dict[str, Any]:
    if stage and stage not in CHECK_STAGES:
        return {"ok": True, "status": "not-applicable"}
    report = check(project, rules_file, write=False)
    if report["status"] in ("failed", "error"):
        details = "; ".join(str(row) for row in report.get("errors", [])[:5])
        raise ForgeError(f"contract testing failed: {details or 'runtime drift'}", "contract")
    return report


def latest(project: dict[str, Any]) -> dict[str, Any] | None:
    try:
        value = read_json(Path(project["root"]) / REPORT_DIR / "report.json", None)
    except ForgeError:
        return None
    return value if isinstance(value, dict) else None


def record(project: dict[str, Any], stage: str, report: dict[str, Any]) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage)
    state["evidence"] = [row for row in state.get("evidence", []) if row.get("kind") != "contract"]
    state["last_contract"] = {
        "ok": report.get("ok"),
        "status": report.get("status"),
        "specs": len(report.get("specs") or []),
        "runtime": (report.get("runtime") or {}).get("status"),
        "at": now(),
    }
    if report.get("status") == "skipped":
        return []
    entry = record_evidence(
        project,
        stage,
        {
            "command": "forge contract",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 1,
            "stdout": json.dumps(report, indent=2)[:8000],
            "stderr": "; ".join(str(row) for row in report.get("errors") or [])[:4000],
            "kind": "contract",
            "duration_ms": report.get("duration_ms", 0),
        },
    )
    return [entry]
