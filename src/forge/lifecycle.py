from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .core import ForgeError, now


@dataclass(frozen=True)
class Stage:
    id: str
    name: str
    purpose: str
    artifacts: tuple[str, ...]
    gate: str
    queries: tuple[str, ...]
    mandatory: bool = True


STAGES: tuple[Stage, ...] = (
    Stage(
        "intake",
        "Intake and framing",
        "Bound the project and preserve provenance.",
        ("intake.md", "inputs/manifest.json"),
        "G0",
        ("problem framing", "software product feasibility"),
    ),
    Stage(
        "opportunity",
        "Opportunity and market research",
        "Establish whether the problem is real and worth solving.",
        ("research/market.md", "research/competitors.csv"),
        "G1",
        ("market demand", "competitor landscape", "pricing"),
    ),
    Stage(
        "users",
        "Users, jobs and domain evidence",
        "Understand users, jobs and domain constraints.",
        ("research/users.md", "research/jobs.csv"),
        "G2",
        ("user research", "jobs to be done", "domain workflow"),
    ),
    Stage(
        "experience",
        "Experience and service design",
        "Design the end-to-end journey, interface states and human service handoffs.",
        ("experience-design.md",),
        "G2.5",
        ("user journey", "service blueprint", "accessibility", "usability testing"),
    ),
    Stage(
        "feasibility",
        "Feasibility and constraints",
        "Test technical, operational, legal and economic feasibility.",
        ("research/feasibility.md", "research/constraints.json"),
        "G3",
        ("technical feasibility", "regulatory constraints"),
    ),
    Stage(
        "business-case",
        "Business case and success metrics",
        "Define value, cost and measurement.",
        ("business-case.md", "metrics.json"),
        "G4",
        ("unit economics", "success metrics"),
    ),
    Stage(
        "constitution",
        "Product constitution",
        "Set quality, security, privacy and engineering standards.",
        ("constitution.md", "standards.json"),
        "G5",
        ("engineering standards", "quality attributes"),
    ),
    Stage(
        "requirements",
        "Requirements and acceptance properties",
        "Convert intent into a testable specification.",
        ("spec/requirements.md", "spec/properties.md"),
        "G6",
        ("functional requirements", "correctness properties"),
    ),
    Stage(
        "architecture",
        "Domain model and architecture",
        "Define boundaries, data, interfaces and failure modes.",
        ("architecture/context.md", "architecture/decisions"),
        "G7",
        ("software architecture", "domain model"),
    ),
    Stage(
        "security",
        "Security, privacy and compliance",
        "Make trust boundaries and obligations explicit.",
        ("security/threat-model.md", "security/compliance.json"),
        "G8",
        ("threat modelling", "privacy compliance"),
    ),
    Stage(
        "data",
        "Data and integration design",
        "Define persistence, migrations and integration contracts.",
        ("data/schema.md", "data/integrations.json"),
        "G9",
        ("database schema", "idempotency integration"),
    ),
    Stage(
        "plan",
        "Delivery plan and backlog",
        "Decompose work into reviewable waves.",
        ("plan/waves.json", "plan/tasks.json"),
        "G10",
        ("delivery planning", "task decomposition"),
    ),
    Stage(
        "build",
        "Implementation waves",
        "Build in small, reviewed increments.",
        ("delivery/results.json",),
        "G11",
        ("implementation evidence", "code review"),
    ),
    Stage(
        "verification",
        "Verification and evaluation",
        "Prove the product meets the specification.",
        ("verification/report.md", "verification/results.json"),
        "G12",
        ("test strategy", "acceptance testing"),
    ),
    Stage(
        "production",
        "Production readiness",
        "Prove safe operation, observability and recovery.",
        ("production/readiness.md", "production/runbook.md"),
        "G13",
        ("production readiness", "observability"),
    ),
    Stage(
        "release",
        "Release and migration",
        "Ship the exact verified artifact.",
        ("release/notes.md", "release/manifest.json"),
        "G14",
        ("release engineering", "migration rollback"),
    ),
    Stage(
        "operate",
        "Operate, learn and evolve",
        "Run, measure and feed evidence back.",
        ("operations/metrics.md", "operations/backlog.md"),
        "G15",
        ("operations", "incident review"),
    ),
)

STAGE_BY_ID = {s.id: s for s in STAGES}
STAGE_INDEX = {s.id: i for i, s in enumerate(STAGES)}

PROFILES = {
    "prototype": [
        "intake",
        "opportunity",
        "users",
        "business-case",
        "requirements",
        "architecture",
        "build",
        "verification",
        "operate",
    ],
    "product": [s.id for s in STAGES],
    "regulated": [s.id for s in STAGES],
    "brownfield": [s.id for s in STAGES],
}

BROWNFIELD_REQUIREMENTS = {
    "build": ("baseline", "risk"),
    "verification": ("baseline", "risk", "compatibility"),
    "production": ("baseline", "risk", "compatibility"),
    "release": ("baseline", "risk", "compatibility"),
    "operate": ("baseline", "risk", "compatibility"),
}


def brownfield_requirements(stage: str) -> list[str]:
    return list(BROWNFIELD_REQUIREMENTS.get(stage, ()))


def stage_def(ref: str) -> Stage:
    if ref in STAGE_BY_ID:
        return STAGE_BY_ID[ref]
    if ref.isdigit():
        index = int(ref)
        if 0 <= index < len(STAGES):
            return STAGES[index]
    raise ForgeError(f"unknown stage: {ref}", "unknown_stage")


def stage_state(project: dict[str, Any], stage_id: str) -> dict[str, Any]:
    return (project.get("stages") or {}).get(stage_id, {})


def stage_status(project: dict[str, Any], stage_id: str) -> str:
    return stage_state(project, stage_id).get("status", "pending")


def current_stage(project: dict[str, Any]) -> Stage:
    return stage_def(project["current_stage"])


def advance(project: dict[str, Any]) -> str:
    profile = project.get("profile", "product")
    allowed = PROFILES.get(profile, PROFILES["product"])
    current = project["current_stage"]
    try:
        index = allowed.index(current)
    except ValueError:
        index = -1
    for stage_id in allowed[index + 1 :]:
        if stage_state(project, stage_id).get("status") not in ("skipped", "complete"):
            project["current_stage"] = stage_id
            project["updated_at"] = now()
            return stage_id
    project["status"] = "complete"
    project["updated_at"] = now()
    return current


def navigator(project: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for stage in STAGES:
        state = stage_state(project, stage.id)
        rows.append(
            {
                "id": stage.id,
                "number": STAGE_INDEX[stage.id],
                "name": stage.name,
                "status": state.get("status", "pending"),
                "gate": stage.gate,
                "gate_status": state.get("gate_status", "open"),
                "current": stage.id == project.get("current_stage"),
            }
        )
    return rows


def ensure_stage_state(project: dict[str, Any], stage_id: str) -> dict[str, Any]:
    stages = project.setdefault("stages", {})
    state = stages.setdefault(
        stage_id,
        {
            "status": "current" if stage_id == project.get("current_stage") else "pending",
            "gate_status": "open",
            "answers": {},
            "research": {},
            "recommendations": {},
            "entered_at": now(),
        },
    )
    return state
