from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Forge:
    def __init__(self, home: Path, projects: Path) -> None:
        self.home = home
        self.projects = projects
        self.env = {
            **os.environ,
            "FORGE_HOME": str(home),
            "FORGE_PROJECTS_ROOT": str(projects),
            "PYTHONPATH": str(ROOT / "src"),
            "PYTHONIOENCODING": "utf-8",
            "FORGE_EXECUTOR": "manual",
        }

    def run(self, *args: str, ok: bool = True, stdin: str | None = None) -> dict:
        result = subprocess.run(
            [sys.executable, "-m", "forge.cli", "--json", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
            input=stdin,
            timeout=120,
            check=False,
        )
        if ok and result.returncode != 0:
            raise AssertionError(
                f"command failed: {args}\nstdout={result.stdout}\nstderr={result.stderr}"
            )
        if not result.stdout.strip():
            return {"returncode": result.returncode, "stderr": result.stderr}
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"non-JSON output: {result.stdout}\n{result.stderr}") from exc
        data["_returncode"] = result.returncode
        return data

    def text(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "forge.cli", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
            timeout=120,
            check=False,
        )


@pytest.fixture()
def forge(tmp_path: Path) -> Forge:
    return Forge(tmp_path / "home", tmp_path / "projects")


@pytest.fixture()
def project(forge: Forge) -> tuple[dict, Path]:
    root = forge.projects / "demo"
    data = forge.run(
        "idea", "A multi-tenant invoicing product", "--name", "Demo", "--root", str(root)
    )
    return data, root
