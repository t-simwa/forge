from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import policy, verification
from .core import ForgeError

IGNORE = {
    ".git",
    ".forge",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "dist",
    "build",
    ".playwright-artifacts",
}


def _ignore(_directory: str, names: list[str]) -> set[str]:
    return {
        name
        for name in names
        if name in IGNORE or name.startswith(".env") or name.endswith((".pyc", ".pyo"))
    }


def root(project: dict[str, Any], step_id: str) -> Path:
    return Path(project["root"]) / ".forge" / "sandbox" / step_id


def prepare(project: dict[str, Any], step_id: str, *, reuse: bool = False) -> Path:
    target = root(project, step_id)
    if reuse and target.exists():
        return target
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(project["root"], target, ignore=_ignore)
    artifacts = Path(project["root"]) / ".forge" / "artifacts"
    if artifacts.exists():
        destination = target / ".forge" / "artifacts"
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(artifacts, destination)
    return target


def env(
    project: dict[str, Any], profile: str, sandbox_root: Path, extra: dict[str, str] | None = None
) -> dict[str, str]:
    clean = policy.scrub_env(project)
    network = (policy.ensure(project).get("network") or {}).get("allow") or []
    clean.update(
        {
            "FORGE_POLICY_PROFILE": profile,
            "FORGE_ALLOWED_HOSTS": ",".join(str(row) for row in network),
            "FORGE_SANDBOX_ROOT": str(sandbox_root),
        }
    )
    if extra:
        clean.update(extra)
    return clean


def assert_unchanged(project: dict[str, Any], before: str, action: str = "agent") -> dict[str, Any]:
    after = verification.hash_tree(Path(project["root"]))
    if after == before:
        return {"ok": True, "hash": after}
    decision = policy._decision(
        "filesystem",
        project["root"],
        False,
        "agent modified the real project instead of the sandbox",
        "sandbox",
    )
    policy.record_violation(project, decision, "sandbox_escape")
    raise ForgeError(
        "agent wrote outside its worktree or sandbox; the real project changed", "sandbox_escape"
    )
