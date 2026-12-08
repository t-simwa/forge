from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import Config
from .core import ForgeError, now, read_json, write_json


def load_registry(config: Config) -> dict[str, Any]:
    data = read_json(config.registry_path, {"schema_version": 1, "projects": {}})
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        raise ForgeError("registry is corrupt", "registry_corrupt")
    return data


def save_registry(config: Config, data: dict[str, Any]) -> None:
    data["schema_version"] = 1
    data["updated_at"] = now()
    write_json(config.registry_path, data)


def register(config: Config, project: dict[str, Any]) -> None:
    data = load_registry(config)
    data["projects"][project["id"]] = {
        "id": project["id"],
        "slug": project["slug"],
        "name": project["name"],
        "root": project["root"],
        "profile": project["profile"],
        "status": project["status"],
        "current_stage": project["current_stage"],
        "last_checkpoint": project.get("last_checkpoint"),
        "last_opened": now(),
        "pinned": False,
        "archived": False,
    }
    save_registry(config, data)


def update(config: Config, project: dict[str, Any]) -> None:
    data = load_registry(config)
    current = data["projects"].get(project["id"], {})
    current.update(
        {
            "slug": project["slug"],
            "name": project["name"],
            "root": project["root"],
            "profile": project["profile"],
            "status": project["status"],
            "current_stage": project["current_stage"],
            "last_checkpoint": project.get("last_checkpoint"),
        }
    )
    data["projects"][project["id"]] = current
    save_registry(config, data)


def get(config: Config, project_id: str) -> dict[str, Any]:
    project = load_registry(config)["projects"].get(project_id)
    if not project:
        candidates = [
            p for p in load_registry(config)["projects"].values() if p["slug"] == project_id
        ]
        if len(candidates) == 1:
            return candidates[0]
        raise ForgeError(f"unknown project: {project_id}", "unknown_project")
    return project


def find_by_root(config: Config, root: Path) -> dict[str, Any] | None:
    target = root.resolve()
    for project in load_registry(config)["projects"].values():
        if Path(project["root"]).resolve() == target:
            return project
    return None


def rebuild(config: Config) -> dict[str, Any]:
    projects: dict[str, Any] = {}
    if config.projects_root.exists():
        for state_file in config.projects_root.glob("*/.forge/project.json"):
            project = read_json(state_file, None)
            if not project or "id" not in project:
                continue
            projects[project["id"]] = {
                "id": project["id"],
                "slug": project["slug"],
                "name": project["name"],
                "root": project["root"],
                "profile": project["profile"],
                "status": project["status"],
                "current_stage": project["current_stage"],
                "last_checkpoint": project.get("last_checkpoint"),
                "last_opened": project.get("updated_at", now()),
                "pinned": False,
                "archived": False,
            }
    save_registry(config, {"schema_version": 1, "projects": projects})
    return {"count": len(projects), "projects": projects}


def list_projects(config: Config, include_archived: bool = False) -> list[dict[str, Any]]:
    projects = list(load_registry(config)["projects"].values())
    if not include_archived:
        projects = [p for p in projects if not p.get("archived")]
    return sorted(projects, key=lambda p: (not p.get("pinned", False), p["name"].lower()))
