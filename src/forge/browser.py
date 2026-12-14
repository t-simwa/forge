from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import policy, stacks
from .core import ForgeError, now, write_json
from .delivery import record_evidence
from .lifecycle import ensure_stage_state

DEFAULT_TIMEOUT = 45
DEFAULT_READY_TIMEOUT = 40


def _command(value: list[str] | str) -> list[str]:
    if isinstance(value, str):
        return shlex.split(value, posix=(os.name != "nt"))
    return list(value)


def _windows(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = shutil.which(command[0])
    if executable and Path(executable).suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", executable, *command[1:]]
    return command


def resolve(
    project: dict[str, Any],
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
) -> dict[str, Any]:
    root = Path(project["root"])
    config = project.get("browser") or {}
    detected = stacks.browser_plan(root)
    resolved_url = url or config.get("url") or detected.get("url")
    command = start_command or config.get("start_command") or detected.get("start")
    journey_path = journey or config.get("journey")
    return {
        "url": str(resolved_url).rstrip("/") if resolved_url else "",
        "start": _command(command) if command else [],
        "source": "explicit" if (url or start_command) else ("config" if config else "detected"),
        "journey": str(Path(journey_path).resolve()) if journey_path else "",
        "stack": detected.get("stack"),
    }


def journey_steps(path: str | None) -> list[dict[str, Any]]:
    if not path:
        return [
            {"goto": "/"},
            {"expect_selector": "body"},
            {"screenshot": "main.png"},
        ]
    file = Path(path)
    if not file.exists():
        raise ForgeError(f"browser journey not found: {file}", "browser_journey")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ForgeError(f"browser journey is not valid JSON: {exc}", "browser_journey") from exc
    steps = data.get("steps") if isinstance(data, dict) else data
    if not isinstance(steps, list) or not steps:
        raise ForgeError("browser journey must contain a non-empty steps list", "browser_journey")
    return [step for step in steps if isinstance(step, dict)]


def _ready(url: str, timeout: int) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return True, ""
                last = f"HTTP {response.status}"
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                return True, ""
            last = f"HTTP {exc.code}"
        except (urllib.error.URLError, OSError) as exc:
            last = str(exc)
        time.sleep(0.5)
    return False, last or "server did not become ready"


class _Server:
    def __init__(self, command: list[str], cwd: Path, url: str, log: Path) -> None:
        self.command = command
        self.cwd = cwd
        self.url = url
        self.log = log
        self.process: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> _Server:
        if not self.command:
            return self
        self.log.parent.mkdir(parents=True, exist_ok=True)
        handle = self.log.open("wb")
        env = {**os.environ, "BROWSER": "none", "CI": "1", "PORT": self._port()}
        self.process = subprocess.Popen(
            _windows(self.command),
            cwd=str(self.cwd),
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        return self

    def __exit__(self, *exc: object) -> None:
        if not self.process:
            return
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
        else:
            self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()

    def _port(self) -> str:
        try:
            return str(urllib.parse.urlparse(self.url).port or 3000)
        except ValueError:
            return "3000"


def _ignored_console(row: dict[str, Any]) -> bool:
    location = row.get("location") or {}
    url = str(location.get("url") or "").lower()
    text = str(row.get("text") or "").lower()
    return url.endswith("/favicon.ico") or ("favicon.ico" in text and "404" in text)


def _a11y(page: Any) -> str:
    try:
        return str(page.locator("body").aria_snapshot())
    except Exception:
        pass
    try:
        return json.dumps(page.accessibility.snapshot(), indent=2)
    except Exception:
        try:
            return str(page.evaluate("() => document.body.innerText"))[:20000]
        except Exception:
            return ""


def _run_steps(page: Any, steps: list[dict[str, Any]], base: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for index, step in enumerate(steps, 1):
        try:
            if "goto" in step:
                target = str(step["goto"])
                if not target.startswith(("http://", "https://")):
                    target = base + "/" + target.lstrip("/")
                page.goto(target, wait_until=str(step.get("wait_until", "load")), timeout=30000)
                results.append({"step": index, "action": "goto", "url": page.url})
            elif "fill" in step:
                row = step["fill"]
                page.fill(str(row["selector"]), str(row.get("value", "")), timeout=15000)
                results.append({"step": index, "action": "fill"})
            elif "click" in step:
                page.click(str(step["click"]), timeout=15000)
                results.append({"step": index, "action": "click"})
            elif "press" in step:
                row = step["press"]
                page.press(str(row["selector"]), str(row["key"]))
                results.append({"step": index, "action": "press"})
            elif "expect_text" in step:
                page.get_by_text(str(step["expect_text"])).first.wait_for(timeout=15000)
                results.append({"step": index, "action": "expect_text"})
            elif "expect_selector" in step:
                page.wait_for_selector(str(step["expect_selector"]), timeout=15000)
                results.append({"step": index, "action": "expect_selector"})
            elif "screenshot" in step:
                name = Path(str(step["screenshot"])).name
                page.screenshot(path=str(Path(step["_dir"]) / name), full_page=True)
                results.append({"step": index, "action": "screenshot", "name": name})
            elif "wait_ms" in step:
                page.wait_for_timeout(int(step["wait_ms"]))
                results.append({"step": index, "action": "wait_ms"})
            else:
                raise ForgeError(f"unknown journey step: {step}", "browser_journey")
        except ForgeError:
            raise
        except Exception as exc:
            raise ForgeError(f"journey step {index} failed: {exc}", "browser_journey") from exc
    return results


def _launch(playwright: Any) -> Any:
    channel = os.environ.get("FORGE_BROWSER_CHANNEL", "msedge").strip()
    attempts = [{"channel": channel}] if channel else []
    attempts.extend([{"channel": "msedge"}, {"channel": "chrome"}, {}])
    last: Exception | None = None
    for options in attempts:
        try:
            return playwright.chromium.launch(headless=True, **options)
        except Exception as exc:
            last = exc
    raise ForgeError(f"no usable Chromium browser: {last}", "browser_missing")


def _execute(
    plan: dict[str, Any],
    steps: list[dict[str, Any]],
    out: Path,
    timeout: int,
    audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ForgeError(
            "playwright is not installed; install playwright to run browser verification",
            "browser_missing",
        ) from exc

    for step in steps:
        step["_dir"] = str(out)
    console: list[dict[str, Any]] = []
    page_errors: list[str] = []
    result: dict[str, Any] = {
        "status": "failed",
        "ok": False,
        "url": plan["url"],
        "artifacts": {},
        "console": console,
        "page_errors": page_errors,
        "steps": [],
        "errors": [],
    }
    with sync_playwright() as p:
        browser = _launch(p)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.tracing.start(screenshots=True, snapshots=True, sources=False)
        page = context.new_page()
        page.set_default_timeout(min(timeout * 1000, 30000))
        page.on(
            "console",
            lambda msg: console.append(
                {"type": msg.type, "text": msg.text, "location": msg.location}
            ),
        )
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        try:
            result["steps"] = _run_steps(page, steps, plan["url"])
            snapshot = _a11y(page)
            (out / "accessibility.json").write_text(
                json.dumps({"url": page.url, "snapshot": snapshot}, indent=2),
                encoding="utf-8",
            )
            result["artifacts"]["accessibility"] = str(out / "accessibility.json")
            if audit is not None:
                try:
                    from . import accessibility

                    audit_result = accessibility.audit_page(page, audit)
                except Exception as exc:
                    audit_result = {
                        "status": "error",
                        "ok": False,
                        "engine": str(audit.get("engine") or "auto"),
                        "violations": [],
                        "counts": {},
                        "blocking": 0,
                        "errors": [f"accessibility audit failed: {exc}"],
                        "checked_at": now(),
                    }
                result["accessibility"] = audit_result
                (out / "a11y.json").write_text(json.dumps(audit_result, indent=2), encoding="utf-8")
                result["artifacts"]["a11y_report"] = str(out / "a11y.json")
            pngs = sorted(out.glob("*.png"))
            if pngs:
                result["artifacts"]["screenshot"] = str(pngs[0])
            result["title"] = page.title()
            result["final_url"] = page.url
            console_errors = [
                row for row in console if row["type"] == "error" and not _ignored_console(row)
            ]
            result["console_errors"] = len(console_errors)
            result["errors"] = page_errors + [row["text"] for row in console_errors]
            result["status"] = "failed" if result["errors"] else "passed"
            result["ok"] = not result["errors"]
        except ForgeError as exc:
            result["errors"] = [str(exc)]
        finally:
            try:
                trace = out / "trace.zip"
                context.tracing.stop(path=str(trace))
                result["artifacts"]["trace"] = str(trace)
            except Exception:
                pass
            try:
                (out / "console.json").write_text(json.dumps(console, indent=2), encoding="utf-8")
                result["artifacts"]["console"] = str(out / "console.json")
            except OSError:
                pass
            context.close()
            browser.close()
    return result


def generate(
    project: dict[str, Any],
    stage: str,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    start: bool = True,
    audit: bool = True,
    audit_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root = Path(project["root"])
    plan = resolve(project, url, start_command, journey)
    if not plan["url"] and not plan["start"]:
        return {
            "status": "skipped",
            "ok": True,
            "reason": "no browser app detected; pass --url or configure project.browser",
            "artifacts": {},
            "errors": [],
            "checked_at": now(),
        }
    if not plan["url"]:
        raise ForgeError("browser verification needs a URL", "browser_url")
    if plan["start"]:
        policy.enforce(
            project,
            policy.check_command(project, plan["start"], policy.IMPLEMENT),
            code="command_denied",
        )
    host = urllib.parse.urlparse(plan["url"]).hostname or ""
    policy.enforce(project, policy.check_host(project, host, policy.IMPLEMENT), code="host_denied")
    steps = journey_steps(plan["journey"] or None)
    if audit:
        source = audit_config
        if source is None:
            from . import accessibility

            source = accessibility.options(project)
        audit_config = dict(source)
        audit_config["root"] = project["root"]
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = root / ".forge" / "browser" / stage / stamp
    out.mkdir(parents=True, exist_ok=True)
    (out / "journey.json").write_text(json.dumps(steps, indent=2), encoding="utf-8")
    server_log = out / "server.log"
    started = time.monotonic()
    try:
        with _Server(plan["start"], root, plan["url"], server_log) if start else _null():
            if plan["start"]:
                ready, reason = _ready(plan["url"], DEFAULT_READY_TIMEOUT)
                if not ready:
                    return {
                        "status": "failed",
                        "ok": False,
                        "url": plan["url"],
                        "start": plan["start"],
                        "source": plan["source"],
                        "reason": f"app did not become ready: {reason}",
                        "artifacts": {"server_log": str(server_log)},
                        "errors": [f"app did not become ready: {reason}"],
                        "checked_at": now(),
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    }
            result = _execute(plan, steps, out, timeout, audit_config)
    except ForgeError:
        raise
    except OSError as exc:
        return {
            "status": "failed",
            "ok": False,
            "url": plan["url"],
            "errors": [str(exc)],
            "artifacts": {"server_log": str(server_log)},
            "checked_at": now(),
        }
    result.update(
        {
            "start": plan["start"],
            "source": plan["source"],
            "stack": plan["stack"],
            "journey": str(out / "journey.json"),
            "server_log": str(server_log) if plan["start"] else "",
            "checked_at": now(),
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
    )
    latest = root / ".forge" / "browser" / stage / "latest.json"
    write_json(latest, result)
    return result


class _null:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> None:
        return None


def record(project: dict[str, Any], stage: str, report: dict[str, Any]) -> dict[str, Any]:
    state = ensure_stage_state(project, stage)
    state["browser"] = report
    artifacts = [
        {"name": name, "path": path} for name, path in (report.get("artifacts") or {}).items()
    ]
    return record_evidence(
        project,
        stage,
        {
            "command": "forge browser",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 1,
            "stdout": json.dumps(
                {
                    "status": report.get("status"),
                    "url": report.get("url"),
                    "journey": report.get("journey"),
                    "console_errors": report.get("console_errors", 0),
                    "page_errors": report.get("page_errors", []),
                },
                indent=2,
            ),
            "stderr": "" if report.get("ok") else "; ".join(report.get("errors") or [])[:4000],
            "kind": "browser",
            "artifact_hashes": artifacts,
            "duration_ms": int(report.get("duration_ms", 0)),
        },
    )


def latest(project: dict[str, Any], stage: str) -> dict[str, Any]:
    path = Path(project["root"]) / ".forge" / "browser" / stage / "latest.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
