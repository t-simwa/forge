from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import ed25519
from .core import ForgeError, atomic_write, canonical, digest, now, read_json, write_json

TRUST_SCHEMA_VERSION = 1
REGISTRY_SCHEMA_VERSION = 1
ALG = "ed25519"
SIGNING_KEY_ENV = "FORGE_EXTENSION_SIGNING_KEY"
TRUST_ENV = "FORGE_EXTENSION_TRUST"
TRUST_REQUIRE_ENV = "FORGE_EXTENSION_TRUST_REQUIRE"
REGISTRY_ENV = "FORGE_EXTENSION_REGISTRY"
REGISTRY_TOKEN_ENV = "FORGE_EXTENSION_REGISTRY_TOKEN"
TRUTHY = {"1", "true", "yes", "on"}
DEFAULT_TIMEOUT = 10.0
MAX_INDEX_BYTES = 2_000_000
MAX_MANIFEST_BYTES = 1_000_000
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
HEX_KEY = re.compile(r"^[0-9a-f]{64}$")
HEX_SIGNATURE = re.compile(r"^[0-9a-f]{128}$")
HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")
IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9._-]{1,80}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9a-z.-]+)?$", re.IGNORECASE)
TRUST_KEYS = {
    "schema_version",
    "keys",
}
TRUST_ENTRY_KEYS = {
    "key_id",
    "public_key",
    "publisher",
    "not_before",
    "expires_at",
    "revoked",
    "revoked_at",
    "revoke_reason",
    "added_at",
}
INDEX_KEYS = {
    "schema_version",
    "name",
    "updated_at",
    "entries",
    "signature",
}
INDEX_ENTRY_KEYS = {
    "id",
    "version",
    "kind",
    "description",
    "publisher",
    "digest",
    "manifest",
    "revoked",
    "revoke_reason",
}
SIGNATURE_KEYS = {"alg", "key_id", "value"}
REGISTRY_KINDS = {"preset", "extension", "workflow", "overlay", "bundle"}


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in TRUTHY


def _public_key_bytes(value: Any, label: str = "public key") -> bytes:
    if not isinstance(value, str) or not HEX_KEY.match(value):
        raise ForgeError(
            f"{label} must be 64 lowercase hex characters (32 bytes)",
            "extension_trust",
        )
    raw = bytes.fromhex(value)
    if not ed25519.is_valid_public_key(raw):
        raise ForgeError(f"{label} is not a valid Ed25519 point", "extension_trust")
    return raw


def _parse_time(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError(f"{label} must be an ISO-8601 timestamp", "extension_trust")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ForgeError(f"{label} must be an ISO-8601 timestamp", "extension_trust") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _key_status(entry: dict[str, Any], at: datetime | None = None) -> str:
    moment = at or datetime.now(UTC)
    if entry.get("revoked") is True:
        return "revoked"
    if entry.get("not_before") and moment < _parse_time(entry["not_before"], "not_before"):
        return "not_yet_valid"
    if entry.get("expires_at") and moment >= _parse_time(entry["expires_at"], "expires_at"):
        return "expired"
    return "active"


def _normalize_trust_entry(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ForgeError("trust store key entries must be objects", "extension_trust")
    unknown = sorted(set(raw) - TRUST_ENTRY_KEYS)
    if unknown:
        raise ForgeError(
            f"trust store key entry has unknown keys: {', '.join(unknown)}",
            "extension_trust",
        )
    public_hex = raw.get("public_key")
    public_bytes = _public_key_bytes(public_hex)
    expected_id = ed25519.key_id(public_bytes)
    provided_id = raw.get("key_id")
    if provided_id is not None and provided_id != expected_id:
        raise ForgeError(
            "trust store key_id does not match the public key fingerprint",
            "extension_trust",
        )
    publisher = raw.get("publisher")
    if not isinstance(publisher, str) or not publisher.strip():
        raise ForgeError(
            "trust store key publisher must be a non-empty string",
            "extension_trust",
        )
    revoked = raw.get("revoked", False)
    if not isinstance(revoked, bool):
        raise ForgeError("trust store revoked must be a boolean", "extension_trust")
    entry: dict[str, Any] = {
        "key_id": expected_id,
        "public_key": str(public_hex),
        "publisher": publisher.strip(),
        "revoked": revoked,
    }
    if raw.get("not_before") is not None:
        _parse_time(raw["not_before"], "not_before")
        entry["not_before"] = str(raw["not_before"])
    if raw.get("expires_at") is not None:
        _parse_time(raw["expires_at"], "expires_at")
        entry["expires_at"] = str(raw["expires_at"])
    if (
        entry.get("not_before")
        and entry.get("expires_at")
        and _parse_time(entry["not_before"], "not_before")
        >= _parse_time(entry["expires_at"], "expires_at")
    ):
        raise ForgeError(
            "trust store key not_before must precede expires_at",
            "extension_trust",
        )
    if raw.get("revoked_at") is not None:
        _parse_time(raw["revoked_at"], "revoked_at")
        entry["revoked_at"] = str(raw["revoked_at"])
    if raw.get("revoke_reason") is not None:
        if not isinstance(raw["revoke_reason"], str):
            raise ForgeError("trust store revoke_reason must be a string", "extension_trust")
        entry["revoke_reason"] = raw["revoke_reason"]
    if raw.get("added_at") is not None:
        _parse_time(raw["added_at"], "added_at")
        entry["added_at"] = str(raw["added_at"])
    return entry


def _validate_store(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ForgeError("extension trust store must be a JSON object", "extension_trust")
    unknown = sorted(set(data) - TRUST_KEYS)
    if unknown:
        raise ForgeError(
            f"extension trust store has unknown keys: {', '.join(unknown)}",
            "extension_trust",
        )
    if data.get("schema_version") != TRUST_SCHEMA_VERSION:
        raise ForgeError("extension trust store schema_version must be 1", "extension_trust")
    raw_keys = data.get("keys")
    if not isinstance(raw_keys, list):
        raise ForgeError("extension trust store keys must be a list", "extension_trust")
    entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_public: set[str] = set()
    for raw in raw_keys:
        entry = _normalize_trust_entry(raw)
        if entry["key_id"] in seen_ids:
            raise ForgeError(f"duplicate trust store key_id: {entry['key_id']}", "extension_trust")
        if entry["public_key"] in seen_public:
            raise ForgeError("duplicate public key in trust store", "extension_trust")
        seen_ids.add(entry["key_id"])
        seen_public.add(entry["public_key"])
        entries.append(entry)
    return {"schema_version": TRUST_SCHEMA_VERSION, "keys": entries}


def _read_store(path: Path) -> dict[str, Any]:
    try:
        data = read_json(path, None)
    except ForgeError as exc:
        raise ForgeError(f"invalid extension trust store: {exc}", "extension_trust") from exc
    return _validate_store(data)


def _default_trust_path(project_root: str | Path | None) -> Path | None:
    if not project_root:
        return None
    return Path(project_root) / ".forge" / "extensions" / "trust.json"


def _resolve_trust_path(
    project_root: str | Path | None, trust_file: str | Path | None
) -> tuple[Path | None, bool]:
    explicit = trust_file or os.environ.get(TRUST_ENV)
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path = path.resolve()
        if not path.is_file():
            raise ForgeError(f"extension trust store not found: {path}", "extension_trust")
        return path, True
    candidate = _default_trust_path(project_root)
    if candidate is not None and candidate.is_file():
        return candidate.resolve(), False
    return None, False


def load_trust_policy(
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
    require_public_key: bool | None = None,
) -> dict[str, Any]:
    path, _explicit = _resolve_trust_path(project_root, trust_file)
    entries = _read_store(path)["keys"] if path is not None else []
    required = bool(require_public_key) or _truthy(os.environ.get(TRUST_REQUIRE_ENV))
    if path is not None:
        required = True
    return {
        "configured": path is not None,
        "path": str(path) if path is not None else None,
        "require_public_key": required,
        "keys": {row["key_id"]: row for row in entries},
        "key_count": len(entries),
    }


def policy_status(
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
    require_public_key: bool | None = None,
) -> dict[str, Any]:
    policy = load_trust_policy(project_root, trust_file, require_public_key)
    rows = []
    for entry in sorted(policy["keys"].values(), key=lambda row: row["key_id"]):
        status = _key_status(entry)
        row = dict(entry)
        row["status"] = status
        rows.append(row)
    return {
        "ok": True,
        "configured": policy["configured"],
        "path": policy["path"],
        "require_public_key": policy["require_public_key"],
        "key_count": policy["key_count"],
        "active_keys": sum(1 for row in rows if row["status"] == "active"),
        "keys": rows,
    }


def verify_signature_block(
    payload: bytes,
    signature: Any,
    policy: dict[str, Any],
    label: str = "extension",
) -> dict[str, Any]:
    if not isinstance(signature, dict):
        raise ForgeError(f"{label} signature format is invalid", "extension_signature")
    unknown = sorted(set(signature) - SIGNATURE_KEYS)
    if unknown:
        raise ForgeError(
            f"{label} signature has unknown keys: {', '.join(unknown)}",
            "extension_signature",
        )
    if signature.get("alg") != ALG:
        raise ForgeError(
            f"{label} signature algorithm is unsupported: {signature.get('alg')}",
            "extension_signature",
        )
    key_id = signature.get("key_id")
    signature_hex = signature.get("value")
    if not isinstance(key_id, str) or not key_id:
        raise ForgeError(f"{label} signature key_id is missing", "extension_signature")
    if not isinstance(signature_hex, str) or not HEX_SIGNATURE.match(signature_hex):
        raise ForgeError(f"{label} signature value is invalid", "extension_signature")
    if not policy.get("configured") or not policy.get("keys"):
        raise ForgeError(
            f"{label} requires an extension trust store with trusted Ed25519 keys",
            "extension_trust",
        )
    entry = policy["keys"].get(key_id)
    if entry is None:
        raise ForgeError(f"{label} signing key is not trusted: {key_id}", "extension_trust")
    status = _key_status(entry)
    if status == "revoked":
        reason = entry.get("revoke_reason") or "no reason recorded"
        raise ForgeError(f"{label} signing key is revoked: {key_id} ({reason})", "extension_trust")
    if status == "expired":
        raise ForgeError(f"{label} signing key is expired: {key_id}", "extension_trust")
    if status == "not_yet_valid":
        raise ForgeError(f"{label} signing key is not yet valid: {key_id}", "extension_trust")
    public_bytes = _public_key_bytes(entry["public_key"])
    if not ed25519.verify(payload, bytes.fromhex(signature_hex), public_bytes):
        raise ForgeError(f"{label} signature is invalid", "extension_signature")
    return {
        "signed": True,
        "trusted": True,
        "alg": ALG,
        "key_id": key_id,
        "publisher": entry["publisher"],
        "key_status": status,
        "trust_path": policy.get("path"),
    }


def verify_signed_document(
    document: dict[str, Any],
    policy: dict[str, Any],
    label: str = "document",
) -> dict[str, Any]:
    signature = document.get("signature")
    if signature is None:
        raise ForgeError(f"{label} signature is required", "extension_signature")
    body = {key: value for key, value in document.items() if key != "signature"}
    return verify_signature_block(canonical(body), signature, policy, label)


def generate_keypair() -> dict[str, Any]:
    seed = secrets.token_bytes(ed25519.SEED_BYTES)
    public = ed25519.public_key_from_seed(seed)
    return {
        "alg": ALG,
        "private_key": seed.hex(),
        "public_key": public.hex(),
        "key_id": ed25519.key_id(public),
    }


def _load_seed_hex(value: str, label: str) -> str:
    text = value.strip()
    if not HEX_KEY.match(text):
        raise ForgeError(
            f"{label} must be 64 lowercase hex characters (32-byte Ed25519 seed)",
            "extension_key",
        )
    return text


def load_private_key(key: str | None = None, key_file: str | Path | None = None) -> str:
    if key_file is not None:
        path = Path(key_file).expanduser()
        if not path.is_file():
            raise ForgeError(f"extension signing key file not found: {path}", "extension_key")
        text = path.read_text(encoding="utf-8").strip()
        if text.startswith("{"):
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ForgeError(
                    f"extension signing key file is not valid JSON: {path}", "extension_key"
                ) from exc
            if not isinstance(data, dict) or not isinstance(data.get("private_key"), str):
                raise ForgeError(
                    f"extension signing key file is missing private_key: {path}",
                    "extension_key",
                )
            text = data["private_key"]
        return _load_seed_hex(text, "extension signing key")
    if key is not None:
        return _load_seed_hex(key, "extension signing key")
    env_value = os.environ.get(SIGNING_KEY_ENV)
    if env_value:
        return _load_seed_hex(env_value, SIGNING_KEY_ENV)
    raise ForgeError(f"ed25519 signing requires a key file or {SIGNING_KEY_ENV}", "extension_key")


def keygen(out: str | Path, force: bool = False) -> dict[str, Any]:
    path = Path(out).expanduser()
    if path.exists() and not force:
        raise ForgeError(
            f"extension key file already exists (pass --force to overwrite): {path}",
            "extension_key",
        )
    pair = generate_keypair()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, pair["private_key"] + "\n")
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return {
        "ok": True,
        "alg": ALG,
        "key_id": pair["key_id"],
        "public_key": pair["public_key"],
        "private_key_file": str(path),
    }


def sign_document(document: dict[str, Any], private_key: str | None = None) -> dict[str, Any]:
    body = {key: value for key, value in document.items() if key != "signature"}
    seed_hex = load_private_key(private_key) if private_key is not None else load_private_key()
    seed = bytes.fromhex(seed_hex)
    public = ed25519.public_key_from_seed(seed)
    signature = ed25519.sign(canonical(body), seed)
    signed = dict(body)
    signed["signature"] = {
        "alg": ALG,
        "key_id": ed25519.key_id(public),
        "value": signature.hex(),
    }
    return signed


def _trust_target(
    project_root: str | Path | None,
    trust_file: str | Path | None,
    *,
    create: bool,
) -> tuple[Path, bool]:
    explicit = trust_file or os.environ.get(TRUST_ENV)
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path = path.resolve()
        if not path.is_file() and not create:
            raise ForgeError(f"extension trust store not found: {path}", "extension_trust")
        return path, True
    candidate = _default_trust_path(project_root)
    if candidate is None:
        raise ForgeError("trust store path requires a project or --trust-file", "extension_trust")
    path = candidate.resolve()
    if create:
        return path, False
    if not path.is_file():
        raise ForgeError(f"extension trust store not found: {path}", "extension_trust")
    return path, False


def trust_list(
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    path, _explicit = _resolve_trust_path(project_root, trust_file)
    if path is None:
        return {
            "ok": True,
            "configured": False,
            "path": None,
            "require_public_key": _truthy(os.environ.get(TRUST_REQUIRE_ENV)),
            "keys": [],
        }
    store = _read_store(path)
    rows = []
    for entry in sorted(store["keys"], key=lambda row: row["key_id"]):
        row = dict(entry)
        row["status"] = _key_status(entry)
        rows.append(row)
    return {
        "ok": True,
        "configured": True,
        "path": str(path),
        "require_public_key": True,
        "keys": rows,
    }


def trust_add(
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
    *,
    public_key: str,
    publisher: str,
    key_id: str | None = None,
    not_before: str | None = None,
    expires_at: str | None = None,
) -> dict[str, Any]:
    path, _explicit = _trust_target(project_root, trust_file, create=True)
    store: dict[str, Any] = (
        _read_store(path) if path.is_file() else {"schema_version": 1, "keys": []}
    )
    public_bytes = _public_key_bytes(public_key)
    derived = ed25519.key_id(public_bytes)
    if key_id is not None and key_id != derived:
        raise ForgeError("key_id does not match the public key fingerprint", "extension_trust")
    if not publisher.strip():
        raise ForgeError("trusted key publisher must be non-empty", "extension_trust")
    if any(row["key_id"] == derived for row in store["keys"]):
        raise ForgeError(f"key is already trusted: {derived}", "extension_trust")
    if any(row["public_key"] == public_key for row in store["keys"]):
        raise ForgeError("public key is already trusted", "extension_trust")
    entry: dict[str, Any] = {
        "key_id": derived,
        "public_key": public_key,
        "publisher": publisher.strip(),
        "revoked": False,
        "added_at": now(),
    }
    if not_before is not None:
        _parse_time(not_before, "not_before")
        entry["not_before"] = not_before
    if expires_at is not None:
        _parse_time(expires_at, "expires_at")
        entry["expires_at"] = expires_at
    candidate = _validate_store({"schema_version": 1, "keys": [*store["keys"], entry]})
    write_json(path, candidate)
    return {"ok": True, "path": str(path), "key": entry, "key_count": len(candidate["keys"])}


def trust_revoke(
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
    *,
    key_id: str,
    reason: str = "",
) -> dict[str, Any]:
    path, _explicit = _trust_target(project_root, trust_file, create=False)
    store = _read_store(path)
    target = next((row for row in store["keys"] if row["key_id"] == key_id), None)
    if target is None:
        raise ForgeError(f"trusted key not found: {key_id}", "extension_trust")
    target["revoked"] = True
    target["revoked_at"] = now()
    target["revoke_reason"] = reason.strip()
    validated = _validate_store(store)
    write_json(path, validated)
    return {"ok": True, "path": str(path), "key": target}


def trust_remove(
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
    *,
    key_id: str,
) -> dict[str, Any]:
    path, _explicit = _trust_target(project_root, trust_file, create=False)
    store = _read_store(path)
    kept = [row for row in store["keys"] if row["key_id"] != key_id]
    if len(kept) == len(store["keys"]):
        raise ForgeError(f"trusted key not found: {key_id}", "extension_trust")
    validated = _validate_store({"schema_version": 1, "keys": kept})
    write_json(path, validated)
    return {"ok": True, "path": str(path), "removed": key_id, "key_count": len(kept)}


def manage_trust(
    action: str,
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
    *,
    public_key: str | None = None,
    publisher: str | None = None,
    key_id: str | None = None,
    expires_at: str | None = None,
    not_before: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    if action in ("list", "status"):
        if action == "status":
            return policy_status(project_root, trust_file)
        return trust_list(project_root, trust_file)
    if action == "add":
        if not public_key:
            raise ForgeError("trust add requires --public-key", "extension_trust")
        if not publisher:
            raise ForgeError("trust add requires --publisher", "extension_trust")
        return trust_add(
            project_root,
            trust_file,
            public_key=public_key,
            publisher=publisher,
            key_id=key_id,
            not_before=not_before,
            expires_at=expires_at,
        )
    if action == "revoke":
        if not key_id:
            raise ForgeError("trust revoke requires --key-id", "extension_trust")
        return trust_revoke(project_root, trust_file, key_id=key_id, reason=reason)
    if action == "remove":
        if not key_id:
            raise ForgeError("trust remove requires --key-id", "extension_trust")
        return trust_remove(project_root, trust_file, key_id=key_id)
    raise ForgeError("trust action must be status, list, add, remove or revoke", "extension_trust")


def _safe_relative(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError(f"{label} must be a non-empty relative path", "extension_registry")
    text = value.strip().replace("\\", "/")
    if (
        "\x00" in text
        or text.startswith("/")
        or re.match(r"^[A-Za-z]:", text)
        or "?" in text
        or "#" in text
    ):
        raise ForgeError(f"{label} must be a safe relative path", "extension_registry")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ForgeError(f"{label} must stay inside the registry", "extension_registry")
    if not re.match(r"^[A-Za-z0-9._/-]+$", "/".join(parts)):
        raise ForgeError(f"{label} contains unsupported characters", "extension_registry")
    return "/".join(parts)


def _safe_registry_url(value: Any, label: str = "registry") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForgeError(f"{label} url is required", "extension_registry")
    text = value.strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise ForgeError(f"{label} url must use http or https", "extension_registry")
    if not parsed.hostname:
        raise ForgeError(f"{label} url is missing a host", "extension_registry")
    if parsed.username is not None or parsed.password is not None:
        raise ForgeError(f"{label} url must not embed credentials", "extension_registry")
    if parsed.query or parsed.fragment:
        raise ForgeError(f"{label} url must not contain a query or fragment", "extension_registry")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ForgeError(f"{label} url has an invalid port", "extension_registry") from exc
    if parsed.scheme == "http" and parsed.hostname.lower() not in LOCAL_HOSTS:
        raise ForgeError(
            f"{label} url must use https unless the host is localhost",
            "extension_registry",
        )
    return text.rstrip("/")


def _registry_source(value: str | None) -> dict[str, Any]:
    raw = value or os.environ.get(REGISTRY_ENV)
    if not raw or not raw.strip():
        raise ForgeError(
            "extension registry requires --registry or FORGE_EXTENSION_REGISTRY",
            "extension_registry",
        )
    text = raw.strip()
    if text.startswith(("http://", "https://")):
        return {"type": "http", "url": _safe_registry_url(text)}
    if "://" in text:
        raise ForgeError("extension registry URL scheme is unsupported", "extension_registry")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    if not path.is_dir():
        raise ForgeError(f"extension registry directory not found: {path}", "extension_registry")
    return {"type": "directory", "path": str(path)}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def _http_get_bytes(url: str, *, max_bytes: int, timeout: float = DEFAULT_TIMEOUT) -> bytes:
    headers = {"User-Agent": "forge-extension-registry/1", "Accept": "application/json"}
    auth_value = os.environ.get(REGISTRY_TOKEN_ENV)
    if auth_value:
        headers["Authorization"] = f"Bearer {auth_value}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            raw = response.read(max_bytes + 1)
            if not (200 <= status < 300):
                raise ForgeError(f"extension registry returned HTTP {status}", "extension_registry")
            if len(raw) > max_bytes:
                raise ForgeError(
                    "extension registry response exceeded size limit", "extension_registry"
                )
            return raw
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(OSError):
            exc.read(4096)
        raise ForgeError(
            f"extension registry returned HTTP {exc.code}", "extension_registry"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ForgeError(
            f"extension registry network error: {str(reason)[:200]}",
            "extension_registry",
        ) from exc


def _registry_read_bytes(
    source: dict[str, Any], relative: str, *, max_bytes: int, timeout: float = DEFAULT_TIMEOUT
) -> bytes:
    safe = _safe_relative(relative, "registry path")
    if source["type"] == "directory":
        base = Path(source["path"]).resolve()
        target = (base / safe).resolve()
        if target != base and base not in target.parents:
            raise ForgeError("registry path escapes the registry directory", "extension_registry")
        if not target.is_file():
            raise ForgeError(f"extension registry file not found: {safe}", "extension_registry")
        if target.stat().st_size > max_bytes:
            raise ForgeError("extension registry file exceeded size limit", "extension_registry")
        return target.read_bytes()
    return _http_get_bytes(f"{source['url']}/{safe}", max_bytes=max_bytes, timeout=timeout)


def _json_bytes(raw: bytes, label: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ForgeError(f"{label} is not valid JSON", "extension_registry") from exc


def _semver_key(version: str) -> tuple[int, int, int, int, str]:
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$", version)
    if not match:
        return (0, 0, 0, 0, version)
    major, minor, patch = (int(match.group(index)) for index in (1, 2, 3))
    prerelease = match.group(4) or ""
    return (major, minor, patch, 1 if not prerelease else 0, prerelease)


def validate_registry_index(
    document: Any,
    *,
    policy: dict[str, Any] | None = None,
    verify: bool = True,
) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ForgeError("extension registry index must be a JSON object", "extension_registry")
    unknown = sorted(set(document) - INDEX_KEYS)
    if unknown:
        raise ForgeError(
            f"extension registry index has unknown keys: {', '.join(unknown)}",
            "extension_registry",
        )
    if document.get("schema_version") != REGISTRY_SCHEMA_VERSION:
        raise ForgeError("extension registry schema_version must be 1", "extension_registry")
    name = document.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ForgeError("extension registry name must be non-empty", "extension_registry")
    if document.get("updated_at") is not None:
        _parse_time(document["updated_at"], "registry updated_at")
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list):
        raise ForgeError("extension registry entries must be a list", "extension_registry")
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_entries:
        if not isinstance(raw, dict):
            raise ForgeError("extension registry entries must be objects", "extension_registry")
        unknown_entry = sorted(set(raw) - INDEX_ENTRY_KEYS)
        if unknown_entry:
            raise ForgeError(
                f"extension registry entry has unknown keys: {', '.join(unknown_entry)}",
                "extension_registry",
            )
        identifier = raw.get("id")
        version = raw.get("version")
        digest_value = raw.get("digest")
        if not isinstance(identifier, str) or not IDENTIFIER.match(identifier):
            raise ForgeError("extension registry id is invalid", "extension_registry")
        if not isinstance(version, str) or not VERSION.match(version):
            raise ForgeError("extension registry version is invalid", "extension_registry")
        if not isinstance(digest_value, str) or not HEX_DIGEST.match(digest_value):
            raise ForgeError("extension registry digest is invalid", "extension_registry")
        key = (identifier, version)
        if key in seen:
            raise ForgeError(
                f"duplicate extension registry entry: {identifier}@{version}",
                "extension_registry",
            )
        seen.add(key)
        revoked = raw.get("revoked", False)
        if not isinstance(revoked, bool):
            raise ForgeError("extension registry revoked must be a boolean", "extension_registry")
        entry: dict[str, Any] = {
            "id": identifier,
            "version": version,
            "digest": digest_value,
            "manifest": _safe_relative(raw.get("manifest"), "registry manifest path"),
            "revoked": revoked,
        }
        for field in ("kind", "description", "publisher", "revoke_reason"):
            if raw.get(field) is not None:
                if not isinstance(raw[field], str):
                    raise ForgeError(
                        f"extension registry {field} must be a string", "extension_registry"
                    )
                entry[field] = raw[field]
        if entry.get("kind") is not None and entry["kind"] not in REGISTRY_KINDS:
            raise ForgeError("extension registry kind is invalid", "extension_registry")
        entries.append(entry)
    signature_info: dict[str, Any] | None = None
    if verify:
        active_policy = policy or load_trust_policy()
        signature_info = verify_signed_document(document, active_policy, "extension registry index")
    return {
        "ok": True,
        "name": name.strip(),
        "updated_at": document.get("updated_at"),
        "entries": entries,
        "signature": signature_info,
    }


def load_registry_index(
    registry: str | None = None,
    *,
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    source = _registry_source(registry)
    policy = load_trust_policy(project_root, trust_file)
    raw = _registry_read_bytes(source, "index.json", max_bytes=MAX_INDEX_BYTES)
    document = _json_bytes(raw, "extension registry index")
    validated = validate_registry_index(document, policy=policy, verify=True)
    return {
        "source": source,
        "registry": registry or os.environ.get(REGISTRY_ENV),
        "document": document,
        "name": validated["name"],
        "updated_at": validated["updated_at"],
        "entries": validated["entries"],
        "signature": validated["signature"],
    }


def _select_registry_entry(
    entries: list[dict[str, Any]], identifier: str, version: str | None = None
) -> dict[str, Any]:
    matches = [row for row in entries if row["id"] == identifier]
    if not matches:
        raise ForgeError(f"extension not found in registry: {identifier}", "extension_registry")
    if version is not None:
        matches = [row for row in matches if row["version"] == version]
        if not matches:
            raise ForgeError(
                f"extension version not found in registry: {identifier}@{version}",
                "extension_registry",
            )
    else:
        available = [row for row in matches if not row.get("revoked")]
        if not available:
            raise ForgeError(
                f"all registry versions are revoked: {identifier}", "extension_registry"
            )
        matches = available
    selected = max(matches, key=lambda row: _semver_key(row["version"]))
    if selected.get("revoked"):
        reason = selected.get("revoke_reason") or "no reason recorded"
        raise ForgeError(
            f"extension version is revoked: {identifier}@{selected['version']} ({reason})",
            "extension_registry",
        )
    return selected


def registry_list(
    registry: str | None = None,
    *,
    query: str | None = None,
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    loaded = load_registry_index(registry, project_root=project_root, trust_file=trust_file)
    rows = []
    needle = (query or "").strip().lower()
    for entry in loaded["entries"]:
        haystack = " ".join(
            str(entry.get(field) or "")
            for field in ("id", "version", "kind", "description", "publisher")
        ).lower()
        if needle and needle not in haystack:
            continue
        rows.append({key: value for key, value in entry.items() if key != "manifest"})
    rows.sort(key=lambda row: (row["id"], _semver_key(row["version"])))
    return {
        "ok": True,
        "registry": loaded["registry"],
        "name": loaded["name"],
        "signature": loaded["signature"],
        "count": len(rows),
        "entries": rows,
    }


def registry_show(
    identifier: str,
    version: str | None = None,
    *,
    registry: str | None = None,
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    loaded = load_registry_index(registry, project_root=project_root, trust_file=trust_file)
    entry = _select_registry_entry(loaded["entries"], identifier, version)
    visible = {key: value for key, value in entry.items() if key != "manifest"}
    visible["manifest"] = entry["manifest"]
    return {
        "ok": True,
        "registry": loaded["registry"],
        "name": loaded["name"],
        "signature": loaded["signature"],
        "entry": visible,
    }


def registry_verify(
    registry: str | None = None,
    *,
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    loaded = load_registry_index(registry, project_root=project_root, trust_file=trust_file)
    identifiers = sorted({row["id"] for row in loaded["entries"]})
    revoked = sum(1 for row in loaded["entries"] if row.get("revoked"))
    return {
        "ok": True,
        "registry": loaded["registry"],
        "name": loaded["name"],
        "updated_at": loaded["updated_at"],
        "signature": loaded["signature"],
        "entries": len(loaded["entries"]),
        "extensions": len(identifiers),
        "revoked_versions": revoked,
        "manifests_verified": False,
    }


def fetch_registry_manifest(
    registry: str | None,
    identifier: str,
    version: str | None = None,
    *,
    project_root: str | Path | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    loaded = load_registry_index(registry, project_root=project_root, trust_file=trust_file)
    entry = _select_registry_entry(loaded["entries"], identifier, version)
    source = loaded["source"]
    raw = _registry_read_bytes(source, entry["manifest"], max_bytes=MAX_MANIFEST_BYTES)
    manifest = _json_bytes(raw, "registry extension manifest")
    if not isinstance(manifest, dict):
        raise ForgeError("registry extension manifest must be a JSON object", "extension_registry")
    actual_digest = digest(manifest)
    if actual_digest != entry["digest"]:
        raise ForgeError(
            f"registry manifest digest mismatch for {identifier}@{entry['version']}",
            "extension_registry",
        )
    if manifest.get("id") != entry["id"] or manifest.get("version") != entry["version"]:
        raise ForgeError(
            f"registry manifest identity does not match index entry: {identifier}@{entry['version']}",
            "extension_registry",
        )
    policy = load_trust_policy(project_root, trust_file)
    signature = manifest.get("signature")
    if signature is None:
        raise ForgeError("extension signature is required", "extension_signature")
    signature_info = verify_signature_block(
        canonical({key: value for key, value in manifest.items() if key != "signature"}),
        signature,
        policy,
        "extension",
    )
    if source["type"] == "directory":
        source_url = str((Path(source["path"]) / entry["manifest"]).resolve())
    else:
        source_url = f"{source['url']}/{entry['manifest']}"
    return {
        "ok": True,
        "registry": loaded["registry"],
        "registry_name": loaded["name"],
        "entry": entry,
        "manifest": manifest,
        "signature": signature_info,
        "source": source_url,
        "manifest_path": entry["manifest"],
        "digest": actual_digest,
    }


def sign_registry_index_file(
    path: str | Path,
    *,
    key_file: str | Path | None = None,
    key: str | None = None,
    out: str | Path | None = None,
) -> dict[str, Any]:
    source = Path(path).expanduser()
    if not source.is_file():
        raise ForgeError(f"extension registry index file not found: {source}", "extension_registry")
    document = read_json(source, None)
    body = (
        {k: v for k, v in document.items() if k != "signature"}
        if isinstance(document, dict)
        else document
    )
    validate_registry_index(body, verify=False)
    seed_hex = load_private_key(key=key, key_file=key_file)
    signed = sign_document(document, seed_hex)
    target = Path(out).expanduser() if out else source
    write_json(target, signed)
    return {
        "ok": True,
        "path": str(target),
        "key_id": signed["signature"]["key_id"],
        "signature": signed["signature"],
    }


def render(result: dict[str, Any], action: str) -> str:
    if action == "trust":
        keys = result.get("keys") or []
        lines = [
            f"extension trust: configured={'yes' if result.get('configured') else 'no'} "
            f"keys={result.get('key_count', len(keys))}"
        ]
        for row in keys:
            lines.append(
                f"- {row.get('key_id')} {row.get('publisher')} [{row.get('status', 'active')}]"
            )
        return "\n".join(lines)
    if action == "registry":
        entries = result.get("entries") or []
        lines = [f"extension registry: {result.get('name', result.get('registry', ''))}"]
        if "entry" in result:
            row = result["entry"]
            lines.append(f"- {row.get('id')}@{row.get('version')} {row.get('digest')}")
        else:
            lines.append(f"- entries: {result.get('count', result.get('entries', len(entries)))}")
        return "\n".join(lines)
    return str(result)
