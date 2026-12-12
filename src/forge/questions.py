from __future__ import annotations

import copy
from typing import Any

from .core import ForgeError


def option(value: str, label: str, description: str) -> dict[str, Any]:
    return {"value": value, "label": label, "description": description, "recommended": False}


def question(
    qid: str,
    prompt: str,
    options: list[dict[str, Any]],
    *,
    multiple: bool = False,
    minimum: int = 1,
    maximum: int | None = None,
) -> dict[str, Any]:
    return {
        "id": qid,
        "prompt": prompt,
        "multiple": multiple,
        "recommendation_min": minimum,
        "recommendation_max": maximum or (minimum if not multiple else 3),
        "options": options,
    }


QUESTION_BANK: dict[str, list[dict[str, Any]]] = {
    "intake": [
        question(
            "profile",
            "Which lifecycle profile fits this product?",
            [
                option(
                    "product",
                    "Product",
                    "Production software with real users and a release lifecycle.",
                ),
                option(
                    "prototype",
                    "Prototype",
                    "A time-boxed validation or internal spike with disposable output.",
                ),
                option(
                    "regulated",
                    "Regulated",
                    "Money, health, identity or other compliance-sensitive scope.",
                ),
                option(
                    "brownfield",
                    "Brownfield",
                    "An existing product or codebase with users or operational constraints.",
                ),
            ],
        ),
        question(
            "scope",
            "What is explicitly outside this product's v1 scope?",
            [
                option(
                    "no-multitenant",
                    "No multi-tenancy",
                    "Single customer or single-tenant deployment.",
                ),
                option("no-mobile", "No native mobile app", "Responsive web or CLI only."),
                option(
                    "no-marketplace", "No marketplace", "No third-party supply side or payouts."
                ),
                option("no-ai", "No AI features", "Deterministic product behaviour only."),
            ],
            multiple=True,
            minimum=1,
            maximum=3,
        ),
        question(
            "success",
            "What is the primary success outcome?",
            [
                option("adoption", "Adoption", "Target users complete the core job repeatedly."),
                option("revenue", "Revenue", "The product produces measurable paid demand."),
                option("efficiency", "Efficiency", "A defined workflow becomes faster or cheaper."),
                option(
                    "risk",
                    "Risk reduction",
                    "The product removes a compliance, security or operational risk.",
                ),
            ],
        ),
    ],
    "opportunity": [
        question(
            "evidence",
            "Which evidence will establish demand?",
            [
                option(
                    "interviews",
                    "User interviews",
                    "Direct qualitative evidence from target users.",
                ),
                option(
                    "market-data",
                    "Market data",
                    "Published market size, adoption or spending data.",
                ),
                option(
                    "competitors", "Competitor analysis", "Existing products, pricing and gaps."
                ),
                option(
                    "behavior",
                    "Observed behaviour",
                    "Support tickets, workflow observation or transaction data.",
                ),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "segment",
            "Which segment is the beachhead?",
            [
                option("smb", "Small business", "Small teams with limited operations capacity."),
                option(
                    "midmarket", "Mid-market", "Larger teams with process and compliance needs."
                ),
                option(
                    "developer", "Developers", "Technical users who adopt through APIs or CLIs."
                ),
                option("internal", "Internal teams", "A single organisation's operators."),
            ],
        ),
        question(
            "differentiator",
            "What is the differentiator?",
            [
                option(
                    "workflow", "Workflow depth", "Best execution of one painful end-to-end job."
                ),
                option(
                    "integration", "Integration", "Native connection to a critical rail or system."
                ),
                option("price", "Price", "A materially lower total cost."),
                option("trust", "Trust", "Auditability, compliance or data ownership."),
            ],
            multiple=True,
            minimum=1,
            maximum=2,
        ),
    ],
    "users": [
        question(
            "job",
            "What is the primary job to be done?",
            [
                option("track", "Track obligations", "Know what is owed, paid or outstanding."),
                option("operate", "Operate a workflow", "Move work through a defined process."),
                option("comply", "Stay compliant", "Meet a regulatory or contractual obligation."),
                option("decide", "Make a decision", "Turn data into a clear operational choice."),
            ],
        ),
        question(
            "pain",
            "Which failure is most expensive today?",
            [
                option("errors", "Errors", "Mistakes create rework or financial loss."),
                option("delay", "Delay", "Work waits on manual coordination."),
                option("visibility", "Poor visibility", "Operators cannot see status or risk."),
                option(
                    "compliance", "Compliance exposure", "Deadlines or records are not dependable."
                ),
            ],
        ),
        question(
            "access",
            "What is the primary access context?",
            [
                option("mobile", "Mobile first", "Users operate from phones in the field."),
                option("desktop", "Desktop first", "Users work at a desk for long sessions."),
                option("api", "API first", "Other systems are the main consumers."),
                option("mixed", "Mixed", "Both human UI and system integrations matter."),
            ],
        ),
    ],
    "experience": [
        question(
            "critical_journey",
            "Which end-to-end journey must the first release perfect?",
            [
                option(
                    "first-value",
                    "First value",
                    "A new user reaches the core outcome without help.",
                ),
                option(
                    "repeat-work",
                    "Repeat work",
                    "A returning user completes the core job quickly.",
                ),
                option(
                    "recovery",
                    "Failure recovery",
                    "A user recovers from an error or interruption without losing work.",
                ),
                option(
                    "human-handoff",
                    "Human handoff",
                    "A user moves to a person and returns with context intact.",
                ),
            ],
        ),
        question(
            "interface_states",
            "Which interface states must be designed before build?",
            [
                option("empty", "Empty", "First use, no records or no results."),
                option("loading", "Loading", "Work in progress and slow responses."),
                option("error", "Error", "Validation, permission and service failures."),
                option("recovery", "Recovery", "Retry, undo, restore and return to task."),
            ],
            multiple=True,
            minimum=4,
            maximum=4,
        ),
        question(
            "accessibility",
            "What accessibility bar applies to the product?",
            [
                option("wcag-aa", "WCAG 2.2 AA", "The default public-product accessibility bar."),
                option(
                    "wcag-aaa",
                    "WCAG 2.2 AAA where feasible",
                    "An enhanced bar for high-stakes or public-sector users.",
                ),
                option(
                    "contractual",
                    "Contractual standard",
                    "A customer or regulator defines the required evidence.",
                ),
                option(
                    "baseline",
                    "Baseline keyboard and contrast",
                    "A documented lower bar with recorded residual risk.",
                ),
            ],
        ),
        question(
            "usability_evidence",
            "Which usability evidence will gate the design?",
            [
                option(
                    "moderated",
                    "Moderated task test",
                    "Observed representative users attempt the critical journey.",
                ),
                option(
                    "unmoderated",
                    "Unmoderated test",
                    "Recorded remote tasks with completion and time-on-task.",
                ),
                option(
                    "analytics",
                    "Production analytics",
                    "Funnel, drop-off and error evidence from real use.",
                ),
                option(
                    "support",
                    "Support shadowing",
                    "Observed tickets, calls and recovery attempts.",
                ),
            ],
            multiple=True,
            minimum=1,
            maximum=3,
        ),
        question(
            "service_handoff",
            "Where does a human take over from the software?",
            [
                option(
                    "support-recovery",
                    "Support recovery",
                    "An agent can resume the user's task with recorded context.",
                ),
                option(
                    "manual-review",
                    "Manual review",
                    "A person approves, corrects or releases an automated outcome.",
                ),
                option(
                    "assisted-onboarding",
                    "Assisted onboarding",
                    "A person sets up or migrates the user's account.",
                ),
                option(
                    "no-handoff",
                    "No human handoff",
                    "The journey is fully self-service with no operational queue.",
                ),
            ],
        ),
    ],
    "feasibility": [
        question(
            "constraint",
            "Which constraint is most likely to block delivery?",
            [
                option("technical", "Technical", "A capability or performance limit."),
                option(
                    "legal", "Legal or regulatory", "A licence, approval or compliance requirement."
                ),
                option("data", "Data access", "Required data is unavailable or unreliable."),
                option("operational", "Operational", "The team cannot run the system safely."),
            ],
        ),
        question(
            "spike",
            "What experiment reduces the biggest uncertainty?",
            [
                option("prototype", "Technical spike", "Prove the riskiest mechanism."),
                option("interview", "User test", "Test the workflow with real users."),
                option("vendor", "Vendor trial", "Test a rail, API or platform dependency."),
                option("load", "Load test", "Measure the operational envelope."),
            ],
        ),
        question(
            "buildbuy",
            "What is the default build/buy stance?",
            [
                option("build", "Build the differentiator", "Own the core advantage."),
                option(
                    "buy",
                    "Buy commodity capability",
                    "Use a proven dependency where it is not differentiating.",
                ),
                option("open", "Use open source", "Adopt a reviewed open-source component."),
                option("partner", "Partner", "Use a vendor or partner for a regulated capability."),
            ],
        ),
    ],
    "business-case": [
        question(
            "model",
            "What is the business model?",
            [
                option("subscription", "Subscription", "Recurring hosted or licensed fee."),
                option("usage", "Usage-based", "Price follows consumption or transactions."),
                option("open-core", "Open core", "Free self-host with a paid hosted tier."),
                option("internal", "Internal value", "Measured by cost or risk reduction."),
            ],
        ),
        question(
            "metric",
            "Which metric proves the business case?",
            [
                option("revenue", "Revenue", "Paid demand and expansion."),
                option("retention", "Retention", "Repeated use and renewal."),
                option("cycle", "Cycle time", "The job becomes materially faster."),
                option("cost", "Cost per job", "The unit cost falls."),
            ],
        ),
        question(
            "kill",
            "What is the kill criterion?",
            [
                option(
                    "demand",
                    "Insufficient demand",
                    "No credible adoption after the validation window.",
                ),
                option("margin", "Unsustainable margin", "Unit economics cannot reach the target."),
                option(
                    "risk", "Unacceptable risk", "Compliance or security risk cannot be mitigated."
                ),
                option("ops", "Unoperable", "The team cannot run it reliably."),
            ],
        ),
    ],
    "constitution": [
        question(
            "quality",
            "Which quality attribute is non-negotiable?",
            [
                option(
                    "correctness", "Correctness", "The product must not produce wrong outcomes."
                ),
                option("security", "Security", "Trust boundaries and data must be protected."),
                option("availability", "Availability", "The core job must remain available."),
                option(
                    "accessibility",
                    "Accessibility",
                    "The product must work for the intended users.",
                ),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "review",
            "What is the definition of done?",
            [
                option("tests", "Tests and static checks", "Automated checks pass."),
                option("review", "Independent review", "A separate review accepts the change."),
                option("docs", "Documentation", "Docs and ADRs are updated."),
                option(
                    "evidence",
                    "Evidence attached",
                    "Command output and artifact hashes are recorded.",
                ),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "change",
            "How should consequential changes be approved?",
            [
                option("gate", "Gate approval", "Explicit human approval before advancing."),
                option("risk", "Risk-based", "Only high-risk or irreversible changes pause."),
                option("pair", "Review pair", "A second reviewer must accept."),
                option("auto", "Autonomous with receipts", "Proceed and record evidence."),
            ],
        ),
    ],
    "requirements": [
        question(
            "req-style",
            "Which requirement style should be canonical?",
            [
                option("ears", "EARS", "Trigger/state/response statements with testable outcomes."),
                option(
                    "user-story", "User stories", "Role, goal and benefit with acceptance criteria."
                ),
                option("jobs", "Job statements", "Outcome-led statements tied to user progress."),
            ],
        ),
        question(
            "critical",
            "Which properties must be proven?",
            [
                option("idempotency", "Idempotency", "A repeated request produces one outcome."),
                option("tenancy", "Tenant isolation", "No cross-tenant access."),
                option("money", "Financial invariants", "Ledger and balances always reconcile."),
                option("availability", "Failure recovery", "Failures never report false success."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "acceptance",
            "What evidence closes acceptance?",
            [
                option("automated", "Automated tests", "Unit, integration and property tests."),
                option("browser", "Browser/E2E evidence", "Real UI verification."),
                option("load", "Load evidence", "Capacity and latency targets."),
                option("review", "Review sign-off", "A human accepts the behaviour."),
            ],
            multiple=True,
            minimum=1,
            maximum=3,
        ),
    ],
    "architecture": [
        question(
            "shape",
            "Which architecture shape fits?",
            [
                option(
                    "monolith", "Modular monolith", "One deployable with clear module boundaries."
                ),
                option("services", "Services", "Independent deployables with explicit contracts."),
                option("serverless", "Serverless", "Managed functions and event triggers."),
                option("local", "Local-first", "Offline-capable core with optional sync."),
            ],
        ),
        question(
            "data",
            "What is the primary data store?",
            [
                option("postgres", "PostgreSQL", "Relational integrity, transactions and SQL."),
                option("sqlite", "SQLite", "Single-node simplicity and portability."),
                option("document", "Document store", "Flexible schemas and document access."),
                option("files", "Files and object storage", "Artifacts, documents or media first."),
            ],
        ),
        question(
            "failure",
            "What failure posture is required?",
            [
                option("retry", "Retry with idempotency", "Transient failures are retried safely."),
                option("degrade", "Graceful degradation", "The core job survives dependency loss."),
                option("queue", "Durable queue", "Work is accepted and processed asynchronously."),
                option("strict", "Fail closed", "Unsafe operations stop rather than guess."),
            ],
            multiple=True,
            minimum=1,
            maximum=2,
        ),
    ],
    "security": [
        question(
            "trust",
            "Where are the trust boundaries?",
            [
                option("users", "End users", "Authentication and authorization."),
                option("tenants", "Tenants", "Isolation between customers."),
                option("integrations", "External integrations", "Third-party APIs and callbacks."),
                option("operators", "Operators/admins", "Privileged staff actions."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "secrets",
            "How are secrets handled?",
            [
                option("env", "Environment secrets", "Injected at deploy time."),
                option("vault", "Secret manager", "Central vault with rotation."),
                option(
                    "tenant",
                    "Tenant-side credentials",
                    "The customer supplies and controls credentials.",
                ),
                option("none", "No stored secrets", "The product never persists credentials."),
            ],
        ),
        question(
            "privacy",
            "What privacy obligation applies?",
            [
                option("minimal", "Data minimisation", "Collect only what the job needs."),
                option(
                    "retention",
                    "Retention and deletion",
                    "Explicit retention windows and deletion.",
                ),
                option("residency", "Data residency", "Data must remain in a jurisdiction."),
                option("pii", "Sensitive PII", "Field-level protection and least privilege."),
            ],
            multiple=True,
            minimum=1,
            maximum=3,
        ),
    ],
    "data": [
        question(
            "schema",
            "How should schema change be handled?",
            [
                option(
                    "migrations",
                    "Versioned migrations",
                    "Forward-only migrations with rollback plan.",
                ),
                option(
                    "expand", "Expand/contract", "Backward-compatible rollout for zero downtime."
                ),
                option("manual", "Manual DBA review", "Human approval for every change."),
            ],
        ),
        question(
            "idempotency",
            "What is the idempotency boundary?",
            [
                option("request", "Request key", "A client-supplied key prevents duplicates."),
                option("event", "Event ID", "Each event is processed once."),
                option("natural", "Natural key", "A domain identifier prevents duplicates."),
                option("none", "No duplicate risk", "Operations are naturally idempotent."),
            ],
        ),
        question(
            "integration",
            "How are external calls made safe?",
            [
                option(
                    "outbox", "Transactional outbox", "State and outbound event commit together."
                ),
                option(
                    "retry", "Retry with backoff", "Transient failures are retried within limits."
                ),
                option("webhook", "Signed webhooks", "Callbacks are verified and deduplicated."),
                option("manual", "Manual reconciliation", "Operators resolve exceptions."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
    ],
    "plan": [
        question(
            "waves",
            "How many delivery waves for v1?",
            [
                option("two", "Two waves", "Thin slice, then completion."),
                option("three", "Three waves", "Core, integration, production."),
                option("four", "Four waves", "Discovery slice, core, hardening, release."),
            ],
        ),
        question(
            "first",
            "What ships in the first wave?",
            [
                option("walking", "Walking skeleton", "One end-to-end path with tests."),
                option(
                    "contract",
                    "Contract and failure model",
                    "Types, interfaces and error vocabulary.",
                ),
                option("risk", "Riskiest mechanism", "The spike that de-risks the build."),
                option("ux", "Primary user job", "The smallest complete user outcome."),
            ],
        ),
        question(
            "stop",
            "What stops a wave?",
            [
                option("failing", "Failing required check", "No advance with a red gate."),
                option("scope", "Scope expansion", "New requirements need approval."),
                option("risk", "New critical risk", "Security or compliance blocker."),
                option("ambiguity", "Ambiguous spec", "No guessing accepted."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
    ],
    "build": [
        question(
            "mode",
            "How should implementation waves run?",
            [
                option("serial", "Serial", "One task at a time with checkpoints."),
                option("parallel", "Parallel", "Independent tasks in isolated branches."),
                option(
                    "paired", "Implement and review pair", "Separate generation and acceptance."
                ),
            ],
        ),
        question(
            "scope",
            "What may a task change?",
            [
                option("declared", "Declared files only", "No opportunistic edits."),
                option("module", "Declared module", "Any file in the owned module."),
                option("tests", "Code and tests", "Implementation and tests together."),
            ],
        ),
        question(
            "proof",
            "What must every task produce?",
            [
                option("tests", "Tests", "New or updated tests."),
                option("receipt", "Command receipt", "Exit code and output hash."),
                option("diff", "Reviewable diff", "A bounded change set."),
                option("docs", "Doc update", "Affected docs and ADRs."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
    ],
    "verification": [
        question(
            "levels",
            "Which verification levels are required?",
            [
                option("unit", "Unit", "Fast deterministic checks."),
                option("integration", "Integration", "Real dependencies and contracts."),
                option("e2e", "Browser/E2E", "Real user path."),
                option("property", "Property-based", "Invariants across generated inputs."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "load",
            "What load evidence is required?",
            [
                option("none", "None for v1", "No load target yet."),
                option("baseline", "Baseline", "Measure one expected workload."),
                option("peak", "Peak", "Measure expected peak with headroom."),
                option("soak", "Soak", "Measure sustained operation."),
            ],
        ),
        question(
            "defect",
            "When is a defect release-blocking?",
            [
                option("critical", "Critical only", "Data loss, security or money errors."),
                option("major", "Major and above", "Core job failures."),
                option("any", "Any known defect", "Zero-known-defect release."),
            ],
        ),
    ],
    "production": [
        question(
            "slo",
            "What is the first SLO?",
            [
                option("availability", "Availability", "Core job success rate."),
                option("latency", "Latency", "p95 time for the primary action."),
                option("freshness", "Data freshness", "Maximum acceptable staleness."),
                option("durability", "Durability", "No accepted write is lost."),
            ],
        ),
        question(
            "recovery",
            "What recovery evidence is required?",
            [
                option("backup", "Backup restore", "Restore into a clean environment."),
                option("rollback", "Rollback", "Return to the previous release."),
                option("pitr", "Point-in-time recovery", "Recover to a timestamp."),
                option("replay", "Event replay", "Rebuild projections from the log."),
            ],
            multiple=True,
            minimum=1,
            maximum=3,
        ),
        question(
            "ops",
            "Who operates the first release?",
            [
                option("owner", "Product owner", "The builder operates it."),
                option("sre", "SRE/ops", "A separate operator takes over."),
                option("managed", "Managed service", "A platform provides operations."),
            ],
        ),
    ],
    "release": [
        question(
            "strategy",
            "Which release strategy?",
            [
                option("direct", "Direct", "Single production release."),
                option("canary", "Canary", "Small traffic slice first."),
                option("bluegreen", "Blue/green", "Parallel environments and switch."),
                option("feature", "Feature flag", "Deploy dark and enable progressively."),
            ],
        ),
        question(
            "migration",
            "What migration is required?",
            [
                option("none", "None", "No state migration."),
                option("data", "Data migration", "Move or reshape existing data."),
                option("contract", "API contract migration", "Clients move to a new contract."),
                option("tenant", "Tenant migration", "Move customers between environments."),
            ],
        ),
        question(
            "rollback",
            "What is the rollback trigger?",
            [
                option("error", "Error rate", "A defined error threshold."),
                option("latency", "Latency", "A defined latency threshold."),
                option("data", "Data integrity", "Any reconciliation failure."),
                option("manual", "Manual only", "Human decision."),
            ],
        ),
    ],
    "operate": [
        question(
            "telemetry",
            "What is reviewed weekly?",
            [
                option("health", "Health and SLOs", "Availability, latency and errors."),
                option("usage", "Usage", "Activation, retention and core job completion."),
                option("cost", "Cost", "Infrastructure and unit cost."),
                option("risk", "Risk", "Security, compliance and incidents."),
            ],
            multiple=True,
            minimum=2,
            maximum=4,
        ),
        question(
            "learning",
            "How does user feedback enter the backlog?",
            [
                option("interviews", "Interviews", "Structured user conversations."),
                option("analytics", "Analytics", "Behaviour and funnel evidence."),
                option("support", "Support tickets", "Operational pain signals."),
                option("reviews", "Reviews and community", "Public feedback."),
            ],
            multiple=True,
            minimum=1,
            maximum=3,
        ),
        question(
            "retire",
            "When should a feature be retired?",
            [
                option("unused", "Unused", "No meaningful adoption."),
                option("cost", "Cost exceeds value", "Operational cost is unjustified."),
                option("risk", "Risk exceeds value", "Security or compliance exposure."),
                option("replaced", "Replaced", "A better capability exists."),
            ],
        ),
    ],
}


def for_stage(stage_id: str) -> list[dict[str, Any]]:
    if stage_id not in QUESTION_BANK:
        raise ForgeError(f"no question bank for stage {stage_id}", "question_bank")
    return copy.deepcopy(QUESTION_BANK[stage_id])


def all_questions(stage_id: str) -> dict[str, dict[str, Any]]:
    return {q["id"]: q for q in for_stage(stage_id)}
