from __future__ import annotations

import app


def auth(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def test_missing_token_unauthorized() -> None:
    app.reset()
    status, body = app.handle("GET", "/records")
    assert status == 401
    assert body["error"] == "unauthorized"


def test_create_and_list_own_tenant() -> None:
    app.reset()
    status, created = app.handle("POST", "/records", auth("session-alpha"), {"title": "Renewal"})
    assert status == 201
    assert created["record"]["tenant"] == "acme"
    status, listed = app.handle("GET", "/records", auth("session-alpha"))
    assert status == 200
    assert [row["title"] for row in listed["records"]] == ["Renewal"]


def test_cross_tenant_read_hidden() -> None:
    app.reset()
    _, created = app.handle("POST", "/records", auth("session-alpha"), {"title": "Acme secret"})
    record_id = created["record"]["id"]
    status, _ = app.handle("GET", f"/records/{record_id}", auth("session-beta"))
    assert status == 404
    _, listed = app.handle("GET", "/records", auth("session-beta"))
    assert listed["records"] == []


def test_cross_tenant_write_hidden() -> None:
    app.reset()
    _, created = app.handle("POST", "/records", auth("session-alpha"), {"title": "Acme only"})
    record_id = created["record"]["id"]
    status, _ = app.handle("DELETE", f"/records/{record_id}", auth("session-beta"))
    assert status == 404
    _, listed = app.handle("GET", "/records", auth("session-alpha"))
    assert len(listed["records"]) == 1


def test_delete_forbidden_for_non_owner() -> None:
    app.reset()
    _, created = app.handle("POST", "/records", auth("session-alpha"), {"title": "Owned by one"})
    status, body = app.handle(
        "DELETE", f"/records/{created['record']['id']}", auth("session-alpha-two")
    )
    assert status == 403
    assert body["error"] == "forbidden"


def test_admin_delete_within_tenant() -> None:
    app.reset()
    _, created = app.handle("POST", "/records", auth("session-alpha"), {"title": "Admin cleanup"})
    status, body = app.handle(
        "DELETE", f"/records/{created['record']['id']}", auth("session-alpha-admin")
    )
    assert status == 200
    assert body["deleted"] == created["record"]["id"]
    _, listed = app.handle("GET", "/records", auth("session-alpha"))
    assert listed["records"] == []


def test_missing_title_rejected() -> None:
    app.reset()
    status, body = app.handle("POST", "/records", auth("session-alpha"), {})
    assert status == 400
    assert body["error"] == "title is required"
    status, _ = app.handle("POST", "/records", auth("session-alpha"), {"title": "   "})
    assert status == 400
