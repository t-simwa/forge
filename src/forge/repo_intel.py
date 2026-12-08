from __future__ import annotations

import csv
from importlib.resources import files
from pathlib import Path
from typing import Any

from .core import ForgeError


def _resource(name: str) -> Path:
    return Path(str(files("forge.resources").joinpath(name)))


def load_matrix() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for name in ("repo-capability-matrix.csv", "repo-supplements.csv"):
        path = _resource(name)
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                row.setdefault(
                    "source",
                    "top500"
                    if name.startswith("repo-") and "supplement" not in name
                    else "supplement",
                )
                rows.append(row)
    if not rows:
        raise ForgeError("repository capability matrix is missing", "matrix")
    return rows


def query(
    text: str = "", module: str | None = None, decision: str | None = None, limit: int = 25
) -> dict[str, Any]:
    rows = load_matrix()
    terms = [t for t in text.lower().split() if t]
    result = []
    for row in rows:
        blob = " ".join(str(v) for v in row.values()).lower()
        if terms and not all(t in blob for t in terms):
            continue
        if module and row.get("forge_module") != module:
            continue
        if decision and row.get("forge_decision") != decision:
            continue
        result.append(row)
    return {"count": len(result), "rows": result[:limit]}


def summary() -> dict[str, Any]:
    rows = load_matrix()
    decisions: dict[str, int] = {}
    modules: dict[str, int] = {}
    for row in rows:
        decisions[row["forge_decision"]] = decisions.get(row["forge_decision"], 0) + 1
        modules[row["forge_module"]] = modules.get(row["forge_module"], 0) + 1
    return {"count": len(rows), "decisions": decisions, "modules": modules}


def record_decision(
    project: dict[str, Any], repository: str, decision: str, reason: str
) -> dict[str, Any]:
    if decision not in ("RUNTIME", "INTEROP", "PATTERN", "REFERENCE", "EVALUATE", "REJECT"):
        raise ForgeError("invalid repository decision", "repo_decision")
    entry = {"repository": repository, "decision": decision, "reason": reason}
    project.setdefault("repo_decisions", []).append(entry)
    return entry


def export_matrix(target: Path) -> Path:
    import shutil

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_resource("repo-capability-matrix.csv"), target)
    return target
