from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import cache
from .core import ForgeError, now, write_json
from .lifecycle import STAGES

DOC_FILES = {"md": "dossier.md", "html": "dossier.html", "pdf": "dossier.pdf"}


def build_markdown(project: dict[str, Any]) -> str:
    spec = project.get("spec") or {}
    lines = [
        f"# {project['name']}",
        "",
        f"**Project:** {project['id']}  ",
        f"**Profile:** {project['profile']}  ",
        f"**Status:** {project['status']}  ",
        f"**Current stage:** {project['current_stage']}  ",
        f"**Generated:** {now()}",
        "",
        "## Executive summary",
        "",
        project.get("brief", {}).get("idea", "") or "No summary recorded.",
        "",
        "## Stage status",
        "",
        "| Stage | Status | Gate | Gate status |",
        "|---|---|---|---|",
    ]
    for stage in STAGES:
        state = (project.get("stages") or {}).get(stage.id, {})
        lines.append(
            f"| {stage.name} | {state.get('status', 'pending')} | {stage.gate} | {state.get('gate_status', 'open')} |"
        )
    lines += ["", "## Requirements", ""]
    for req in spec.get("requirements", []):
        lines += [
            f"### {req['id']}",
            "",
            req.get("ears", ""),
            "",
            f"Acceptance: {', '.join(req.get('acceptance', []))}",
            "",
        ]
    lines += ["", "## Properties", ""]
    for prop in spec.get("properties", []):
        lines += [f"- **{prop['id']}** — {prop['statement']} ({prop['verification']})"]
    lines += ["", "## Autonomous runbook", ""]
    runbook = project.get("autonomy", {})
    if runbook.get("steps"):
        lines += ["| Stage | Step | Status | Approved by |", "|---|---|---|---|"]
        for step in runbook.get("steps", []):
            lines.append(
                f"| {step.get('stage')} | {step.get('title')} | {step.get('status')} | {step.get('approved_by') or '—'} |"
            )
    else:
        lines.append("No runbook steps recorded.")
    lines += ["", "## Delivery surface", ""]
    repository = project.get("repository") or {}
    if repository.get("url"):
        lines.append(
            f"- Repository: {repository['url']} ({repository.get('visibility', 'private')})"
        )
        ruleset = repository.get("ruleset") or {}
        if ruleset:
            lines.append(
                f"- Default-branch ruleset: {'applied' if ruleset.get('ok') else 'warning'}"
            )
    else:
        lines.append("- Repository: not created yet")
    release = project.get("release") or {}
    lines.append(f"- Release: {release.get('tag') or release.get('version') or 'not published'}")
    operations = project.get("operations") or {}
    if operations:
        lines.append(
            f"- Deployment: {operations.get('deploy_target', 'local')} — "
            f"{'deployed' if operations.get('deployed') else operations.get('reason', 'not deployed')}"
        )
    lines += ["", "## Decisions", ""]
    for decision in project.get("decisions", []):
        lines.append(
            f"- `{decision.get('id')}` {decision.get('type')}: {decision.get('reason', decision.get('value', ''))}"
        )
    lines += ["", "## Evidence", ""]
    for stage in STAGES:
        for ev in project.get("stages", {}).get(stage.id, {}).get("evidence") or []:
            lines.append(f"- `{ev['id']}` {stage.name}: `{ev['command']}` exit {ev['exit_code']}")
    lines += ["", "## Sources", ""]
    for stage in STAGES:
        research = project.get("stages", {}).get(stage.id, {}).get("research") or {}
        for source in research.get("sources", []):
            lines.append(
                f"- [{source['title']}]({source['url']}) — retrieved {source['retrieved_at']}"
            )
    lines += ["", "## Open risks", ""]
    for warning in project.get("warnings", []) or ["No warnings recorded."]:
        lines.append(f"- {warning}")
    return "\n".join(lines) + "\n"


def render_html(markdown_text: str, title: str) -> str:
    try:
        from markdown_it import MarkdownIt
    except ImportError as exc:
        raise ForgeError("markdown-it-py is required for HTML docs", "docs_dependency") from exc

    body = (
        MarkdownIt("commonmark", {"html": False, "linkify": True})
        .enable("table")
        .render(markdown_text)
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
body{{margin:0;background:#f5f1e8;color:#17202c;font:14px/1.5 Georgia,serif}}
header{{background:linear-gradient(135deg,#0d192b,#1b3155 60%,#3b2a46);color:#fff;padding:28px 24px;border-bottom:5px solid #b7862f}}
main{{max-width:1050px;margin:0 auto;padding:20px}}
h1,h2,h3{{color:#0f2039}}h2{{border-bottom:2px solid #b7862f;padding-bottom:5px}}a{{color:#174a8b}}
table{{width:100%;border-collapse:collapse;background:#fffdf8;font-size:12px}}th{{background:#0f2039;color:#fff;text-align:left;padding:6px}}td{{border:1px solid #c9d3df;padding:5px}}
code{{background:#ece7db;padding:1px 4px;border-radius:3px}}pre{{background:#0f1b2c;color:#e8eef7;padding:12px;overflow:auto}}
@media print{{body{{background:#fff}}header{{padding:14px}}main{{max-width:none}}table{{break-inside:avoid}}}}
</style></head><body><header><h1>{title}</h1><p>Generated by Forge from project state, evidence and the source ledger.</p></header><main>{body}</main></body></html>"""


def _stable_markdown(md: str) -> str:
    return re.sub(
        r"^\*\*Generated:\*\* .*$",
        "**Generated:** <cache>",
        md,
        count=1,
        flags=re.MULTILINE,
    )


def build(
    project: dict[str, Any],
    formats: tuple[str, ...] = ("md", "html", "pdf"),
    use_cache: bool | None = None,
) -> dict[str, Any]:
    root = Path(project["root"]) / ".forge" / "docs"
    root.mkdir(parents=True, exist_ok=True)
    cfg = cache.active_config(project, use_cache)
    md = build_markdown(project)
    files: dict[str, str] = {}
    cache_info: dict[str, Any] | None = None
    cache_key = ""
    if cfg is not None:
        cache_key = cache.key_for(
            "docs",
            {
                "schema_version": 1,
                "formats": sorted(set(formats)),
                "title": project["name"],
                "markdown": _stable_markdown(md),
                "renderer": "forge-docs-1",
            },
        )
        hit = cache.get_entry(project, "docs", cache_key)
        if hit is not None:
            wanted = [fmt for fmt in formats if fmt in DOC_FILES]
            if (
                wanted
                and all(fmt in hit["files"] for fmt in wanted)
                and len(wanted) == len(set(formats))
            ):
                for fmt in wanted:
                    path = root / DOC_FILES[fmt]
                    path.write_bytes(hit["files"][fmt])
                    files[fmt] = str(path)
                cache_info = {
                    "hit": True,
                    "key": cache_key,
                    "namespace": "docs",
                    "source": hit["source"],
                    "stored_at": hit["entry"].get("created_at"),
                }
                write_json(
                    root / "docs.json",
                    {"generated_at": now(), "files": files, "cache": cache_info},
                )
                return {
                    "files": files,
                    "markdown": hit["files"]["md"].decode("utf-8", errors="replace")
                    if "md" in hit["files"]
                    else md,
                    "cache": cache_info,
                }
            cache.delete_entry(project, cache_key)
    if "md" in formats:
        path = root / "dossier.md"
        path.write_text(md, encoding="utf-8")
        files["md"] = str(path)
    if "html" in formats or "pdf" in formats:
        html = render_html(md, project["name"])
        path = root / "dossier.html"
        path.write_text(html, encoding="utf-8")
        files["html"] = str(path)
    if "pdf" in formats:
        pdf = root / "dossier.pdf"
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge")
                page = browser.new_page()
                page.goto((root / "dossier.html").resolve().as_uri(), wait_until="load")
                page.pdf(path=str(pdf), format="A4", print_background=True)
                browser.close()
            files["pdf"] = str(pdf)
        except Exception as exc:
            project.setdefault("warnings", []).append(f"PDF generation unavailable: {exc}")
    if cfg is not None:
        stored_files = {
            fmt: Path(path_text).read_bytes()
            for fmt, path_text in files.items()
            if fmt in DOC_FILES and Path(path_text).is_file()
        }
        if stored_files:
            try:
                stored = cache.put_entry(
                    project,
                    "docs",
                    cache_key,
                    stored_files,
                    {
                        "kind": "docs",
                        "formats": sorted(stored_files),
                        "title": project["name"],
                    },
                    ttl_seconds=int(cfg["ttl_seconds"]),
                )
                cache_info = {
                    "hit": False,
                    "stored": True,
                    "key": cache_key,
                    "namespace": "docs",
                    "source": "store",
                    "remote": stored.get("remote"),
                }
            except ForgeError as exc:
                cache_info = {
                    "hit": False,
                    "stored": False,
                    "key": cache_key,
                    "namespace": "docs",
                    "reason": str(exc),
                }
    docs_meta: dict[str, Any] = {"generated_at": now(), "files": files}
    if cache_info is not None:
        docs_meta["cache"] = cache_info
    write_json(root / "docs.json", docs_meta)
    result: dict[str, Any] = {"files": files, "markdown": md}
    if cache_info is not None:
        result["cache"] = cache_info
    return result
