from __future__ import annotations

import contextlib
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .core import ForgeError, atomic_write, now, read_jsonl
from .telemetry import telemetry_file

DEFAULT_TIMEOUT = 10.0
MAX_RESPONSE_BYTES = 4096
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SERVICE_NAME = "forge"
SCOPE_NAME = "forge.telemetry"
SCOPE_VERSION = "1.0.0"
OTLP_ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"
OTLP_AUTH_ENV = "FORGE_OTLP_TOKEN"
ERROR_STATUSES = {"failed", "error", "timeout", "exception", "denied", "rejected", "cancelled"}
OK_STATUSES = {"complete", "completed", "ok", "passed", "manual", "not_run"}


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _nanos(value: Any, fallback: datetime | None = None) -> int:
    parsed = _parse_iso(value) or fallback or datetime.now(UTC)
    return int(parsed.timestamp() * 1_000_000_000)


def _span_times(span: dict[str, Any]) -> tuple[int, int]:
    start = _parse_iso(span.get("started_at"))
    end = _parse_iso(span.get("finished_at"))
    if start is None and end is not None:
        duration = float(span.get("duration_ms") or 0)
        start = datetime.fromtimestamp(end.timestamp() - duration / 1000, UTC)
    if start is None:
        start = datetime.now(UTC)
    if end is None:
        duration = float(span.get("duration_ms") or 0)
        end = datetime.fromtimestamp(start.timestamp() + duration / 1000, UTC)
    start_ns = _nanos(start.isoformat(), start)
    end_ns = _nanos(end.isoformat(), end)
    return start_ns, max(start_ns, end_ns)


def _attr(key: str, value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    if isinstance(value, str):
        return {"key": key, "value": {"stringValue": value}}
    try:
        packed = json.dumps(value, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        packed = str(value)
    return {"key": key, "value": {"stringValue": packed}}


def _attributes(items: list[tuple[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for key, value in items:
        row = _attr(key, value)
        if row is not None:
            rows.append(row)
    return rows


def _status_code(status: str) -> int:
    lowered = status.strip().lower()
    if lowered in ERROR_STATUSES:
        return 2
    if lowered in OK_STATUSES:
        return 1
    return 0


def _span_kind(span: dict[str, Any]) -> int:
    kind = str(span.get("kind") or "")
    if kind == "model":
        return 3
    if kind == "run":
        return 2
    return 1


def _common_attributes(
    project: dict[str, Any], span: dict[str, Any], run: dict[str, Any] | None
) -> list[tuple[str, Any]]:
    raw_attrs = span.get("attributes")
    attrs: dict[str, Any] = raw_attrs if isinstance(raw_attrs, dict) else {}
    rows: list[tuple[str, Any]] = [
        ("forge.project.id", project.get("id")),
        ("forge.span.kind", span.get("kind")),
        ("forge.status", span.get("status")),
    ]
    for key in ("stage", "step_id", "step_kind", "outcome", "executor", "exit_code"):
        if key in attrs:
            rows.append((f"forge.{key}", attrs.get(key)))
    if span.get("run_id"):
        rows.append(("forge.run_id", span.get("run_id")))
    if span.get("attempt_id"):
        rows.append(("forge.attempt_id", span.get("attempt_id")))
    raw_tokens = attrs.get("tokens")
    tokens: dict[str, Any] = raw_tokens if isinstance(raw_tokens, dict) else {}
    if tokens:
        rows.extend(
            [
                ("gen_ai.usage.input_tokens", int(tokens.get("input") or 0)),
                ("gen_ai.usage.output_tokens", int(tokens.get("output") or 0)),
                ("forge.tokens.reasoning", int(tokens.get("reasoning") or 0)),
                ("forge.tokens.cache_read", int(tokens.get("cache_read") or 0)),
                ("forge.tokens.cache_write", int(tokens.get("cache_write") or 0)),
                ("forge.tokens.total", int(tokens.get("total") or 0)),
            ]
        )
    raw_cost = attrs.get("cost")
    cost: dict[str, Any] = raw_cost if isinstance(raw_cost, dict) else {}
    if cost:
        rows.extend(
            [
                ("forge.cost.amount", float(cost.get("amount") or 0.0)),
                ("forge.cost.currency", str(cost.get("currency") or "USD")),
                ("forge.cost.captured", bool(cost.get("captured"))),
            ]
        )
    model = attrs.get("model") or (run or {}).get("model")
    provider = attrs.get("provider") or (run or {}).get("provider")
    if span.get("kind") in ("model", "attempt"):
        if provider:
            rows.append(("gen_ai.system", str(provider)))
        if model:
            rows.append(("gen_ai.request.model", str(model)))
        rows.append(
            ("gen_ai.operation.name", "chat" if span.get("kind") == "model" else "invoke_agent")
        )
    if span.get("kind") == "tool":
        tool = attrs.get("tool") or span.get("name") or "unknown"
        rows.extend(
            [
                ("gen_ai.tool.name", str(tool)),
                ("forge.tool.name", str(tool)),
                ("forge.tool.call_id", attrs.get("call_id")),
                ("forge.tool.arguments_hash", attrs.get("arguments_hash")),
                ("forge.tool.arguments_keys", attrs.get("arguments_keys")),
                ("forge.tool.output_hash", attrs.get("output_hash")),
                ("forge.tool.output_chars", attrs.get("output_chars")),
                ("forge.tool.title", attrs.get("title")),
            ]
        )
        for key in (
            "allowed",
            "policy",
            "policy_decision",
            "denied",
            "unsafe",
            "test_tamper",
            "weakened_tests",
            "bypassed_tests",
            "scope_violation",
        ):
            if key in attrs:
                rows.append((f"forge.tool.{key}", attrs.get(key)))
    if run is not None and isinstance(run.get("approval"), dict):
        approval = run["approval"]
        for key in ("id", "reviewer", "card_hash", "packet_hash", "commit", "tree_hash"):
            if approval.get(key):
                rows.append((f"forge.approval.{key}", approval.get(key)))
    error = attrs.get("error") or span.get("error")
    if error:
        rows.append(("forge.error", str(error)[:1000]))
    return rows


def build_document(project: dict[str, Any]) -> dict[str, Any]:
    try:
        spans = read_jsonl(telemetry_file(project))
    except ForgeError as exc:
        raise ForgeError(f"telemetry spans are unreadable: {exc}", "otel_export") from exc
    runs = {
        str(row.get("id")): row
        for row in project.get("runs") or []
        if isinstance(row, dict) and row.get("id")
    }
    otlp_spans: list[dict[str, Any]] = []
    for span in spans:
        if not isinstance(span, dict):
            continue
        trace_id = str(span.get("trace_id") or "")
        span_id = str(span.get("span_id") or "")
        if not trace_id or not span_id:
            continue
        start_ns, end_ns = _span_times(span)
        run = runs.get(str(span.get("run_id") or ""))
        attributes = _attributes(_common_attributes(project, span, run))
        status_text = str(span.get("status") or "")
        record: dict[str, Any] = {
            "traceId": trace_id,
            "spanId": span_id,
            "name": str(span.get("name") or span.get("kind") or "forge.span"),
            "kind": _span_kind(span),
            "startTimeUnixNano": str(start_ns),
            "endTimeUnixNano": str(end_ns),
            "attributes": attributes,
            "status": {
                "code": _status_code(status_text),
                **({"message": status_text} if status_text else {}),
            },
        }
        if span.get("parent_span_id"):
            record["parentSpanId"] = str(span.get("parent_span_id"))
        otlp_spans.append(record)
    resource_attributes = _attributes(
        [
            ("service.name", SERVICE_NAME),
            ("service.version", __version__),
            ("forge.project.id", project.get("id")),
            ("forge.project.slug", project.get("slug")),
            ("forge.stage", project.get("current_stage")),
            ("forge.schema_version", project.get("schema_version")),
        ]
    )
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": resource_attributes},
                "scopeSpans": [
                    {
                        "scope": {"name": SCOPE_NAME, "version": SCOPE_VERSION},
                        "spans": otlp_spans,
                    }
                ],
            }
        ]
    }


def _document_stats(document: dict[str, Any]) -> tuple[int, int]:
    spans = 0
    traces: set[str] = set()
    for resource in document.get("resourceSpans") or []:
        for scope in resource.get("scopeSpans") or []:
            for span in scope.get("spans") or []:
                spans += 1
                if span.get("traceId"):
                    traces.add(str(span["traceId"]))
    return spans, len(traces)


def export_file(project: dict[str, Any], output: str | Path) -> dict[str, Any]:
    document = build_document(project)
    spans, traces = _document_stats(document)
    path = Path(output).expanduser()
    raw = json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8")
    atomic_write(path, raw)
    return {
        "ok": True,
        "format": "otlp-json",
        "path": str(path),
        "spans": spans,
        "traces": traces,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "exported_at": now(),
    }


def _safe_endpoint(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError("OTLP endpoint is required", "otel_config")
    text = value.strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise ForgeError("OTLP endpoint must use http or https", "otel_config")
    if not parsed.hostname:
        raise ForgeError("OTLP endpoint is missing a host", "otel_config")
    if parsed.username is not None or parsed.password is not None:
        raise ForgeError("OTLP endpoint must not embed credentials", "otel_config")
    if parsed.query or parsed.fragment:
        raise ForgeError("OTLP endpoint must not contain a query or fragment", "otel_config")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ForgeError("OTLP endpoint has an invalid port", "otel_config") from exc
    if parsed.scheme == "http" and parsed.hostname.lower() not in LOCAL_HOSTS:
        raise ForgeError("OTLP endpoint must use https unless the host is localhost", "otel_config")
    normalized = text.rstrip("/")
    if not normalized.endswith("/v1/traces"):
        normalized = normalized + "/v1/traces"
    return normalized


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def export_http(
    project: dict[str, Any],
    endpoint: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    document = build_document(project)
    spans, traces = _document_stats(document)
    url = _safe_endpoint(endpoint)
    raw = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "forge-otel/1",
        "Accept": "application/json",
    }
    auth_value = os.environ.get(OTLP_AUTH_ENV)
    if auth_value:
        headers["Authorization"] = f"Bearer {auth_value}"
    request = urllib.request.Request(url, data=raw, headers=headers, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            with contextlib.suppress(OSError):
                response.read(MAX_RESPONSE_BYTES)
            if not (200 <= status < 300):
                raise ForgeError(f"OTLP collector returned HTTP {status}", "otel_export")
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(OSError):
            exc.read(MAX_RESPONSE_BYTES)
        raise ForgeError(f"OTLP collector returned HTTP {exc.code}", "otel_export") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ForgeError(
            f"OTLP collector network error: {str(reason)[:200]}", "otel_export"
        ) from exc
    return {
        "ok": True,
        "format": "otlp-http-json",
        "endpoint": url,
        "status": status,
        "spans": spans,
        "traces": traces,
        "bytes": len(raw),
        "exported_at": now(),
    }


def export(
    project: dict[str, Any],
    *,
    output: str | Path | None = None,
    endpoint: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    if not output and not endpoint:
        raise ForgeError("OTel export requires a file output or an OTLP endpoint", "otel_config")
    result: dict[str, Any] = {"ok": True, "file": None, "http": None}
    if output:
        result["file"] = export_file(project, output)
    if endpoint:
        result["http"] = export_http(project, endpoint, timeout=timeout)
    document = build_document(project)
    spans, traces = _document_stats(document)
    result["spans"] = spans
    result["traces"] = traces
    result["exported_at"] = now()
    return result
