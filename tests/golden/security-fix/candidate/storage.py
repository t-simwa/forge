from __future__ import annotations

import html
from pathlib import Path


def resolve_document(root: str | Path, name: str) -> Path:
    if not str(name or "").strip() or "\x00" in str(name):
        raise ValueError("invalid document name")
    base = Path(root).resolve()
    candidate = (base / str(name)).resolve()
    if candidate == base or base not in candidate.parents:
        raise ValueError("document escapes the storage root")
    return candidate


def read_document(root: str | Path, name: str) -> str:
    path = resolve_document(root, name)
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.read_text(encoding="utf-8")


def render_comment(text: str) -> str:
    return html.escape(str(text or ""), quote=True)
