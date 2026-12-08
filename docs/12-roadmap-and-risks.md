# 12. Roadmap and risks

## 12.1 Delivery phases

### Phase 0 — Blueprint approval

Deliverables: requirements, architecture, lifecycle, protocols, repo matrix, MarkItDown policy.

Exit: user approves.

### Phase 1 — Core skeleton

- package, config, IDs, atomic writes, locks;
- project registry;
- event log, projection and checkpoints;
- CLI envelope;
- `forge doctor`, `forge init`, `forge projects`, `forge status`, `forge resume`;
- tests for state and crash recovery.

Exit: project can be paused and resumed in a new process.

### Phase 2 — Lifecycle and questions

- stage profiles and navigator;
- question batches;
- stage and batch research requests;
- recommendation recording;
- gate state machine;
- pause/skip/redo/resume.

Exit: one stage can run end to end with evidence-backed questions.

### Phase 3 — Spec and delivery

- canonical spec;
- EARS validation;
- properties and traceability;
- wave plan and task contracts;
- spec interop;
- drift detection.

Exit: a synthetic idea produces a reviewable spec and wave plan.

### Phase 4 — Evidence and gates

- command receipts;
- artifact hashes;
- deterministic gate runner;
- production readiness checklist;
- export/import.

Exit: a gate cannot pass without evidence.

### Phase 5 — Documentation

- MarkItDown intake;
- stage docs and ADRs;
- Archify diagrams;
- HTML/PDF dossier;
- repo capability matrix query.

Exit: a complete project dossier generated from state.

### Phase 6 — Synthetic pilot

- execute the full lifecycle;
- pause and resume at every stage;
- verify all receipts;
- fix gaps.

Exit: all pilot criteria pass.

### Phase 7 — Biashara benchmark

- map Biashara;
- run discovery through architecture on Forge;
- compare output to the plan;
- record engine gaps.

Exit: no special-case stages required.

## 12.2 Risk register

| Risk | Impact | Mitigation |
|---|---|---|
| Research becomes slow and expensive | project stalls | stage/batch budgets, caching, deep-research approval |
| Question fatigue | user disengages | adaptive batches, strong recommendations, defer options |
| Specs decay | implementation drift | traceability, drift checks, gate invalidation |
| State corruption | lost work | append-only log, checkpoints, atomic writes, rebuild |
| Too many integrations | dependency and licence risk | capability matrix, runtime shortlist, review gates |
| Gate theatre | false confidence | evidence-only pass, independent verification, no silent waiver |
| Documentation bloat | unreadable dossier | structured sections, summary first, source ledger |
| Model hallucination | false recommendations | source ledger, confidence, contradictions, evidence gaps |
| Local path assumptions | portability | path abstraction, Windows-first tests, spaces tested |
| MarkItDown PDF limits | bad requirements | Docling/MinerU fallback and provenance |
| Power loss during writes | corrupt state | fsync/rename, recovery on next start |

## 12.3 Success metrics

- 100% of stages resume without chat history.
- 100% of recommendations have evidence or an explicit gap.
- 100% of gate passes have named evidence.
- 100% of implementation tasks trace to requirements.
- 0 silent state corruption in crash tests.
- 0 orphaned or unhashed artifacts at gate time.
- A new session can state the next action in under 10 seconds.

## 12.4 Open decisions for implementation

1. Exact event serialization and hashing library.
2. SQLite projection schema and migration policy.
3. Whether Archify is mandatory for diagrams or optional in v1.
4. Whether Graphify is a hard dependency or an optional adapter.
5. PDF renderer: local Chromium via Playwright or reportlab.
6. Project ID format: ULID vs UUIDv7.
7. Research budget unit: calls, tokens or currency.
8. Packaging: pipx, uv tool or local console script.

These are implementation decisions, not unresolved product scope.
