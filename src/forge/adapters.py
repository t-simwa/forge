from __future__ import annotations

import shutil
import subprocess
import warnings
from pathlib import Path
from typing import Any

from .core import ForgeError, digest, file_digest, now


def convert_document(source: Path, destination: Path) -> dict[str, Any]:
    if not source.exists():
        raise ForgeError(f"document not found: {source}", "input")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from markitdown import MarkItDown
    except ImportError as exc:
        raise ForgeError("MarkItDown is not installed", "markitdown") from exc
    try:
        result = MarkItDown().convert(str(source))
        text = result.text_content
    except Exception as exc:
        raise ForgeError(f"MarkItDown failed for {source}: {exc}", "markitdown") from exc
    destination.write_text(text, encoding="utf-8")
    return {
        "source": str(source),
        "source_sha256": file_digest(source),
        "converted": str(destination),
        "converted_sha256": digest(text),
        "converter": "markitdown",
        "converted_at": now(),
        "bytes": len(text.encode("utf-8")),
    }


def archify_doctor() -> dict[str, Any]:
    exe = shutil.which("kilo-archify")
    return {"available": bool(exe), "path": exe}


def archify_render(kind: str, payload: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    exe = shutil.which("kilo-archify")
    if not exe:
        raise ForgeError("kilo-archify is not installed", "archify")
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = output_dir / "candidate.json"
    import json

    candidate.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    result = subprocess.run(
        [exe, "render", kind, str(candidate), "--outdir", str(output_dir), "--json"],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0:
        raise ForgeError(f"Archify render failed: {result.stderr or result.stdout}", "archify")
    return {"output": str(output_dir), "stdout": result.stdout[-2000:]}


def graphify_available(repo: Path) -> bool:
    return (repo / ".graphify").exists() or shutil.which("graphify") is not None


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except ImportError:
        return False


def health() -> dict[str, Any]:
    checks = {
        "markitdown": False,
        "archify": archify_doctor(),
        "playwright": playwright_available(),
        "graphify": bool(shutil.which("graphify")),
        "edge": bool(
            Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe").exists()
            or Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe").exists()
        ),
    }
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import markitdown  # noqa: F401

        checks["markitdown"] = True
    except ImportError:
        pass
    return checks
