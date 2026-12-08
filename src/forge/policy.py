from __future__ import annotations

from typing import Any

from .core import ForgeError, now


def require_approval(project: dict[str, Any], action: str, reason: str) -> dict[str, Any]:
    decision = {
        "kind": action,
        "reason": reason,
        "requested_at": now(),
        "status": "pending",
    }
    project.setdefault("approvals", []).append(decision)
    return decision


def network_allowed(project: dict[str, Any], allow: bool) -> None:
    if allow and not project.get("allow_network", False):
        raise ForgeError(
            "network is disabled for this project; add a recorded approval first",
            "network_denied",
        )


def classify_path(root: str, target: str) -> str:
    from pathlib import Path

    base = Path(root).resolve()
    path = Path(target).resolve()
    try:
        path.relative_to(base)
        return "inside"
    except ValueError:
        return "outside"
