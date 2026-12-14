from __future__ import annotations

import contextlib
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from . import policy, stacks
from .browser import _command, _null, _ready, _Server
from .core import ForgeError, now, read_json, write_json
from .delivery import record_evidence
from .lifecycle import ensure_stage_state

RULES_FILE = "performance.json"
REPORT_DIR = Path(".forge") / "performance"
DEFAULT_TIMEOUT = 10
DEFAULT_STARTUP_TIMEOUT = 45
DEFAULT_REQUESTS = 40
DEFAULT_CONCURRENCY = 5
DEFAULT_P95_MS = 750.0
DEFAULT_ERROR_RATE = 0.01
CHECK_STAGES = {"build", "verification", "production", "release", "operate"}
MAX_BODY = 262144


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _rules_path(project: dict[str, Any], value: str | Path | None = None) -> Path | None:
    root = Path(project["root"])
    if value:
        path = Path(value)
        return path if path.is_absolute() else root / path
    for candidate in (root / RULES_FILE, root / ".forge" / RULES_FILE):
        if candidate.exists():
            return candidate
    return None


def _integer(
    data: dict[str, Any],
    key: str,
    default: int,
    low: int,
    high: int,
    errors: list[str],
) -> int:
    try:
        value = int(data.get(key, default))
    except (TypeError, ValueError):
        errors.append(f"{key} must be an integer")
        return default
    if not low <= value <= high:
        errors.append(f"{key} must be between {low} and {high}")
    return value


def _number(
    data: dict[str, Any],
    key: str,
    default: float,
    low: float,
    high: float,
    errors: list[str],
) -> float:
    try:
        value = float(data.get(key, default))
    except (TypeError, ValueError):
        errors.append(f"{key} must be a number")
        return default
    if not low <= value <= high:
        errors.append(f"{key} must be between {low:g} and {high:g}")
    return value


def _paths(raw: Any, errors: list[str]) -> list[str]:
    values = [raw] if isinstance(raw, str) else list(raw or [])
    if not isinstance(values, list) or any(not isinstance(row, str) for row in values):
        errors.append("paths must be a string or list of strings")
        return ["/"]
    out: list[str] = []
    for value in values:
        path = value.strip()
        if not path:
            continue
        if not path.startswith("/"):
            errors.append(f"path must start with /: {value}")
            continue
        out.append(path)
    return out or ["/"]


def _load(project: dict[str, Any], value: str | Path | None = None) -> dict[str, Any]:
    path = _rules_path(project, value)
    config: dict[str, Any] = {
        "configured": path is not None,
        "path": str(path) if path else None,
        "enabled": True,
        "url": "",
        "start": [],
        "paths": ["/"],
        "requests": DEFAULT_REQUESTS,
        "concurrency": DEFAULT_CONCURRENCY,
        "timeout": DEFAULT_TIMEOUT,
        "startup_timeout": DEFAULT_STARTUP_TIMEOUT,
        "method": "GET",
        "p95_ms": DEFAULT_P95_MS,
        "error_rate": DEFAULT_ERROR_RATE,
        "errors": [],
    }
    if path is None:
        return config
    if not path.exists():
        config["errors"].append(f"performance rules file does not exist: {path}")
        return config
    try:
        data = read_json(path)
    except ForgeError as exc:
        config["errors"].append(str(exc))
        return config
    if not isinstance(data, dict):
        config["errors"].append("performance rules must be a JSON object")
        return config
    config["enabled"] = bool(data.get("enabled", True))
    config["requests"] = _integer(data, "requests", DEFAULT_REQUESTS, 1, 1000, config["errors"])
    config["concurrency"] = _integer(
        data, "concurrency", DEFAULT_CONCURRENCY, 1, 50, config["errors"]
    )
    if int(config["concurrency"]) > int(config["requests"]):
        config["errors"].append("concurrency cannot exceed requests")
    config["timeout"] = _integer(data, "timeout", DEFAULT_TIMEOUT, 1, 300, config["errors"])
    config["startup_timeout"] = _integer(
        data, "startup_timeout", DEFAULT_STARTUP_TIMEOUT, 1, 600, config["errors"]
    )
    config["p95_ms"] = _number(data, "p95_ms", DEFAULT_P95_MS, 0.1, 600000, config["errors"])
    config["error_rate"] = _number(data, "error_rate", DEFAULT_ERROR_RATE, 0, 1, config["errors"])
    config["paths"] = _paths(data.get("paths", ["/"]), config["errors"])
    method = str(data.get("method") or "GET").upper()
    if method not in ("GET", "HEAD"):
        config["errors"].append("method must be GET or HEAD")
    else:
        config["method"] = method
    config["url"] = str(data.get("url") or "").rstrip("/")
    start = data.get("start_command") or []
    if isinstance(start, str):
        start = _command(start)
    if start and not isinstance(start, list):
        config["errors"].append("start_command must be a string or list")
        start = []
    config["start"] = [str(value) for value in start]
    return config


def options(project: dict[str, Any], rules_file: str | Path | None = None) -> dict[str, Any]:
    return _load(project, rules_file)


def _apply_overrides(
    project: dict[str, Any],
    config: dict[str, Any],
    *,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    paths: list[str] | None = None,
    requests: int | None = None,
    concurrency: int | None = None,
    timeout: int | None = None,
    startup_timeout: int | None = None,
    p95_ms: float | None = None,
    error_rate: float | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    if url is not None:
        config["url"] = url.rstrip("/")
        config["configured"] = True
    if start_command is not None:
        config["start"] = _command(start_command)
        config["configured"] = True
    if paths is not None:
        config["paths"] = _paths(paths, config["errors"])
        config["configured"] = True
    if requests is not None:
        if not 1 <= requests <= 1000:
            config["errors"].append("requests must be between 1 and 1000")
        config["requests"] = requests
    if concurrency is not None:
        if not 1 <= concurrency <= 50:
            config["errors"].append("concurrency must be between 1 and 50")
        config["concurrency"] = concurrency
    if timeout is not None:
        if not 1 <= timeout <= 300:
            config["errors"].append("timeout must be between 1 and 300")
        config["timeout"] = timeout
    if startup_timeout is not None:
        if not 1 <= startup_timeout <= 600:
            config["errors"].append("startup_timeout must be between 1 and 600")
        config["startup_timeout"] = startup_timeout
    if p95_ms is not None:
        if not 0.1 <= p95_ms <= 600000:
            config["errors"].append("p95_ms must be between 0.1 and 600000")
        config["p95_ms"] = p95_ms
        config["configured"] = True
    if error_rate is not None:
        if not 0 <= error_rate <= 1:
            config["errors"].append("error_rate must be between 0 and 1")
        config["error_rate"] = error_rate
        config["configured"] = True
    if enabled is not None:
        config["enabled"] = enabled
    if int(config["concurrency"]) > int(config["requests"]):
        message = "concurrency cannot exceed requests"
        if message not in config["errors"]:
            config["errors"].append(message)
    if not config["url"] and not config["start"]:
        plan = stacks.performance_plan(Path(project["root"]))
        config["url"] = str(plan.get("url") or "").rstrip("/")
        config["start"] = [str(value) for value in plan.get("start") or []]
    if not config["url"]:
        browser = project.get("browser") or {}
        config["url"] = str(browser.get("url") or "").rstrip("/")
    if not config["start"]:
        browser = project.get("browser") or {}
        start = browser.get("start_command") or []
        if start:
            config["start"] = (
                _command(start) if isinstance(start, str) else [str(row) for row in start]
            )
    return config


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = math.ceil((percentile / 100.0) * len(ordered))
    return ordered[min(max(rank, 1), len(ordered)) - 1]


def _latency(values: list[float]) -> dict[str, float]:
    if not values:
        return {"min": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "avg": 0.0}
    return {
        "min": round(min(values), 2),
        "p50": round(_percentile(values, 50), 2),
        "p95": round(_percentile(values, 95), 2),
        "p99": round(_percentile(values, 99), 2),
        "max": round(max(values), 2),
        "avg": round(sum(values) / len(values), 2),
    }


def _request(
    opener: urllib.request.OpenerDirector, url: str, method: str, timeout: int
) -> dict[str, Any]:
    started = time.perf_counter()
    status = 0
    error = ""
    try:
        request = urllib.request.Request(
            url, method=method, headers={"User-Agent": "Forge-Performance/1"}
        )
        with opener.open(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 0) or response.getcode())
            response.read(MAX_BODY)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        error = f"HTTP {status}"
        with contextlib.suppress(OSError):
            exc.read(MAX_BODY)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        error = str(getattr(exc, "reason", exc)) or exc.__class__.__name__
    elapsed = (time.perf_counter() - started) * 1000
    return {"status": status, "latency_ms": elapsed, "error": error, "url": url}


def _run_load(
    base: str,
    paths: list[str],
    requests: int,
    concurrency: int,
    timeout: int,
    method: str,
) -> dict[str, Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    urls = [base.rstrip("/") + (path if path.startswith("/") else f"/{path}") for path in paths]
    latencies: list[float] = []
    counts = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "network": 0}
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [
            pool.submit(_request, opener, urls[index % len(urls)], method, timeout)
            for index in range(requests)
        ]
        for future in as_completed(futures):
            row = future.result()
            latencies.append(float(row["latency_ms"]))
            status = int(row["status"])
            if 200 <= status < 300:
                counts["2xx"] += 1
            elif 300 <= status < 400:
                counts["3xx"] += 1
            elif 400 <= status < 500:
                counts["4xx"] += 1
            elif status >= 500:
                counts["5xx"] += 1
            else:
                counts["network"] += 1
            if row["error"] and len(failures) < 10:
                failures.append(f"{row['error']} ({row['url']})")
    failed = requests - counts["2xx"]
    metrics = _latency(latencies)
    metrics["error_rate"] = round(failed / requests if requests else 1.0, 6)
    return {
        "latency": metrics,
        "counts": counts,
        "failures": failures,
        "requests": requests,
        "concurrency": concurrency,
    }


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
        "paths": config.get("paths", ["/"]),
        "requests": config.get("requests", DEFAULT_REQUESTS),
        "concurrency": config.get("concurrency", DEFAULT_CONCURRENCY),
        "timeout": config.get("timeout", DEFAULT_TIMEOUT),
        "startup_timeout": config.get("startup_timeout", DEFAULT_STARTUP_TIMEOUT),
        "method": config.get("method", "GET"),
        "thresholds": {
            "p95_ms": config.get("p95_ms", DEFAULT_P95_MS),
            "error_rate": config.get("error_rate", DEFAULT_ERROR_RATE),
        },
        "metrics": {
            "min": 0.0,
            "p50": 0.0,
            "p95": 0.0,
            "p99": 0.0,
            "max": 0.0,
            "avg": 0.0,
            "error_rate": 0.0,
        },
        "counts": {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "network": 0},
        "failures": [],
        "errors": list(config.get("errors") or []),
        "warnings": [],
        "duration_ms": 0,
    }


def _finish(
    report: dict[str, Any], root: Path, stage: str | None, write: bool, started: float
) -> dict[str, Any]:
    report["duration_ms"] = round((time.monotonic() - started) * 1000)
    if write:
        write_json(root / REPORT_DIR / "report.json", report)
        if stage:
            write_json(root / REPORT_DIR / stage / "latest.json", report)
    return report


def check(
    project: dict[str, Any],
    stage: str | None = None,
    rules_file: str | Path | None = None,
    *,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    paths: list[str] | None = None,
    requests: int | None = None,
    concurrency: int | None = None,
    timeout: int | None = None,
    startup_timeout: int | None = None,
    p95_ms: float | None = None,
    error_rate: float | None = None,
    start: bool = True,
    enabled: bool | None = None,
    write: bool = True,
) -> dict[str, Any]:
    started = time.monotonic()
    config = _apply_overrides(
        project,
        _load(project, rules_file),
        url=url,
        start_command=start_command,
        paths=paths,
        requests=requests,
        concurrency=concurrency,
        timeout=timeout,
        startup_timeout=startup_timeout,
        p95_ms=p95_ms,
        error_rate=error_rate,
        enabled=enabled,
    )
    config["root"] = project["root"]
    root = Path(project["root"])
    report = _report(project, config, "skipped")
    if not config["enabled"]:
        report["reason"] = "performance checks are disabled"
        return _finish(report, root, stage, write, started)
    if not config["configured"]:
        report["reason"] = "no performance budget declared"
        return _finish(report, root, stage, write, started)
    if config["errors"]:
        report["status"] = "error"
        report["ok"] = False
        return _finish(report, root, stage, write, started)
    if not config["url"] and not config["start"]:
        report["status"] = "error"
        report["ok"] = False
        report["errors"].append(
            "no service URL or start command; pass --url or configure performance.json"
        )
        return _finish(report, root, stage, write, started)
    if not config["url"]:
        report["status"] = "error"
        report["ok"] = False
        report["errors"].append("performance checks need a URL")
        return _finish(report, root, stage, write, started)
    parsed = urllib.parse.urlparse(str(config["url"]))
    if parsed.scheme not in ("http", "https"):
        report["status"] = "error"
        report["ok"] = False
        report["errors"].append("url must use http or https")
        return _finish(report, root, stage, write, started)
    policy.enforce(project, policy.check_host(project, str(config["url"])))
    if config["start"]:
        policy.enforce(project, policy.check_command(project, config["start"]))
    context = (
        _Server(
            list(config["start"]),
            root,
            str(config["url"]),
            root / ".forge" / "performance" / "server.log",
        )
        if start and config["start"]
        else _null()
    )
    with context:
        if start and config["start"]:
            ready, detail = _ready(str(config["url"]), int(config["startup_timeout"]))
            if not ready:
                report["status"] = "error"
                report["ok"] = False
                report["errors"].append(f"service did not become ready: {detail}")
                return _finish(report, root, stage, write, started)
        result = _run_load(
            str(config["url"]),
            list(config["paths"]),
            int(config["requests"]),
            int(config["concurrency"]),
            int(config["timeout"]),
            str(config["method"]),
        )
    report["metrics"] = result["latency"]
    report["counts"] = result["counts"]
    report["failures"] = result["failures"]
    report["requests"] = result["requests"]
    report["concurrency"] = result["concurrency"]
    budget_p95 = float(config["p95_ms"])
    budget_error = float(config["error_rate"])
    if float(report["metrics"]["p95"]) > budget_p95:
        report["errors"].append(
            f"p95 latency {report['metrics']['p95']:.2f} ms exceeds {budget_p95:g} ms budget"
        )
    if float(report["metrics"]["error_rate"]) > budget_error:
        report["errors"].append(
            f"error rate {float(report['metrics']['error_rate']) * 100:.2f}% "
            f"exceeds {budget_error * 100:.2f}% threshold"
        )
    report["status"] = "failed" if report["errors"] else "passed"
    report["ok"] = report["status"] == "passed"
    return _finish(report, root, stage, write, started)


def generate(
    project: dict[str, Any],
    stage: str,
    rules_file: str | Path | None = None,
    *,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    paths: list[str] | None = None,
    requests: int | None = None,
    concurrency: int | None = None,
    timeout: int | None = None,
    startup_timeout: int | None = None,
    p95_ms: float | None = None,
    error_rate: float | None = None,
    start: bool = True,
) -> dict[str, Any]:
    return check(
        project,
        stage,
        rules_file,
        url=url,
        start_command=start_command,
        paths=paths,
        requests=requests,
        concurrency=concurrency,
        timeout=timeout,
        startup_timeout=startup_timeout,
        p95_ms=p95_ms,
        error_rate=error_rate,
        start=start,
    )


def require(
    project: dict[str, Any], stage: str | None = None, rules_file: str | Path | None = None
) -> dict[str, Any]:
    if stage and stage not in CHECK_STAGES:
        return {"ok": True, "status": "not-applicable"}
    report = check(project, stage, rules_file, write=True)
    if report["status"] in ("failed", "error"):
        details = "; ".join(str(row) for row in report.get("errors", [])[:5])
        raise ForgeError(f"performance gate failed: {details or 'budget exceeded'}", "performance")
    return report


def latest(project: dict[str, Any], stage: str | None = None) -> dict[str, Any] | None:
    path = Path(project["root"]) / REPORT_DIR / (f"{stage}/latest.json" if stage else "report.json")
    try:
        value = read_json(path, None)
    except ForgeError:
        return None
    return value if isinstance(value, dict) else None


def record(project: dict[str, Any], stage: str, report: dict[str, Any]) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage)
    state["evidence"] = [
        row for row in state.get("evidence", []) if row.get("kind") != "performance"
    ]
    metrics = report.get("metrics") or {}
    state["last_performance"] = {
        "ok": report.get("ok"),
        "status": report.get("status"),
        "url": report.get("url"),
        "p95_ms": metrics.get("p95"),
        "error_rate": metrics.get("error_rate"),
        "thresholds": report.get("thresholds"),
        "requests": report.get("requests"),
        "concurrency": report.get("concurrency"),
        "at": now(),
    }
    if report.get("status") == "skipped":
        return []
    entry = record_evidence(
        project,
        stage,
        {
            "command": "forge performance",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 1,
            "stdout": json.dumps(report, indent=2)[:8000],
            "stderr": "; ".join(str(row) for row in report.get("errors") or [])[:4000],
            "kind": "performance",
            "duration_ms": int(report.get("duration_ms", 0)),
        },
    )
    return [entry]
