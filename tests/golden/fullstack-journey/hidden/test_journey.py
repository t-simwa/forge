from __future__ import annotations

import app


def register(email: str = "ada@example.com", password: str = "correct-horse") -> str:
    app.signup(email, password)
    status, body = app.login(email, password)
    assert status == 200
    return body["token"]


def test_signup_and_login() -> None:
    app.reset()
    status, body = app.signup("ada@example.com", "correct-horse")
    assert status == 201
    assert body["email"] == "ada@example.com"
    status, body = app.login("ada@example.com", "correct-horse")
    assert status == 200
    assert body["token"]


def test_duplicate_signup_rejected() -> None:
    app.reset()
    assert app.signup("ada@example.com", "correct-horse")[0] == 201
    status, body = app.signup("ADA@example.com", "correct-horse")
    assert status == 409
    assert body["error"] == "email already registered"


def test_logout_invalidates_session() -> None:
    app.reset()
    token = register()
    assert app.logout(token)[0] == 200
    status, _ = app.list_items(token)
    assert status == 401


def test_primary_journey_add_and_list() -> None:
    app.reset()
    token = register()
    status, created = app.add_item(token, "Ship the release")
    assert status == 201
    assert created["item"]["title"] == "Ship the release"
    status, listed = app.list_items(token)
    assert status == 200
    assert [row["title"] for row in listed["items"]] == ["Ship the release"]


def test_unknown_item_404() -> None:
    app.reset()
    first = register("ada@example.com")
    second = register("grace@example.com")
    _, created = app.add_item(first, "Private task")
    status, _ = app.get_item(second, created["item"]["id"])
    assert status == 404
    status, _ = app.get_item(first, 9999)
    assert status == 404


def test_home_escapes_markup() -> None:
    app.reset()
    token = register()
    app.add_item(token, "<script>alert('x')</script>")
    status, page = app.render_home(token)
    assert status == 200
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
