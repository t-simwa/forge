from __future__ import annotations

import html
import secrets
from pathlib import Path
from typing import Any

_users: dict[str, dict[str, Any]] = {}
_sessions: dict[str, str] = {}
_items: list[dict[str, Any]] = []
_next_id = 1
TEMPLATE = Path(__file__).parent / "templates" / "index.html"


def reset() -> None:
    global _next_id
    _users.clear()
    _sessions.clear()
    _items.clear()
    _next_id = 1


def signup(email: str, password: str) -> tuple[int, dict[str, Any]]:
    address = str(email or "").strip().lower()
    if "@" not in address or len(str(password or "")) < 8:
        return 400, {"error": "valid email and 8+ character password required"}
    if address in _users:
        return 409, {"error": "email already registered"}
    _users[address] = {"email": address, "password": str(password)}
    return 201, {"email": address}


def login(email: str, password: str) -> tuple[int, dict[str, Any]]:
    address = str(email or "").strip().lower()
    user = _users.get(address)
    if user is None or not secrets.compare_digest(user["password"], str(password or "")):
        return 401, {"error": "invalid credentials"}
    token = secrets.token_urlsafe(16)
    _sessions[token] = address
    return 200, {"token": token}


def logout(token: str) -> tuple[int, dict[str, Any]]:
    if _sessions.pop(str(token or ""), None) is None:
        return 401, {"error": "invalid session"}
    return 200, {"ok": True}


def _user(token: str) -> str | None:
    return _sessions.get(str(token or ""))


def add_item(token: str, title: str) -> tuple[int, dict[str, Any]]:
    global _next_id
    email = _user(token)
    if email is None:
        return 401, {"error": "invalid session"}
    text = str(title or "").strip()
    if not text:
        return 400, {"error": "title is required"}
    item = {"id": _next_id, "owner": email, "title": text}
    _next_id += 1
    _items.append(item)
    return 201, {"item": dict(item)}


def get_item(token: str, item_id: int) -> tuple[int, dict[str, Any]]:
    email = _user(token)
    if email is None:
        return 401, {"error": "invalid session"}
    for item in _items:
        if item["id"] == item_id and item["owner"] == email:
            return 200, {"item": dict(item)}
    return 404, {"error": "not found"}


def list_items(token: str) -> tuple[int, dict[str, Any]]:
    email = _user(token)
    if email is None:
        return 401, {"error": "invalid session"}
    return 200, {"items": [dict(item) for item in _items if item["owner"] == email]}


def render_home(token: str) -> tuple[int, str]:
    email = _user(token)
    if email is None:
        return 401, "unauthorized"
    rows = [f"<li>{html.escape(item['title'])}</li>" for item in _items if item["owner"] == email]
    template = TEMPLATE.read_text(encoding="utf-8")
    return 200, template.replace("{{items}}", "\n".join(rows))
