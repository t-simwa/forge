from __future__ import annotations

from typing import Any

from .core import ForgeError, new_id, normalize, now
from .lifecycle import STAGES, ensure_stage_state
from .questions import for_stage


def apply_recommendations(questions: list[dict[str, Any]], recommendations: dict[str, Any]) -> None:
    for q in questions:
        for o in q["options"]:
            o["recommended"] = False
            o.pop("recommendation_reason", None)
            o.pop("recommendation_sources", None)
    for qid, entry in (recommendations.get("questions") or {}).items():
        match: dict[str, Any] | None = None
        for candidate in questions:
            if candidate["id"] == qid:
                match = candidate
                break
        if match is None:
            continue
        q = match
        values = set(entry.get("recommended") or [])
        for o in q["options"]:
            if o["value"] in values:
                o["recommended"] = True
                o["recommendation_reason"] = entry.get("reason", "")
                o["recommendation_sources"] = entry.get("sources", [])


def batch_size(stage_id: str) -> int:
    questions = for_stage(stage_id)
    if len(questions) <= 3:
        return 2
    average = sum(len(q["options"]) for q in questions) / len(questions)
    return 2 if average >= 4 else 3


def batches(project: dict[str, Any], stage_id: str) -> list[dict[str, Any]]:
    stage = next((s for s in STAGES if s.id == stage_id), None)
    if not stage:
        raise ForgeError(f"unknown stage: {stage_id}", "stage")
    state = ensure_stage_state(project, stage_id)
    questions = for_stage(stage_id)
    apply_recommendations(questions, state.get("recommendations") or {})
    recorded = state.get("answers") or {}
    size = batch_size(stage_id)
    out = []
    for start in range(0, len(questions), size):
        chunk = questions[start : start + size]
        pending = [q for q in chunk if q["id"] not in recorded]
        if not pending:
            continue
        number = start // size + 1
        rec = (state.get("recommendations") or {}).get(str(number)) or {}
        out.append(
            {
                "stage": stage_id,
                "batch": number,
                "batch_size": size,
                "question_count": len(pending),
                "research_required": not rec.get("questions"),
                "recommendations_recorded": bool(rec.get("questions")),
                "batch_research_request": None
                if rec.get("questions")
                else {
                    "required": True,
                    "stage": stage_id,
                    "batch": number,
                    "project_brief": project.get("brief", {}),
                    "prior_answers": recorded,
                    "questions": pending,
                    "rules": [
                        "Research first with Parallel search and fetch.",
                        "Recommend only the best options for this project.",
                        "Respect recommendation_min and recommendation_max.",
                        "Cite at least one source for every recommendation.",
                    ],
                    "record_with": f"forge recommend <project> --stage {stage_id} --batch {number} --file <json>",
                },
                "question_tool": {
                    "questions": [question_tool(q) for q in pending],
                },
            }
        )
    return out


def question_tool(q: dict[str, Any]) -> dict[str, Any]:
    options = []
    for o in q["options"]:
        desc = o.get("description", "")
        if o.get("recommendation_reason"):
            desc += " Project fit: " + o["recommendation_reason"]
            if o.get("recommendation_sources"):
                desc += " Sources: " + ", ".join(o["recommendation_sources"][:2])
        options.append(
            {
                "value": o["value"],
                "label": ("(Recommended) " if o.get("recommended") else "") + o["label"],
                "description": desc,
                "recommended": bool(o.get("recommended")),
            }
        )
    return {
        "id": q["id"],
        "question": q["prompt"],
        "header": q["id"][:30],
        "options": options,
        "multiple": q["multiple"],
        "recommendation_min": q["recommendation_min"],
        "recommendation_max": q["recommendation_max"],
    }


def record_recommendations(
    project: dict[str, Any], stage_id: str, batch: int, payload: dict[str, Any]
) -> dict[str, Any]:
    stage = next((s for s in STAGES if s.id == stage_id), None)
    if not stage:
        raise ForgeError(f"unknown stage: {stage_id}", "stage")
    state = ensure_stage_state(project, stage_id)
    size = batch_size(stage_id)
    start = (batch - 1) * size
    expected_questions = [
        q
        for q in for_stage(stage_id)[start : start + size]
        if q["id"] not in state.get("answers", {})
    ]
    expected = {q["id"] for q in expected_questions}
    supplied = payload.get("questions") or {}
    if set(supplied) != expected:
        raise ForgeError(
            f"batch question mismatch; expected {sorted(expected)} got {sorted(supplied)}",
            "recommendation_questions",
        )
    clean: dict[str, Any] = {}
    for q in expected_questions:
        entry = supplied[q["id"]]
        values = list(entry.get("recommended") or [])
        valid = {o["value"] for o in q["options"]}
        if len(values) != len(set(values)):
            raise ForgeError(f"{q['id']}: duplicate values", "recommendation_duplicate")
        if any(v not in valid for v in values):
            raise ForgeError(f"{q['id']}: unknown option", "recommendation_option")
        if values and not (q["recommendation_min"] <= len(values) <= q["recommendation_max"]):
            raise ForgeError(
                f"{q['id']}: expected {q['recommendation_min']}-{q['recommendation_max']} recommendations",
                "recommendation_count",
            )
        reason = normalize(entry.get("reason") or "")
        sources = [s for s in entry.get("sources") or [] if s]
        if not reason:
            raise ForgeError(f"{q['id']}: reason required", "recommendation_reason")
        if values and not sources:
            raise ForgeError(f"{q['id']}: source required", "recommendation_source")
        clean[q["id"]] = {"recommended": values, "reason": reason, "sources": sources}
    state.setdefault("recommendations", {})[str(batch)] = {
        "batch": batch,
        "questions": clean,
        "research_status": payload.get("research_status", "complete"),
        "recorded_at": now(),
    }
    project.setdefault("decisions", []).append(
        {
            "id": new_id("dec"),
            "type": "recommendations",
            "stage": stage_id,
            "batch": batch,
            "at": now(),
        }
    )
    return state["recommendations"][str(batch)]


def answer(
    project: dict[str, Any], stage_id: str, question_id: str, values: list[str], note: str = ""
) -> dict[str, Any]:
    q = next((x for x in for_stage(stage_id) if x["id"] == question_id), None)
    if not q:
        raise ForgeError(f"unknown question: {question_id}", "question")
    valid = {o["value"] for o in q["options"]}
    if not values or any(v not in valid for v in values):
        raise ForgeError("answer contains unknown or empty values", "answer")
    if not q["multiple"] and len(values) != 1:
        raise ForgeError(f"{question_id} accepts one value", "answer_single")
    if q["multiple"] and not (q["recommendation_min"] <= len(values) <= q["recommendation_max"]):
        raise ForgeError(
            f"{question_id} accepts {q['recommendation_min']}-{q['recommendation_max']} values",
            "answer_count",
        )
    state = ensure_stage_state(project, stage_id)
    state.setdefault("answers", {})[question_id] = {
        "values": values,
        "note": note,
        "answered_at": now(),
    }
    project["updated_at"] = now()
    return state["answers"][question_id]
