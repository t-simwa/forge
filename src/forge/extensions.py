from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path
from typing import Any

from . import ed25519, plugin_trust
from .core import ForgeError, canonical, digest, new_id, now, read_json, write_json
from .lifecycle import STAGE_BY_ID

KINDS = ("preset", "extension", "workflow", "overlay", "bundle")
LAYERS = {"preset": 0, "extension": 1, "workflow": 2, "overlay": 3, "bundle": 4}
MANIFEST_KEYS = {
    "schema_version",
    "id",
    "name",
    "version",
    "kind",
    "description",
    "requires",
    "tools",
    "permissions",
    "artifacts",
    "evidence",
    "gates",
    "settings",
    "signature",
}
REQUIRED_KEYS = {
    "schema_version",
    "id",
    "name",
    "version",
    "kind",
    "description",
    "tools",
    "permissions",
    "artifacts",
    "evidence",
    "gates",
}
WEAKEN_KEYS = {"remove", "disable", "allow_missing", "optional", "waive", "weaken", "skip"}
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,80}$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9a-z.-]+)?$", re.IGNORECASE)


def _key(key: str | None = None) -> str:
    value = key or os.environ.get("FORGE_EXTENSION_KEY") or ""
    if not value:
        raise ForgeError(
            "extension signature operations require FORGE_EXTENSION_KEY", "extension_signature"
        )
    return value


def _payload(manifest: dict[str, Any]) -> bytes:
    return canonical({k: v for k, v in manifest.items() if k != "signature"})


def sign_value(manifest: dict[str, Any], key: str | None = None) -> str:
    return hmac.new(_key(key).encode("utf-8"), _payload(manifest), hashlib.sha256).hexdigest()


def _verify_signature(
    manifest: dict[str, Any],
    required: bool,
    key: str | None = None,
    trust_file: str | Path | None = None,
    project_root: str | Path | None = None,
) -> dict[str, Any]:
    policy = plugin_trust.load_trust_policy(project_root, trust_file)
    signature = manifest.get("signature")
    if signature is None:
        if policy["require_public_key"] or required:
            raise ForgeError("extension signature is required", "extension_signature")
        return {
            "signed": False,
            "trusted": False,
            "alg": None,
            "key_id": None,
            "publisher": None,
        }
    if not isinstance(signature, dict):
        raise ForgeError("unsupported extension signature format", "extension_signature")
    algorithm = signature.get("alg")
    if algorithm == plugin_trust.ALG:
        return plugin_trust.verify_signature_block(
            _payload(manifest), signature, policy, "extension"
        )
    if algorithm != "hmac-sha256":
        raise ForgeError("unsupported extension signature format", "extension_signature")
    if policy["require_public_key"]:
        raise ForgeError("extension trust policy requires an ed25519 signature", "extension_trust")
    expected = sign_value(manifest, key)
    if not hmac.compare_digest(str(signature.get("value") or ""), expected):
        raise ForgeError("extension signature is invalid", "extension_signature")
    return {
        "signed": True,
        "trusted": False,
        "alg": "hmac-sha256",
        "key_id": None,
        "publisher": None,
    }


def _string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(row, str) and row for row in value):
        raise ForgeError(f"{field} must be a list of non-empty strings", "extension_config")
    return value


def _stage(value: Any, field: str) -> str:
    stage = str(value or "")
    if stage not in STAGE_BY_ID:
        raise ForgeError(f"{field} references unknown stage: {stage}", "extension_config")
    return stage


def _relative_path(value: str) -> str:
    if not value.strip():
        raise ForgeError("extension artifact path is required", "extension_config")
    path = Path(value)
    normalized = path.as_posix()
    if path.is_absolute() or ".." in path.parts or normalized in ("", "."):
        raise ForgeError("extension artifact paths must be relative", "extension_config")
    return normalized


def validate_manifest(
    manifest: Any,
    require_signature: bool = False,
    key: str | None = None,
    trust_file: str | Path | None = None,
    project_root: str | Path | None = None,
    verify_signature: bool = True,
) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise ForgeError("extension manifest must be a JSON object", "extension_config")
    unknown = sorted(set(manifest) - MANIFEST_KEYS)
    if unknown:
        raise ForgeError(
            f"unknown extension manifest keys: {', '.join(unknown)}", "extension_config"
        )
    missing = sorted(REQUIRED_KEYS - set(manifest))
    if missing:
        raise ForgeError(f"extension manifest is missing: {', '.join(missing)}", "extension_config")
    if manifest.get("schema_version") != 1:
        raise ForgeError("extension schema_version must be 1", "extension_config")
    identifier = str(manifest.get("id") or "")
    if not ID_PATTERN.match(identifier):
        raise ForgeError(
            "extension id must use lowercase letters, digits, dot, dash or underscore",
            "extension_config",
        )
    version = str(manifest.get("version") or "")
    if not VERSION_PATTERN.match(version):
        raise ForgeError("extension version must be semantic, e.g. 1.0.0", "extension_config")
    kind = str(manifest.get("kind") or "")
    if kind not in KINDS:
        raise ForgeError(f"extension kind must be one of: {', '.join(KINDS)}", "extension_config")
    for field in ("name", "description"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ForgeError(f"extension {field} must be a non-empty string", "extension_config")
    _string_list(manifest.get("requires") or [], "requires")
    tools = manifest.get("tools")
    if not isinstance(tools, list) or not all(
        isinstance(row, str) or (isinstance(row, dict) and isinstance(row.get("name"), str))
        for row in tools
    ):
        raise ForgeError("tools must declare strings or objects with name", "extension_config")
    permissions = manifest.get("permissions")
    if not isinstance(permissions, dict):
        raise ForgeError("permissions must be a JSON object", "extension_config")
    for name, values in permissions.items():
        if not isinstance(name, str) or not isinstance(values, list):
            raise ForgeError("permission entries must be lists", "extension_config")
        if not all(isinstance(row, str) for row in values):
            raise ForgeError("permission values must be strings", "extension_config")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise ForgeError("artifacts must be a list", "extension_config")
    declared_artifacts: set[tuple[str, str]] = set()
    for row in artifacts:
        if not isinstance(row, dict):
            raise ForgeError("artifact declarations must be objects", "extension_config")
        stage = _stage(row.get("stage"), "artifact")
        path = _relative_path(str(row.get("path") or ""))
        if not path:
            raise ForgeError("artifact path is required", "extension_config")
        declared_artifacts.add((stage, path))
    evidence = manifest.get("evidence")
    if not isinstance(evidence, list):
        raise ForgeError("evidence must be a list", "extension_config")
    declared_evidence: set[tuple[str, str]] = set()
    for row in evidence:
        if not isinstance(row, dict):
            raise ForgeError("evidence declarations must be objects", "extension_config")
        stage = _stage(row.get("stage"), "evidence")
        kind = str(row.get("kind") or "")
        if not kind:
            raise ForgeError("evidence kind is required", "extension_config")
        declared_evidence.add((stage, kind))
    gates = manifest.get("gates")
    if not isinstance(gates, list):
        raise ForgeError("gates must be a list", "extension_config")
    for row in gates:
        if not isinstance(row, dict):
            raise ForgeError("gate declarations must be objects", "extension_config")
        _stage(row.get("stage"), "gate")
        weakening = sorted(WEAKEN_KEYS.intersection(row))
        if weakening:
            raise ForgeError(
                f"extension may not weaken a gate: {', '.join(weakening)}", "gate_weakening"
            )
        unknown_gate = sorted(set(row) - {"stage", "required_artifacts", "required_evidence"})
        if unknown_gate:
            raise ForgeError(f"unknown gate keys: {', '.join(unknown_gate)}", "extension_config")
        for path in _string_list(row.get("required_artifacts") or [], "required_artifacts"):
            _relative_path(path)
        _string_list(row.get("required_evidence") or [], "required_evidence")
    settings = manifest.get("settings", {})
    if not isinstance(settings, dict):
        raise ForgeError("settings must be a JSON object", "extension_config")
    if verify_signature:
        signature_info = _verify_signature(
            manifest,
            require_signature,
            key,
            trust_file=trust_file,
            project_root=project_root,
        )
    else:
        signature_info = {
            "signed": False,
            "trusted": False,
            "alg": None,
            "key_id": None,
            "publisher": None,
        }
    return {
        "ok": True,
        "id": identifier,
        "name": manifest["name"],
        "version": version,
        "kind": kind,
        "signed": signature_info["signed"],
        "trusted": signature_info.get("trusted", False),
        "signature_alg": signature_info.get("alg"),
        "key_id": signature_info.get("key_id"),
        "publisher": signature_info.get("publisher"),
        "digest": digest({k: v for k, v in manifest.items() if k != "signature"}),
        "artifacts": len(declared_artifacts),
        "evidence": len(declared_evidence),
        "gates": len(gates),
    }


def load_manifest(
    path: Path,
    require_signature: bool = False,
    key: str | None = None,
    trust_file: str | Path | None = None,
    project_root: str | Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = read_json(path, None)
    return manifest, validate_manifest(
        manifest,
        require_signature,
        key,
        trust_file=trust_file,
        project_root=project_root,
    )


def sign_file(
    path: Path,
    key: str | None = None,
    key_file: str | Path | None = None,
    algorithm: str | None = None,
    trust_file: str | Path | None = None,
    project_root: str | Path | None = None,
) -> dict[str, Any]:
    manifest = read_json(path, None)
    if isinstance(manifest, dict):
        manifest.pop("signature", None)
    validate_manifest(manifest, False, key, verify_signature=False)
    chosen = algorithm
    if chosen is None:
        if key_file is not None or os.environ.get(plugin_trust.SIGNING_KEY_ENV):
            chosen = plugin_trust.ALG
        else:
            chosen = "hmac-sha256"
    public = b""
    if chosen == plugin_trust.ALG:
        seed_value = key if algorithm == plugin_trust.ALG and key_file is None else None
        seed_hex = plugin_trust.load_private_key(key=seed_value, key_file=key_file)
        seed = bytes.fromhex(seed_hex)
        public = ed25519.public_key_from_seed(seed)
        signature = ed25519.sign(_payload(manifest), seed)
        manifest["signature"] = {
            "alg": plugin_trust.ALG,
            "key_id": ed25519.key_id(public),
            "value": signature.hex(),
        }
        policy = plugin_trust.load_trust_policy(project_root, trust_file)
        if policy["configured"] or policy["require_public_key"]:
            validate_manifest(
                manifest,
                True,
                key,
                trust_file=trust_file,
                project_root=project_root,
            )
        elif not ed25519.verify(_payload(manifest), signature, public):
            raise ForgeError("extension signature is invalid", "extension_signature")
    elif chosen == "hmac-sha256":
        policy = plugin_trust.load_trust_policy(project_root, trust_file)
        if policy["configured"] or policy["require_public_key"]:
            raise ForgeError(
                "extension trust policy requires an ed25519 signature", "extension_trust"
            )
        manifest["signature"] = {"alg": "hmac-sha256", "value": sign_value(manifest, key)}
        validate_manifest(manifest, True, key)
    else:
        raise ForgeError(
            "extension signature algorithm must be hmac-sha256 or ed25519",
            "extension_signature",
        )
    write_json(path, manifest)
    result: dict[str, Any] = {
        "ok": True,
        "path": str(path),
        "signature": manifest["signature"],
        "alg": manifest["signature"]["alg"],
    }
    if manifest["signature"]["alg"] == plugin_trust.ALG:
        result["key_id"] = manifest["signature"]["key_id"]
        result["public_key"] = public.hex()
    return result


def _roots(project: dict[str, Any] | None, path: Path | None) -> list[Path]:
    if path:
        return [path]
    roots: list[Path] = []
    if project:
        roots.append(Path(project["root"]) / ".forge" / "extensions" / "catalog")
    home = os.environ.get("FORGE_EXTENSION_HOME")
    if home:
        roots.append(Path(home))
    roots.append(Path.cwd() / "extensions")
    return roots


def catalog(
    project: dict[str, Any] | None = None,
    path: Path | None = None,
    require_signature: bool = False,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    seen: set[Path] = set()
    project_root = project["root"] if project else None
    for root in _roots(project, path):
        if root.is_file() and root.suffix == ".json":
            paths = [root]
        elif root.exists():
            paths = sorted(root.rglob("*.json"))
        else:
            continue
        for manifest_path in paths:
            resolved = manifest_path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                manifest, info = load_manifest(
                    manifest_path,
                    require_signature,
                    trust_file=trust_file,
                    project_root=project_root,
                )
                entries.append(
                    {
                        "path": str(manifest_path),
                        "ok": True,
                        **info,
                        "description": manifest["description"],
                    }
                )
            except ForgeError as exc:
                entries.append(
                    {"path": str(manifest_path), "ok": False, "error": str(exc), "code": exc.code}
                )
    return {
        "ok": all(row["ok"] for row in entries),
        "entries": sorted(entries, key=lambda row: (row.get("id") or "", row["path"])),
    }


def _requirements(manifests: list[dict[str, Any]]) -> dict[str, dict[str, list[str]]]:
    requirements: dict[str, dict[str, set[str]]] = {}
    for manifest in sorted(
        manifests, key=lambda row: (LAYERS[row["kind"]], row["id"], row["version"])
    ):
        for row in manifest.get("artifacts") or []:
            bucket = requirements.setdefault(
                row["stage"], {"required_artifacts": set(), "required_evidence": set()}
            )
            bucket["required_artifacts"].add(_relative_path(str(row["path"])))
        for row in manifest.get("evidence") or []:
            bucket = requirements.setdefault(
                row["stage"], {"required_artifacts": set(), "required_evidence": set()}
            )
            bucket["required_evidence"].add(str(row["kind"]))
        for row in manifest.get("gates") or []:
            bucket = requirements.setdefault(
                row["stage"], {"required_artifacts": set(), "required_evidence": set()}
            )
            for path in row.get("required_artifacts") or []:
                bucket["required_artifacts"].add(_relative_path(str(path)))
            for kind in row.get("required_evidence") or []:
                bucket["required_evidence"].add(str(kind))
    return {
        stage: {
            "required_artifacts": sorted(values["required_artifacts"]),
            "required_evidence": sorted(values["required_evidence"]),
        }
        for stage, values in sorted(requirements.items())
    }


def _installed(project: dict[str, Any]) -> list[dict[str, Any]]:
    return project.setdefault("extensions", {}).setdefault("installed", [])


def _load_installed(
    project: dict[str, Any],
    verify_signatures: bool = True,
    trust_file: str | Path | None = None,
) -> list[dict[str, Any]]:
    root = Path(project["root"])
    manifests = []
    for record in _installed(project):
        path = root / str(record.get("path") or "")
        if not path.is_file():
            raise ForgeError(
                f"installed extension file is missing: {record.get('id')}", "extension_missing"
            )
        manifest = read_json(path, None)
        actual = digest({k: v for k, v in manifest.items() if k != "signature"})
        if actual != record.get("digest"):
            raise ForgeError(
                f"installed extension was modified: {record.get('id')}", "extension_tampered"
            )
        if verify_signatures:
            validate_manifest(
                manifest,
                False,
                project_root=project["root"],
                trust_file=trust_file,
            )
        manifests.append(manifest)
    return manifests


def _settings(manifests: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for manifest in sorted(
        manifests, key=lambda row: (LAYERS[row["kind"]], row["id"], row["version"])
    ):
        for key, value in (manifest.get("settings") or {}).items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = {**result[key], **value}
            else:
                result[key] = value
    return result


def _apply(project: dict[str, Any], manifests: list[dict[str, Any]]) -> dict[str, Any]:
    data = project.setdefault("extensions", {})
    data["requirements"] = _requirements(manifests)
    data["settings"] = _settings(manifests)
    data["composed_at"] = now()
    return data


def apply(project: dict[str, Any]) -> dict[str, Any]:
    return _apply(project, _load_installed(project))


def _source(catalog_data: dict[str, Any] | None, source: str) -> tuple[dict[str, Any], Path]:
    path = Path(source)
    if path.is_file():
        manifest = read_json(path, None)
        return manifest, path
    if catalog_data:
        matches = [
            row for row in catalog_data["entries"] if row.get("ok") and row.get("id") == source
        ]
        if len(matches) == 1:
            selected = Path(matches[0]["path"])
            return read_json(selected, None), selected
        if len(matches) > 1:
            raise ForgeError(f"extension id is ambiguous: {source}", "extension_source")
    raise ForgeError(f"extension manifest not found: {source}", "extension_source")


def _history(project: dict[str, Any], action: str, identifier: str) -> None:
    data = project.setdefault("extensions", {})
    data.setdefault("history", []).append(
        {"id": new_id("ext"), "action": action, "extension": identifier, "at": now()}
    )


def _install_manifest(
    project: dict[str, Any],
    manifest: dict[str, Any],
    source_label: str,
    require_signature: bool,
    key: str | None,
    trust_file: str | Path | None = None,
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    info = validate_manifest(
        manifest,
        require_signature,
        key,
        trust_file=trust_file,
        project_root=project["root"],
    )
    old = _load_installed(project, trust_file=trust_file)
    proposed = [row for row in old if row.get("id") != info["id"]] + [manifest]
    identifiers = {row["id"] for row in proposed}
    if info["id"] in (manifest.get("requires") or []):
        raise ForgeError("extension may not require itself", "extension_dependency")
    for dependency in manifest.get("requires") or []:
        if dependency not in identifiers:
            raise ForgeError(
                f"extension requires missing dependency: {dependency}", "extension_dependency"
            )
    before = _requirements(old)
    after = _requirements(proposed)
    for stage, requirements in before.items():
        for kind in ("required_artifacts", "required_evidence"):
            removed = set(requirements[kind]) - set(after.get(stage, {}).get(kind, []))
            if removed:
                raise ForgeError(
                    f"extension change would weaken {stage} gate: {', '.join(sorted(removed))}",
                    "gate_weakening",
                )
    directory = Path(project["root"]) / ".forge" / "extensions"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{info['id']}.json"
    write_json(target, manifest)
    record = {
        "id": info["id"],
        "name": info["name"],
        "version": info["version"],
        "kind": info["kind"],
        "digest": info["digest"],
        "signed": info["signed"],
        "trusted": info.get("trusted", False),
        "signature_alg": info.get("signature_alg"),
        "key_id": info.get("key_id"),
        "publisher": info.get("publisher"),
        "path": target.relative_to(Path(project["root"])).as_posix(),
        "source": source_label,
        "installed_at": now(),
    }
    if registry is not None:
        record["registry"] = registry
    installed = _installed(project)
    existing = next((row for row in installed if row.get("id") == info["id"]), None)
    if existing is None:
        installed.append(record)
    else:
        existing.update(record)
    _history(project, "install", info["id"])
    _apply(project, _load_installed(project, trust_file=trust_file))
    return {"ok": True, "manifest": info, "record": record}


def install(
    project: dict[str, Any],
    source: str,
    require_signature: bool = False,
    key: str | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    require_signature = require_signature or os.environ.get(
        "FORGE_EXTENSION_REQUIRE_SIGNATURE"
    ) in ("1", "true", "yes")
    catalog_data = catalog(project, trust_file=trust_file)
    manifest, source_path = _source(catalog_data, source)
    return _install_manifest(
        project,
        manifest,
        str(source_path),
        require_signature,
        key,
        trust_file=trust_file,
    )


def install_from_registry(
    project: dict[str, Any],
    registry: str,
    identifier: str,
    version: str | None = None,
    key: str | None = None,
    trust_file: str | Path | None = None,
) -> dict[str, Any]:
    fetched = plugin_trust.fetch_registry_manifest(
        registry,
        identifier,
        version,
        project_root=project["root"],
        trust_file=trust_file,
    )
    entry = fetched["entry"]
    registry_info = {
        "registry": fetched["registry"],
        "name": fetched["registry_name"],
        "manifest": fetched["manifest_path"],
        "digest": fetched["digest"],
        "version": entry["version"],
        "signature": fetched["signature"],
    }
    result = _install_manifest(
        project,
        fetched["manifest"],
        fetched["source"],
        True,
        key,
        trust_file=trust_file,
        registry=registry_info,
    )
    result["registry"] = registry_info
    return result


def remove(project: dict[str, Any], identifier: str, force: bool = False) -> dict[str, Any]:
    if not force:
        raise ForgeError(
            "removing an extension can weaken a gate; pass --force to record the decision",
            "gate_weakening",
        )
    installed = _installed(project)
    kept = [row for row in installed if row.get("id") != identifier]
    if len(kept) == len(installed):
        raise ForgeError(f"extension is not installed: {identifier}", "extension_missing")
    dependency = next(
        (
            row.get("id")
            for row in _load_installed(project, verify_signatures=False)
            if row.get("id") != identifier and identifier in (row.get("requires") or [])
        ),
        None,
    )
    if dependency:
        raise ForgeError(f"extension is required by {dependency}", "extension_dependency")
    installed[:] = kept
    _history(project, "remove", identifier)
    _apply(project, _load_installed(project))
    return {"ok": True, "removed": identifier}


def audit(project: dict[str, Any], stage: str) -> dict[str, Any]:
    data = project.get("extensions") or {}
    requirements = (data.get("requirements") or {}).get(stage) or {}
    state = (project.get("stages") or {}).get(stage) or {}
    evidence = {
        str(row.get("kind"))
        for row in state.get("evidence") or []
        if int(row.get("exit_code", 1)) == 0
    }
    blockers: list[str] = []
    try:
        _load_installed(project)
    except ForgeError as exc:
        blockers.append(f"installed extension verification failed: {exc}")
    for path in requirements.get("required_artifacts") or []:
        if not (Path(project["root"]) / path).is_file():
            blockers.append(f"extension requires artifact: {path}")
    for kind in requirements.get("required_evidence") or []:
        if kind not in evidence:
            blockers.append(f"extension requires evidence: {kind}")
    return {
        "ok": not blockers,
        "stage": stage,
        "requirements": requirements,
        "blockers": blockers,
    }


def status(project: dict[str, Any]) -> dict[str, Any]:
    data = project.get("extensions") or {}
    try:
        trust = plugin_trust.policy_status(project_root=project["root"])
    except ForgeError as exc:
        trust = {"ok": False, "error": str(exc), "code": exc.code}
    return {
        "installed": data.get("installed") or [],
        "requirements": data.get("requirements") or {},
        "settings": data.get("settings") or {},
        "history": data.get("history") or [],
        "trust": trust,
        "composed_at": data.get("composed_at"),
    }
