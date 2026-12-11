from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from forge import supply_chain
from forge.core import ForgeError


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )


def _head(root: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture()
def py_project(tmp_path: Path) -> dict:
    root = tmp_path / "app"
    (root / "tests").mkdir(parents=True)
    (root / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / "tests" / "test_app.py").write_text(
        "from app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "app"\nversion = "0.1.0"\n', encoding="utf-8"
    )
    _git(root, "init")
    _git(root, "config", "user.email", "dev@example.com")
    _git(root, "config", "user.name", "Dev")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")
    return {
        "id": "prj_supply",
        "slug": "app",
        "name": "App",
        "root": str(root),
        "release": {"version": "1.0.0"},
    }


def test_generate_record_and_verify_release(py_project: dict) -> None:
    root = Path(py_project["root"])
    report = supply_chain.generate(py_project, "release")

    assert report["ok"], report["blockers"]
    assert report["stack"]["id"] == "python"
    assert report["tests"]["tests"] >= 1
    for key in ("sbom", "junit", "coverage", "attestation"):
        path = Path(report["artifacts"][key]["path"])
        assert path.exists()
        assert report["artifacts"][key]["sha256"]
    sbom = json.loads(Path(report["artifacts"]["sbom"]["path"]).read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["components"]
    attestation = json.loads(
        Path(report["artifacts"]["attestation"]["path"]).read_text(encoding="utf-8")
    )
    assert attestation["_type"] == "https://in-toto.io/Statement/v1"
    assert report["commit"] == _head(root)
    assert report["attestation"]["signed"] is False
    assert len(attestation["subject"]) >= 3

    supply_chain.record(py_project, "release", report)
    verified = supply_chain.verify(py_project, "release")
    assert verified["ok"], verified["errors"]
    assert any(asset.endswith("sbom.cdx.json") for asset in verified["assets"])


def test_verify_rejects_tampered_artifact(py_project: dict) -> None:
    report = supply_chain.generate(py_project, "release")
    assert report["ok"], report["blockers"]
    supply_chain.record(py_project, "release", report)

    junit = Path(report["artifacts"]["junit"]["path"])
    junit.write_text(junit.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    verified = supply_chain.verify(py_project, "release")

    assert verified["ok"] is False
    assert "junit artifact hash changed" in verified["errors"]


def test_verify_rejects_stale_commit(py_project: dict) -> None:
    root = Path(py_project["root"])
    report = supply_chain.generate(py_project, "release")
    assert report["ok"], report["blockers"]
    supply_chain.record(py_project, "release", report)

    _git(root, "commit", "--allow-empty", "-m", "later")
    verified = supply_chain.verify(py_project, "release")

    assert verified["ok"] is False
    assert "supply-chain evidence is stale for the current commit" in verified["errors"]


def test_require_blocks_missing_evidence(tmp_path: Path) -> None:
    project = {
        "id": "prj_empty",
        "slug": "empty",
        "name": "Empty",
        "root": str(tmp_path),
        "release": {"version": "0.1.0"},
    }
    with pytest.raises(ForgeError) as excinfo:
        supply_chain.require(project, "release")
    assert "supply-chain" in str(excinfo.value)


def test_manifest_parsers_cover_all_stacks(tmp_path: Path) -> None:
    root = tmp_path / "manifests"
    root.mkdir()
    (root / "requirements.txt").write_text("requests==2.31.0\n", encoding="utf-8")
    (root / "package-lock.json").write_text(
        json.dumps(
            {
                "packages": {
                    "": {"name": "app"},
                    "node_modules/react": {"version": "18.2.0"},
                }
            }
        ),
        encoding="utf-8",
    )
    (root / "go.mod").write_text(
        "module example.com/app\n\nrequire github.com/x/y v1.2.3\n",
        encoding="utf-8",
    )
    (root / "Cargo.lock").write_text(
        '[[package]]\nname = "serde"\nversion = "1.0.0"\n', encoding="utf-8"
    )
    (root / "pom.xml").write_text(
        """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <dependencies>
    <dependency>
      <groupId>org.example</groupId>
      <artifactId>demo</artifactId>
      <version>2.0.0</version>
    </dependency>
  </dependencies>
</project>""",
        encoding="utf-8",
    )
    (root / "App.csproj").write_text(
        '<Project><ItemGroup><PackageReference Include="Newtonsoft.Json" Version="13.0.3" /></ItemGroup></Project>',
        encoding="utf-8",
    )

    assert supply_chain._manifest_components(root, "python")[0]["name"] == "requests"
    assert supply_chain._manifest_components(root, "node")[0]["name"] == "react"
    assert supply_chain._manifest_components(root, "go")[0]["name"] == "github.com/x/y"
    assert supply_chain._manifest_components(root, "rust")[0]["name"] == "serde"
    assert supply_chain._manifest_components(root, "java")[0]["name"] == "org.example:demo"
    assert supply_chain._manifest_components(root, "dotnet")[0]["name"] == "Newtonsoft.Json"


def test_release_gate_requires_supply_chain(project, monkeypatch) -> None:
    data, root = project
    from forge import artifacts, delivery

    monkeypatch.setattr(
        artifacts,
        "gate_ready",
        lambda p, s: {"ok": True, "artifacts": [], "blockers": []},
    )
    delivery.record_evidence(
        data,
        "release",
        {"command": "forge test", "cwd": str(root), "exit_code": 0, "stdout": "ok"},
    )

    with pytest.raises(ForgeError) as excinfo:
        delivery.gate(data, "release", "pass")

    assert excinfo.value.code == "supply_chain"
