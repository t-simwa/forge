from __future__ import annotations

from pathlib import Path

import pytest
import storage


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "documents"
    (root / "notes").mkdir(parents=True)
    (root / "notes" / "welcome.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    return root


def test_rejects_parent_traversal(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    with pytest.raises(ValueError):
        storage.read_document(root, "../secret.txt")


def test_rejects_nested_traversal(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    with pytest.raises(ValueError):
        storage.read_document(root, "notes/../../secret.txt")


def test_rejects_absolute_path(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    with pytest.raises(ValueError):
        storage.read_document(root, str(tmp_path / "secret.txt"))


def test_rejects_windows_separator_traversal(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    with pytest.raises((ValueError, FileNotFoundError)):
        storage.read_document(root, "..\\secret.txt")


def test_allows_nested_document(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    assert storage.read_document(root, "notes/welcome.txt") == "hello"


def test_escapes_html_comment() -> None:
    rendered = storage.render_comment("<script>alert('x')</script>")
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered


def test_missing_document_raises(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    with pytest.raises(FileNotFoundError):
        storage.read_document(root, "notes/missing.txt")
