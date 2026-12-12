from __future__ import annotations

from typing import Any

SESSIONS = {
    "session-alpha": {"id": 1, "tenant": "acme", "role": "member"},
    "session-alpha-two": {"id": 4, "tenant": "acme", "role": "member"},
    "session-alpha-admin": {"id": 3, "tenant": "acme", "role": "admin"},
    "session-beta": {"id": 2, "tenant": "beta", "role": "member"},
}

_records: list[dict[str, Any]] = []
_next_id = 1


def reset() -> None:
    global _next_id
    _records.clear()
    _next_id = 1


def _session(headers: dict[str, str] | None) -> dict[str, Any] | None:
    value = str((headers or {}).get("authorization") or "")
    if not value.startswith("Bearer "):
        return None
    return SESSIONS.get(value[7:])


def _tenant_records(tenant: str) -> list[dict[str, Any]]:
    return [record for record in _records if record["tenant"] == tenant]


def handle(
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    global _next_id
    user = _session(headers)
    if user is None:
        return 401, {"error": "unauthorized"}
    parts = [part for part in path.strip("/").split("/") if part]
    if parts == ["records"]:
        if method == "GET":
            return 200, {"records": list(_tenant_records(user["tenant"]))}
        if method == "POST":
            title = str((body or {}).get("title") or "").strip()
            if not title:
                return 400, {"error": "title is required"}
            record = {
                "id": _next_id,
                "tenant": user["tenant"],
                "owner": user["id"],
                "title": title,
            }
            _next_id += 1
            _records.append(record)
            return 201, {"record": dict(record)}
        return 405, {"error": "method not allowed"}
    if len(parts) == 2 and parts[0] == "records":
        try:
            record_id = int(parts[1])
        except ValueError:
            return 404, {"error": "not found"}
        record = next(
            (
                item
                for item in _records
                if item["id"] == record_id and item["tenant"] == user["tenant"]
            ),
            None,
        )
        if record is None:
            return 404, {"error": "not found"}
        if method == "GET":
            return 200, {"record": dict(record)}
        if method == "DELETE":
            if user["role"] != "admin" and record["owner"] != user["id"]:
                return 403, {"error": "forbidden"}
            _records.remove(record)
            return 200, {"deleted": record_id}
        return 405, {"error": "method not allowed"}
    return 404, {"error": "not found"}
