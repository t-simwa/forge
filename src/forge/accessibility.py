from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from . import policy, stacks
from .browser import _command
from .core import ForgeError, now, read_json, write_json
from .delivery import record_evidence
from .lifecycle import ensure_stage_state

RULES_FILE = "accessibility.json"
REPORT_DIR = Path(".forge") / "accessibility"
DEFAULT_TIMEOUT = 45
DEFAULT_MAX_NODES = 50
DEFAULT_FAIL_ON = ("critical",)
IMPACTS = ("critical", "serious", "moderate", "minor")
CHECK_STAGES = {"build", "verification", "production", "release", "operate"}
AXE_TAGS = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa")

NATIVE_SCRIPT = r"""
(options) => {
  const maxNodes = Math.max(1, Number(options.maxNodes) || 50);
  const excludes = (options.exclude || []).filter((value) => typeof value === "string" && value.trim());
  const disabled = new Set(options.disabled || []);
  const violations = [];
  const escape = (value) => (window.CSS && CSS.escape ? CSS.escape(String(value)) : String(value).replace(/[^a-zA-Z0-9_-]/g, "\\$&"));
  const norm = (value) => String(value || "").replace(/\s+/g, " ").trim();
  const selector = (el) => {
    if (!el || el.nodeType !== 1) return "";
    if (el.id) return "#" + escape(el.id);
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 4) {
      let part = node.tagName.toLowerCase();
      if (node.id) {
        parts.unshift("#" + escape(node.id));
        break;
      }
      const classes = Array.from(node.classList || []).slice(0, 2).map((name) => "." + escape(name)).join("");
      part += classes;
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(" > ");
  };
  const skip = (el) => {
    if (!el || !el.isConnected || el.nodeType !== 1) return true;
    if (el.closest("script, style, noscript, template")) return true;
    if (el.closest('[aria-hidden="true"]')) return true;
    for (const rule of excludes) {
      try {
        if (el.matches(rule) || el.closest(rule)) return true;
      } catch (error) {
        void error;
      }
    }
    const style = getComputedStyle(el);
    return style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0;
  };
  const add = (id, impact, help, helpUrl, tags, rows) => {
    if (disabled.has(id)) return;
    const seen = new Set();
    const nodes = [];
    for (const row of rows || []) {
      if (!row || !row.el || skip(row.el)) continue;
      const target = selector(row.el);
      if (!target || seen.has(target)) continue;
      seen.add(target);
      nodes.push({
        target: [target],
        html: String(row.el.outerHTML || "").slice(0, 300),
        failureSummary: row.message || help,
      });
      if (nodes.length >= maxNodes) break;
    }
    if (nodes.length) violations.push({ id, impact, help, helpUrl, tags, nodes });
  };
  const nameOf = (el) => {
    const aria = norm(el.getAttribute("aria-label"));
    if (aria) return aria;
    const labelled = norm(el.getAttribute("aria-labelledby"));
    if (labelled) {
      const value = norm(labelled.split(/\s+/).map((id) => {
        const node = document.getElementById(id);
        return node ? node.innerText || node.textContent : "";
      }).join(" "));
      if (value) return value;
    }
    if (el.labels && el.labels.length) {
      const value = norm(Array.from(el.labels).map((label) => label.innerText || label.textContent).join(" "));
      if (value) return value;
    }
    const tag = el.tagName.toLowerCase();
    if (tag === "input") {
      const type = String(el.getAttribute("type") || "text").toLowerCase();
      if (["submit", "button", "reset"].includes(type)) {
        const value = norm(el.value);
        if (value) return value;
      }
      if (type === "image") {
        const value = norm(el.getAttribute("alt"));
        if (value) return value;
      }
    }
    if (tag === "button" || (tag === "a" && el.hasAttribute("href")) || el.getAttribute("role") === "button" || el.getAttribute("role") === "link") {
      const text = norm(el.innerText || el.textContent);
      if (text) return text;
      const title = el.querySelector("svg title");
      if (title && norm(title.textContent)) return norm(title.textContent);
      const image = el.querySelector("img[alt]");
      if (image && norm(image.getAttribute("alt"))) return norm(image.getAttribute("alt"));
    }
    return norm(el.getAttribute("title"));
  };
  const visible = (el) => !skip(el);
  const hasText = (el) => Array.from(el.childNodes || []).some((node) => node.nodeType === 3 && norm(node.nodeValue));
  const parse = (value) => {
    const match = String(value || "").match(/rgba?\(([^)]+)\)/);
    if (!match) return null;
    const parts = match[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    if (parts.length < 3 || parts.some((part) => Number.isNaN(part))) return null;
    return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
  };
  const blend = (top, bottom) => ({
    r: top.r * top.a + bottom.r * (1 - top.a),
    g: top.g * top.a + bottom.g * (1 - top.a),
    b: top.b * top.a + bottom.b * (1 - top.a),
    a: 1,
  });
  const background = (el) => {
    const layers = [];
    for (let node = el; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.backgroundImage && style.backgroundImage !== "none") return null;
      const color = parse(style.backgroundColor);
      if (color && color.a > 0) layers.push(color);
    }
    let out = { r: 255, g: 255, b: 255, a: 1 };
    for (let index = layers.length - 1; index >= 0; index -= 1) out = blend(layers[index], out);
    return out;
  };
  const channel = (value) => {
    const v = value / 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  };
  const luminance = (color) => 0.2126 * channel(color.r) + 0.7152 * channel(color.g) + 0.0722 * channel(color.b);
  const contrast = (a, b) => {
    const first = luminance(a);
    const second = luminance(b);
    return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
  };
  const html = document.documentElement;
  if (!norm(html.getAttribute("lang"))) {
    add("html-has-lang", "serious", "The html element must have a lang attribute", "https://www.w3.org/WAI/WCAG22/Understanding/language-of-page.html", ["wcag2a", "wcag22aa"], [{ el: html, message: "html element is missing a lang attribute" }]);
  }
  if (!norm(document.title)) {
    add("document-title", "serious", "Documents must have a title", "https://www.w3.org/WAI/WCAG22/Understanding/page-titled.html", ["wcag2a", "wcag22aa"], [{ el: html, message: "document has no title" }]);
  }
  const images = Array.from(document.querySelectorAll("img")).filter(visible);
  add("image-alt", "critical", "Images must have alternative text", "https://www.w3.org/WAI/WCAG22/Understanding/non-text-content.html", ["wcag2a", "wcag22aa"], images.filter((el) => !el.hasAttribute("alt") && !norm(el.getAttribute("aria-label")) && !norm(el.getAttribute("aria-labelledby")) && !["none", "presentation"].includes(String(el.getAttribute("role") || "").toLowerCase())).map((el) => ({ el, message: "image is missing alt text" })));
  const buttons = Array.from(document.querySelectorAll("button, [role='button'], input[type='submit'], input[type='button'], input[type='reset'], input[type='image']")).filter(visible);
  add("button-name", "critical", "Buttons must have discernible text", "https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html", ["wcag2a", "wcag22aa"], buttons.filter((el) => !nameOf(el)).map((el) => ({ el, message: "button has no accessible name" })));
  const links = Array.from(document.querySelectorAll("a[href], [role='link']")).filter(visible);
  add("link-name", "critical", "Links must have discernible text", "https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html", ["wcag2a", "wcag22aa"], links.filter((el) => !nameOf(el)).map((el) => ({ el, message: "link has no accessible name" })));
  const fields = Array.from(document.querySelectorAll("input:not([type='hidden']):not([type='submit']):not([type='button']):not([type='reset']):not([type='image']), select, textarea, [role='checkbox'], [role='radio'], [role='switch']")).filter(visible);
  add("label", "critical", "Form fields must have labels", "https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html", ["wcag2a", "wcag22aa"], fields.filter((el) => !nameOf(el)).map((el) => ({ el, message: "form field has no label" })));
  const mains = Array.from(document.querySelectorAll("main, [role='main']")).filter(visible);
  add("landmark-one-main", "moderate", "Documents should have one main landmark", "https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships.html", ["best-practice"], mains.length === 1 ? [] : [{ el: document.body || html, message: mains.length ? "document has multiple main landmarks" : "document has no main landmark" }]);
  const headings = Array.from(document.querySelectorAll("h1, h2, h3, h4, h5, h6")).filter(visible);
  const headingRows = [];
  let previous = 0;
  for (const heading of headings) {
    const level = Number(heading.tagName.slice(1));
    if (previous && level > previous + 1) headingRows.push({ el: heading, message: `heading level ${level} follows level ${previous}` });
    previous = level;
  }
  add("heading-order", "moderate", "Heading levels should increase by one", "https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships.html", ["best-practice"], headingRows);
  const idRows = [];
  const ids = new Map();
  for (const el of document.querySelectorAll("[id]")) {
    if (skip(el)) continue;
    const id = el.getAttribute("id");
    if (!id) continue;
    const rows = ids.get(id) || [];
    rows.push(el);
    ids.set(id, rows);
  }
  for (const [id, rows] of ids) {
    if (rows.length > 1) idRows.push({ el: rows[0], message: `id "${id}" is used ${rows.length} times` });
  }
  add("duplicate-id", "moderate", "id attributes must be unique", "https://www.w3.org/WAI/WCAG22/Understanding/parsing.html", ["wcag2a", "wcag22aa"], idRows);
  const tabRows = [];
  for (const el of document.querySelectorAll("[tabindex]")) {
    if (skip(el)) continue;
    const value = Number(el.getAttribute("tabindex"));
    if (value > 0) tabRows.push({ el, message: `positive tabindex ${value} disrupts focus order` });
  }
  add("tabindex", "serious", "Avoid positive tabindex values", "https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html", ["best-practice"], tabRows);
  const hiddenRows = [];
  const focusable = "a[href], button, input, select, textarea, [tabindex]:not([tabindex='-1'])";
  for (const root of document.querySelectorAll('[aria-hidden="true"]')) {
    if (skip(root)) continue;
    const target = root.matches(focusable) ? root : root.querySelector(focusable);
    if (target) hiddenRows.push({ el: target, message: "focusable content is hidden from assistive technology" });
  }
  add("aria-hidden-focus", "serious", "aria-hidden content must not be focusable", "https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html", ["wcag2a", "wcag22aa"], hiddenRows);
  const contrastRows = [];
  const textElements = Array.from(document.querySelectorAll("body *")).filter((el) => el.namespaceURI === "http://www.w3.org/1999/xhtml" && hasText(el) && visible(el));
  for (const el of textElements.slice(0, 3000)) {
    const style = getComputedStyle(el);
    const foreground = parse(style.color);
    const bg = background(el);
    if (!foreground || !bg) continue;
    const color = blend(foreground, bg);
    const ratio = contrast(color, bg);
    const size = Number.parseFloat(style.fontSize) || 16;
    const weight = style.fontWeight === "bold" ? 700 : Number.parseInt(style.fontWeight, 10) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    const required = large ? 3 : 4.5;
    if (ratio + 0.01 < required) {
      contrastRows.push({ el, message: `contrast ratio ${ratio.toFixed(2)}:1 is below ${required}:1` });
    }
  }
  add("color-contrast", "serious", "Text must meet WCAG AA contrast", "https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html", ["wcag2aa", "wcag22aa"], contrastRows);
  return { violations, elements: textElements.length };
}
"""


def _rules_path(project: dict[str, Any], value: str | Path | None = None) -> Path | None:
    root = Path(project["root"])
    if value:
        path = Path(value)
        return path if path.is_absolute() else root / path
    for candidate in (root / RULES_FILE, root / ".forge" / RULES_FILE):
        if candidate.exists():
            return candidate
    return None


def _fail_on(raw: Any) -> tuple[list[str], list[str]]:
    values = [raw] if isinstance(raw, str) else list(raw or [])
    errors: list[str] = []
    out: list[str] = []
    for value in values:
        impact = str(value).strip().lower()
        if impact not in IMPACTS:
            errors.append(f"unknown accessibility impact: {value}")
        elif impact not in out:
            out.append(impact)
    return out or list(DEFAULT_FAIL_ON), errors


def _load(project: dict[str, Any], value: str | Path | None = None) -> dict[str, Any]:
    path = _rules_path(project, value)
    config: dict[str, Any] = {
        "configured": path is not None,
        "path": str(path) if path else None,
        "enabled": True,
        "engine": "auto",
        "fail_on": list(DEFAULT_FAIL_ON),
        "max_nodes": DEFAULT_MAX_NODES,
        "exclude": [],
        "disabled": [],
        "url": "",
        "start": [],
        "journey": "",
        "timeout": DEFAULT_TIMEOUT,
        "errors": [],
    }
    if path is None:
        return config
    if not path.exists():
        config["errors"].append(f"accessibility rules file does not exist: {path}")
        return config
    try:
        data = read_json(path)
    except ForgeError as exc:
        config["errors"].append(str(exc))
        return config
    if not isinstance(data, dict):
        config["errors"].append("accessibility rules must be a JSON object")
        return config
    config["enabled"] = bool(data.get("enabled", True))
    engine = str(data.get("engine") or "auto").lower()
    if engine not in ("auto", "native", "axe"):
        config["errors"].append("engine must be auto, native or axe")
    else:
        config["engine"] = engine
    fail_on, errors = _fail_on(data.get("fail_on", list(DEFAULT_FAIL_ON)))
    config["fail_on"] = fail_on
    config["errors"].extend(errors)
    try:
        config["max_nodes"] = int(data.get("max_nodes", DEFAULT_MAX_NODES))
    except (TypeError, ValueError):
        config["errors"].append("max_nodes must be an integer")
        config["max_nodes"] = DEFAULT_MAX_NODES
    if not 1 <= int(config["max_nodes"]) <= 200:
        config["errors"].append("max_nodes must be between 1 and 200")
    excludes = data.get("exclude") or []
    if isinstance(excludes, str):
        excludes = [excludes]
    if not isinstance(excludes, list) or any(not isinstance(row, str) for row in excludes):
        config["errors"].append("exclude must be a string or list of strings")
        excludes = []
    config["exclude"] = [str(row) for row in excludes if str(row).strip()]
    disabled = data.get("disabled") or []
    if isinstance(disabled, str):
        disabled = [disabled]
    if not isinstance(disabled, list) or any(not isinstance(row, str) for row in disabled):
        config["errors"].append("disabled must be a string or list of strings")
        disabled = []
    config["disabled"] = [str(row) for row in disabled if str(row).strip()]
    config["url"] = str(data.get("url") or "").rstrip("/")
    start = data.get("start_command") or []
    if isinstance(start, str):
        start = _command(start)
    if start and not isinstance(start, list):
        config["errors"].append("start_command must be a string or list")
        start = []
    config["start"] = [str(value) for value in start]
    config["journey"] = str(data.get("journey") or "")
    try:
        config["timeout"] = int(data.get("timeout", DEFAULT_TIMEOUT))
    except (TypeError, ValueError):
        config["errors"].append("timeout must be an integer")
        config["timeout"] = DEFAULT_TIMEOUT
    if not 1 <= int(config["timeout"]) <= 3600:
        config["errors"].append("timeout must be between 1 and 3600 seconds")
    return config


def options(project: dict[str, Any], rules_file: str | Path | None = None) -> dict[str, Any]:
    return _load(project, rules_file)


def _apply_overrides(
    project: dict[str, Any],
    config: dict[str, Any],
    *,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
    timeout: int | None = None,
    fail_on: list[str] | None = None,
    max_nodes: int | None = None,
    exclude: list[str] | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    if url is not None:
        config["url"] = url.rstrip("/")
    if start_command is not None:
        config["start"] = _command(start_command)
    if journey is not None:
        config["journey"] = journey
    if timeout is not None:
        config["timeout"] = timeout
    if fail_on is not None:
        values, errors = _fail_on(fail_on)
        config["fail_on"] = values
        config["errors"].extend(errors)
    if max_nodes is not None:
        config["max_nodes"] = max_nodes
    if exclude is not None:
        config["exclude"] = list(exclude)
    if enabled is not None:
        config["enabled"] = enabled
    if not config["url"] and not config["start"]:
        plan = stacks.accessibility_plan(Path(project["root"]))
        config["url"] = str(plan.get("url") or "").rstrip("/")
        config["start"] = [str(value) for value in plan.get("start") or []]
    if not config["journey"]:
        browser = project.get("browser") or {}
        if browser.get("journey"):
            config["journey"] = str(browser["journey"])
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


def _axe_path(root: Path) -> Path | None:
    env = os.environ.get("FORGE_AXE_PATH")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    for base in (root, Path.cwd()):
        candidates.extend(
            [
                base / "node_modules" / "axe-core" / "axe.min.js",
                base / "node_modules" / "axe-core" / "axe.js",
            ]
        )
    return next((path for path in candidates if path.is_file()), None)


def _counts(violations: list[dict[str, Any]]) -> dict[str, int]:
    counts = dict.fromkeys(IMPACTS, 0)
    for violation in violations:
        impact = str(violation.get("impact") or "minor")
        if impact in counts:
            counts[impact] += 1
    return counts


def audit_page(page: Any, config: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    if not config.get("enabled", True):
        return {
            "status": "skipped",
            "ok": True,
            "reason": "accessibility checks are disabled",
            "standard": "WCAG 2.2 AA",
            "engine": "none",
            "violations": [],
            "counts": dict.fromkeys(IMPACTS, 0),
            "blocking": 0,
            "fail_on": list(config.get("fail_on") or DEFAULT_FAIL_ON),
            "checked_at": now(),
            "url": getattr(page, "url", ""),
        }
    root = Path(str(config.get("root") or "."))
    engine = str(config.get("engine") or "auto")
    axe = _axe_path(root) if engine in ("auto", "axe") else None
    warnings: list[str] = []
    if engine == "axe" and not axe:
        return {
            "status": "error",
            "ok": False,
            "standard": "WCAG 2.2 AA",
            "engine": "axe",
            "violations": [],
            "counts": dict.fromkeys(IMPACTS, 0),
            "blocking": 0,
            "fail_on": list(config.get("fail_on") or DEFAULT_FAIL_ON),
            "errors": ["axe-core was requested but node_modules/axe-core/axe.min.js was not found"],
            "warnings": warnings,
            "checked_at": now(),
            "url": getattr(page, "url", ""),
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
    if axe:
        try:
            page.add_script_tag(path=str(axe))
            raw = page.evaluate(
                """
                async (options) => {
                  const result = await axe.run(document, {
                    runOnly: { type: "tag", values: options.tags },
                    resultTypes: ["violations"],
                  });
                  return result.violations.map((violation) => ({
                    id: violation.id,
                    impact: violation.impact || "minor",
                    help: violation.help,
                    helpUrl: violation.helpUrl,
                    tags: violation.tags,
                    nodes: violation.nodes.slice(0, options.maxNodes).map((node) => ({
                      target: node.target,
                      html: node.html,
                      failureSummary: node.failureSummary,
                    })),
                  }));
                }
                """,
                {"tags": list(AXE_TAGS), "maxNodes": int(config.get("max_nodes") or 50)},
            )
            violations = list(raw or [])
            actual = "axe"
        except Exception as exc:
            if engine == "axe":
                return {
                    "status": "error",
                    "ok": False,
                    "standard": "WCAG 2.2 AA",
                    "engine": "axe",
                    "violations": [],
                    "counts": dict.fromkeys(IMPACTS, 0),
                    "blocking": 0,
                    "fail_on": list(config.get("fail_on") or DEFAULT_FAIL_ON),
                    "errors": [f"axe audit failed: {exc}"],
                    "warnings": warnings,
                    "checked_at": now(),
                    "url": getattr(page, "url", ""),
                    "duration_ms": round((time.monotonic() - started) * 1000),
                }
            warnings.append(f"axe audit failed; native audit used: {exc}")
            raw = page.evaluate(NATIVE_SCRIPT, _native_options(config))
            violations = list(raw.get("violations") or [])
            actual = "native"
    else:
        raw = page.evaluate(NATIVE_SCRIPT, _native_options(config))
        violations = list(raw.get("violations") or [])
        actual = "native"
        if engine == "axe":
            warnings.append("axe-core not found; native audit used")
    counts = _counts(violations)
    fail_on = list(config.get("fail_on") or DEFAULT_FAIL_ON)
    blocking = sum(
        1 for violation in violations if str(violation.get("impact") or "minor") in fail_on
    )
    return {
        "status": "failed" if blocking else "passed",
        "ok": blocking == 0,
        "standard": "WCAG 2.2 AA",
        "engine": actual,
        "violations": violations,
        "counts": counts,
        "blocking": blocking,
        "fail_on": fail_on,
        "warnings": warnings,
        "checked_at": now(),
        "url": getattr(page, "url", ""),
        "duration_ms": round((time.monotonic() - started) * 1000),
    }


def _native_options(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "maxNodes": int(config.get("max_nodes") or 50),
        "exclude": list(config.get("exclude") or []),
        "disabled": list(config.get("disabled") or []),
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
        "standard": "WCAG 2.2 AA",
        "engine": config.get("engine", "auto"),
        "url": config.get("url", ""),
        "start": config.get("start", []),
        "journey": config.get("journey", ""),
        "timeout": config.get("timeout", DEFAULT_TIMEOUT),
        "fail_on": config.get("fail_on", list(DEFAULT_FAIL_ON)),
        "max_nodes": config.get("max_nodes", DEFAULT_MAX_NODES),
        "exclude": config.get("exclude", []),
        "counts": dict.fromkeys(IMPACTS, 0),
        "blocking": 0,
        "violations": [],
        "browser": {},
        "artifacts": {},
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


def _merge_audit(report: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]:
    report["engine"] = audit.get("engine", report["engine"])
    report["violations"] = audit.get("violations") or []
    report["counts"] = audit.get("counts") or report["counts"]
    fail_on = list(report.get("fail_on") or DEFAULT_FAIL_ON)
    report["blocking"] = sum(
        1
        for violation in report["violations"]
        if str(violation.get("impact") or "minor") in fail_on
    )
    report["fail_on"] = fail_on
    report["warnings"] = audit.get("warnings") or []
    report["url"] = audit.get("url") or report["url"]
    if audit.get("status") == "skipped":
        report["status"] = "skipped"
        report["ok"] = True
        report["reason"] = audit.get("reason") or "accessibility checks are disabled"
        return report
    if audit.get("status") == "error" or audit.get("ok") is False:
        report["status"] = "error" if audit.get("status") == "error" else "failed"
        report["ok"] = False
        report["errors"].extend(str(row) for row in audit.get("errors") or [])
        return report
    report["status"] = "failed" if report["blocking"] else "passed"
    report["ok"] = report["blocking"] == 0
    return report


def check(
    project: dict[str, Any],
    stage: str | None = None,
    rules_file: str | Path | None = None,
    *,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
    timeout: int | None = None,
    start: bool = True,
    fail_on: list[str] | None = None,
    max_nodes: int | None = None,
    exclude: list[str] | None = None,
    enabled: bool | None = None,
    report: dict[str, Any] | None = None,
    write: bool = True,
) -> dict[str, Any]:
    started = time.monotonic()
    config = _apply_overrides(
        project,
        _load(project, rules_file),
        url=url,
        start_command=start_command,
        journey=journey,
        timeout=timeout,
        fail_on=fail_on,
        max_nodes=max_nodes,
        exclude=exclude,
        enabled=enabled,
    )
    config["root"] = project["root"]
    state = _report(project, config, "skipped")
    if not config["enabled"]:
        state["reason"] = "accessibility checks are disabled"
        return _finish(state, Path(project["root"]), stage, write, started)
    if config["errors"]:
        state["status"] = "error"
        state["ok"] = False
        return _finish(state, Path(project["root"]), stage, write, started)
    if not config["url"] and not config["start"]:
        state["reason"] = "no browser app detected; pass --url or configure accessibility.json"
        return _finish(state, Path(project["root"]), stage, write, started)
    if not config["url"]:
        state["status"] = "error"
        state["ok"] = False
        state["errors"].append("accessibility checks need a URL")
        return _finish(state, Path(project["root"]), stage, write, started)
    policy.enforce(project, policy.check_host(project, config["url"]))
    if config["start"]:
        policy.enforce(project, policy.check_command(project, config["start"]))
    browser_report = report
    if browser_report is None:
        from . import browser

        browser_report = browser.generate(
            project,
            stage or project["current_stage"],
            url=config["url"],
            start_command=config["start"],
            journey=config["journey"] or None,
            timeout=int(config["timeout"]),
            start=start,
            audit=True,
            audit_config=config,
        )
    state["browser"] = {
        "status": browser_report.get("status"),
        "ok": browser_report.get("ok"),
        "url": browser_report.get("url"),
        "errors": browser_report.get("errors") or [],
    }
    state["artifacts"] = {
        key: value
        for key, value in (browser_report.get("artifacts") or {}).items()
        if isinstance(value, str)
    }
    if browser_report.get("status") == "skipped":
        state["status"] = "skipped"
        state["ok"] = True
        state["reason"] = browser_report.get("reason") or "browser verification was skipped"
        return _finish(state, Path(project["root"]), stage, write, started)
    audit = browser_report.get("accessibility")
    if not isinstance(audit, dict):
        if browser_report.get("status") == "failed":
            state["status"] = "skipped"
            state["ok"] = True
            state["reason"] = "browser journey failed before the accessibility audit ran"
        else:
            state["status"] = "error"
            state["ok"] = False
            state["errors"].append("browser verification did not return an accessibility audit")
        return _finish(state, Path(project["root"]), stage, write, started)
    _merge_audit(state, audit)
    return _finish(state, Path(project["root"]), stage, write, started)


def generate(
    project: dict[str, Any],
    stage: str,
    rules_file: str | Path | None = None,
    *,
    url: str | None = None,
    start_command: list[str] | str | None = None,
    journey: str | None = None,
    timeout: int | None = None,
    start: bool = True,
    fail_on: list[str] | None = None,
    max_nodes: int | None = None,
    exclude: list[str] | None = None,
) -> dict[str, Any]:
    return check(
        project,
        stage,
        rules_file,
        url=url,
        start_command=start_command,
        journey=journey,
        timeout=timeout,
        start=start,
        fail_on=fail_on,
        max_nodes=max_nodes,
        exclude=exclude,
    )


def require(
    project: dict[str, Any], stage: str | None = None, rules_file: str | Path | None = None
) -> dict[str, Any]:
    if stage and stage not in CHECK_STAGES:
        return {"ok": True, "status": "not-applicable"}
    report = check(project, stage, rules_file, write=True)
    if report["status"] in ("failed", "error"):
        details = "; ".join(str(row) for row in report.get("errors", [])[:5])
        raise ForgeError(
            f"accessibility gate failed: {details or 'critical violations found'}", "accessibility"
        )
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
        row for row in state.get("evidence", []) if row.get("kind") != "accessibility"
    ]
    state["last_accessibility"] = {
        "ok": report.get("ok"),
        "status": report.get("status"),
        "engine": report.get("engine"),
        "blocking": report.get("blocking"),
        "fail_on": report.get("fail_on"),
        "counts": report.get("counts"),
        "url": report.get("url"),
        "at": now(),
    }
    if report.get("status") == "skipped":
        return []
    artifacts = [
        {"name": name, "path": path}
        for name, path in (report.get("artifacts") or {}).items()
        if isinstance(path, str) and Path(path).is_file()
    ]
    entry = record_evidence(
        project,
        stage,
        {
            "command": "forge accessibility",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 1,
            "stdout": json.dumps(report, indent=2)[:8000],
            "stderr": "; ".join(str(row) for row in report.get("errors") or [])[:4000],
            "kind": "accessibility",
            "artifact_hashes": artifacts,
            "duration_ms": int(report.get("duration_ms", 0)),
        },
    )
    return [entry]
