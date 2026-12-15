from __future__ import annotations

from pathlib import Path
from typing import Any

from . import telemetry
from .core import ForgeError, read_json

CONFIG_FILES = (".forge/router.json", "router.json")
TIERS = {"fast": 0, "standard": 1, "review": 2}
KIND_TIER = {
    "research": "fast",
    "artifacts": "standard",
    "implementation": "standard",
    "repair": "standard",
    "verification": "review",
    "deploy": "review",
}
KIND_ALIASES = {
    "task-red": "implementation",
    "task-green": "implementation",
    "task-review": "verification",
    "task-repair": "repair",
}
RISK_TIER = {"low": "fast", "medium": "standard", "high": "review", "critical": "review"}


def _config(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    for relative in CONFIG_FILES:
        path = root / relative
        if not path.exists():
            continue
        data = read_json(path, None)
        if not isinstance(data, dict):
            raise ForgeError(f"{relative} must contain a JSON object", "router_config")
        models = data.get("models") or {}
        if not isinstance(models, dict):
            raise ForgeError("router models must be a JSON object", "router_config")
        for identifier, row in models.items():
            if not isinstance(row, dict):
                raise ForgeError(f"router model {identifier} must be an object", "router_config")
            if row.get("tier") not in TIERS:
                raise ForgeError(f"router model {identifier} has an unknown tier", "router_config")
            if not row.get("provider") or not row.get("model"):
                raise ForgeError(
                    f"router model {identifier} requires provider and model", "router_config"
                )
        tasks = data.get("tasks") or {}
        if not isinstance(tasks, dict):
            raise ForgeError("router tasks must be a JSON object", "router_config")
        return data
    return {}


def _usage(project: dict[str, Any], stage: str) -> dict[str, Any]:
    data = telemetry.metrics(project)
    total = data.get("total") or {}
    stage_rows = data.get("cost_per_stage") or {}
    stage_cost = (stage_rows.get(stage) or {}).get("cost") or {}
    return {
        "cost": float((total.get("cost") or {}).get("amount") or 0),
        "captured": bool((total.get("cost") or {}).get("captured")),
        "tokens": int((total.get("tokens") or {}).get("total") or 0),
        "stage_cost": float(stage_cost.get("amount") or 0),
        "stage_captured": bool(stage_cost.get("captured")),
        "stage_tokens": int(((stage_rows.get(stage) or {}).get("tokens") or {}).get("total") or 0),
    }


def _limit(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def budget(project: dict[str, Any], stage: str | None = None) -> dict[str, Any]:
    data = _config(project)
    limits = data.get("budgets") or {}
    stage = stage or project.get("current_stage") or "intake"
    usage = _usage(project, stage)
    result: dict[str, Any] = {"stage": stage, "usage": usage, "limits": limits}
    for scope, cost_key, token_key in (
        ("project", "cost", "tokens"),
        ("stage", "cost", "tokens"),
    ):
        row = limits.get(scope) or {}
        cost_limit = _limit(row.get(cost_key))
        token_limit = _limit(row.get(token_key))
        spent_cost = usage["cost"] if scope == "project" else usage["stage_cost"]
        spent_tokens = usage["tokens"] if scope == "project" else usage["stage_tokens"]
        result[scope] = {
            "cost_limit": cost_limit,
            "cost_remaining": None if cost_limit is None else max(0.0, cost_limit - spent_cost),
            "token_limit": token_limit,
            "token_remaining": None
            if token_limit is None
            else max(0, int(token_limit - spent_tokens)),
            "cost_exhausted": cost_limit is not None and spent_cost >= cost_limit,
            "tokens_exhausted": token_limit is not None and spent_tokens >= token_limit,
        }
    step = limits.get("step") or {}
    result["step"] = {
        "cost_limit": _limit(step.get("cost")),
        "token_limit": _limit(step.get("tokens")),
        "minutes": _limit(step.get("minutes")),
    }
    attempt = limits.get("attempt") or {}
    result["attempt"] = {
        "cost_limit": _limit(attempt.get("cost")),
        "token_limit": _limit(attempt.get("tokens")),
        "minutes": _limit(attempt.get("minutes")),
    }
    result["allowed"] = not any(
        result[scope][f"{key}_exhausted"]
        for scope in ("project", "stage")
        for key in ("cost", "tokens")
    )
    return result


def _task_models(data: dict[str, Any], kind: str) -> tuple[list[str], str]:
    tasks = data.get("tasks") or {}
    key = KIND_ALIASES.get(kind, kind)
    row = tasks.get(key) or tasks.get(kind) or tasks.get("default")
    if row is None:
        return [], ""
    if isinstance(row, list):
        return [str(value) for value in row], KIND_TIER.get(key, "standard")
    if isinstance(row, dict):
        models = row.get("models") or []
        if not isinstance(models, list):
            raise ForgeError(f"router task {kind} models must be a list", "router_config")
        tier = row.get("min_tier") or KIND_TIER.get(key, "standard")
        if tier not in TIERS:
            raise ForgeError(f"router task {kind} has an unknown min_tier", "router_config")
        return [str(value) for value in models], tier
    raise ForgeError(f"router task {kind} must be a list or object", "router_config")


def route(
    project: dict[str, Any],
    kind: str,
    stage: str | None = None,
    risk: str | None = None,
) -> dict[str, Any]:
    data = _config(project)
    status = budget(project, stage)
    if not data:
        return {
            "ok": True,
            "configured": False,
            "kind": kind,
            "primary": None,
            "models": [],
            "fallback": False,
            "budget": status,
            "reason": "no router config; using the executor default model",
        }
    identifiers, minimum_tier = _task_models(data, kind)
    if not identifiers:
        raise ForgeError(f"router has no task route for {kind}", "router_task")
    required = RISK_TIER.get(str(risk or "").lower(), minimum_tier)
    required_rank = max(TIERS[minimum_tier], TIERS.get(required, 0))
    models = []
    for identifier in identifiers:
        row = (data.get("models") or {}).get(identifier)
        if not row:
            raise ForgeError(f"router references unknown model {identifier}", "router_model")
        if TIERS[str(row["tier"])] < required_rank:
            continue
        models.append(
            {
                "id": identifier,
                "provider": str(row["provider"]),
                "model": str(row["model"]),
                "selector": f"{row['provider']}/{row['model']}",
                "tier": row["tier"],
                "cost_per_1k": row.get("cost_per_1k"),
            }
        )
    if not models:
        raise ForgeError(
            f"no model meets the {kind} tier requirement ({minimum_tier})",
            "router_no_model",
        )
    if not status["allowed"]:
        models = []
    minutes = [
        float(value)
        for key in ("step", "attempt")
        for value in [status[key].get("minutes")]
        if value is not None
    ]
    route_timeout = int(min(minutes) * 60) if minutes else None
    return {
        "ok": bool(models),
        "configured": True,
        "kind": kind,
        "primary": models[0] if models else None,
        "models": models,
        "fallback": bool(data.get("fallback", True)),
        "budget": status,
        "reason": (
            "budget exhausted"
            if not models
            else f"{kind} route requires {required_rank and list(TIERS)[required_rank]} tier"
        ),
        "timeout": route_timeout,
    }


def within_step(
    project: dict[str, Any],
    stage: str | None,
    cost: dict[str, Any] | None,
    tokens: dict[str, Any] | None,
) -> dict[str, Any]:
    state = budget(project, stage)
    limits = [state.get("step") or {}, state.get("attempt") or {}]
    spent_cost = float((cost or {}).get("amount") or 0)
    spent_tokens = int((tokens or {}).get("total") or 0)
    cost_values: list[float] = []
    token_values: list[float] = []
    for row in limits:
        if row.get("cost_limit") is not None:
            cost_values.append(float(row["cost_limit"]))
        if row.get("token_limit") is not None:
            token_values.append(float(row["token_limit"]))
    cost_limit = min(cost_values) if cost_values else None
    token_limit = min(token_values) if token_values else None
    return {
        "ok": (cost_limit is None or spent_cost <= float(cost_limit))
        and (token_limit is None or spent_tokens <= float(token_limit)),
        "cost": spent_cost,
        "tokens": spent_tokens,
        "cost_limit": cost_limit,
        "token_limit": token_limit,
    }


def status(project: dict[str, Any]) -> dict[str, Any]:
    data = _config(project)
    stage = project.get("current_stage") or "intake"
    return {
        "ok": True,
        "configured": bool(data),
        "models": data.get("models") or {},
        "tasks": data.get("tasks") or {},
        "fallback": bool(data.get("fallback", True)),
        "budget": budget(project, stage),
    }


def render(data: dict[str, Any]) -> str:
    lines = [
        f"Router configured: {'yes' if data.get('configured') else 'no'}",
        f"Fallback: {'enabled' if data.get('fallback') else 'disabled'}",
    ]
    for name, row in (data.get("models") or {}).items():
        lines.append(f"  {name}: {row.get('provider')}/{row.get('model')} ({row.get('tier')})")
    for kind, row in (data.get("tasks") or {}).items():
        value = row.get("models") if isinstance(row, dict) else row
        lines.append(f"  {kind} -> {', '.join(str(item) for item in value or [])}")
    budget_row = data.get("budget") or {}
    project = budget_row.get("project") or {}
    stage = budget_row.get("stage") or {}
    lines.append(
        f"Budget: project cost remaining {project.get('cost_remaining')} / "
        f"tokens remaining {project.get('token_remaining')}; stage cost remaining "
        f"{stage.get('cost_remaining')} / tokens remaining {stage.get('token_remaining')}"
    )
    return "\n".join(lines)
