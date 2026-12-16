from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
from typing import Any

from .core import ForgeError, canonical, read_json

ALG = "hmac-sha256"
KEY_ENV = "FORGE_SIGNING_KEY"
REQUIRE_ENV = "FORGE_SIGNING_REQUIRE"
TRUTHY = {"1", "true", "yes", "on"}


def signing_key(key: str | None = None) -> str | None:
    value = key if key is not None else os.environ.get(KEY_ENV)
    if value is None or not value.strip():
        return None
    return value


def require_signatures(required: bool | None = None) -> bool:
    if required is not None:
        return required
    return os.environ.get(REQUIRE_ENV, "").strip().lower() in TRUTHY


def key_id(key: str | None = None) -> str | None:
    value = signing_key(key)
    if value is None:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _body(record: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in record.items() if name != "signature"}


def sign_value(record: dict[str, Any], key: str | None = None) -> str | None:
    value = signing_key(key)
    if value is None:
        return None
    return hmac.new(value.encode("utf-8"), canonical(_body(record)), hashlib.sha256).hexdigest()


def sign_record(record: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    value = signing_key(key)
    if value is None:
        if record.get("signature") is not None:
            raise ForgeError(
                f"{KEY_ENV} is required to update an already-signed record",
                "signing_key",
            )
        if require_signatures():
            raise ForgeError(
                f"{KEY_ENV} is required when signatures are required",
                "signing_key",
            )
        return record
    record["signature"] = {
        "alg": ALG,
        "key_id": key_id(value),
        "value": sign_value(record, value),
    }
    return record


def verify_record(
    record: dict[str, Any],
    key: str | None = None,
    required: bool | None = None,
    label: str = "record",
) -> dict[str, Any]:
    required_flag = require_signatures(required)
    signature = record.get("signature")
    active_key = signing_key(key)
    result: dict[str, Any] = {
        "ok": True,
        "signed": False,
        "required": required_flag,
        "alg": ALG,
        "key_id": key_id(active_key),
        "errors": [],
    }
    if signature is None:
        if required_flag:
            result["ok"] = False
            result["errors"].append(f"{label} signature is missing")
        return result
    result["signed"] = True
    errors: list[str] = []
    if not isinstance(signature, dict):
        errors.append(f"{label} signature format is invalid")
        result["ok"] = False
        result["errors"] = errors
        return result
    algorithm = signature.get("alg")
    provided_key_id = signature.get("key_id")
    provided_value = signature.get("value")
    result["key_id"] = provided_key_id
    if algorithm != ALG:
        errors.append(f"{label} signature algorithm is unsupported")
    if not isinstance(provided_key_id, str) or not provided_key_id:
        errors.append(f"{label} signature key id is missing")
    if not isinstance(provided_value, str) or not provided_value:
        errors.append(f"{label} signature value is missing")
    if active_key is None:
        errors.append(f"{label} signing key is unavailable to verify signature")
    else:
        active_id = key_id(active_key)
        if isinstance(provided_key_id, str) and provided_key_id != active_id:
            errors.append(f"{label} signature key id does not match active key")
        expected = sign_value(record, active_key)
        if (
            not isinstance(provided_value, str)
            or expected is None
            or not hmac.compare_digest(provided_value, expected)
        ):
            errors.append(f"{label} signature is invalid")
    result["ok"] = not errors
    result["errors"] = errors
    return result


def _artifact_approvals(project: dict[str, Any]) -> list[dict[str, Any]]:
    path = Path(project["root"]) / ".forge" / "artifact-registry.json"
    try:
        data = read_json(path, {"artifacts": []})
    except ForgeError:
        return []
    if not isinstance(data, dict) or not isinstance(data.get("artifacts"), list):
        return []
    rows: list[dict[str, Any]] = []
    for entry in data["artifacts"]:
        if not isinstance(entry, dict):
            continue
        approved = entry.get("approved")
        if isinstance(approved, dict):
            rows.append(
                {
                    "id": entry.get("id") or "?",
                    "approved": approved,
                }
            )
    return rows


def verify_approvals(
    project: dict[str, Any],
    key: str | None = None,
    required: bool | None = None,
) -> dict[str, Any]:
    required_flag = require_signatures(required)
    errors: list[str] = []
    items: list[dict[str, Any]] = []

    def check(record: dict[str, Any], kind: str, identifier: Any) -> None:
        label = f"{kind} {identifier}"
        result = verify_record(record, key=key, required=required_flag, label=label)
        items.append(
            {
                "kind": kind,
                "id": identifier,
                "signed": result["signed"],
                "ok": result["ok"],
                "key_id": result.get("key_id"),
                "errors": result.get("errors") or [],
            }
        )
        for error in result.get("errors") or []:
            errors.append(error)

    for row in project.get("approvals") or []:
        if isinstance(row, dict):
            check(row, "approval", row.get("id") or "?")
    for row in project.get("deployment_approvals") or []:
        if isinstance(row, dict):
            check(row, "deployment-approval", row.get("id") or "?")
    for row in _artifact_approvals(project):
        check(row["approved"], "artifact-approval", row["id"])
    signed = sum(1 for row in items if row["signed"])
    return {
        "ok": not errors,
        "required": required_flag,
        "checked": len(items),
        "signed": signed,
        "unsigned": len(items) - signed,
        "errors": errors,
        "items": items,
    }


def status(key: str | None = None, required: bool | None = None) -> dict[str, Any]:
    active_key = signing_key(key)
    return {
        "ok": True,
        "alg": ALG,
        "key_env": KEY_ENV,
        "require_env": REQUIRE_ENV,
        "key_configured": active_key is not None,
        "key_id": key_id(active_key),
        "require_signatures": require_signatures(required),
    }
