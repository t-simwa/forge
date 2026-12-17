from __future__ import annotations

import contextlib
import json
import math
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import router, telemetry
from .core import ForgeError, now, read_json, redact

CONFIG_FILES = (".forge/gateway.json", "gateway.json")
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RESPONSE = 2_000_000
DEFAULT_API_PREFIX = "/v1"
DEFAULT_HEALTH_PATH = "/health"
TOP_KEYS = {
    "schema_version",
    "gateways",
    "models",
    "default_model",
    "fallback",
    "timeout",
    "max_response_bytes",
    "cost_per_1k",
    "api_prefix",
    "health_path",
}
GATEWAY_KEYS = {
    "id",
    "url",
    "api_key_env",
    "timeout",
    "api_prefix",
    "health_path",
    "cost_per_1k",
}
MODEL_KEYS = {"model", "fallbacks", "gateways", "cost_per_1k"}
PRICE_KEYS = {"input", "output"}
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
GATEWAY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
COST_HEADERS = (
    "x-litellm-response-cost",
    "x-litellm-cost",
    "x-gateway-cost",
    "x-openrouter-cost",
)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _pricing(value: Any, label: str) -> dict[str, float] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ForgeError(f"{label} cost_per_1k must be an object", "gateway_config")
    for key in sorted(set(value) - PRICE_KEYS):
        raise ForgeError(f"{label} cost_per_1k: unknown setting: {key}", "gateway_config")
    result: dict[str, float] = {}
    for key in ("input", "output"):
        number = _number(value.get(key, 0))
        if number is None or number < 0:
            raise ForgeError(
                f"{label} cost_per_1k.{key} must be a non-negative number",
                "gateway_config",
            )
        result[key] = number
    return result


def _safe_url(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError(f"{label} url is required", "gateway_config")
    text = value.strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise ForgeError(f"{label} url must use http or https", "gateway_config")
    if not parsed.hostname:
        raise ForgeError(f"{label} url is missing a host", "gateway_config")
    if parsed.username is not None or parsed.password is not None:
        raise ForgeError(
            f"{label} url must not embed credentials; use api_key_env",
            "gateway_config",
        )
    if parsed.query or parsed.fragment:
        raise ForgeError(f"{label} url must not contain a query or fragment", "gateway_config")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ForgeError(f"{label} url has an invalid port", "gateway_config") from exc
    host = parsed.hostname.lower()
    if parsed.scheme == "http" and host not in LOCAL_HOSTS:
        raise ForgeError(
            f"{label} url must use https unless the host is localhost",
            "gateway_config",
        )
    return text.rstrip("/")


def _prefix(value: Any, label: str, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.startswith("/") or value.startswith("//"):
        raise ForgeError(f"{label} must start with a single /", "gateway_config")
    if "?" in value or "#" in value or "://" in value:
        raise ForgeError(
            f"{label} must be a simple path without query or fragment", "gateway_config"
        )
    return value.rstrip("/") or ""


def _timeout(value: Any, label: str, default: float) -> float:
    if value is None:
        return default
    number = _number(value)
    if number is None or number <= 0:
        raise ForgeError(f"{label} must be a positive number", "gateway_config")
    return number


def _positive_int(value: Any, label: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ForgeError(f"{label} must be a positive integer", "gateway_config")
    return value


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
                raise ForgeError(f"invalid gateway config: {exc}", "gateway_config") from exc
            break
    if found is None:
        return {
            "configured": False,
            "path": None,
            "gateways": [],
            "models": {},
            "default_model": None,
            "fallback": True,
            "timeout": DEFAULT_TIMEOUT,
            "max_response_bytes": DEFAULT_MAX_RESPONSE,
            "cost_per_1k": None,
            "api_prefix": DEFAULT_API_PREFIX,
            "health_path": DEFAULT_HEALTH_PATH,
        }
    if not isinstance(found, dict):
        raise ForgeError("gateway config must be a JSON object", "gateway_config")
    for key in sorted(set(found) - TOP_KEYS):
        raise ForgeError(f"gateway config: unknown setting: {key}", "gateway_config")
    if found.get("schema_version", 1) != 1:
        raise ForgeError("gateway config: schema_version must be 1", "gateway_config")
    fallback = found.get("fallback", True)
    if not isinstance(fallback, bool):
        raise ForgeError("gateway config: fallback must be a boolean", "gateway_config")
    timeout = _timeout(found.get("timeout"), "gateway config timeout", DEFAULT_TIMEOUT)
    max_bytes = _positive_int(
        found.get("max_response_bytes"),
        "gateway config max_response_bytes",
        DEFAULT_MAX_RESPONSE,
    )
    api_prefix = _prefix(found.get("api_prefix"), "gateway config api_prefix", DEFAULT_API_PREFIX)
    health_path = _prefix(
        found.get("health_path"), "gateway config health_path", DEFAULT_HEALTH_PATH
    )
    default_pricing = _pricing(found.get("cost_per_1k"), "gateway config")
    raw_gateways = found.get("gateways", [])
    if not isinstance(raw_gateways, list):
        raise ForgeError("gateway config: gateways must be a list", "gateway_config")
    gateways: list[dict[str, Any]] = []
    gateway_ids: set[str] = set()
    for index, row in enumerate(raw_gateways):
        if not isinstance(row, dict):
            raise ForgeError(f"gateway {index + 1} must be an object", "gateway_config")
        for key in sorted(set(row) - GATEWAY_KEYS):
            raise ForgeError(f"gateway {index + 1}: unknown setting: {key}", "gateway_config")
        gateway_id = row.get("id")
        if not isinstance(gateway_id, str) or not GATEWAY_ID.match(gateway_id):
            raise ForgeError(
                f"gateway {index + 1}: id is required and must be a safe identifier",
                "gateway_config",
            )
        if gateway_id in gateway_ids:
            raise ForgeError(f"duplicate gateway id: {gateway_id}", "gateway_config")
        gateway_ids.add(gateway_id)
        url = _safe_url(row.get("url"), f"gateway {gateway_id}")
        key_env = row.get("api_key_env")
        if key_env is not None and (not isinstance(key_env, str) or not ENV_NAME.match(key_env)):
            raise ForgeError(
                f"gateway {gateway_id}: api_key_env must be an environment variable name",
                "gateway_config",
            )
        gateways.append(
            {
                "id": gateway_id,
                "url": url,
                "api_key_env": key_env,
                "timeout": _timeout(row.get("timeout"), f"gateway {gateway_id} timeout", timeout),
                "api_prefix": _prefix(
                    row.get("api_prefix"), f"gateway {gateway_id} api_prefix", api_prefix
                ),
                "health_path": _prefix(
                    row.get("health_path"),
                    f"gateway {gateway_id} health_path",
                    health_path,
                ),
                "cost_per_1k": _pricing(row.get("cost_per_1k"), f"gateway {gateway_id}"),
            }
        )
    raw_models = found.get("models", {})
    if not isinstance(raw_models, dict):
        raise ForgeError("gateway config: models must be an object", "gateway_config")
    models: dict[str, dict[str, Any]] = {}
    for alias, raw in raw_models.items():
        if not isinstance(alias, str) or not alias.strip():
            raise ForgeError("gateway model aliases must be non-empty strings", "gateway_config")
        if isinstance(raw, str):
            row = {"model": raw}
        elif isinstance(raw, dict):
            row = raw
        else:
            raise ForgeError(f"gateway model {alias} must be a string or object", "gateway_config")
        for key in sorted(set(row) - MODEL_KEYS):
            raise ForgeError(f"gateway model {alias}: unknown setting: {key}", "gateway_config")
        model_name = row.get("model")
        if not isinstance(model_name, str) or not model_name.strip():
            raise ForgeError(f"gateway model {alias} requires a model name", "gateway_config")
        raw_fallbacks = row.get("fallbacks", [])
        if not isinstance(raw_fallbacks, list) or any(
            not isinstance(item, str) or not item.strip() for item in raw_fallbacks
        ):
            raise ForgeError(
                f"gateway model {alias} fallbacks must be a list of model names or aliases",
                "gateway_config",
            )
        raw_routes = row.get("gateways")
        route_ids: list[str] | None = None
        if raw_routes is not None:
            if not isinstance(raw_routes, list) or any(
                not isinstance(item, str) for item in raw_routes
            ):
                raise ForgeError(
                    f"gateway model {alias} gateways must be a list of gateway ids",
                    "gateway_config",
                )
            unknown = [item for item in raw_routes if item not in gateway_ids]
            if unknown:
                raise ForgeError(
                    f"gateway model {alias} references unknown gateway(s): {', '.join(unknown)}",
                    "gateway_config",
                )
            route_ids = [str(item) for item in raw_routes]
        models[alias] = {
            "model": model_name.strip(),
            "fallbacks": [str(item).strip() for item in raw_fallbacks],
            "gateways": route_ids,
            "cost_per_1k": _pricing(row.get("cost_per_1k"), f"gateway model {alias}"),
        }
    default_model = found.get("default_model")
    if default_model is not None:
        if not isinstance(default_model, str) or not default_model.strip():
            raise ForgeError("gateway config: default_model must be a string", "gateway_config")
        default_model = default_model.strip()
        if models and default_model not in models and "/" not in default_model:
            raise ForgeError(
                f"gateway config: default_model references unknown alias: {default_model}",
                "gateway_config",
            )
    return {
        "configured": True,
        "path": str(path) if path else None,
        "gateways": gateways,
        "models": models,
        "default_model": default_model,
        "fallback": fallback,
        "timeout": timeout,
        "max_response_bytes": max_bytes,
        "cost_per_1k": default_pricing,
        "api_prefix": api_prefix,
        "health_path": health_path,
    }


def _key_present(gateway: dict[str, Any]) -> bool:
    env_name = gateway.get("api_key_env")
    if not env_name:
        return True
    value = os.environ.get(str(env_name))
    return bool(value and value.strip())


def _gateway_key(gateway: dict[str, Any]) -> str | None:
    env_name = gateway.get("api_key_env")
    if not env_name:
        return None
    value = os.environ.get(str(env_name))
    return value if value and value.strip() else None


def _endpoint(gateway: dict[str, Any], suffix: str, *, raw: bool = False) -> str:
    base = str(gateway["url"]).rstrip("/")
    if raw:
        return base + str(gateway.get("health_path") or DEFAULT_HEALTH_PATH)
    prefix = str(gateway.get("api_prefix") or "").rstrip("/")
    return base + prefix + suffix


def _http_json(
    gateway: dict[str, Any],
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    max_bytes: int,
) -> dict[str, Any]:
    started = time.monotonic()
    key = _gateway_key(gateway)
    headers = {"Accept": "application/json", "User-Agent": "forge-gateway/1"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    result: dict[str, Any] = {
        "ok": False,
        "status": None,
        "headers": {},
        "json": None,
        "error": "",
        "duration_ms": 0,
    }
    try:
        with opener.open(
            request, timeout=float(gateway.get("timeout") or DEFAULT_TIMEOUT)
        ) as response:
            status = response.status
            raw = response.read(max_bytes + 1)
            result["headers"] = {key.lower(): value for key, value in response.headers.items()}
            result["status"] = status
            if len(raw) > max_bytes:
                result["error"] = "gateway response exceeded max_response_bytes"
                return _finish_http(result, started)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                result["error"] = "gateway response is not valid JSON"
                return _finish_http(result, started)
            result["json"] = parsed
            result["ok"] = 200 <= status < 300
            if not result["ok"]:
                result["error"] = f"gateway returned HTTP {status}"
            return _finish_http(result, started)
    except urllib.error.HTTPError as exc:
        status = exc.code
        result["status"] = status
        result["headers"] = (
            {key.lower(): value for key, value in exc.headers.items()} if exc.headers else {}
        )
        with contextlib.suppress(OSError):
            exc.read(max_bytes + 1)
        result["error"] = f"gateway returned HTTP {status}"
        return _finish_http(result, started)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        result["error"] = f"gateway network error: {redact(str(reason))[:200]}"
        return _finish_http(result, started)


def _finish_http(result: dict[str, Any], started: float) -> dict[str, Any]:
    result["duration_ms"] = max(0, int((time.monotonic() - started) * 1000))
    return result


def _retryable(result: dict[str, Any]) -> bool:
    status = result.get("status")
    if status is None:
        return True
    if isinstance(status, int) and (status == 429 or 500 <= status <= 599):
        return True
    return bool(
        200 <= int(status) < 300
        and not result.get("ok")
        and result.get("error")
        in (
            "gateway response is not valid JSON",
            "gateway response exceeded max_response_bytes",
        )
    )


def _tokens(usage: Any) -> dict[str, int]:
    data = usage if isinstance(usage, dict) else {}
    input_tokens = int(
        _number(
            data.get("prompt_tokens")
            if data.get("prompt_tokens") is not None
            else data.get("input_tokens")
        )
        or 0
    )
    output_tokens = int(
        _number(
            data.get("completion_tokens")
            if data.get("completion_tokens") is not None
            else data.get("output_tokens")
        )
        or 0
    )
    total = int(_number(data.get("total_tokens")) or 0)
    if not total:
        total = input_tokens + output_tokens
    return {
        "input": max(0, input_tokens),
        "output": max(0, output_tokens),
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
        "total": max(0, total),
    }


def _empty_cost(source: str = "not_reported") -> dict[str, Any]:
    return {
        "amount": 0.0,
        "currency": "USD",
        "captured": False,
        "sources": 0,
        "source": source,
    }


def _extract_cost(
    headers: dict[str, Any],
    data: dict[str, Any],
    tokens: dict[str, int],
    pricing: dict[str, float] | None,
) -> dict[str, Any]:
    for header in COST_HEADERS:
        raw = headers.get(header)
        if raw is not None:
            amount = _number(raw)
            if amount is not None and amount >= 0:
                return {
                    "amount": round(amount, 8),
                    "currency": "USD",
                    "captured": True,
                    "sources": 1,
                    "source": "response_header",
                }
    raw_usage = data.get("usage")
    usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
    for key in ("cost", "total_cost"):
        amount = _number(usage.get(key))
        if amount is not None and amount >= 0:
            return {
                "amount": round(amount, 8),
                "currency": "USD",
                "captured": True,
                "sources": 1,
                "source": "response_usage",
            }
    top_cost = _number(data.get("cost"))
    if top_cost is not None and top_cost >= 0:
        return {
            "amount": round(top_cost, 8),
            "currency": "USD",
            "captured": True,
            "sources": 1,
            "source": "response_usage",
        }
    if pricing:
        amount = tokens["input"] / 1000.0 * pricing.get("input", 0.0) + tokens[
            "output"
        ] / 1000.0 * pricing.get("output", 0.0)
        return {
            "amount": round(amount, 8),
            "currency": "USD",
            "captured": True,
            "sources": 1,
            "source": "configured_pricing",
        }
    return _empty_cost()


def _content(data: dict[str, Any]) -> tuple[str, str | None, str]:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ForgeError("gateway response has no choices", "gateway_response")
    choice = choices[0]
    raw_message = choice.get("message")
    message: dict[str, Any] = raw_message if isinstance(raw_message, dict) else {}
    content = message.get("content")
    if isinstance(content, list):
        parts = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("text") is not None
        ]
        content_text = "".join(parts)
    elif content is None:
        content_text = str(choice.get("text") or "")
    else:
        content_text = str(content)
    return content_text, choice.get("finish_reason"), str(message.get("role") or "assistant")


def _record(
    project: dict[str, Any],
    *,
    call_id: str,
    attempt: int,
    stage: str,
    alias: str | None,
    gateway: str,
    requested_model: str,
    model: str | None,
    status: str,
    http_status: int | None,
    duration_ms: int,
    tokens: dict[str, int],
    cost: dict[str, Any],
    finish_reason: str | None,
    error: str | None,
    selected: bool,
) -> dict[str, Any]:
    entry = {
        "id": f"{call_id}_{attempt}",
        "call_id": call_id,
        "attempt": attempt,
        "at": now(),
        "project_id": project.get("id"),
        "stage": stage,
        "alias": alias,
        "gateway": gateway,
        "requested_model": requested_model,
        "model": model or requested_model,
        "status": status,
        "http_status": http_status,
        "duration_ms": max(0, int(duration_ms)),
        "tokens": tokens,
        "cost": cost,
        "finish_reason": finish_reason,
        "error": redact(error)[:500] if error else None,
        "selected": selected,
    }
    project.setdefault("gateway_calls", []).append(entry)
    return entry


def _attempt_summary(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": entry["id"],
        "gateway": entry["gateway"],
        "model": entry["model"],
        "status": entry["status"],
        "http_status": entry["http_status"],
        "duration_ms": entry["duration_ms"],
        "error": entry["error"],
        "selected": entry["selected"],
    }


def _chain(config: dict[str, Any], requested: str) -> list[tuple[str | None, dict[str, Any]]]:
    models = config["models"]
    nodes: list[tuple[str | None, dict[str, Any]]] = []
    visited: set[str] = set()

    def add(name: str, depth: int = 0) -> None:
        if depth > 8:
            raise ForgeError("gateway model fallback chain is too deep", "gateway_config")
        if name in visited:
            return
        visited.add(name)
        if name in models:
            entry = models[name]
            nodes.append((name, entry))
            if config["fallback"]:
                for fallback in entry.get("fallbacks") or []:
                    if fallback in models:
                        add(fallback, depth + 1)
                    elif "/" in fallback:
                        if fallback not in visited:
                            visited.add(fallback)
                            nodes.append(
                                (
                                    None,
                                    {
                                        "model": fallback,
                                        "fallbacks": [],
                                        "gateways": entry.get("gateways"),
                                        "cost_per_1k": None,
                                    },
                                )
                            )
                    else:
                        raise ForgeError(
                            f"gateway model {name} fallback references unknown alias: {fallback}",
                            "gateway_config",
                        )
        elif "/" in name or not models:
            nodes.append(
                (
                    None,
                    {
                        "model": name,
                        "fallbacks": [],
                        "gateways": None,
                        "cost_per_1k": None,
                    },
                )
            )
        else:
            raise ForgeError(f"unknown gateway model alias: {name}", "gateway_model")

    add(requested)
    return nodes


def _merge_usage_cost(calls: list[dict[str, Any]]) -> tuple[dict[str, int], dict[str, Any]]:
    tokens = telemetry.empty_tokens()
    cost = telemetry.empty_cost()
    for call in calls:
        tokens = telemetry.merge_tokens(tokens, call.get("tokens"))
        cost = telemetry.merge_cost(cost, call.get("cost"))
    return tokens, cost


def _spend(project: dict[str, Any]) -> dict[str, Any]:
    calls = [row for row in project.get("gateway_calls", []) if isinstance(row, dict)]
    tokens, cost = _merge_usage_cost(calls)
    selected = [row for row in calls if row.get("selected")]
    by_gateway: dict[str, dict[str, Any]] = {}
    for row in calls:
        gateway = str(row.get("gateway") or "unknown")
        bucket = by_gateway.setdefault(
            gateway,
            {
                "attempts": 0,
                "complete": 0,
                "failed": 0,
                "tokens": telemetry.empty_tokens(),
                "cost": telemetry.empty_cost(),
            },
        )
        bucket["attempts"] += 1
        if row.get("status") == "complete":
            bucket["complete"] += 1
        else:
            bucket["failed"] += 1
        bucket["tokens"] = telemetry.merge_tokens(bucket["tokens"], row.get("tokens"))
        bucket["cost"] = telemetry.merge_cost(bucket["cost"], row.get("cost"))
    return {
        "attempts": len(calls),
        "complete": sum(1 for row in calls if row.get("status") == "complete"),
        "failed": sum(1 for row in calls if row.get("status") != "complete"),
        "selected": len(selected),
        "tokens": tokens,
        "cost": cost,
        "by_gateway": by_gateway,
    }


def status(project: dict[str, Any], stage: str | None = None) -> dict[str, Any]:
    config = load_config(project)
    selected_stage = stage or project.get("current_stage") or "intake"
    return {
        "ok": True,
        "configured": bool(config["configured"]),
        "config_path": config.get("path"),
        "default_model": config.get("default_model"),
        "fallback": config.get("fallback", True),
        "gateways": [
            {
                "id": row["id"],
                "url": row["url"],
                "api_key_env": row.get("api_key_env"),
                "key_present": _key_present(row),
                "timeout": row.get("timeout"),
                "api_prefix": row.get("api_prefix"),
            }
            for row in config["gateways"]
        ],
        "models": config["models"],
        "spend": _spend(project),
        "budget": router.budget(project, selected_stage),
    }


def spend(project: dict[str, Any]) -> dict[str, Any]:
    metrics = telemetry.metrics(project)
    gateway_spend = _spend(project)
    return {
        "ok": True,
        "gateway": gateway_spend,
        "metrics_total": metrics.get("total"),
        "cost_per_stage": metrics.get("cost_per_stage"),
    }


def models(project: dict[str, Any]) -> dict[str, Any]:
    config = load_config(project)
    results: list[dict[str, Any]] = []
    for gateway in config["gateways"]:
        entry: dict[str, Any] = {
            "id": gateway["id"],
            "url": gateway["url"],
            "ok": False,
            "http_status": None,
            "error": "",
            "models": [],
        }
        if not _key_present(gateway):
            entry["error"] = f"missing API key environment variable {gateway.get('api_key_env')}"
            results.append(entry)
            continue
        response = _http_json(
            gateway,
            "GET",
            _endpoint(gateway, "/models"),
            None,
            config["max_response_bytes"],
        )
        entry["http_status"] = response.get("status")
        if not response.get("ok"):
            entry["error"] = str(response.get("error") or "gateway request failed")
            results.append(entry)
            continue
        data = response.get("json")
        rows = data.get("data") if isinstance(data, dict) else None
        ids = [
            str(row.get("id"))
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, dict) and row.get("id")
        ]
        entry["ok"] = True
        entry["models"] = ids
        results.append(entry)
    return {
        "ok": bool(results) and all(row["ok"] for row in results),
        "configured": bool(config["configured"]),
        "aliases": config["models"],
        "gateways": results,
    }


def complete(
    project: dict[str, Any],
    *,
    model: str | None = None,
    messages: list[dict[str, Any]] | None = None,
    stage: str | None = None,
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> dict[str, Any]:
    config = load_config(project)
    if not config["configured"] or not config["gateways"]:
        raise ForgeError("gateway is not configured; add .forge/gateway.json", "gateway_config")
    clean_messages: list[dict[str, str]] = []
    for item in messages or []:
        if not isinstance(item, dict):
            raise ForgeError("gateway messages must be objects", "gateway_input")
        role = str(item.get("role") or "").strip()
        content = item.get("content")
        if not role or not isinstance(content, str) or not content:
            raise ForgeError(
                "gateway messages require role and non-empty content",
                "gateway_input",
            )
        clean_messages.append({"role": role, "content": content})
    if not clean_messages:
        raise ForgeError("gateway complete requires at least one message", "gateway_input")
    requested = model or config.get("default_model")
    if not requested:
        if len(config["models"]) == 1:
            requested = next(iter(config["models"]))
        elif "default" in config["models"]:
            requested = "default"
        else:
            raise ForgeError(
                "gateway complete requires --model or gateway default_model",
                "gateway_model",
            )
    selected_stage = stage or project.get("current_stage") or "intake"
    budget = router.budget(project, selected_stage)
    if not budget.get("allowed"):
        raise ForgeError(
            "gateway budget is exhausted; increase the router budget or stop",
            "gateway_budget",
        )
    chain = _chain(config, requested)
    if not config["fallback"]:
        chain = chain[:1]
    gateway_by_id = {row["id"]: row for row in config["gateways"]}
    call_id = f"gwc_{secrets.token_hex(6).upper()}"
    attempts: list[dict[str, Any]] = []
    last_error = ""
    attempt_number = 0
    for alias, node in chain:
        route_ids = node.get("gateways") or [row["id"] for row in config["gateways"]]
        if not config["fallback"]:
            route_ids = route_ids[:1]
        for gateway_id in route_ids:
            gateway = gateway_by_id.get(gateway_id)
            if gateway is None:
                raise ForgeError(f"unknown gateway id: {gateway_id}", "gateway_config")
            attempt_number += 1
            requested_model = str(node["model"])
            if not _key_present(gateway):
                error = f"missing API key environment variable {gateway.get('api_key_env')}"
                entry = _record(
                    project,
                    call_id=call_id,
                    attempt=attempt_number,
                    stage=selected_stage,
                    alias=alias,
                    gateway=gateway_id,
                    requested_model=requested_model,
                    model=None,
                    status="skipped",
                    http_status=None,
                    duration_ms=0,
                    tokens=telemetry.empty_tokens(),
                    cost=_empty_cost(),
                    finish_reason=None,
                    error=error,
                    selected=False,
                )
                attempts.append(_attempt_summary(entry))
                last_error = error
                continue
            payload: dict[str, Any] = {
                "model": requested_model,
                "messages": clean_messages,
                "stream": False,
            }
            if max_tokens is not None:
                if max_tokens <= 0:
                    raise ForgeError("max_tokens must be positive", "gateway_input")
                payload["max_tokens"] = int(max_tokens)
            if temperature is not None:
                payload["temperature"] = float(temperature)
            response = _http_json(
                gateway,
                "POST",
                _endpoint(gateway, "/chat/completions"),
                payload,
                config["max_response_bytes"],
            )
            if not response.get("ok"):
                error = str(response.get("error") or "gateway request failed")
                entry = _record(
                    project,
                    call_id=call_id,
                    attempt=attempt_number,
                    stage=selected_stage,
                    alias=alias,
                    gateway=gateway_id,
                    requested_model=requested_model,
                    model=None,
                    status="failed",
                    http_status=response.get("status"),
                    duration_ms=int(response.get("duration_ms") or 0),
                    tokens=telemetry.empty_tokens(),
                    cost=_empty_cost(),
                    finish_reason=None,
                    error=error,
                    selected=False,
                )
                attempts.append(_attempt_summary(entry))
                last_error = f"{gateway_id}: {error}"
                if not _retryable(response) or not config["fallback"]:
                    raise ForgeError(f"gateway call failed: {last_error}", "gateway_failed")
                continue
            data = response.get("json")
            if not isinstance(data, dict):
                error = "gateway response is not an object"
                entry = _record(
                    project,
                    call_id=call_id,
                    attempt=attempt_number,
                    stage=selected_stage,
                    alias=alias,
                    gateway=gateway_id,
                    requested_model=requested_model,
                    model=None,
                    status="failed",
                    http_status=response.get("status"),
                    duration_ms=int(response.get("duration_ms") or 0),
                    tokens=telemetry.empty_tokens(),
                    cost=_empty_cost(),
                    finish_reason=None,
                    error=error,
                    selected=False,
                )
                attempts.append(_attempt_summary(entry))
                last_error = f"{gateway_id}: {error}"
                if not config["fallback"]:
                    raise ForgeError(f"gateway call failed: {last_error}", "gateway_failed")
                continue
            try:
                content, finish_reason, role = _content(data)
            except ForgeError as exc:
                entry = _record(
                    project,
                    call_id=call_id,
                    attempt=attempt_number,
                    stage=selected_stage,
                    alias=alias,
                    gateway=gateway_id,
                    requested_model=requested_model,
                    model=None,
                    status="failed",
                    http_status=response.get("status"),
                    duration_ms=int(response.get("duration_ms") or 0),
                    tokens=telemetry.empty_tokens(),
                    cost=_empty_cost(),
                    finish_reason=None,
                    error=str(exc),
                    selected=False,
                )
                attempts.append(_attempt_summary(entry))
                last_error = f"{gateway_id}: {exc}"
                if not config["fallback"]:
                    raise ForgeError(
                        f"gateway call failed: {last_error}", "gateway_failed"
                    ) from exc
                continue
            tokens = _tokens(data.get("usage"))
            pricing = (
                node.get("cost_per_1k") or gateway.get("cost_per_1k") or config.get("cost_per_1k")
            )
            cost = _extract_cost(response.get("headers") or {}, data, tokens, pricing)
            resolved_model = str(data.get("model") or requested_model)
            entry = _record(
                project,
                call_id=call_id,
                attempt=attempt_number,
                stage=selected_stage,
                alias=alias,
                gateway=gateway_id,
                requested_model=requested_model,
                model=resolved_model,
                status="complete",
                http_status=response.get("status"),
                duration_ms=int(response.get("duration_ms") or 0),
                tokens=tokens,
                cost=cost,
                finish_reason=finish_reason,
                error=None,
                selected=True,
            )
            attempts.append(_attempt_summary(entry))
            return {
                "ok": True,
                "call_id": call_id,
                "requested_model": requested,
                "alias": alias,
                "model": resolved_model,
                "gateway": gateway_id,
                "gateway_url": gateway["url"],
                "role": role,
                "content": content,
                "finish_reason": finish_reason,
                "tokens": tokens,
                "cost": cost,
                "duration_ms": entry["duration_ms"],
                "attempts": attempts,
                "budget": router.budget(project, selected_stage),
                "spend": _spend(project),
            }
    if attempts and all(
        row["status"] == "skipped" and "missing API key" in str(row.get("error") or "")
        for row in attempts
    ):
        raise ForgeError(f"no gateway has a usable API key: {last_error}", "gateway_auth")
    raise ForgeError(
        f"all gateway attempts failed: {last_error or 'no gateway candidates'}",
        "gateway_failed",
    )


def render(result: dict[str, Any], action: str) -> str:
    if action in ("complete", "chat"):
        cost = result.get("cost") or {}
        tokens = result.get("tokens") or {}
        lines = [
            f"gateway {action}: {result.get('gateway')} / {result.get('model')}",
            f"- cost: ${float(cost.get('amount') or 0):.8f} "
            f"({'captured' if cost.get('captured') else 'not captured'}; {cost.get('source')})",
            f"- tokens: {tokens.get('total', 0)} "
            f"(input {tokens.get('input', 0)}, output {tokens.get('output', 0)})",
            f"- attempts: {len(result.get('attempts') or [])}",
            "",
            str(result.get("content") or ""),
        ]
        return "\n".join(lines)
    if action == "spend":
        gateway = result.get("gateway") or {}
        cost = gateway.get("cost") or {}
        tokens = gateway.get("tokens") or {}
        return (
            f"gateway spend: {gateway.get('attempts', 0)} attempts, "
            f"{gateway.get('complete', 0)} complete, "
            f"cost ${float(cost.get('amount') or 0):.8f} "
            f"({'captured' if cost.get('captured') else 'not captured'}), "
            f"tokens {tokens.get('total', 0)}"
        )
    if action == "models":
        lines = ["gateway models:"]
        for row in result.get("gateways") or []:
            status = "ok" if row.get("ok") else f"failed: {row.get('error')}"
            lines.append(
                f"- {row.get('id')} [{status}]: " + (", ".join(row.get("models") or []) or "none")
            )
        return "\n".join(lines)
    lines = [
        f"gateway configured: {'yes' if result.get('configured') else 'no'}",
        f"- fallback: {'enabled' if result.get('fallback') else 'disabled'}",
    ]
    if result.get("default_model"):
        lines.append(f"- default model: {result['default_model']}")
    for row in result.get("gateways") or []:
        lines.append(
            f"- {row.get('id')}: {row.get('url')} "
            f"(key env {row.get('api_key_env') or 'none'}, "
            f"{'present' if row.get('key_present') else 'missing'})"
        )
    for alias, row in (result.get("models") or {}).items():
        lines.append(
            f"- model {alias}: {row.get('model')} "
            f"gateways={','.join(row.get('gateways') or []) or 'all'}"
        )
    spend = result.get("spend") or {}
    cost = spend.get("cost") or {}
    lines.append(
        f"- gateway spend: ${float(cost.get('amount') or 0):.8f} "
        f"({spend.get('attempts', 0)} attempts)"
    )
    return "\n".join(lines)
