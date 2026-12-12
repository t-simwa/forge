from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "repo"
HTML = (ROOT / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "styles.css").read_text(encoding="utf-8")
JS = (ROOT / "app.js").read_text(encoding="utf-8")


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.labels: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {key: value or "" for key, value in attrs}
        self.tags.append((tag, data))
        if tag == "label" and data.get("for"):
            self.labels.add(data["for"])


def parsed() -> Page:
    page = Page()
    page.feed(HTML)
    return page


def attr(tag: str, **wanted: str) -> list[dict[str, str]]:
    return [
        data
        for name, data in parsed().tags
        if name == tag and all(data.get(key) == value for key, value in wanted.items())
    ]


def test_document_language_and_viewport() -> None:
    assert re.search(r"<html[^>]*lang=\"en\"", HTML)
    assert re.search(r'name="viewport"[^>]*width=device-width', HTML)


def test_landmarks_and_heading() -> None:
    assert attr("main", id="main")
    assert attr("h1")
    assert attr("nav", **{"aria-label": "Primary"})


def test_skip_link_targets_main() -> None:
    links = attr("a", href="#main")
    assert links
    assert "skip" in links[0].get("class", "").lower()


def test_navigation_has_accessible_name() -> None:
    assert attr("nav", **{"aria-label": "Primary"})


def test_form_controls_have_labels() -> None:
    page = parsed()
    inputs = [data for name, data in page.tags if name == "input"]
    assert inputs
    for data in inputs:
        assert data.get("id") in page.labels
    buttons = [data for name, data in page.tags if name == "button"]
    assert any(data.get("type") == "submit" for data in buttons)


def test_images_have_alt_text() -> None:
    images = [data for name, data in parsed().tags if name == "img"]
    assert images
    assert all(data.get("alt", "").strip() for data in images)


def test_responsive_breakpoint_present() -> None:
    assert "@media" in CSS
    assert "max-width" in CSS


def test_focus_visible_style() -> None:
    assert ":focus-visible" in CSS


def test_navigation_toggle_updates_aria() -> None:
    assert "aria-expanded" in JS
    assert "aria-hidden" in JS
    assert 'addEventListener("click"' in JS
