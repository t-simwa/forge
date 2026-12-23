from __future__ import annotations

from typing import Any

from .core import ForgeError, digest, new_id, normalize, now
from .lifecycle import STAGES, Stage, ensure_stage_state


def stage_request(project: dict[str, Any], stage: Stage) -> dict[str, Any]:
    state = ensure_stage_state(project, stage.id)
    return {
        "required": state.get("research", {}).get("status") != "complete",
        "stage": stage.id,
        "stage_name": stage.name,
        "objective": stage.purpose,
        "project_brief": project.get("brief", {}),
        "prior_decisions": project.get("decisions", []),
        "search_plan": list(stage.queries),
        "source_types": ["standards", "documentation", "market reports", "case studies"],
        "deliverable": {
            "synthesis": "markdown",
            "claims": [{"claim": "", "sources": [], "confidence": "high|medium|low"}],
            "contradictions": [],
        },
        "rules": [
            "Use Parallel search and fetch; do not answer from memory.",
            "Cross-check critical claims against a second source.",
            "Record source URL, title, date, excerpt and retrieval time.",
            "Use deep research only with budget approval.",
            "Cite a source URL for each claim where possible; unsupported claims are flagged for user review.",
        ],
        "record_with": f"forge research <project> --stage {stage.id} --file <research.json>",
    }


def record_research(
    project: dict[str, Any], stage_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    stage = next((s for s in STAGES if s.id == stage_id), None)
    if not stage:
        raise ForgeError(f"unknown stage: {stage_id}", "stage")
    state = ensure_stage_state(project, stage_id)
    sources = payload.get("sources") or []
    claims = payload.get("claims") or []
    if not isinstance(sources, list) or not isinstance(claims, list):
        raise ForgeError("research payload needs sources and claims lists", "research_shape")
    recorded = []
    for source in sources:
        url = (source.get("url") or "").strip()
        title = normalize(source.get("title") or "")
        if not url or not title:
            raise ForgeError("every source needs url and title", "source_shape")
        entry = {
            "id": new_id("src"),
            "url": url,
            "title": title,
            "publish_date": source.get("publish_date"),
            "retrieved_at": source.get("retrieved_at") or now(),
            "excerpt": normalize(source.get("excerpt") or "")[:2000],
            "confidence": source.get("confidence", "medium"),
            "content_hash": digest(source),
        }
        recorded.append(entry)
    recorded_claims = []
    warnings = []
    for index, claim in enumerate(claims, start=1):
        claim_text = normalize(str(claim.get("claim") or ""))[:120]
        if not claim_text:
            raise ForgeError(f"claim {index} needs text", "claim_shape")
        supported = bool(claim.get("sources"))
        entry = {**claim, "supported": supported}
        recorded_claims.append(entry)
        if not supported:
            warnings.append(
                {
                    "code": "unsupported_claim",
                    "claim_index": index,
                    "claim": claim_text,
                    "message": f"claim {index} has no source URL and needs user review",
                }
            )
    state["research"] = {
        "status": payload.get("status", "complete"),
        "synthesis": payload.get("synthesis", ""),
        "sources": recorded,
        "claims": recorded_claims,
        "warnings": warnings,
        "contradictions": payload.get("contradictions", []),
        "recorded_at": now(),
        "budget_units": int(payload.get("budget_units", 0)),
    }
    budget = project.setdefault(
        "research_budget", {"limit": 25, "used": 0, "approval_threshold": 20}
    )
    budget["used"] = int(budget.get("used", 0)) + int(payload.get("budget_units", 0))
    if budget["used"] > budget["limit"]:
        raise ForgeError(
            f"research budget exceeded: {budget['used']}/{budget['limit']}",
            "research_budget",
        )
    return state["research"]


def check_budget(project: dict[str, Any], units: int = 1) -> dict[str, Any]:
    budget = project.setdefault(
        "research_budget", {"limit": 25, "used": 0, "approval_threshold": 20}
    )
    projected = int(budget.get("used", 0)) + units
    return {
        "allowed": projected <= budget["limit"],
        "needs_approval": projected >= budget.get("approval_threshold", budget["limit"]),
        "used": budget.get("used", 0),
        "limit": budget["limit"],
        "projected": projected,
    }


def approve_budget(project: dict[str, Any], new_limit: int, reason: str) -> dict[str, Any]:
    if new_limit < project.get("research_budget", {}).get("used", 0):
        raise ForgeError("new budget is below already-used units", "budget")
    project.setdefault("research_budget", {})["limit"] = new_limit
    project["decisions"].append(
        {
            "id": new_id("dec"),
            "type": "research_budget",
            "value": new_limit,
            "reason": reason,
            "at": now(),
        }
    )
    return project["research_budget"]
