from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import artifacts, ed25519, extensions, plugin_trust
from forge.core import ForgeError, digest, now, read_json


def _manifest(
    identifier: str = "acme.performance", version: str = "1.0.0", **overrides: Any
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": identifier,
        "name": "Performance pack",
        "version": version,
        "kind": "extension",
        "description": "Adds performance evidence to the build gate.",
        "requires": [],
        "tools": [],
        "permissions": {"commands": []},
        "artifacts": [{"stage": "build", "path": ".forge/performance/report.json"}],
        "evidence": [{"stage": "build", "kind": "performance"}],
        "gates": [],
        "settings": {},
    }
    manifest.update(overrides)
    return manifest


def _project(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / ".forge" / "extensions" / "catalog").mkdir(parents=True)
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    return {
        "id": "prj_plugin_trust",
        "slug": "plugin-trust",
        "name": "Plugin Trust",
        "root": str(tmp_path),
        "profile": "standard",
        "current_stage": "build",
        "stage": "build",
        "stages": {"build": {"status": "active", "evidence": []}},
        "delivery": {"tasks": [{"id": "task_1", "status": "complete"}]},
        "extensions": {"installed": [], "requirements": {}, "settings": {}, "history": []},
    }


def _write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _keypair(tmp_path: Path, name: str = "publisher") -> tuple[dict[str, str], Path]:
    pair = plugin_trust.generate_keypair()
    key_file = tmp_path / f"{name}.key"
    key_file.write_text(pair["private_key"] + "\n", encoding="utf-8")
    return pair, key_file


def _trust_project(root: Path, pair: dict[str, str], **extra: Any) -> str:
    result = plugin_trust.trust_add(
        root,
        public_key=pair["public_key"],
        publisher=str(extra.pop("publisher", "Acme")),
        **extra,
    )
    return str(result["key"]["key_id"])


def _sign_manifest(
    path: Path, key_file: Path, *, project_root: Path | None = None, **kwargs: Any
) -> dict[str, Any]:
    extensions.sign_file(path, key_file=key_file, project_root=project_root, **kwargs)
    return read_json(path, None)


class RegistryServer:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.calls: list[dict[str, Any]] = []
        self.redirect: set[str] = set()
        self.missing: set[str] = set()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, status: int, body: bytes = b"") -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self) -> None:
                owner.calls.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                    }
                )
                if self.path in owner.redirect:
                    self.send_response(302)
                    self.send_header("Location", owner.url + "/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path in owner.missing:
                    self._send(404, b"not found")
                    return
                raw = owner.files.get(self.path)
                if raw is None:
                    self._send(404, b"not found")
                else:
                    self._send(200, raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def registry_server():
    server = RegistryServer()
    try:
        yield server
    finally:
        server.close()


def _build_registry(
    directory: Path,
    project_root: Path,
    key_file: Path,
    entries: list[dict[str, Any]],
    *,
    sign: bool = True,
    index_name: str = "forge-test-registry",
    manifest_trust_root: Path | None = None,
) -> Path:
    trust_root = project_root if manifest_trust_root is None else manifest_trust_root
    directory.mkdir(parents=True, exist_ok=True)
    manifest_rows = []
    for spec in entries:
        identifier = str(spec["id"])
        version = str(spec.get("version", "1.0.0"))
        manifest = _manifest(
            identifier,
            version,
            **{
                key: value
                for key, value in spec.items()
                if key not in {"id", "version", "entry_extra"}
            },
        )
        relative = f"manifests/{identifier}-{version}.json"
        manifest_path = directory / relative
        _write_json(manifest_path, manifest)
        _sign_manifest(manifest_path, key_file, project_root=trust_root)
        signed_manifest = read_json(manifest_path, None)
        row: dict[str, Any] = {
            "id": identifier,
            "version": version,
            "digest": digest(signed_manifest),
            "manifest": relative,
        }
        row.update(spec.get("entry_extra") or {})
        manifest_rows.append(row)
    index = {
        "schema_version": 1,
        "name": index_name,
        "updated_at": now(),
        "entries": manifest_rows,
    }
    index_path = directory / "index.json"
    _write_json(index_path, index)
    if sign:
        plugin_trust.sign_registry_index_file(index_path, key_file=key_file)
    return directory


def test_ed25519_rfc8032_vectors_and_tamper_rejection() -> None:
    vectors = [
        (
            "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
            "",
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
        ),
        (
            "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
            "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
            "72",
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
        ),
        (
            "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
            "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
            "af82",
            "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
            "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
        ),
    ]
    for seed_hex, public_hex, message_hex, signature_hex in vectors:
        seed = bytes.fromhex(seed_hex)
        public = ed25519.public_key_from_seed(seed)
        message = bytes.fromhex(message_hex)
        signature = ed25519.sign(message, seed)
        assert public.hex() == public_hex
        assert signature.hex() == signature_hex
        assert ed25519.verify(message, signature, public) is True
        assert ed25519.verify(message + b"\x00", signature, public) is False
        tampered = bytearray(signature)
        tampered[0] ^= 1
        assert ed25519.verify(message, bytes(tampered), public) is False
        other_public = bytes.fromhex(
            vectors[1][1] if public_hex == vectors[0][1] else vectors[0][1]
        )
        assert ed25519.verify(message, signature, other_public) is False
        assert ed25519.verify(message, b"short", public) is False
        assert ed25519.verify(message, signature, b"short") is False
    assert len(ed25519.key_id(bytes.fromhex(vectors[0][1]))) == 16
    assert ed25519.is_valid_public_key(bytes(32)) is False
    assert ed25519.is_valid_public_key(bytes.fromhex("ff" * 32)) is False


def test_keygen_key_file_and_private_key_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pair = plugin_trust.generate_keypair()
    assert len(pair["private_key"]) == 64
    assert len(pair["public_key"]) == 64
    assert pair["alg"] == "ed25519"

    out = tmp_path / "keys" / "publisher.key"
    generated = plugin_trust.keygen(out)
    assert generated["ok"] is True
    assert "private_key" not in generated
    assert generated["key_id"] == ed25519.key_id(bytes.fromhex(generated["public_key"]))
    assert out.is_file()
    seed = plugin_trust.load_private_key(key_file=out)
    assert ed25519.public_key_from_seed(bytes.fromhex(seed)).hex() == generated["public_key"]

    with pytest.raises(ForgeError) as exists:
        plugin_trust.keygen(out)
    assert exists.value.code == "extension_key"
    replaced = plugin_trust.keygen(out, force=True)
    assert replaced["key_id"] != generated["key_id"]

    json_key = tmp_path / "json.key"
    _write_json(json_key, {"private_key": pair["private_key"]})
    assert plugin_trust.load_private_key(key_file=json_key) == pair["private_key"]
    monkeypatch.setenv("FORGE_EXTENSION_SIGNING_KEY", pair["private_key"])
    assert plugin_trust.load_private_key() == pair["private_key"]
    with pytest.raises(ForgeError) as bad_key:
        plugin_trust.load_private_key(key="not-hex")
    assert bad_key.value.code == "extension_key"
    with pytest.raises(ForgeError) as missing:
        plugin_trust.load_private_key(key_file=tmp_path / "missing.key")
    assert missing.value.code == "extension_key"


def test_trust_store_management_validation_revocation_and_expiry(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    pair, _key_file = _keypair(tmp_path)
    other = plugin_trust.generate_keypair()

    before = plugin_trust.load_trust_policy(project_root)
    assert before["configured"] is False
    assert before["require_public_key"] is False

    added = plugin_trust.trust_add(
        project_root,
        public_key=pair["public_key"],
        publisher="Acme Security",
    )
    key_id = added["key"]["key_id"]
    assert added["key"]["key_id"] == pair["key_id"]
    policy = plugin_trust.load_trust_policy(project_root)
    assert policy["configured"] is True
    assert policy["require_public_key"] is True
    assert policy["path"] == str(project_root / ".forge" / "extensions" / "trust.json")
    assert key_id in policy["keys"]

    listed = plugin_trust.trust_list(project_root)
    assert listed["keys"][0]["status"] == "active"
    assert listed["keys"][0]["publisher"] == "Acme Security"
    status = plugin_trust.policy_status(project_root)
    assert status["active_keys"] == 1

    with pytest.raises(ForgeError) as duplicate:
        plugin_trust.trust_add(project_root, public_key=pair["public_key"], publisher="Acme")
    assert duplicate.value.code == "extension_trust"
    with pytest.raises(ForgeError) as mismatched:
        plugin_trust.trust_add(
            project_root,
            public_key=other["public_key"],
            publisher="Other",
            key_id="0000000000000000",
        )
    assert mismatched.value.code == "extension_trust"
    with pytest.raises(ForgeError) as invalid_key:
        plugin_trust.trust_add(project_root, public_key="ff" * 32, publisher="Bad")
    assert invalid_key.value.code == "extension_trust"
    with pytest.raises(ForgeError) as no_publisher:
        plugin_trust.trust_add(project_root, public_key=other["public_key"], publisher=" ")
    assert no_publisher.value.code == "extension_trust"
    with pytest.raises(ForgeError) as bad_time:
        plugin_trust.trust_add(
            project_root,
            public_key=other["public_key"],
            publisher="Other",
            not_before="not-a-time",
        )
    assert bad_time.value.code == "extension_trust"

    store_path = project_root / ".forge" / "extensions" / "trust.json"
    raw = read_json(store_path, None)
    raw["unknown"] = True
    _write_json(store_path, raw)
    with pytest.raises(ForgeError) as unknown_field:
        plugin_trust.load_trust_policy(project_root)
    assert unknown_field.value.code == "extension_trust"
    raw.pop("unknown")
    raw["keys"][0]["revoked"] = "false"
    _write_json(store_path, raw)
    with pytest.raises(ForgeError) as bad_revoked:
        plugin_trust.load_trust_policy(project_root)
    assert bad_revoked.value.code == "extension_trust"
    raw["keys"][0]["revoked"] = False
    _write_json(store_path, raw)

    revoked = plugin_trust.trust_revoke(project_root, key_id=key_id, reason="rotated")
    assert revoked["key"]["revoked"] is True
    assert revoked["key"]["revoke_reason"] == "rotated"
    assert plugin_trust.policy_status(project_root)["keys"][0]["status"] == "revoked"
    with pytest.raises(ForgeError) as revoked_error:
        plugin_trust.trust_revoke(project_root, key_id="0000000000000000", reason="x")
    assert revoked_error.value.code == "extension_trust"

    removed = plugin_trust.trust_remove(project_root, key_id=key_id)
    assert removed["key_count"] == 0
    with pytest.raises(ForgeError) as missing:
        plugin_trust.trust_remove(project_root, key_id=key_id)
    assert missing.value.code == "extension_trust"

    external = tmp_path / "standalone-trust.json"
    created = plugin_trust.trust_add(
        trust_file=external,
        public_key=pair["public_key"],
        publisher="External",
        expires_at="2000-01-01T00:00:00+00:00",
    )
    assert external.is_file()
    assert created["key"]["key_id"] == pair["key_id"]
    external_policy = plugin_trust.load_trust_policy(trust_file=external)
    assert external_policy["configured"] is True
    external_rows = {
        row["key_id"]: row for row in plugin_trust.trust_list(trust_file=external)["keys"]
    }
    assert external_rows[pair["key_id"]]["status"] == "expired"
    expired_policy = plugin_trust.load_trust_policy(trust_file=external)
    expired_document = plugin_trust.sign_document({"name": "doc"}, pair["private_key"])
    with pytest.raises(ForgeError) as expired_signature:
        plugin_trust.verify_signed_document(expired_document, expired_policy, "document")
    assert expired_signature.value.code == "extension_trust"
    with pytest.raises(ForgeError):
        plugin_trust.verify_signature_block(
            b"{}",
            {"alg": "ed25519", "key_id": pair["key_id"], "value": "00" * 64},
            expired_policy,
            "document",
        )
    future = (datetime.now(UTC) + timedelta(days=30)).isoformat(timespec="seconds")
    not_yet = plugin_trust.trust_add(
        trust_file=external,
        public_key=other["public_key"],
        publisher="Future",
        not_before=future,
    )
    external_rows = {
        row["key_id"]: row for row in plugin_trust.trust_list(trust_file=external)["keys"]
    }
    assert external_rows[other["key_id"]]["status"] == "not_yet_valid"
    assert not_yet["key"]["key_id"] == other["key_id"]
    future_policy = plugin_trust.load_trust_policy(trust_file=external)
    with pytest.raises(ForgeError) as not_yet_signature:
        plugin_trust.verify_signed_document(
            plugin_trust.sign_document({"name": "future"}, other["private_key"]),
            future_policy,
            "document",
        )
    assert not_yet_signature.value.code == "extension_trust"
    assert "not yet valid" in str(not_yet_signature.value)
    with pytest.raises(ForgeError) as missing_store:
        plugin_trust.load_trust_policy(trust_file=tmp_path / "missing-trust.json")
    assert missing_store.value.code == "extension_trust"


def test_ed25519_manifest_signing_validation_and_legacy_hmac(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FORGE_EXTENSION_TRUST", raising=False)
    monkeypatch.delenv("FORGE_EXTENSION_TRUST_REQUIRE", raising=False)
    monkeypatch.delenv("FORGE_EXTENSION_SIGNING_KEY", raising=False)
    project_root = tmp_path / "project"
    project_root.mkdir()
    pair, key_file = _keypair(tmp_path)
    trust_file = tmp_path / "trust.json"
    plugin_trust.trust_add(trust_file=trust_file, public_key=pair["public_key"], publisher="Acme")

    manifest_path = _write_json(tmp_path / "manifest.json", _manifest())
    signed = extensions.sign_file(manifest_path, key_file=key_file, trust_file=trust_file)
    assert signed["signature"]["alg"] == "ed25519"
    assert signed["signature"]["key_id"] == pair["key_id"]
    assert signed["alg"] == "ed25519"
    manifest, info = extensions.load_manifest(
        manifest_path, require_signature=True, trust_file=trust_file
    )
    assert info["signed"] is True
    assert info["trusted"] is True
    assert info["signature_alg"] == "ed25519"
    assert info["key_id"] == pair["key_id"]
    assert info["publisher"] == "Acme"
    assert manifest["signature"]["alg"] == "ed25519"

    with pytest.raises(ForgeError) as no_store:
        extensions.load_manifest(manifest_path, require_signature=True)
    assert no_store.value.code == "extension_trust"

    signed_manifest = read_json(manifest_path, None)
    for bad_signature, code in (
        ({"alg": "rsa", "key_id": pair["key_id"], "value": "00" * 64}, "extension_signature"),
        ({"alg": "ed25519", "key_id": "unknown-key", "value": "00" * 64}, "extension_trust"),
        ({"alg": "ed25519", "key_id": pair["key_id"], "value": "short"}, "extension_signature"),
        (
            {"alg": "ed25519", "key_id": pair["key_id"], "value": "00" * 64, "extra": 1},
            "extension_signature",
        ),
    ):
        broken = {**signed_manifest, "signature": bad_signature}
        with pytest.raises(ForgeError) as bad_block:
            extensions.validate_manifest(broken, trust_file=trust_file)
        assert bad_block.value.code == code
    unknown_key = {
        **signed_manifest,
        "signature": {"alg": "ed25519", "key_id": "deadbeefdeadbeef", "value": "00" * 64},
    }
    with pytest.raises(ForgeError) as unknown_signer:
        extensions.validate_manifest(unknown_key, trust_file=trust_file)
    assert unknown_signer.value.code == "extension_trust"

    manifest["name"] = "Tampered"
    _write_json(manifest_path, manifest)
    with pytest.raises(ForgeError) as tampered:
        extensions.load_manifest(manifest_path, require_signature=True, trust_file=trust_file)
    assert tampered.value.code == "extension_signature"

    manifest.pop("signature")
    _write_json(manifest_path, manifest)
    with pytest.raises(ForgeError) as unsigned:
        extensions.load_manifest(manifest_path, require_signature=True, trust_file=trust_file)
    assert unsigned.value.code == "extension_signature"

    hmac_manifest = _write_json(tmp_path / "hmac.json", _manifest())
    extensions.sign_file(hmac_manifest, key="hmac-test-key")
    with pytest.raises(ForgeError) as hmac_rejected:
        extensions.load_manifest(hmac_manifest, trust_file=trust_file)
    assert hmac_rejected.value.code == "extension_trust"
    with pytest.raises(ForgeError) as sign_hmac_rejected:
        extensions.sign_file(hmac_manifest, key="hmac-test-key", trust_file=trust_file)
    assert sign_hmac_rejected.value.code == "extension_trust"

    legacy = _write_json(tmp_path / "legacy.json", _manifest())
    extensions.sign_file(legacy, key="legacy-hmac-key")
    legacy_manifest, legacy_info = extensions.load_manifest(
        legacy, require_signature=True, key="legacy-hmac-key"
    )
    assert legacy_manifest["signature"]["alg"] == "hmac-sha256"
    assert legacy_info["signed"] is True
    assert legacy_info["trusted"] is False

    _trust_project(project_root, pair)
    auto_path = _write_json(tmp_path / "auto.json", _manifest())
    auto_signed = extensions.sign_file(auto_path, key_file=key_file, project_root=project_root)
    assert auto_signed["signature"]["alg"] == "ed25519"
    _auto_manifest, auto_info = extensions.load_manifest(
        auto_path, require_signature=True, project_root=project_root
    )
    assert auto_info["trusted"] is True
    assert auto_info["publisher"] == "Acme"

    untrusted_pair, untrusted_key = _keypair(tmp_path, "untrusted")
    with pytest.raises(ForgeError) as untrusted_sign:
        extensions.sign_file(
            _write_json(tmp_path / "untrusted.json", _manifest()),
            key_file=untrusted_key,
            project_root=project_root,
        )
    assert untrusted_sign.value.code == "extension_trust"
    assert untrusted_pair["key_id"] not in plugin_trust.load_trust_policy(project_root)["keys"]

    unsigned_project = _write_json(tmp_path / "unsigned-project.json", _manifest())
    unsigned_manifest = read_json(unsigned_project, None)
    with pytest.raises(ForgeError) as policy_required:
        extensions.validate_manifest(unsigned_manifest, project_root=project_root)
    assert policy_required.value.code == "extension_signature"

    monkeypatch.setenv("FORGE_EXTENSION_TRUST", str(trust_file))
    with pytest.raises(ForgeError) as env_required:
        extensions.validate_manifest(_manifest())
    assert env_required.value.code == "extension_signature"
    env_path = _write_json(tmp_path / "env-trusted.json", _manifest("acme.env"))
    extensions.sign_file(env_path, key_file=key_file)
    _env_manifest, env_info = extensions.load_manifest(env_path, require_signature=True)
    assert env_info["trusted"] is True
    monkeypatch.delenv("FORGE_EXTENSION_TRUST")
    monkeypatch.setenv("FORGE_EXTENSION_TRUST_REQUIRE", "1")
    with pytest.raises(ForgeError) as fail_closed:
        extensions.validate_manifest(_manifest())
    assert fail_closed.value.code == "extension_signature"


def test_installation_enforces_trust_and_revocation_blocks_gates(tmp_path: Path) -> None:
    project = _project(tmp_path)
    root = Path(project["root"])
    pair, key_file = _keypair(tmp_path)
    key_id = _trust_project(root, pair, publisher="Acme")

    manifest_path = _write_json(tmp_path / "manifest.json", _manifest())
    _sign_manifest(manifest_path, key_file, project_root=root)
    installed = extensions.install(project, str(manifest_path), require_signature=True)
    record = installed["record"]
    assert record["trusted"] is True
    assert record["signature_alg"] == "ed25519"
    assert record["key_id"] == key_id
    assert record["publisher"] == "Acme"
    assert extensions.status(project)["trust"]["active_keys"] == 1
    assert extensions.apply(project)["requirements"]["build"]["required_evidence"] == [
        "performance"
    ]
    audit = extensions.audit(project, "build")
    assert audit["ok"] is False
    assert any("requires artifact" in item for item in audit["blockers"])
    assert not any("verification failed" in item for item in audit["blockers"])

    plugin_trust.trust_revoke(root, key_id=key_id, reason="rotated")
    with pytest.raises(ForgeError) as apply_failed:
        extensions.apply(project)
    assert apply_failed.value.code == "extension_trust"
    blocked = extensions.audit(project, "build")
    assert blocked["ok"] is False
    assert any("installed extension verification failed" in item for item in blocked["blockers"])
    assert any("revoked" in item for item in blocked["blockers"])
    gate = artifacts.gate_ready(project, "build")
    assert gate["ok"] is False
    assert any("extension" in item for item in gate.get("blockers", []))
    assert gate["extensions"]["ok"] is False

    removed = extensions.remove(project, "acme.performance", force=True)
    assert removed["ok"] is True
    assert extensions.status(project)["installed"] == []
    assert extensions.apply(project)["requirements"] == {}

    second_pair, second_key = _keypair(tmp_path, "second")
    plugin_trust.trust_add(root, public_key=second_pair["public_key"], publisher="Second")
    plugin_trust.trust_revoke(root, key_id=key_id, reason="already revoked")
    second_manifest = _write_json(tmp_path / "second-manifest.json", _manifest("acme.second"))
    _sign_manifest(second_manifest, second_key, project_root=root)
    second_install = extensions.install(project, str(second_manifest), require_signature=True)
    assert second_install["record"]["key_id"] == second_pair["key_id"]

    unsigned_path = _write_json(tmp_path / "unsigned.json", _manifest("acme.unsigned"))
    with pytest.raises(ForgeError) as unsigned_fail:
        extensions.install(project, str(unsigned_path))
    assert unsigned_fail.value.code == "extension_signature"
    hmac_path = _write_json(tmp_path / "hmac.json", _manifest("acme.hmac"))
    extensions.sign_file(hmac_path, key="hmac-legacy")
    with pytest.raises(ForgeError) as hmac_fail:
        extensions.install(project, str(hmac_path))
    assert hmac_fail.value.code == "extension_trust"

    catalog_dir = root / ".forge" / "extensions" / "catalog"
    catalog_dir.mkdir(parents=True, exist_ok=True)
    for source_path, target_name in (
        (second_manifest, "second.json"),
        (unsigned_path, "unsigned.json"),
        (hmac_path, "hmac.json"),
    ):
        (catalog_dir / target_name).write_bytes(source_path.read_bytes())
    catalog = extensions.catalog(project)
    assert catalog["ok"] is False
    rows = {row.get("id"): row for row in catalog["entries"] if row.get("ok")}
    assert rows["acme.second"]["trusted"] is True
    failed = {Path(row["path"]).name: row for row in catalog["entries"] if not row.get("ok")}
    assert failed["unsigned.json"]["code"] == "extension_signature"
    assert failed["hmac.json"]["code"] == "extension_trust"

    explicit_project = _project(tmp_path / "explicit-project")
    explicit_root = Path(explicit_project["root"])
    explicit_key_pair, explicit_key = _keypair(tmp_path, "explicit")
    explicit_manifest = _write_json(tmp_path / "explicit-manifest.json", _manifest("acme.explicit"))
    extensions.sign_file(explicit_manifest, key_file=explicit_key)
    explicit_trust = tmp_path / "explicit-trust.json"
    plugin_trust.trust_add(
        trust_file=explicit_trust,
        public_key=explicit_key_pair["public_key"],
        publisher="Explicit",
    )
    explicit_install = extensions.install(
        explicit_project,
        str(explicit_manifest),
        require_signature=True,
        trust_file=explicit_trust,
    )
    assert explicit_install["record"]["trusted"] is True
    assert extensions.status(explicit_project)["trust"]["configured"] is False
    with pytest.raises(ForgeError) as no_persisted_trust:
        extensions.apply(explicit_project)
    assert no_persisted_trust.value.code == "extension_trust"
    assert explicit_root.is_dir()


def test_registry_index_validation_signing_listing_and_trust_checks(
    tmp_path: Path, registry_server: RegistryServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    pair, key_file = _keypair(tmp_path)
    key_id = _trust_project(project_root, pair, publisher="Registry Publisher")
    registry_dir = _build_registry(
        tmp_path / "registry",
        project_root,
        key_file,
        [
            {"id": "acme.performance", "version": "1.0.0"},
            {"id": "acme.performance", "version": "1.2.0", "description": "Newer"},
            {"id": "acme.performance", "version": "1.10.0", "description": "Newest"},
            {"id": "acme.preset", "version": "0.1.0", "kind": "preset"},
        ],
    )
    listing = plugin_trust.registry_list(str(registry_dir), project_root=project_root)
    assert listing["ok"] is True
    assert listing["name"] == "forge-test-registry"
    assert listing["signature"]["key_id"] == key_id
    assert listing["signature"]["publisher"] == "Registry Publisher"
    assert listing["count"] == 4
    filtered = plugin_trust.registry_list(
        str(registry_dir), query="preset", project_root=project_root
    )
    assert [row["id"] for row in filtered["entries"]] == ["acme.preset"]
    shown = plugin_trust.registry_show(
        "acme.performance", registry=str(registry_dir), project_root=project_root
    )
    assert shown["entry"]["version"] == "1.10.0"
    assert shown["entry"]["manifest"] == "manifests/acme.performance-1.10.0.json"
    verified = plugin_trust.registry_verify(str(registry_dir), project_root=project_root)
    assert verified["entries"] == 4
    assert verified["extensions"] == 2
    assert verified["signature"]["trusted"] is True
    assert verified["manifests_verified"] is False

    unsigned_dir = _build_registry(
        tmp_path / "registry-unsigned",
        project_root,
        key_file,
        [{"id": "acme.performance", "version": "1.0.0"}],
        sign=False,
    )
    unsigned_path = unsigned_dir / "index.json"
    document = read_json(unsigned_path, None)
    with pytest.raises(ForgeError) as unsigned:
        plugin_trust.validate_registry_index(
            document,
            policy=plugin_trust.load_trust_policy(project_root),
            verify=True,
        )
    assert unsigned.value.code == "extension_signature"
    signed = plugin_trust.sign_registry_index_file(
        unsigned_path, key_file=key_file, out=tmp_path / "signed-index.json"
    )
    assert signed["signature"]["alg"] == "ed25519"
    candidate_dir = tmp_path / "registry-signed"
    candidate_dir.mkdir()
    (candidate_dir / "index.json").write_bytes((tmp_path / "signed-index.json").read_bytes())
    loaded = plugin_trust.load_registry_index(str(candidate_dir), project_root=project_root)
    assert loaded["entries"][0]["id"] == "acme.performance"

    invalid_variants: list[tuple[dict[str, Any], str]] = []
    base_doc = read_json(registry_dir / "index.json", None)
    bad = json.loads(json.dumps(base_doc))
    bad["unknown"] = True
    invalid_variants.append((bad, "unknown keys"))
    bad = json.loads(json.dumps(base_doc))
    bad["schema_version"] = 2
    invalid_variants.append((bad, "schema_version"))
    bad = json.loads(json.dumps(base_doc))
    bad["name"] = ""
    invalid_variants.append((bad, "name"))
    bad = json.loads(json.dumps(base_doc))
    bad["entries"].append(dict(bad["entries"][0]))
    invalid_variants.append((bad, "duplicate"))
    bad = json.loads(json.dumps(base_doc))
    bad["entries"][0]["digest"] = "not-a-digest"
    invalid_variants.append((bad, "digest"))
    bad = json.loads(json.dumps(base_doc))
    bad["entries"][0]["manifest"] = "../escape.json"
    invalid_variants.append((bad, "stay inside the registry"))
    bad = json.loads(json.dumps(base_doc))
    bad["entries"][0]["revoked"] = "false"
    invalid_variants.append((bad, "boolean"))
    bad = json.loads(json.dumps(base_doc))
    bad["entries"][0]["id"] = "Bad ID!"
    invalid_variants.append((bad, "id is invalid"))
    bad = json.loads(json.dumps(base_doc))
    bad["entries"][0]["kind"] = "binary"
    invalid_variants.append((bad, "kind is invalid"))
    for document_row, needle in invalid_variants:
        with pytest.raises(ForgeError) as invalid:
            plugin_trust.validate_registry_index(document_row, verify=False)
        assert invalid.value.code == "extension_registry"
        assert needle in str(invalid.value)

    tampered_dir = tmp_path / "registry-tampered"
    tampered_dir.mkdir()
    tampered = json.loads(json.dumps(base_doc))
    tampered["entries"][0]["digest"] = "0" * 64
    (tampered_dir / "index.json").write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ForgeError) as tampered_error:
        plugin_trust.registry_list(str(tampered_dir), project_root=project_root)
    assert tampered_error.value.code == "extension_signature"

    other_pair, other_key = _keypair(tmp_path, "other")
    other_registry = _build_registry(
        tmp_path / "registry-other",
        project_root,
        other_key,
        [{"id": "acme.other", "version": "1.0.0"}],
        manifest_trust_root=tmp_path,
    )
    # Sign with a key that is not trusted.
    plugin_trust.sign_registry_index_file(other_registry / "index.json", key_file=other_key)
    with pytest.raises(ForgeError) as untrusted:
        plugin_trust.registry_list(str(other_registry), project_root=project_root)
    assert untrusted.value.code == "extension_trust"
    assert other_pair["key_id"] not in plugin_trust.load_trust_policy(project_root)["keys"]

    with pytest.raises(ForgeError) as no_store:
        plugin_trust.registry_list(str(registry_dir), trust_file=tmp_path / "empty-trust.json")
    assert no_store.value.code == "extension_trust"

    registry_server.files["/index.json"] = (registry_dir / "index.json").read_bytes()
    for path in (registry_dir / "manifests").glob("*.json"):
        registry_server.files[f"/manifests/{path.name}"] = path.read_bytes()
    monkeypatch.setenv("FORGE_EXTENSION_REGISTRY_TOKEN", "registry-read-value")
    http_listing = plugin_trust.registry_list(registry_server.url, project_root=project_root)
    assert http_listing["count"] == 4
    assert any(
        call["path"] == "/index.json" and call["authorization"] == "Bearer registry-read-value"
        for call in registry_server.calls
    )
    assert "registry-read-value" not in json.dumps(http_listing)
    monkeypatch.delenv("FORGE_EXTENSION_REGISTRY_TOKEN")

    registry_server.redirect.add("/index.json")
    with pytest.raises(ForgeError) as redirected:
        plugin_trust.registry_list(registry_server.url, project_root=project_root)
    assert redirected.value.code == "extension_registry"
    assert "302" in str(redirected.value)
    registry_server.redirect.clear()
    registry_server.missing.add("/index.json")
    with pytest.raises(ForgeError) as missing_index:
        plugin_trust.registry_list(registry_server.url, project_root=project_root)
    assert missing_index.value.code == "extension_registry"
    assert "404" in str(missing_index.value)
    registry_server.missing.clear()

    monkeypatch.setattr(plugin_trust, "MAX_INDEX_BYTES", 10)
    with pytest.raises(ForgeError) as oversized:
        plugin_trust.registry_list(registry_server.url, project_root=project_root)
    assert oversized.value.code == "extension_registry"
    assert "size limit" in str(oversized.value)
    monkeypatch.setattr(plugin_trust, "MAX_INDEX_BYTES", 2_000_000)

    for bad_url in (
        "http://example.com/registry",
        "https://u:p@example.com",
        "https://x.example?a=1",
        "ftp://example.com",
    ):
        with pytest.raises(ForgeError) as bad_source:
            plugin_trust.registry_list(bad_url, project_root=project_root)
        assert bad_source.value.code == "extension_registry"

    monkeypatch.setenv("FORGE_EXTENSION_REGISTRY", str(registry_dir))
    assert plugin_trust.registry_list(project_root=project_root)["count"] == 4


def test_registry_install_verifies_digest_trust_revocation_and_records(tmp_path: Path) -> None:
    project = _project(tmp_path)
    root = Path(project["root"])
    pair, key_file = _keypair(tmp_path)
    key_id = _trust_project(root, pair, publisher="Acme")
    registry_dir = _build_registry(
        tmp_path / "registry",
        root,
        key_file,
        [
            {"id": "acme.performance", "version": "1.0.0"},
            {
                "id": "acme.performance",
                "version": "1.2.0",
                "entry_extra": {"publisher": "Acme"},
            },
            {
                "id": "acme.revoked-old",
                "version": "1.0.0",
                "entry_extra": {"revoked": True, "revoke_reason": "security"},
            },
            {
                "id": "acme.revoked-old",
                "version": "0.9.0",
            },
        ],
    )
    fetched = plugin_trust.fetch_registry_manifest(
        str(registry_dir), "acme.performance", project_root=root
    )
    assert fetched["entry"]["version"] == "1.2.0"
    assert fetched["digest"] == digest(fetched["manifest"])
    assert fetched["signature"]["trusted"] is True
    assert fetched["signature"]["key_id"] == key_id

    installed = extensions.install_from_registry(
        project, str(registry_dir), "acme.performance", "1.0.0"
    )
    record = installed["record"]
    assert record["trusted"] is True
    assert record["key_id"] == key_id
    assert record["publisher"] == "Acme"
    installed_manifest = read_json(root / ".forge" / "extensions" / "acme.performance.json", None)
    assert record["registry"]["digest"] == digest(installed_manifest)
    assert record["registry"]["version"] == "1.0.0"
    assert record["registry"]["manifest"] == "manifests/acme.performance-1.0.0.json"
    assert installed["registry"]["signature"]["key_id"] == key_id
    assert extensions.apply(project)["requirements"]["build"]["required_evidence"] == [
        "performance"
    ]

    latest = extensions.install_from_registry(project, str(registry_dir), "acme.performance")
    assert latest["record"]["version"] == "1.2.0"
    exact_latest = extensions.install_from_registry(
        project, str(registry_dir), "acme.performance", "1.2.0"
    )
    assert exact_latest["record"]["version"] == "1.2.0"

    repaired = extensions.install_from_registry(project, str(registry_dir), "acme.revoked-old")
    assert repaired["record"]["version"] == "0.9.0"
    with pytest.raises(ForgeError) as revoked_version:
        extensions.install_from_registry(project, str(registry_dir), "acme.revoked-old", "1.0.0")
    assert revoked_version.value.code == "extension_registry"
    assert "revoked" in str(revoked_version.value).lower()
    with pytest.raises(ForgeError) as missing_id:
        plugin_trust.registry_show("acme.missing", registry=str(registry_dir), project_root=root)
    assert missing_id.value.code == "extension_registry"
    with pytest.raises(ForgeError) as missing_version:
        plugin_trust.registry_show(
            "acme.performance", "9.9.9", registry=str(registry_dir), project_root=root
        )
    assert missing_version.value.code == "extension_registry"

    manifest_file = registry_dir / "manifests" / "acme.performance-1.2.0.json"
    tampered_manifest = read_json(manifest_file, None)
    tampered_manifest["name"] = "Tampered"
    _write_json(manifest_file, tampered_manifest)
    with pytest.raises(ForgeError) as digest_mismatch:
        plugin_trust.fetch_registry_manifest(
            str(registry_dir), "acme.performance", "1.2.0", project_root=root
        )
    assert digest_mismatch.value.code == "extension_registry"
    assert "digest mismatch" in str(digest_mismatch.value)

    mismatch_dir = _build_registry(
        tmp_path / "registry-mismatch",
        root,
        key_file,
        [{"id": "acme.identity", "version": "1.0.0"}],
    )
    mismatch_manifest_path = mismatch_dir / "manifests" / "acme.identity-1.0.0.json"
    mismatch_manifest = read_json(mismatch_manifest_path, None)
    mismatch_manifest["id"] = "acme.other"
    _write_json(mismatch_manifest_path, mismatch_manifest)
    _sign_manifest(mismatch_manifest_path, key_file, project_root=root)
    mismatch_manifest = read_json(mismatch_manifest_path, None)
    mismatch_index = read_json(mismatch_dir / "index.json", None)
    mismatch_index.pop("signature", None)
    mismatch_index["entries"][0]["digest"] = digest(mismatch_manifest)
    _write_json(mismatch_dir / "index.json", mismatch_index)
    plugin_trust.sign_registry_index_file(mismatch_dir / "index.json", key_file=key_file)
    with pytest.raises(ForgeError) as identity_mismatch:
        plugin_trust.fetch_registry_manifest(
            str(mismatch_dir), "acme.identity", "1.0.0", project_root=root
        )
    assert identity_mismatch.value.code == "extension_registry"
    assert "identity does not match" in str(identity_mismatch.value)

    all_revoked_dir = _build_registry(
        tmp_path / "registry-revoked",
        root,
        key_file,
        [
            {
                "id": "acme.all-revoked",
                "version": "1.0.0",
                "entry_extra": {"revoked": True},
            }
        ],
    )
    with pytest.raises(ForgeError) as all_revoked:
        plugin_trust.fetch_registry_manifest(
            str(all_revoked_dir), "acme.all-revoked", project_root=root
        )
    assert all_revoked.value.code == "extension_registry"

    plugin_trust.trust_revoke(root, key_id=key_id, reason="rotated")
    with pytest.raises(ForgeError) as revoked_key:
        plugin_trust.fetch_registry_manifest(
            str(registry_dir), "acme.performance", "1.0.0", project_root=root
        )
    assert revoked_key.value.code == "extension_trust"
    assert "revoked" in str(revoked_key.value)


def test_registry_http_install_and_errors(
    tmp_path: Path, registry_server: RegistryServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    root = Path(project["root"])
    pair, key_file = _keypair(tmp_path)
    _trust_project(root, pair)
    registry_dir = _build_registry(
        tmp_path / "registry-http",
        root,
        key_file,
        [{"id": "acme.http", "version": "1.0.0"}],
    )
    registry_server.files["/index.json"] = (registry_dir / "index.json").read_bytes()
    for manifest in (registry_dir / "manifests").glob("*.json"):
        registry_server.files[f"/manifests/{manifest.name}"] = manifest.read_bytes()
    monkeypatch.setenv("FORGE_EXTENSION_REGISTRY_TOKEN", "http-read-value")
    fetched = plugin_trust.fetch_registry_manifest(
        registry_server.url, "acme.http", project_root=root
    )
    assert fetched["manifest"]["id"] == "acme.http"
    assert any(
        call["path"] == "/manifests/acme.http-1.0.0.json"
        and call["authorization"] == "Bearer http-read-value"
        for call in registry_server.calls
    )
    monkeypatch.delenv("FORGE_EXTENSION_REGISTRY_TOKEN")
    installed = extensions.install_from_registry(project, registry_server.url, "acme.http", "1.0.0")
    assert installed["record"]["registry"]["name"] == "forge-test-registry"
    assert installed["record"]["source"].startswith(registry_server.url)

    monkeypatch.setattr(plugin_trust, "MAX_MANIFEST_BYTES", 10)
    with pytest.raises(ForgeError) as manifest_limit:
        plugin_trust.fetch_registry_manifest(
            registry_server.url, "acme.http", "1.0.0", project_root=root
        )
    assert manifest_limit.value.code == "extension_registry"
    assert "size limit" in str(manifest_limit.value)
    monkeypatch.setattr(plugin_trust, "MAX_MANIFEST_BYTES", 1_000_000)

    registry_server.redirect.add("/manifests/acme.http-1.0.0.json")
    with pytest.raises(ForgeError) as redirected_manifest:
        plugin_trust.fetch_registry_manifest(
            registry_server.url, "acme.http", "1.0.0", project_root=root
        )
    assert redirected_manifest.value.code == "extension_registry"
    assert "302" in str(redirected_manifest.value)


def test_cli_extension_f35_keygen_trust_sign_install_and_registry(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _data, root = project
    key_file = tmp_path / "cli-publisher.key"
    generated = forge.run("extension", "keygen", "--out", str(key_file))
    assert generated["ok"] is True
    assert "private_key" not in generated
    assert key_file.is_file()
    overwrite = forge.run("extension", "keygen", "--out", str(key_file), ok=False)
    assert overwrite["_returncode"] == 2
    assert overwrite["code"] == "extension_key"

    added = forge.run(
        "extension",
        "trust",
        "--path",
        str(root),
        "--trust-action",
        "add",
        "--public-key",
        generated["public_key"],
        "--publisher",
        "Acme CLI",
    )
    key_id = added["key"]["key_id"]
    assert key_id == generated["key_id"]
    trust_file = root / ".forge" / "extensions" / "trust.json"
    assert trust_file.is_file()
    listed = forge.run("extension", "trust", "--path", str(root), "--trust-action", "list")
    assert listed["keys"][0]["status"] == "active"

    manifest = _write_json(tmp_path / "cli-manifest.json", _manifest())
    signed = forge.run(
        "extension",
        "sign",
        "--path",
        str(manifest),
        "--key-file",
        str(key_file),
        "--trust-file",
        str(trust_file),
    )
    assert signed["signature"]["alg"] == "ed25519"
    validated = forge.run(
        "extension",
        "validate",
        "--path",
        str(manifest),
        "--trust-file",
        str(trust_file),
        "--require-signature",
    )
    assert validated["manifest"]["trusted"] is True
    installed = forge.run(
        "extension",
        "install",
        "--path",
        str(root),
        "--source",
        str(manifest),
        "--require-signature",
    )
    assert installed["record"]["trusted"] is True
    assert installed["record"]["key_id"] == key_id

    revoked = forge.run(
        "extension",
        "trust",
        "--path",
        str(root),
        "--trust-action",
        "revoke",
        "--key-id",
        key_id,
        "--reason",
        "rotation",
    )
    assert revoked["key"]["revoked"] is True
    second_manifest = _write_json(tmp_path / "cli-second.json", _manifest("acme.second"))
    forge.run(
        "extension",
        "sign",
        "--path",
        str(second_manifest),
        "--key-file",
        str(key_file),
    )
    rejected = forge.run(
        "extension",
        "install",
        "--path",
        str(root),
        "--source",
        str(second_manifest),
        ok=False,
    )
    assert rejected["_returncode"] == 2
    assert rejected["code"] == "extension_trust"
    removed = forge.run(
        "extension",
        "remove",
        "--path",
        str(root),
        "--id",
        "acme.performance",
        "--force",
    )
    assert removed["removed"] == "acme.performance"

    new_pair, new_key = _keypair(tmp_path, "new-publisher")
    new_added = forge.run(
        "extension",
        "trust",
        "--path",
        str(root),
        "--trust-action",
        "add",
        "--public-key",
        new_pair["public_key"],
        "--publisher",
        "New Publisher",
    )
    new_id = new_added["key"]["key_id"]
    registry_dir = _build_registry(
        tmp_path / "cli-registry",
        root,
        new_key,
        [{"id": "acme.registry", "version": "1.0.0"}],
    )
    registry_list = forge.run(
        "extension",
        "registry",
        "--path",
        str(root),
        "--registry",
        str(registry_dir),
        "--registry-action",
        "list",
    )
    assert registry_list["count"] == 1
    registry_verify = forge.run(
        "extension",
        "registry",
        "--path",
        str(root),
        "--registry",
        str(registry_dir),
        "--registry-action",
        "verify",
    )
    assert registry_verify["signature"]["key_id"] == new_id
    registry_installed = forge.run(
        "extension",
        "registry",
        "--path",
        str(root),
        "--registry",
        str(registry_dir),
        "--registry-action",
        "install",
        "--id",
        "acme.registry",
        "--version",
        "1.0.0",
    )
    assert registry_installed["record"]["registry"]["name"] == "forge-test-registry"
    assert registry_installed["record"]["trusted"] is True

    standalone = tmp_path / "standalone-trust.json"
    external = forge.run(
        "extension",
        "trust",
        "--trust-file",
        str(standalone),
        "--trust-action",
        "add",
        "--public-key",
        generated["public_key"],
        "--publisher",
        "Standalone",
    )
    assert external["key"]["key_id"] == key_id
    assert standalone.is_file()

    unsigned_index = _write_json(
        tmp_path / "unsigned-index.json",
        {
            "schema_version": 1,
            "name": "unsigned",
            "entries": [],
        },
    )
    signed_index = forge.run(
        "extension",
        "registry",
        "--registry-action",
        "sign",
        "--index-file",
        str(unsigned_index),
        "--key-file",
        str(new_key),
        "--out",
        str(tmp_path / "signed-index.json"),
    )
    assert signed_index["signature"]["key_id"] == new_id
    assert (tmp_path / "signed-index.json").is_file()

    event_lines = [
        json.loads(line)
        for line in (root / ".forge" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    event_types = [row["type"] for row in event_lines]
    assert "extension.trust.added" in event_types
    assert "extension.trust.revoked" in event_types
    assert "extension.installed" in event_types
