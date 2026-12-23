from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def install(kilo_home: Path, repo: Path, *, dry_run: bool = False) -> dict[str, Any]:
    source_skill = repo / "kilo" / "forge"
    source_command = repo / "commands" / "forge.md"
    if not (source_skill / "SKILL.md").is_file():
        raise SystemExit(f"Forge skill source not found: {source_skill / 'SKILL.md'}")
    if not source_command.is_file():
        raise SystemExit(f"Forge command source not found: {source_command}")
    target_skill = kilo_home / "skills" / "forge"
    target_command = kilo_home / "command" / "forge.md"
    copied: list[str] = []
    if not dry_run:
        target_skill.mkdir(parents=True, exist_ok=True)
        for source in sorted(source_skill.rglob("*")):
            if not source.is_file():
                continue
            relative = source.relative_to(source_skill)
            target = target_skill / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied.append(str(target))
        target_command.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_command, target_command)
        copied.append(str(target_command))
        legacy_dirs = [kilo_home.parent / ".kilo" / "command"]
        if kilo_home.parent.name == ".config" and len(kilo_home.parents) > 1:
            legacy_dirs.append(kilo_home.parents[1] / ".kilo" / "command")
        for legacy_command in legacy_dirs:
            if legacy_command.is_dir():
                legacy_target = legacy_command / "forge.md"
                shutil.copy2(source_command, legacy_target)
                copied.append(str(legacy_target))
    skill_target = target_skill / "SKILL.md"
    command_target = target_command
    return {
        "ok": True,
        "dry_run": dry_run,
        "kilo_home": str(kilo_home),
        "repo": str(repo),
        "skill": str(target_skill),
        "skill_installed": skill_target.is_file() if not dry_run else True,
        "skill_sha256": _hash(skill_target)
        if skill_target.is_file()
        else _hash(source_skill / "SKILL.md"),
        "command": str(command_target),
        "command_installed": command_target.is_file() if not dry_run else True,
        "command_sha256": _hash(command_target)
        if command_target.is_file()
        else _hash(source_command),
        "copied": copied,
        "sources": {
            "skill": str(source_skill),
            "command": str(source_command),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Install the canonical Forge interactive skill and /forge launcher into Kilo."
    )
    parser.add_argument(
        "--kilo-home",
        default=str(Path(os.environ.get("USERPROFILE", Path.home())) / ".config" / "kilo"),
        help="Kilo configuration directory (contains skills/ and command/).",
    )
    parser.add_argument(
        "--repo",
        default=str(Path(__file__).resolve().parents[1]),
        help="Forge repository root containing kilo/forge and commands/forge.md.",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    result = install(
        Path(args.kilo_home).expanduser().resolve(),
        Path(args.repo).expanduser().resolve(),
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
