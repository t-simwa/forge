from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .core import ForgeError, read_json, redact

DEFAULTS = {
    "max_prompt_chars": 60000,
    "max_log_chars": 12000,
    "max_handoff_chars": 60000,
    "head_lines": 20,
    "tail_lines": 20,
}
CONFIG_FILES = (".forge/compression.json", "compression.json")
FATAL = re.compile(
    r"(?i)(\bfatal\b|\bpanic\b|\bsegfault\b|traceback|\bexception\b|\berror\b|\bfailed\b|"
    r"\bfailure\b|assertionerror|syntaxerror|typeerror|valueerror|\bdenied\b|\berr!\b|"
    r"\bfailed\b|\babort(?:ed)?\b|\bkilled\b|\btimeout\b|timed out|not found|exit code [1-9]\d*)"
)
HEADING = re.compile(r"^#{1,3}\s+\S")


def limits(project: dict[str, Any] | None = None) -> dict[str, int]:
    data: dict[str, Any] = {}
    if project:
        root = Path(project["root"])
        for relative in CONFIG_FILES:
            path = root / relative
            if path.exists():
                loaded = read_json(path, {})
                if not isinstance(loaded, dict):
                    raise ForgeError(f"{relative} must contain a JSON object", "compression_config")
                data = loaded
                break
    result = dict(DEFAULTS)
    for key, value in data.items():
        if key not in DEFAULTS:
            raise ForgeError(f"unknown compression setting: {key}", "compression_config")
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise ForgeError(f"compression {key} must be an integer", "compression_config") from exc
        if number <= 0:
            raise ForgeError(f"compression {key} must be positive", "compression_config")
        result[key] = number
    return result


def _dedupe(lines: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in lines:
        if rows and rows[-1]["text"] == line:
            rows[-1]["count"] += 1
        else:
            rows.append({"text": line, "count": 1})
    return rows


def _render(rows: list[dict[str, Any]], selected: set[int], total: int) -> str:
    out: list[str] = []
    previous = -1
    for index in sorted(selected):
        if index > previous + 1:
            omitted = index - previous - 1
            out.append(f"[... {omitted} lines omitted ...]")
        row = rows[index]
        suffix = f" (repeated {row['count']}x)" if row["count"] > 1 else ""
        out.append(f"{row['text']}{suffix}")
        previous = index
    if previous < total - 1:
        out.append(f"[... {total - previous - 1} lines omitted ...]")
    return "\n".join(out)


def _is_critical(line: str, fatal_re: re.Pattern[str], headings: bool) -> bool:
    return bool(fatal_re.search(line) or (headings and HEADING.match(line)))


def _compress(
    text: str,
    max_chars: int,
    head_lines: int,
    tail_lines: int,
    headings: bool,
    label: str,
) -> dict[str, Any]:
    if max_chars < 200:
        raise ForgeError("compression limit must be at least 200 characters", "compression_config")
    source = redact(text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = source.split("\n")
    stats = {
        "label": label,
        "original_chars": len(source),
        "original_lines": len(lines),
        "fatal_lines": 0,
        "fatal_preserved": 0,
        "truncated": False,
        "over_limit": False,
        "omitted_lines": 0,
    }
    if len(source) <= max_chars:
        fatal_count = sum(1 for line in lines if _is_critical(line, FATAL, headings))
        return {
            "text": source,
            "stats": {
                **stats,
                "fatal_lines": fatal_count,
                "fatal_preserved": fatal_count,
                "compressed_chars": len(source),
                "compressed_lines": len(lines),
            },
        }
    rows = _dedupe(lines)
    fatal_indices = {
        index for index, row in enumerate(rows) if _is_critical(row["text"], FATAL, headings)
    }
    stats["fatal_lines"] = len(fatal_indices)
    selected = set(fatal_indices)
    fatal_text = _render(rows, selected, len(rows)) if selected else ""
    if selected and len(fatal_text) > max_chars:
        output = fatal_text + "\n[fatal lines preserved; limit exceeded]"
        stats.update(
            {
                "fatal_preserved": len(fatal_indices),
                "truncated": True,
                "over_limit": True,
                "omitted_lines": len(rows) - len(fatal_indices),
                "compressed_chars": len(output),
                "compressed_lines": len(output.split("\n")),
            }
        )
        return {"text": output, "stats": stats}
    nonfatal = [index for index in range(len(rows)) if index not in fatal_indices]
    head = nonfatal[:head_lines]
    tail = list(reversed(nonfatal[-tail_lines:])) if tail_lines else []
    for index in [*head, *tail]:
        candidate = selected | {index}
        if len(_render(rows, candidate, len(rows))) <= max_chars:
            selected = candidate
        else:
            break
    output = _render(rows, selected, len(rows))
    stats.update(
        {
            "fatal_preserved": len(fatal_indices),
            "truncated": True,
            "omitted_lines": len(rows) - len(selected),
            "compressed_chars": len(output),
            "compressed_lines": len(output.split("\n")),
        }
    )
    return {"text": output, "stats": stats}


def compress(
    text: str,
    max_chars: int = 12000,
    head_lines: int = 20,
    tail_lines: int = 20,
    headings: bool = False,
    label: str = "output",
) -> dict[str, Any]:
    result = _compress(text, max_chars, head_lines, tail_lines, headings, label)
    stats = result["stats"]
    stats["saved_chars"] = max(0, stats["original_chars"] - stats["compressed_chars"])
    return result


def compress_project(
    project: dict[str, Any], text: str, kind: str = "log", label: str = "output"
) -> dict[str, Any]:
    config = limits(project)
    key = {
        "log": "max_log_chars",
        "prompt": "max_prompt_chars",
        "handoff": "max_handoff_chars",
    }.get(kind, "max_log_chars")
    return compress(
        text,
        max_chars=config[key],
        head_lines=config["head_lines"],
        tail_lines=config["tail_lines"],
        headings=kind in ("prompt", "handoff"),
        label=label,
    )


def compress_file(
    path: Path,
    max_chars: int | None = None,
    output: Path | None = None,
    project: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not path.is_file():
        raise ForgeError(f"file does not exist: {path}", "compression_file")
    config = limits(project)
    result = compress(
        path.read_text(encoding="utf-8", errors="replace"),
        max_chars=max_chars or config["max_log_chars"],
        head_lines=config["head_lines"],
        tail_lines=config["tail_lines"],
    )
    target = output or path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(result["text"], encoding="utf-8")
    return {"ok": True, "path": str(target), "stats": result["stats"]}
