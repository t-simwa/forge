# 13. Implementation status

Version: 0.3.1  
Date: 2026-12-22

## Implemented surfaces

| Area | Status | Evidence |
|---|---|---|
| Project registry and creation | Implemented | `forge idea`, `forge projects`, registry mirror |
| 17-stage lifecycle and profiles | Implemented | `src/forge/lifecycle.py` |
| Stage navigator | Implemented | `forge next`, stage transitions |
| Pause, resume, skip and redo | Implemented | checkpoint tests |
| Append-only event log | Implemented | hash chain and `forge verify` |
| Checkpoints and next action | Implemented | `.forge/state/` |
| Research request and ledger | Implemented | `forge research`, source/claim validation |
| Research budget | Implemented | `forge budget` |
| Research-first question batches | Implemented | adaptive batches, batch research requests |
| Evidence-backed recommendations | Implemented | `forge recommend`, count and source checks |
| Answers and checkpointing | Implemented | `forge answer` |
| Canonical spec | Implemented | EARS, properties, trace |
| Spec Kit/OpenSpec export and import | Implemented | `forge spec` |
| Delivery plan and tasks | Implemented | `forge plan`, `forge task` |
| Evidence receipts | Implemented | `forge evidence` |
| Gates | Implemented | pass, conditional, fail, waive |
| Markdown/HTML/PDF dossier | Implemented | `forge docs` |
| MarkItDown intake | Implemented | `forge idea --doc` |
| Repository capability matrix | Implemented | 500 + supplements, `forge repo` |
| Archify/Graphify/Playwright checks | Implemented | `forge doctor`; Graphify 0.9.128 and skill installed |
| CLI and `/forge` command | Implemented | `src/forge/cli.py`, command protocol |
| Live Run Inspector | Implemented | `forge serve`, SSE status stream, web dashboard |
| Desktop inspector | Implemented | `forge desktop`, pywebview 5.x |
| Stage artifact contracts | Implemented | `src/forge/artifacts.py`; experience design requires journey, states, accessibility, usability evidence and service handoffs |
| Artifact registry and versions | Implemented | `.forge/artifact-registry.json` |
| Hard gate artifact enforcement | Implemented | `delivery.gate` |
| Architecture invariants | Implemented | `src/forge/context.py`, `forge invariant`; deterministic Python/JS/TS/Go import graph, declared boundaries, allow-lists and cycle checks; violations block high-risk gates and independent verification |
| Context plane | Implemented | `src/forge/context.py`, `forge context`; symbol, docs, dependency, decision, impact, test-plan and handoff queries; compact prompt briefs; step handoff copies; read-only agent policy |
| Artifact UI tab | Implemented | `/api/artifacts`, `/artifact/<id>` |
| State migrations | Implemented | schema 4 in `src/forge/migrations.py`, `forge migrate --dry-run`, versioned backup |
| Derived live todos | Implemented | `status_view()` in `src/forge/ui.py` |
| Step-approved autonomy runbook | Implemented | `src/forge/autonomy.py`, `forge run` |
| Approval card and review views | Implemented | `src/forge/card.py`; `forge run next` decision card with diff/command/artifact/environment previews, `forge review diff`, `forge review evidence`, web Run-tab card with approve/reject/diff/evidence |
| Interactive Kilo session skill and screen engine | Implemented | `src/forge/session.py`, `kilo/forge/SKILL.md` + references, concise `/forge` launcher, `scripts/install_kilo_integration.py`; guided question/todo UX, explicit approvals, stage questions, human/manual/interrupted states, 38-feature category hub and global skill installation |
| Durable run journal, resume and crash tests | Implemented | `src/forge/journal.py`, `agent.py`, `autonomy.py`, `github.py`, `deploy.py`, `cli.py`; SQLite activity/event journal with leases, idempotency keys, stored-result replay, uncertain-side-effect reconciliation, streamed model/tool activities, resume-prompt replay context, resume within original unexpired approval/scope, journal CLI and crash-injection tests |
| Review 8.4 defect fixes | Implemented | `autonomy.py`, `card.py`, `artifacts.py`, `ui.py`, `cli.py`; accurate approval-mode error, reserved serial workers label, publish after gate pass with current evidence, hand-written JUnit/CycloneDX/SARIF rejection with tool gates authoritative, approval previews, and read-only status/review projections with deterministic step IDs |
| Run telemetry, metrics and OpenTelemetry export | Implemented | `src/forge/telemetry.py`, `src/forge/otel.py`; run/attempt/model/tool spans with trace IDs, tokens, cost and outcome in `.forge/telemetry.jsonl`; `forge telemetry`, web Telemetry tab; success, first-pass, rework, approval latency/reversal, cost and time per stage, trace completeness and policy-denial rate; OTLP JSON file export and optional OTLP/HTTP POST with GenAI semantic attributes, safe URL/redirect/size/timeout constraints and optional `FORGE_OTLP_TOKEN` |
| Golden evaluation harness and trajectory grading | Implemented | `src/forge/eval.py`, `src/forge/trajectory.py`, `tests/golden/`; five hidden-test projects with safe trajectory fixtures, requirement mapping, secret/SAST review, artifact quality, repeated-run variance, cost-quality Pareto, strict baseline gate and failure taxonomy; deterministic G-09 approval/policy/scope/test/trace/retry/evidence/state grading in eval and verification gates; `forge eval list|run|report|gate` |
| Agent executor and repair loop | Implemented | `src/forge/agent.py`, three repair attempts |
| Stack detection and CI/Docker baseline | Implemented | `src/forge/stacks.py`, `forge stack` |
| GitHub repository automation | Implemented | `src/forge/github.py`, private repo, PR-only review flow, required `verify`, merge queue, no bypass, secret scanning, Dependabot |
| Local Docker deployment policy | Implemented | `forge run` deploy step; migration, health, smoke and previous-release rollback rehearsal with deployment records; explicit skip when Docker is absent |
| Remote deployment adapters | Implemented | `src/forge/deploy.py`, `forge deploy`; command and webhook adapters, single-use environment/artifact approvals, config and artifact invalidation, mandatory health checks and deployment records |
| Extension system | Implemented | `src/forge/extensions.py`, `forge extension`; validated catalog, preset/extension/workflow/overlay/bundle composition, additive gate requirements, tamper detection, legacy HMAC signatures and gate-weakening blocks |
| Plugin trust and signed registry | Implemented | `src/forge/ed25519.py`, `src/forge/plugin_trust.py`, `forge extension keygen|trust|sign|validate|registry`; pure-Python Ed25519, pinned trust store with expiry/revocation/rotation, fail-closed public-key policy when a trust store is active, signed shared-directory/HTTPS registry with digest/identity verification and install metadata |
| Brownfield mode | Implemented | `src/forge/brownfield.py`, `forge brownfield`; baseline test capture, context-backed risk map, test preservation, full rerun, contract compatibility, gate requirements and evidence |
| Portfolio dashboard | Implemented | `telemetry.portfolio`, `forge portfolio`, `GET /api/portfolio` and the inspector Portfolio tab; stage duration, cost, runs and escaped-defect comparison across projects |
| Stage skills | Implemented | `src/forge/skills.py`, `forge skill`; generated Agent Skills for all 17 stages, structural validation and golden-project coverage evaluation |
| Model router | Implemented | `src/forge/router.py`, `forge router`; task/risk/tier selection, project/stage/step budgets, fallback attempts and model flags |
| Context compression | Implemented | `src/forge/compression.py`, `forge compress`; prompt, handoff and log limits with fatal-line preservation, deduplication and over-limit reporting |
| Workspace graph | Implemented | `src/forge/workspace.py`, `forge workspace`; workspace manifest plus npm/uv/go.work/Cargo discovery, dependency/import graph, build order, rules, cycles, drift checks, workspace-aware context and gate enforcement |
| Signed event log and approvals | Implemented | `src/forge/signing.py`, `forge verify`; optional HMAC-SHA256 event and gate/step/deployment/artifact approval signatures, key-id fingerprints, strict mode, tamper rejection in gates and verification |
| Incident and postmortem workflow | Implemented | `src/forge/incidents.py`, `forge incident`; incident lifecycle, timeline, deployment links, postmortems, corrective actions, operate gate/verify/autonomy loop blocking and incident evidence |
| Human-only setup wizard | Implemented | `src/forge/wizard.py`, `forge wizard`; built-in credential/infrastructure catalog, custom manifest steps, hidden `.env.local` capture, runbooks, presence/manual checks, live gate/verify/autonomy blocking, agent command denial and human-step evidence |
| Provider-neutral gateway | Implemented | `src/forge/gateway.py`, `forge gateway`, `telemetry.py`; OpenAI-compatible gateway config, ordered gateway/model fallback, strict URL/redirect/key/key hygiene, bounded responses, gateway_calls ledger merged into telemetry totals, cost-per-stage, portfolio metrics and router budgets |
| Local and remote artifact cache | Implemented | `src/forge/cache.py`, `forge cache`, `toolchain.py`, `artifacts.py`, `docs.py`, `autonomy.py`, `telemetry.py`; opt-in content-addressed local store with TTL/size/LRU, verification result reuse and build-output restore, artifact/docs/research payload reuse, shared-directory/HTTPS remote sync with digest verification, evidence/telemetry provenance |
| Validation and evidence bridge | Implemented | `src/forge/toolchain.py`, `forge validate` |
| Security gates | Implemented | `src/forge/security.py`, `forge security`; secret, SAST, SCA, licence and IaC findings in JSON/SARIF; high or critical findings block |
| Supply-chain evidence | Implemented | `src/forge/supply_chain.py`, `forge supply-chain`; CycloneDX SBOM, JUnit, coverage, in-toto provenance, hash verification, release gate and GitHub asset attachment |
| Browser verification | Implemented | `src/forge/browser.py`, `forge browser`; headless journey for Vite, Next, Node, Django and static apps with trace, console and accessibility artifacts; failed journeys block verification |
| Web approve/reject API | Implemented | `/api/run`, inspector runbook controls |
| Export/import | Implemented | `forge export`, `forge import` |
| Hash-bound evidence packets | Implemented | `src/forge/evidence.py`; gates and step approvals bound to candidate, artifacts and expiry |
| Independent verifier | Implemented | `src/forge/verification.py`; read-only review copy, separate run, critical findings block |
| Task-graph TDD | Implemented | `src/forge/tasks.py`; red, green, affected-test validation, review, commit and merge in isolated worktrees; full suite once at integration |
| Context plane | Implemented | `src/forge/context.py`, `forge context`; symbol/docs/dependency/decision indexes, reverse impact, test-plan selection, brief and handoff artifacts |
| Mutation testing | Implemented | `src/forge/mutation.py`, `forge mutation`; AST-seeded mutants for declared critical Python modules, threshold enforcement, report and evidence |
| Contract testing | Implemented | `src/forge/contract.py`, `forge contract`; OpenAPI 3.x/AsyncAPI 2.x/3.x structural validation, live spec comparison, response probes, report and evidence |
| Accessibility gate | Implemented | `src/forge/accessibility.py`, `forge accessibility`; WCAG 2.2 AA audit of the primary journey with axe-core or a native fallback, blocking critical impacts, report and evidence |
| Performance gate | Implemented | `src/forge/performance.py`, `forge performance`; deterministic smoke load test with p95 and error-rate budgets, report and evidence |
| Test suite | Implemented | 277 tests including full lifecycle, task graph, affected-test selection and integration, mutation, contract, accessibility and performance gates, local deployment/rollback rehearsal, remote deployment approvals and adapters, extension catalog and gate protection, Ed25519 plugin trust and signed registry, review 8.4 defect fixes, G-09 trajectory/state/recovery evaluation, G-15 OpenTelemetry export and observability metrics, durable run journal and crash-safe idempotent resume, interactive Kilo skill/session screens, Parallel-only research hardening, brownfield baseline/risk/compatibility, portfolio metrics, stage-skill packaging/evaluation, model routing/budgets, context compression, workspace/monorepo and multi-repository graphs, signed event logs and approvals, incident/postmortem workflow, human-only setup wizard, provider-neutral model gateway, local/remote artifact cache, autonomous runbook, telemetry, golden evaluation, evidence binding, architecture invariants, context-plane queries and handoff, security gates, supply-chain generation/verification, browser journey evidence and PR-only GitHub flow |
| Local verification | Implemented | `scripts/verify-fast.py` pre-push fast path, `scripts/verify.py` full release gate, `scripts/secret_scan.py`; GitHub Actions disabled |
| Private repository | Implemented | `https://github.com/t-simwa/forge` |

## Requirement trace

| Requirement group | Module |
|---|---|
| FR-001–005 project and intake | `state`, `registry`, `adapters`, `cli` |
| FR-010–014 lifecycle and gates | `lifecycle`, `delivery`, `cli` |
| FR-020–027 research | `research`, `questioning` |
| FR-030–036 questions | `questions`, `questioning` |
| FR-040–045 spec | `spec` |
| FR-050–054 delivery | `delivery` |
| FR-060–065 verification | `delivery`, `docs`, `toolchain` |
| FR-070–074 documentation | `docs`, `state` |
| FR-080–084 repository intelligence | `repo_intel` |
| FR-090–096 autonomy, GitHub and desktop | `autonomy`, `agent`, `github`, `stacks`, `desktop` |
| NFR-001–015 | `state`, `core`, `config`, `policy` |

## Verification

| Check | Result |
|---|---|
| `python -m ruff check src tests` | pass |
| `python -m mypy src` | pass |
| `python -m pytest` | 276 passed |
| Full 17-stage synthetic lifecycle | pass |
| Step-approved intake gate and advance | pass |
| Event-chain verification | pass |
| HTML/PDF dossier | pass |
| Package build | wheel and sdist built |
| Local pre-push verification | Fast path: Ruff, format and mypy; full verify adds pytest, build and history secret scan |
| `forge doctor` | GitHub and desktop available; Docker absent on this host |
| `forge desktop --check` | pywebview available |

## Known limits

- The default executor launches the installed Kilo CLI; direct model API execution is not used.
- Docker is absent on the current host, so local deployment records an explicit skip.
- Remote deployment command and webhook adapters are exercised against local fixtures; no external provider credentials or hosted rollback path are bundled.
- Plugin trust is pinned-key Ed25519 without an external CA/transparency-log or Sigstore identity layer; a configured registry is trusted only through its signed index and trusted manifest keys, and private seed files must be protected by the operator. Trust stores live in the project or an explicit/env path; explicit trust files are not automatically copied into the project store.
- Autonomy execution is serial; the `workers` setting is stored only for forward compatibility and explicitly labelled reserved. JUnit, CycloneDX SBOM and SARIF evidence is generated by tool gates (supply-chain and security), never authored through artifact scaffold/add; release publication occurs only after the release gate passes with current evidence.
- The artifact cache is disabled until `.forge/cache.json` enables it. Remote cache access is explicit unless `auto_pull`/`auto_push` is set, and a configured remote is trusted to serve well-formed entries for requested keys after digest verification; local entries are not encrypted at rest.
- G-09 trajectory grading is deterministic rule-based evaluation, not an LLM judge; it grades recorded project telemetry/events/approvals/evidence, explicit trajectory fixtures, and workspace state. Durable run journal/resume is implemented for local SQLite execution; semantic cross-session memory beyond journal replay context, hosted rollback/environment promotion, cross-repository branch orchestration and an operated public registry service remain open.
- G-15 OpenTelemetry export emits OTLP JSON (file or HTTP POST to `/v1/traces`) with optional bearer authentication; it does not ship protobuf OTLP or auto-instrumentation, and network export is explicit-only (offline local telemetry remains the default).
- SBOM generation prefers `cyclonedx-py` or `syft` and falls back to deterministic manifest parsing; `cosign` signing requires `FORGE_COSIGN_KEY`.
- Rust, Java and .NET coverage report `unsupported` with a reason when their coverage tooling is absent; the release gate still requires the coverage artifact.
- Optional deep research requires the user's approval and budget.
- Archify, Graphify and Playwright are optional external capabilities; `forge doctor` reports availability.
- The capability matrix is a snapshot and refreshes only by explicit command.
- The engine is single-user and local-first; it is not a hosted multi-tenant service.
