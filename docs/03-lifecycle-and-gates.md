# 3. Lifecycle and gates

Forge uses an adaptive software product lifecycle informed by ISO/IEC/IEEE 12207, Stage-Gate, Google production readiness reviews, AI-DLC and spec-driven development. It is not a fixed waterfall: stages can overlap, iterate and recur, but every stage has a contract and every consequential boundary has a gate.

## 3.1 Lifecycle profiles

| Profile | Use | Mandatory stages |
|---|---|---|
| Prototype | disposable validation or internal spike | Intake, opportunity, users, business case, requirements, architecture, build, verification and operate |
| Product | production software with users | All 17 stages |
| Regulated / money-critical | payments, health, identity, compliance-sensitive | All 17 stages plus enhanced security, audit and reliability gates |
| Brownfield | existing product or codebase | All 17 stages with baseline evidence |

The profile is selected during intake and can be upgraded when risk increases. It cannot be silently downgraded after a production gate without a recorded decision.

## 3.2 Stages

### Stage 0 — Intake and framing

**Purpose:** turn a raw idea, document or repository into a bounded project.

**Inputs:** idea text, plan, documents, repository, prior product state.

**Activities:** MarkItDown intake, provenance capture, project profile selection, initial scope and non-goals, stakeholder and constraint capture.

**Artifacts:** `project.json`, `inputs/manifest.json`, `intake.md`, initial risk and tier.

**Exit:** project is registered; source provenance is complete; profile is selected.

**Gate G0 — Framing:** the project has a name, scope, non-goals, owner, profile and source inventory.

### Stage 1 — Opportunity and market research

**Purpose:** establish whether the problem is real and worth solving.

**Research:** market evidence, competitors, substitutes, demand signals, pricing, distribution, regulatory context.

**Artifacts:** `research/market.md`, `research/competitors.csv`, `evidence/sources.json`, opportunity brief.

**Exit:** problem statement, target segment and evidence quality are explicit.

**Gate G1 — Opportunity:** the problem has credible evidence and a defined target user; unresolved uncertainty is listed.

### Stage 2 — Users, jobs and domain evidence

**Purpose:** understand users, jobs, workflows and domain constraints before designing a solution.

**Research:** interviews, support data, public research, workflow observations, domain rules.

**Artifacts:** personas, jobs-to-be-done, journey map, glossary, domain rules, assumptions register.

**Exit:** the primary job and success outcome are testable.

**Gate G2 — User evidence:** the primary job, user segment and measurable outcome are supported by evidence.

### Stage 3 — Experience and service design

**Purpose:** design the end-to-end experience, interface states and human service handoffs before committing to a solution shape.

**Research:** journey observation, task analysis, accessibility needs, service blueprints, support and recovery evidence.

**Artifacts:** `experience-design.md` covering the primary journey, information architecture, empty/loading/error/recovery states, WCAG accessibility, usability evidence and service handoffs.

**Exit:** the critical journey, interface states, accessibility bar, usability method and human handoffs are explicit and reviewable.

**Gate G2.5 — Experience:** the journey, states, accessibility and usability evidence are complete, and human handoffs are owned.

### Stage 4 — Feasibility and constraints

**Purpose:** test technical, operational, legal and economic feasibility.

**Research:** technical spikes, vendor and licence review, data availability, regulatory obligations, delivery constraints.

**Artifacts:** feasibility memo, constraint register, build/buy/partner analysis, risk register.

**Exit:** fatal constraints are known; unresolved feasibility questions have experiments.

**Gate G3 — Feasibility:** no unmitigated fatal constraint; experiments have owners and stop conditions.

### Stage 5 — Business case and success metrics

**Purpose:** define the value case and the measurement contract.

**Artifacts:** business case, unit economics, success metrics, leading/lagging indicators, kill criteria, budget.

**Exit:** the project has a measurable definition of success and a stop condition.

**Gate G4 — Business case:** value, cost, risk and success metrics are coherent; spend boundary is recorded.

### Stage 6 — Product constitution

**Purpose:** define non-negotiable quality, security, privacy, accessibility, reliability and engineering standards.

**Artifacts:** `constitution.md`, quality attributes, architecture principles, coding and review standards, definition of done.

**Exit:** the constitution is versioned and accepted.

**Gate G5 — Constitution:** the project has enforceable principles and a definition of done.

### Stage 7 — Requirements and acceptance properties

**Purpose:** convert intent into a testable specification.

**Artifacts:** EARS requirements, invariants, correctness properties, acceptance criteria, non-goals, edge cases, traceability IDs.

**Exit:** every must-have requirement has an acceptance method; ambiguities are resolved or explicitly deferred.

**Gate G6 — Specification:** requirements are testable, traceable and consistent with the constitution.

### Stage 8 — Domain model and architecture

**Purpose:** define boundaries, data, interfaces, failure modes and quality tactics.

**Research:** candidate architectures, prior art, repository capability matrix, platform constraints.

**Artifacts:** context diagram, component model, data model, API contracts, ADRs, threat model input, non-functional targets.

**Exit:** architecture satisfies the quality attributes and has explicit trade-offs.

**Gate G7 — Architecture:** boundaries, data ownership, interfaces, failure behaviour and quality tactics are reviewable.

### Stage 9 — Security, privacy and compliance

**Purpose:** make trust boundaries and obligations explicit.

**Artifacts:** threat model, data classification, auth model, secrets model, retention/deletion, compliance register, abuse cases.

**Exit:** high-risk threats have controls and verification methods.

**Gate G8 — Trust:** no unresolved critical threat; compliance obligations have owners and evidence.

### Stage 10 — Data and integration design

**Purpose:** define persistence, migrations, integration contracts and failure handling.

**Artifacts:** schema, migration plan, idempotency model, event/outbox design, external adapter contracts, data lifecycle.

**Exit:** data flows and failure modes are testable.

**Gate G9 — Data and integration:** schemas, migrations, retries, idempotency and external contracts are reviewable.

### Stage 11 — Delivery plan and backlog

**Purpose:** decompose the work into reviewable waves with evidence.

**Artifacts:** wave plan, tasks linked to requirements, dependencies, test strategy, environment plan, release slices.

**Exit:** each wave has a reviewable outcome, validation command and stop condition.

**Gate G10 — Plan readiness:** the first wave is implementation-ready and the backlog is traceable.

### Stage 12 — Implementation waves

**Purpose:** build in small, reviewable increments.

**Activities:** generate code and tests, run checks, record evidence, update docs, manage deviations.

**Exit:** each wave satisfies its task contract; no known critical defect is hidden.

**Gate G11 — Wave complete:** code, tests, static checks, review evidence and docs are present.

### Stage 13 — Verification and evaluation

**Purpose:** establish that the product meets the specification and user outcome.

**Artifacts:** test report, coverage of money/critical paths, property tests, browser/E2E evidence, load results, usability/eval results, defect register.

**Exit:** acceptance criteria pass or have approved exceptions.

**Gate G12 — Verification:** acceptance evidence is complete and reproducible.

### Stage 14 — Production readiness

**Purpose:** prove the product can be operated safely.

**Artifacts:** production readiness review, SLOs, dashboards, alerts, runbooks, backup/restore rehearsal, rollback, capacity, incident plan, security review.

**Exit:** operational ownership, observability and recovery are demonstrated.

**Gate G13 — Production readiness:** reliability, security, observability, backup/restore and rollback are evidenced.

### Stage 15 — Release and migration

**Purpose:** ship the exact tested artifact.

**Artifacts:** release notes, versioned artifact, migration/rollback plan, deployment receipt, approval record.

**Exit:** the released artifact hash matches the verified artifact.

**Gate G14 — Release:** artifact identity, migration, rollback and approval are complete.

### Stage 16 — Operate, learn and evolve

**Purpose:** run the product and feed evidence back into the lifecycle.

**Artifacts:** incident reviews, metric reviews, user feedback, cost review, maintenance backlog, deprecation/retirement decisions.

**Exit:** ongoing operation has owners, metrics and a next decision.

**Gate G15 — Operate:** the product has live health, learning and maintenance loops.

## 3.3 Gate rules

A gate result is one of:

- **PASS** — every required criterion has evidence.
- **PASS WITH CONDITIONS** — minor gaps with an owner, deadline and follow-up task.
- **FAIL** — a required criterion is unmet.
- **WAIVED** — a recorded human decision with rationale and expiry.

Rules:

1. No gate passes on prose alone; evidence must be named and linked.
2. A failed gate stops forward movement but does not stop research or repair.
3. A waiver expires and creates a follow-up task.
4. Downstream gates are invalidated when an upstream decision changes materially.
5. A gate record includes inputs, evidence, decision, approver, timestamp and hash.
6. From build onward, declared architecture boundaries, allow-lists and acyclic rules are checked
   against the code graph; a violation or malformed rule file fails the gate.

## 3.4 Stage navigator

Every stage response includes:

- all stages and status;
- current stage and gate;
- next required action;
- blockers;
- skip, redo, pause, resume and return actions.

Skipping a mandatory stage is allowed only with a recorded reason and invalidates all downstream gates that depend on it.
