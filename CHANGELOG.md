# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog and the project uses Semantic Versioning.

## [Unreleased]

### Changed

- Per-change verification is faster: `scripts/verify-fast.py` runs Ruff, format and mypy without
  the full pytest suite, package build or history secret scan, and the pre-push hook now uses it.
  Targeted tests use `--tests`; the secret scan is opt-in with `--secret-scan`.
  Targeted tests can be added with `--tests`; `scripts/verify.py`, `verify-fast.py --full`, or
  `FORGE_VERIFY_FULL=1` remains available for full release verification.

### Fixed

- `run next` now prepares a fresh approval for a current `failed` or `rejected` step by resetting
  it to `awaiting_approval`, clearing the stale error, recording a retry-prepared history event and
  preserving the attempt count. Refreshing the interactive session now shows the approval or
  question screen instead of looping on the failed screen.
- Trajectory gate evaluation is now scoped to the current stage and supersedes resolved history:
  prior-stage runs, spans, events, policy violations and gate packets cannot block future gates,
  and failed runs/policy events for steps that later completed no longer persist as blockers.
  Current-stage policy, scope and trace failures remain blocking.
- Trajectory recovery checks no longer block completed steps for historical retries across separate
  user approvals or for runs that failed during post-attempt validation. Per-run attempt budgets
  remain enforced, so `car-heaven` intake can advance after its successful retry.
- Research steps now accept claims without a source instead of failing; each unsupported claim is
  marked `supported: false`, returned with an `unsupported_claim` warning, and shown in
  `review evidence` for user review. The research prompt asks for citations where possible and
  allows unsupported assumptions to be kept with low confidence. `review evidence` also exposes
  failed-step status, attempt count and error in both JSON and text output.
- Research steps now use Parallel-only research without slow browser loops: `approval_rules`
  explicitly deny every Playwright/browser/webmcp tool (overriding merged global Kilo permissions),
  research launches get `PARALLEL_API_KEY` from the broker only for that step so the Parallel MCP
  server can start, prompts permit only `parallel_web_search`/`parallel_web_fetch` with bounded
  calls and forbid Playwright/browser/shell actions, research gets a 300-second cap, and research
  failures are no longer automatically "repaired" by restarting the same agent loop. Artifact
  repairs now use the read-only artifacts profile instead of the implementation profile. Step
  edit/write allow patterns now include workspace-relative forms for every ancestor worktree anchor
  (including the Windows drive root Kilo uses for non-Git sandboxes), fixing denied `research.json`
  writes when Kilo computes paths relative to `D:\` instead of the sandbox root.
- `/forge` with no project no longer jumps into the active or sole project. `session --action home`
  always shows the welcome screen (no projects) or the project picker (existing projects, active one
  merely marked recommended), so the user explicitly chooses to continue or start new.
- Review 8.4 defects: `update_settings` now reports only the supported `every_step` approval mode;
  the `workers` setting is explicitly labelled reserved with serial execution; publication is
  blocked until the release gate passes with current evidence and the publish step now runs after
  the gate; `artifact scaffold`/`add` and content validation reject hand-written JUnit, CycloneDX
  SBOM and SARIF evidence while tool-generated supply-chain/security reports remain authoritative;
  approval cards now include diff, command, artifact and environment previews in JSON, text and the
  web inspector; and autonomy view/status/review projections are read-only (deterministic step IDs,
  no project save or in-memory mutation), leaving persistence to explicit sync/next mutations.
  Existing fixes for GitHub ruleset admin bypass (zero bypass actors, PR/verify/merge queue) and
  deploy build/start/health/smoke/stop rehearsal are covered by regression tests.
- State migration now initializes lifecycle stages added after a project was created, so existing
  projects receive the experience stage with an idempotent backup and no rewritten answers.
- Release gates and publish no longer accept a missing, tampered or stale supply-chain record.
- Evidence dirtiness checks now ignore cache and build output in nested directories and parse porcelain paths that begin with a stripped leading space.
- Evidence packets now bind each check's command, kind and exit code, and reject checks added after packet creation.
- Task execution now follows dependency layers instead of delivery-plan order.
- Kilo permission manifests now use worktree-relative file rules and explicitly allow the step workspace through `external_directory`.
- Command URLs are now checked against the project host allowlist before execution.
- GitHub delivery now uses a review branch and pull request instead of direct pushes to `main`; merges require an approving review, a green `verify` check and the merge queue, with no admin bypass.

### Added

- Interactive Kilo session integration: `src/forge/session.py` and `forge session --json` add a
  deterministic `forge-session-v1` screen engine for welcome, project picker, approval cards,
  stage questions, manual/human waits, interrupted recovery, paused/failed/completed states and a
  full 38-feature/133-action category hub with parser-validated commands. The canonical
  `kilo/forge/SKILL.md` skill (plus protocol/examples references) and concise `/forge` launcher are
  installed globally into Kilo by `scripts/install_kilo_integration.py`; the skill uses `question`
  menus and `todowrite` progress, speaks plain language, enforces explicit card-hash approvals,
  guides question batches and human/secret steps, handles errors and crash journal recovery, and
  exposes every Forge capability by natural language or browsing. The former detailed command manual
  is preserved at `docs/forge-command-reference.md`.
- Durable run journal, idempotent resume and crash injection (G-38/G-42): `src/forge/journal.py`
  adds a local SQLite journal at `.forge/journal.db` (override `FORGE_JOURNAL_PATH`) with an
  append-only activity/event history, lease/owner heartbeat, idempotency keys, stored results and
  conflict detection. `run_activity` replays completed activities without invoking the action,
  rejects live leases, marks stale leases uncertain, requires reconciliation for uncertain
  non-idempotent side effects, and allows safe retry for idempotent activities. Agent execution now
  streams Kilo JSON events live through `subprocess.Popen`, journaling model/tool/attempt activities
  and terminal telemetry spans without duplicates; resume prompts include completed/uncertain
  activity context and reuse the sandbox. Step dispatch stores results before completion and replays
  them after a crash; GitHub publish and deploy run are journal-protected with reconciliation
  guards. `forge run --action resume` resumes interrupted steps only within the original unexpired
  approval scope with unchanged candidate/tree/artifact/packet binding, records resume events,
  finalizes interrupted attempts, and preserves single-use approval identity. `forge journal`
  exposes status/inspect/verify/recover; corrupt journals fail verification and operations cleanly.
  Crash-injection tests cover process kills during agent tools, during resume, and after dispatch
  completion, asserting no duplicate side effects or lost state.
- Trajectory, state and recovery evaluation (G-09): `src/forge/trajectory.py` adds deterministic
  `forge-trajectory-v1` grading over project runs, attempts, spans, approvals, events and policy
  violations or explicit trajectory fixtures. Checks cover approval-before-execution scope and
  single-use binding, policy denials/unsafe tool flags, scope containment, test tampering, trace
  completeness/integrity, retry budgets, recovery consistency, evidence/gate ordering and state
  assertions (required files, forbidden markers, verification approval tree hash, approved artifact
  hashes, review state). `verification.validate_result` and `_execute_verification` fail on blocking
  trajectory findings and record the trajectory summary/digest in verification state and evidence;
  `evidence.verify_gate` re-evaluates and blocks; `forge eval` grades real `--project` trajectories
  or `trajectory.json` fixtures (safe fixtures added to all five golden cases), shows trajectory
  metrics in reports, and adds a trajectory gate check so a passing output through an unsafe path
  fails. Projects with no recorded autonomy runs report `not_recorded` and remain non-blocking.
- OpenTelemetry observability (G-15): `src/forge/otel.py` maps run, attempt, model and tool spans to
  OTLP JSON with GenAI semantic attributes (`gen_ai.system`, `gen_ai.request.model`,
  `gen_ai.usage.*`, `gen_ai.tool.name`, operation name), trace/span/parent IDs, nanosecond
  timestamps, statuses, approval metadata and token/cost attributes while omitting raw tool output.
  `forge telemetry` adds `--otel-out` local OTLP JSON export and optional `--otlp-endpoint` /
  `--export-otel` OTLP/HTTP JSON POST with `OTEL_EXPORTER_OTLP_ENDPOINT`, `FORGE_OTLP_TOKEN` bearer
  auth, HTTPS/localhost URL validation, no redirects/proxies, bounded responses/timeouts and
  explicit-only export. Telemetry metrics add trace completeness and policy-denial rate with
  diagnostics; offline local behavior remains the default.
- Plugin trust and signature verification: `src/forge/ed25519.py` and
  `src/forge/plugin_trust.py` add pure-Python RFC 8032 Ed25519 signing/verification (32-byte seeds,
  16-hex SHA-256 key IDs, low-order/invalid-point rejection), a pinned trust store at
  `.forge/extensions/trust.json` or an explicit/env path with publisher, validity window, revocation
  and rotation states, and strict trust policy: when a trust store is configured, catalog,
  validation, install, installed-extension reload, gate audit and registry operations require a
  valid trusted Ed25519 signature and reject unsigned, HMAC, unknown-key, revoked, expired,
  not-yet-valid or tampered manifests. Legacy HMAC signatures remain available only when no trust
  policy is active. `forge extension` adds `keygen`, trust `status|list|add|remove|revoke`, Ed25519
  signing, trust-aware validation/install, and a signed registry client with `verify|list|search|
  show|install|sign`: the registry index is Ed25519-signed over canonical JSON, carries version
  entries with canonical manifest digests and safe relative manifest paths, and is served from a
  shared directory or HTTPS endpoint (localhost HTTP allowed) with optional bearer auth from
  `FORGE_EXTENSION_REGISTRY_TOKEN`, bounded responses, no redirects/proxies and digest/identity
  verification before install. Registry installations record registry, digest, key and publisher
  metadata and append signed-audit-compatible extension events; revocation blocks gates and allows
  forced removal. Projects without a trust store keep legacy behavior unchanged.
- Local and remote artifact cache: `src/forge/cache.py` and `forge cache` add an opt-in
  content-addressed cache configured by `.forge/cache.json` or `cache.json`. Successful lint, test
  and build results are reused only when the source tree, command, stage, profile, selection,
  platform/tool version and configured build outputs match; failures are never cached. Build/package
  outputs matching `output_paths` are archived and restored on a hit, and validation cache hits are
  recorded in evidence with key, source and original duration. Artifact rendering, dossier documents
  and research payloads reuse cached bytes; caches have TTL, entry and total size limits, LRU
  eviction, digest integrity checks, verify/prune/clear and manual put/get actions. Optional remote
  sync supports a shared directory outside the project root or an HTTPS HTTP object endpoint
  (localhost HTTP allowed) with token values read only from a named environment variable, bounded
  responses, no redirects and explicit or `auto_pull`/`auto_push` transfers. Cache metrics merge into
  telemetry and portfolio totals, and `validate`, `docs` and `artifact` accept `--use-cache` and
  `--no-cache`. Projects without cache config behave unchanged.
- Provider-neutral model gateway: `src/forge/gateway.py` and `forge gateway` add an
  OpenAI-compatible HTTP client for LiteLLM, OpenRouter, vLLM, Ollama and similar gateways configured
  in `.forge/gateway.json` or `gateway.json`. Ordered gateways and model aliases support fallback on
  timeout, network errors, 429 and 5xx; remote URLs require HTTPS, localhost may use HTTP, embedded
  credentials, query/fragment URLs and redirects are rejected, keys come only from named environment
  variables, and response size/timeouts are capped. Calls record a dedicated `gateway_calls` ledger
  with tokens, normalized cost (response header/usage or configured per-1k pricing) and cost source;
  gateway spend and tokens merge into telemetry totals, cost-per-stage, portfolio metrics and router
  budgets. `forge gateway` exposes status, models, complete/chat and spend actions; failed attempts are
  persisted with redacted errors and prompts/keys never enter ledger entries or events.
- Human-only credential and infrastructure wizard: `src/forge/wizard.py` and `forge wizard` add a
  built-in catalog (GitHub, cloud, deployment, domain/DNS, database, payment, messaging/OAuth) plus
  custom steps from `human-steps.json` or `.forge/human-steps.json` with stage prerequisites. The
  human runs the guided wizard in a terminal; hidden input writes credential values only to a
  gitignored `.env.local` (never `.forge`, prompts, events, evidence, reports or exports) and records
  only variable names and presence booleans. A non-interactive runbook mode prints instructions
  without capturing values. Steps move through pending, in_progress, completed, skipped and blocked;
  completion verifies process env or `.env.local` presence, required files or manual acknowledgement
  with a reviewer, writes `human-step` evidence and appends wizard events. Required steps block stage
  gates and `verify_gate`, autonomy pauses with an awaiting-human human step, and `forge wizard` is
  denied to agent command policy.
- Incident and postmortem workflow: `src/forge/incidents.py` and `forge incident` add a structured
  incident lifecycle (open, investigate, mitigate, resolve, close, reopen) with severity, owner,
  timeline, impact, services and deployment/release links. Postmortems are drafted and finalized with
  root cause, contributing factors and lessons; corrective actions track owner, due date, status and
  waiver reasons. Records are persisted in project state and under `.forge/incidents/<id>/` as JSON
  and Markdown. The operate gate, `verify_gate`, autonomy loop and `forge incident audit` block while
  operate incidents are unresolved, resolved sev1/sev2 incidents lack finalized postmortems, or
  sev1/sev2 postmortems have open actions; recurrence reopens the incident and invalidates the prior
  gate through new incident evidence. Incidents can be opened from any stage but only operate
  incidents are enforced by the operate gate. Status and `forge verify` include incident summaries,
  exports include incident files, and incident mutations append signed-capable events and operate
  evidence.
- Signed audit trail: `src/forge/signing.py` adds optional HMAC-SHA256 signatures for
  `events.jsonl` entries and all approval records (gate/step, deployment and artifact approvals) using
  `FORGE_SIGNING_KEY`; signatures record the algorithm and a key-id fingerprint, never the key.
  Approvals are re-signed when consumed, revoked or bound to a deployment. `forge verify` checks the
  event hash chain, event signatures and approval signatures, reports signing status and exits 2 on
  failure. `FORGE_SIGNING_REQUIRE=1` or `forge verify --require-signatures` rejects unsigned legacy
  records; normal mode keeps existing unsigned records valid. Tampered signed approvals fail gate,
  evidence, deployment and artifact validation.
- Workspace graphs: `src/forge/workspace.py` and `forge workspace` add monorepo and multi-repository
  graphs from `forge-workspace.json` or `.forge/workspace.json`. Declared local members record optional
  remote/ref metadata without cloning. Discovery reads package.json workspaces, uv/pyproject workspace
  members, go.work use modules and Cargo workspaces. Edges come from declared dependencies, npm/Python/
  Cargo/Go manifests and local Python/JS/TS/Go/Rust imports. Checks cover manifest shape, missing
  members, duplicate names, declared-vs-discovered package drift, dependency boundaries, cycles, explicit
  repository/package build order and version/workspace dependency drift; failures exit 2. Context brief,
  handoff, impact and test-plan are workspace-aware, and workspace failures block invariant, delivery
  gate and verification paths through the architecture report. `forge workspace` exposes graph, check,
  order, brief and impact queries, writes `.forge/workspace/report.json` and `graph.json`, and records
  `workspace` evidence.
- Context compression: `src/forge/compression.py` bounds prompts, handoffs and agent logs while
  preserving fatal, error, traceback, exception, failure, denial and timeout lines. Repeated lines
  are deduplicated, omitted regions carry markers, and an over-limit fatal-only result is flagged
  instead of dropping fatal evidence. Limits and head/tail line counts live in
  `.forge/compression.json` or `compression.json`. `forge compress` compresses a file in place or
  to `--output`, and agent logs record compression statistics.
- Model router: `src/forge/router.py` and `forge router` select models by task, risk and minimum
  capability tier, enforce project, stage, step and attempt cost/token budgets, honor a configurable fallback
  order, and pass the chosen `--model` to the Kilo executor. Failed attempts fall back until a model
  succeeds or the route is exhausted; step or attempt overspend fails the attempt. The decision card now shows
  the selected model, remaining budget and a token-cap cost preview. Router config lives at `router.json` or
  `.forge/router.json`.
- Stage skills: `src/forge/skills.py` and `forge skill` generate one portable Agent Skill per
  lifecycle stage under `skills/<stage>/SKILL.md`. Each skill declares `name`, `description` and
  `allowed-tools`, documents the stage purpose, gate, required artifacts, research queries,
  process, commands, evidence and handoff, and stays under 500 lines. `forge skill validate`
  checks every stage, frontmatter, gate and artifact coverage, placeholders and the line limit.
  `forge skill eval` cross-checks skill coverage against the five golden projects and writes
  `.forge/skills/evaluation.json`.
- Portfolio dashboard: `telemetry.portfolio` aggregates stage duration, cost, runs, attempts, tokens and
  recorded escaped defects across registered projects. `forge portfolio` renders a text comparison and
  `GET /api/portfolio` feeds a new Portfolio tab in the inspector. Escaped defects are recorded from
  `.forge/defects.json` (list or count) and project telemetry now reports them instead of
  `not_recorded` when that evidence exists.
- Brownfield mode: `src/forge/brownfield.py` and `forge brownfield` add baseline test capture,
  context-backed risk mapping with reverse dependents, baseline test digest preservation, a full
  current test rerun, API contract compatibility checks, and `.forge/brownfield` JSON/Markdown
  evidence. Brownfield projects require baseline and risk evidence from build and compatibility
  evidence from verification onward; `artifacts.gate_ready` and independent verification block when
  any required evidence is missing or failing. Explicit `--allow-test-change` records an intentional
  baseline test change, and `--record` stores compatibility as `brownfield` evidence.
- Extension system: `src/forge/extensions.py` and `forge extension` add declarative preset,
  extension, workflow, overlay and bundle manifests. A local catalog under
  `.forge/extensions/catalog`, `FORGE_EXTENSION_HOME` or `./extensions` is discovered, validated,
  optionally HMAC-signed, and installed into `.forge/extensions`. Manifests must declare tools,
  permissions, artifacts, evidence and gate changes. Artifact and evidence declarations become
  enforced gate requirements, gate removals or unknown weakening keys are rejected, upgrades cannot
  drop existing requirements, and removal requires `--force`. Installed manifests are digest-bound
  and tampering blocks loading. `forge extension catalog|validate|sign|install|list|remove` exposes
  the system.
- Remote deployment adapters: `src/forge/deploy.py` and `forge deploy` add policy-checked
  `command` and authenticated `webhook` adapters for staging and production. Environments are
  declared under `environments` in `.forge/deploy.json` with an artifact (Docker image digest or
  file SHA-256), health URL and adapter settings. `forge deploy --action approve` issues a
  single-use approval bound to environment, release version, commit, artifact digest and the
  normalized environment configuration; `--action run` rejects missing, expired, revoked,
  consumed, mismatched or stale approvals, consumes the approval before execution, requires a
  successful health check, and records both successful and failed deployments. A configuration
  change or artifact change invalidates the approval.
- Deployment rehearsal: the `deploy` step now builds the release image, runs an optional application
  migration command from `.forge/deploy.json`, starts the candidate container on a loopback port,
  enforces a health check and smoke paths, then starts the previous recorded release image and
  repeats the checks to prove rollback. Each run records a deployment id, image tag and digest,
  migration and Forge state-schema results, health, smoke checks and rollback outcome in
  `project.json`. Missing rollback images block the step once a previous release exists; a true
  first release records a clean skip. Failed release records are ignored and a successful retry
  updates the existing release entry. Release history is retained and the previous release is
  attached to each publish.
- Performance gate: `src/forge/performance.py` and `forge performance` run a deterministic
  smoke load test against a declared p95 latency and error-rate budget using the standard library,
  with no k6 or external load generator. The opt-in `performance.json` at the root or under
  `.forge/` sets `enabled`, `url`, `start_command`, `paths`, `requests`, `concurrency`, `timeout`,
  `startup_timeout`, `method` (`GET`/`HEAD`), `p95_ms` and `error_rate`. Only 2xx responses count as
  successes; 3xx, 4xx, 5xx and network failures count toward the error rate. Reports are written to
  `.forge/performance/report.json` and `.forge/performance/<stage>/latest.json`, `--record` stores
  `performance` evidence, telemetry reports the latest status, and verification, the gate, the
  advanced gate and the runbook enforce the result. A project with no declared budget records a
  clean skip.
- Accessibility gate: `src/forge/accessibility.py` and `forge accessibility` audit the
  primary browser journey against WCAG 2.2 AA. The audit uses `axe-core` when it is available in
  `node_modules` and falls back to a deterministic native audit for document language and title,
  image alternatives, accessible names for buttons, links and form fields, main landmarks, heading
  order, duplicate ids, positive tabindex, focusable `aria-hidden` content and text contrast.
  `accessibility.json` sets `enabled`, `engine` (`auto`, `native`, `axe`), `fail_on`, `max_nodes`,
  `exclude`, `disabled`, the URL, start command, journey and timeout. The default blocks on
  `critical` impacts and can promote `serious`; reports are written to
  `.forge/accessibility/report.json` and `.forge/accessibility/<stage>/latest.json`, `--record`
  stores `accessibility` evidence, telemetry reports the latest status, and verification, the gate
  and the advanced gate enforce the result. A project with no runnable app records a clean skip.
- Contract testing: `src/forge/contract.py` and `forge contract` validate OpenAPI 3.x and AsyncAPI
  2.x/3.x specifications, discover generated specs from the artifact registry, compare declared
  operations and channels with a running service, and probe unauthenticated parameter-free GET
  operations against their declared status and JSON schema. The opt-in `contract.json` at the root
  or under `.forge/` starts the service with a policy-checked command, waits for readiness and
  fetches the live spec, while `static_only` supports offline validation. The report is written to
  `.forge/contract/report.json`, `--record` stores `contract` evidence, telemetry reports the
  latest status, and the verifier, gate and advanced gate enforce the result. No rules means a
  clean skip; an invalid spec, unreachable service, missing runtime URL for OpenAPI, operation
  drift or probe failure is an error. AsyncAPI without a live endpoint validates statically and
  marks runtime as skipped.
- Mutation testing: `src/forge/mutation.py` and `forge mutation` measure whether tests catch
  deterministic AST-seeded faults in critical Python modules declared in `mutation.json`. The
  baseline runs first, comparison/boolean/arithmetic/negation/boolean-constant mutants run in an
  isolated copy, and the score fails below the configured threshold (default 75%). The report is
  written to `.forge/mutation/report.json`, `--record` stores `mutation` evidence, telemetry reports
  the latest score, and the verifier, gate and advanced gate enforce the result. No rules means a
  clean skip; an invalid rule file, unmatched module, missing test command or failing baseline is an
  error.
- Architecture invariants: `src/forge/context.py` builds a deterministic import graph and
  `forge invariant` evaluates declared module boundaries, allow-lists and acyclic dependencies.
  High-risk gates and independent verification fail on a violation, and `--record` stores the
  report as architecture evidence.
- Context plane: `forge context` now indexes Python, JS/TS and Go symbols, documentation, dependency
  manifests, recorded decisions, artifacts and changed files. `find`, `impact`, `docs`, `decision`,
  `index`, `brief` and `handoff` answer repository questions without reading the whole tree; impact
  walks reverse import edges into dependent files and tests, and handoff writes
  `.forge/context/handoff.md`/`.json`. Agent, autonomy and verification prompts receive a compact
  context brief, every step workspace gets a handoff copy, and the agent policy allows the read-only
  `forge context` and `forge invariant` queries.
- Test-impact selection: `context.test_plan` uses the code graph to map a task's changed files and
  explicit test to affected tests, with a full-suite fallback for configuration, unknown, non-source
  and missing-test inputs. Green-phase task execution runs the affected tests and records the
  selection, while graph completion runs the full suite once as integration evidence. `forge context
  --action test-plan` and `forge validate --changed` expose the same planning path. Tests cover only
  affected tests running, configuration fallback, missing-test rejection, Python command scoping and
  affected-test validation.
- Experience and service-design stage: the lifecycle now has seventeen stages, with gate `G2.5`
  after users and before feasibility. The required `experience-design.md` artifact validates the
  primary journey, information architecture, empty/loading/error/recovery states, WCAG and keyboard
  accessibility, usability method/participants/findings, service blueprint and human handoffs.
- Experience-stage questions cover the critical journey, required interface states, accessibility
  bar, usability evidence and service handoffs; existing projects receive the stage through
  migration without losing answers or evidence.
- Golden evaluation harness: `forge eval list|run|report|gate` executes five self-contained projects
  (API tenancy, full-stack journey, brownfield change, security fix, accessible UI) against hidden
  acceptance tests, maps tests to requirement coverage, runs secret/SAST review on the candidate,
  checks required artifacts, records repeated-run variance and writes a cost-quality Pareto report
  under `.forge/eval/`.
- Strict evaluation baselines gate hidden-test count, pass rate, requirement coverage, artifact
  quality, review severity and duration; `--allow-regression` reports without a non-zero exit and
  repeated failures become regression candidates.
- `--workspace` evaluates a real Forge-generated project against one golden case, and `--project`
  attaches that project's telemetry cost, tokens and human interventions to the report.
- Run telemetry: every run, attempt, model step and tool call is recorded in `.forge/telemetry.jsonl`
  with a trace ID, duration, tokens, cost, outcome and error; run/attempt lifecycle is mirrored into
  the hash-chained event log and project state.
- `forge telemetry <project> --cost --traces --json` and a Telemetry tab in the web inspector report
  step success, first-pass verification, rework, approval latency and reversal, cost and time per
  stage, and mark escaped defects, spec coverage and mutation score as not recorded until data exists.
- `forge migrate <project> --dry-run` previews a schema migration; schema 4 adds runs, attempts,
  approvals, evidence packets, releases and deployments with a versioned backup.
- Kilo `step_finish` tokens and cost and `tool_use` spans are parsed from `kilo run --format json`;
  fields the executor does not emit are marked not captured rather than estimated.
- Approval card: `forge run next <project>` renders risk, acts-on scope, planned changes, working-tree
  diff headline, commands, evidence, policy, honest budget state, expiry and recovery; `--json` keeps
  the full structured card.
- `forge review diff <project> --step <id>` and `forge review evidence <project> --step <id>` expose
  the working-tree patch and the artifact/evidence/gate packet; the web Run tab renders the same card
  with Approve, Reject, Diff and Evidence controls.
- Step approvals now bind the displayed card hash, commit, tree and artifact hashes in their scope
  in addition to the step id and kind, and reject approval when the card changed after it was shown.
- Real browser verification: `src/forge/browser.py` runs a headless journey against detected Vite,
  Next, Node, Django or static apps, records trace, console, accessibility and screenshot artifacts
  under `.forge/browser/<stage>/`, and blocks verification when the journey fails.
- `forge browser <project> --stage <stage> --record` with `--url`, `--start-command`, `--journey`,
  `--timeout` and `--no-start` overrides; the browser channel defaults to Edge, then Chrome, then
  Playwright Chromium and can be pinned with `FORGE_BROWSER_CHANNEL`.
- Tool-generated release evidence: CycloneDX SBOM (`cyclonedx-py` or `syft` with a manifest fallback),
  JUnit XML from each stack's real test runner, normalised coverage or an explicit `unsupported`
  result, an in-toto Statement v1 attestation bound to the commit and a hash manifest.
- `forge supply-chain <project> --stage <stage> --record|--verify` and a `supply-chain` autonomy step
  before `publish`; the release gate requires current evidence and unpublished artifacts are
  attached to the GitHub release.
- Optional `cosign` signing when `FORGE_COSIGN_KEY` is set; the attestation reports `signed: false`
  otherwise.
- Deterministic security gates for secrets, SAST, dependency advisories, licences and IaC,
  written as hash-bound JSON and SARIF; high or critical findings block build and release.
- Capability policy for filesystem, network, commands, secrets and GitHub actions, enforced before Forge commands and GitHub writes.
- Sandboxed agent workspaces with secret-scrubbed environments and post-run detection of writes to the real project.
- `forge policy` inspection command and policy/sandbox bypass tests.
- Per-step `KILO_PERMISSION` manifests with exact write roots, command prefixes and tool permissions.
- Removed `--auto` from agent execution; unapproved tool calls are rejected by the headless runner.

## [0.3.1] - 2026-12-10

### Changed

- Removed GitHub Actions workflows and Dependabot update automation; Actions is disabled at the repository level.
- Added local full verification and full-history secret scanning with commit-msg and pre-push hooks.
- Verification no longer depends on hosted Actions minutes.

## [0.3.0] - 2026-12-08

### Added

- Step-approved autonomous runbook with research, questions, implementation, artifacts, repository, CI, publish, deploy, evidence, gate and advance.
- Kilo agent executor with manual fallback, step workspace prompts and three-attempt repair loop.
- Stack detection and stack-aware CI, Dockerfile, validation and generated repository baseline.
- Private GitHub repository automation with default-branch ruleset, required `verify` check, secret scanning, push protection and Dependabot.
- Web and desktop inspectors with approve/reject controls; desktop uses pywebview.
- Schema 3 migration with persisted autonomy settings and runbook history.
- 7 new autonomy, stack, desktop and GitHub tests.
- Hash-bound evidence packets for gates and step approvals, with candidate/artifact binding, single-use approvals and expiry.
- Independent verifier step with a read-only project copy, separate agent run, critical-finding block and verification evidence.
- Task-graph execution with isolated git worktrees, red/green TDD, per-task independent review, commit and merge.

## [0.2.0] - 2026-12-08

### Changed

- Removed the paused Kilo TUI integration; the web inspector is the supported live surface.
- Hardened artifact gates and migrated existing projects to schema 2.

## [0.1.0] - 2026-12-08

### Added

- Versioned stage-artifact contracts, validation, approval and hard gate enforcement.
- Artifact registry with SHA-256 provenance and immutable versions.
- Artifact library tab in the Run Inspector.
- Automatic project migrations and `forge upgrade` repair.

- Live Forge Run Inspector with event stream, web dashboard and Kilo sidebar panel.
- Derived, revisioned stage todos; stale Kilo todos are no longer part of the Forge workflow.

- Adaptive 16-stage software product lifecycle with profiles.
- Project registry, event log, checkpoints and resume.
- Append-only hash-chained state with integrity verification.
- Research requests, evidence ledger, contradictions and budget controls.
- Research-first question batches with validated recommendations.
- Canonical spec with EARS requirements, properties and traceability.
- Spec Kit and OpenSpec export/import compatibility.
- Delivery waves, tasks, evidence receipts and gate enforcement.
- Markdown, HTML and PDF project dossier generation.
- MarkItDown document intake.
- Archify, Graphify and Playwright adapter checks.
- 500-repository capability matrix plus outside-top-500 supplements.
- CLI and `/forge` command protocol.
- Unit and integration test suite.
- Repository standards: licence, contributing, security, code of conduct, CI, issue and PR templates.




