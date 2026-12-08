from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .core import ForgeError, read_json, write_json


@dataclass(frozen=True)
class Config:
    home: Path
    projects_root: Path
    registry_path: Path
    config_path: Path

    @property
    def default_project_root(self) -> Path:
        if os.name == "nt":
            preferred = Path("D:/Projects/forge-projects")
            if preferred.parent.exists():
                return preferred
        return self.home / "forge-projects"

    def ensure(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.projects_root.mkdir(parents=True, exist_ok=True)

    def save(self) -> None:
        self.ensure()
        write_json(
            self.config_path,
            {
                "schema_version": 1,
                "projects_root": str(self.projects_root),
                "default_research_budget": 25,
                "network": "deny_by_default",
            },
        )


def load_config() -> Config:
    home = Path(os.environ.get("FORGE_HOME", Path.home() / ".config" / "kilo" / "forge"))
    raw = read_json(home / "config.json", {}) or {}
    root = Path(
        os.environ.get(
            "FORGE_PROJECTS_ROOT",
            raw.get("projects_root")
            or (
                Path("D:/Projects/forge-projects")
                if os.name == "nt"
                else Path.home() / "forge-projects"
            ),
        )
    )
    return Config(
        home=home,
        projects_root=root,
        registry_path=Path(os.environ.get("FORGE_REGISTRY", home / "projects.json")),
        config_path=home / "config.json",
    )


def ensure_writable_root(config: Config) -> None:
    try:
        config.projects_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ForgeError(
            f"projects root is unavailable: {config.projects_root}. "
            "Set FORGE_PROJECTS_ROOT or pass --root.",
            "projects_root",
        ) from exc
