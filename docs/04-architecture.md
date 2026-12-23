# 4. Architecture

## 4.1 Shape

Forge is a Python modular monolith with a CLI and a Kilo slash-command surface. It uses an append-only event log as the source of truth, a SQLite index for fast queries, and content-addressed artifacts for evidence and documents. No microservices, no database server and no background daemon are required.

```text
Kilo /forge ──► Kilo agent ──► Forge request ──► research / question / spec / gate
                                      │
                                      ▼
                               Forge engine (Python)
                         ┌────────────┼────────────┐
                         ▼            ▼            ▼
                    event log     SQLite index   artifact store
                         │
                         ▼
                 project dossier + evidence + manifests
```

## 4.2 Package layout

```text
forge/
  pyproject.toml
  src/forge/
    cli.py                 command dispatch and JSON output
    config.py              paths, policy, budgets, feature flags
    core/
      ids.py               stable IDs and hashes
      clock.py
      errors.py
      atomic.py            atomic writes and locks
    registry/
      registry.py          project registry, mirror, relocate
    lifecycle/
      profiles.py          prototype/product/regulated/brownfield
      stages.py            stage definitions and navigator
      gates.py             gate definitions, results, waivers
      transitions.py       stage transitions and invalidation
    state/
      event_log.py         append-only JSONL events
      projector.py         rebuild state from events
      snapshots.py         checkpoints and integrity
      lock.py              single-writer project lock
    research/
      requests.py          stage and batch research request builders
      ledger.py            sources, claims, contradictions, budget
      budget.py            spend approval and usage
      decisions.py         recommendation acceptance/rejection
    questions/
      batches.py           adaptive batching and counts
      contracts.py         question/option schema
      recommendations.py   evidence-backed recommendations
    spec/
      model.py             intent, requirements, properties, tasks
      ears.py              EARS requirement parser/validator
      trace.py             requirement ↔ task ↔ evidence links
      interop.py           Spec Kit and OpenSpec import/export
      drift.py             spec/code drift checks
    delivery/
      waves.py             wave plan and task contracts
      evidence.py          command receipts and hashes
      gates.py             deterministic check orchestration
    docs/
      dossier.py           combined project documentation
      render.py            Markdown → HTML/PDF
      adr.py               decision records
    repo_intel/
      matrix.py            capability matrix load/query
      scoring.py           fit, licence, maintenance, risk
      refresh.py           explicit refresh workflow
    adapters/
      markitdown_adapter.py
      archify_adapter.py
      graphify_adapter.py
      playwright_adapter.py
      speckit_adapter.py
      openspec_adapter.py
    policy/
      network.py
      secrets.py
      approvals.py
  tests/
  docs/
  commands/
    forge.md               Kilo slash command protocol
```

## 4.3 Core domain objects

| Object | Identity | Purpose |
|---|---|---|
| Project | `prj_<ulid>` | root, slug, profile, status, current stage, policy |
| StageRun | `stg_<ulid>` | one stage execution with entry/exit and gate |
| Question | `q_<stable>` | prompt, type, options, recommendation contract |
| Answer | `ans_<ulid>` | selected values, user note, timestamp |
| ResearchRequest | `rr_<ulid>` | stage or batch research objective and schema |
| Source | `src_<hash>` | URL, title, date, excerpt, retrieval time, hash |
| Claim | `clm_<hash>` | normalized finding linked to sources |
| Recommendation | `rec_<ulid>` | selected option, reason, confidence, sources |
| Decision | `dec_<ulid>` | accepted/rejected/deferred choice with context |
| Spec | `spec_<version>` | canonical typed specification |
| Requirement | `req_<stable>` | EARS requirement and acceptance |
| Property | `prop_<stable>` | invariant or correctness property |
| Task | `tsk_<ulid>` | wave task linked to requirements |
| Evidence | `ev_<hash>` | command, output, artifact hash, timestamp |
| GateResult | `gate_<ulid>` | pass/conditional/fail/waived with evidence |
| Artifact | `art_<hash>` | content-addressed file with media type and manifest |
| Checkpoint | `cp_<ulid>` | full project state digest and event offset |

## 4.4 State model

Project source of truth:

```text
<project>/.forge/
  project.json
  events.jsonl
  index.sqlite
  lock
  state/
    current.json
    checkpoints/<event-offset>.json
  stages/<stage-id>/
    stage.json
    questions.json
    answers.json
    research/
      request.json
      sources.json
      synthesis.md
      contradictions.json
    gate.json
  spec/
    constitution.md
    spec.json
    requirements.md
    properties.md
    tasks.json
    trace.json
  delivery/
    waves.json
    tasks/<task-id>/
      contract.json
      result.json
      evidence.json
  docs/
    dossier.md
    dossier.html
    dossier.pdf
    decisions/ADR-*.md
  artifacts/
    <sha256>.<ext>
  manifests/
    files.json
  exports/
```

`events.jsonl` is append-only and is the authoritative history. `current.json`, `index.sqlite` and snapshots are projections that can be rebuilt. Artifacts are immutable and referenced by hash.

## 4.5 Event types

```text
project.created
project.profile.changed
project.relocated
project.locked
stage.entered
stage.paused
stage.skipped
stage.redone
question.batch.created
question.answered
question.deferred
research.requested
research.source.recorded
research.synthesis.recorded
research.contradiction.recorded
recommendation.recorded
recommendation.rejected
spec.created
spec.requirement.changed
spec.property.changed
spec.drift.detected
decision.recorded
task.planned
task.started
task.completed
evidence.recorded
gate.opened
gate.passed
gate.conditional
gate.failed
gate.waived
artifact.created
checkpoint.created
project.exported
project.imported
```

Every event carries `id`, `type`, `project_id`, `stage_id`, `timestamp`, `actor`, `payload`, `prev_hash` and `hash`. Hash chaining detects tampering and accidental truncation.

## 4.6 Command surfaces

### CLI

```text
forge init
forge idea "..." | --file <path> | --repo <path/url> | --doc <path>
forge projects [--json]
forge open <project>
forge resume <project> [--stage <stage>]
forge status <project> [--json]
forge stage <project> --action next|skip|redo|pause|resume
forge research <project> --stage <stage> [--batch <n>]
forge answer <project> --stage <stage> --question <qid> --value <v>...
forge recommend <project> --stage <stage> --batch <n> --file <json>
forge spec <project> --action show|validate|export|import
forge plan <project>
forge task <project> --wave <n> [--task <id>]
forge gate <project> --stage <stage> --action open|pass|conditional|fail|waive
forge evidence <project> --stage <stage> --file <json>
forge docs <project> [--format html,pdf]
forge context <project> --action graph|find|impact|test-plan|docs|decision|brief|index|handoff
forge workspace <project> --action graph|check|order|brief|impact
forge performance <project> --stage <stage> [--url <url>] [--record]
forge deploy <project> --action status|approve|run|revoke [--environment <name>]
forge extension <action> [project] [--path <file>] [--source <id|path>]
forge brownfield <project> --action status|baseline|risk|check
forge repo <project> --query <capability>
forge export <project> --output <zip>
forge import <zip> --root <path>
forge doctor
forge menu
```

Every command supports `--json` and returns a stable JSON envelope with `ok`, `project`, `stage`, `next`, `warnings` and `data`.

### Kilo slash command

`/forge` opens a menu:

1. Start a product
2. Resume a product
3. Explore lifecycle
4. Repository intelligence

The command protocol requires research before questions, gate approvals, checkpointing and documentation updates.

## 4.7 Module boundaries

| Module | Owns | Must not own |
|---|---|---|
| `registry` | project discovery, relocation, locks | stage logic |
| `lifecycle` | stages, profiles, gates, transitions | research content |
| `state` | event log, snapshots, rebuild | business decisions |
| `research` | requests, evidence, budgets | question wording |
| `questions` | batches, recommendations | spec rendering |
| `spec` | requirements, properties, traceability | code generation |
| `delivery` | waves, tasks, evidence | architecture decisions |
| `docs` | dossier and ADR rendering | source of truth |
| `repo_intel` | capability matrix and scoring | runtime integration |
| `adapters` | external tools | domain policy |

## 4.8 Model and research execution

Forge does not call a model directly in v1. It emits structured requests; the active Kilo agent completes them and records the result through the CLI. This keeps model credentials, cost and execution inside Kilo while Forge owns state and evidence.

Forge may add an optional provider adapter later, but it must not become the only path.

## 4.9 Repository intelligence

The engine loads `forge-repo-capability-matrix.csv` into SQLite at startup. Queries return candidates by stage, capability, licence, language, maturity and integration mode. A project decision is recorded when a repo is adopted or rejected.

Integration modes:

- **RUNTIME** — direct dependency or adapter.
- **INTEROP** — import/export or protocol compatibility.
- **PATTERN** — design is borrowed with attribution.
- **REFERENCE** — consulted, not integrated.
- **EVALUATE** — promising but needs a spike.
- **REJECT** — wrong fit, licence or risk.

## 4.10 Security

- No secrets in state or logs; redact patterns at write time.
- Paths are resolved and constrained to the project root for generated artifacts.
- MarkItDown is called with trusted local paths only; untrusted inputs require narrow `convert_stream` or a sandbox.
- External URLs are untrusted data; never execute page instructions.
- Network calls are policy-gated and logged.
- Project lock prevents concurrent writers.
- Export and import verify hashes before merging.

## 4.11 Architecture invariants

`src/forge/context.py` builds a deterministic import graph from Python syntax trees and lightweight
JS/TS and Go import parsing. It maps source paths to module names, resolves relative imports and
records internal edges and external imports. The graph is generated on demand, so it cannot become a
stale cached view of the repository.

Projects declare rules in `architecture-invariants.json` at the project root (or under `.forge/`):

```json
{
  "modules": {
    "api": ["src/api/*"],
    "domain": ["src/domain/*"],
    "infra": ["src/infra/*"]
  },
  "rules": [
    {
      "id": "domain-is-pure",
      "from": ["domain"],
      "deny": ["api", "infra"],
      "reason": "Domain logic must not depend on transport or persistence"
    }
  ],
  "forbid_cycles": true
}
```

`forge invariant` reports `status`, file and edge counts, denied edges, allow-list violations,
cycles and any rule errors; the report is written to `.forge/architecture/report.json`. A malformed
rule file or any violation sets `status=fail` and exits `2`. `--record` stores the report as
architecture evidence.

The check is enforced independently of the reviewer. `delivery.gate` fails `pass` and `conditional`
actions for build, verification, production, release and operate when invariants fail.
`evidence.verify_gate` rechecks before a high-risk advance, and `verification.validate_result`
blocks a verifier `pass` when the deterministic architecture report fails.

## 4.12 Context plane

`src/forge/context.py` is also the project context plane. It builds the import graph on demand and
adds:

- a symbol index for Python AST declarations and lightweight JS/TS and Go declarations, including
  file, line, qualified name, kind, signature and docstring;
- a documentation index for Markdown, RST, text and HTML, including headings and a searchable summary;
- dependency manifests from `pyproject.toml`, `requirements.txt`, `package.json`, `go.mod` and
  `Cargo.toml`;
- recorded recommendations, research budgets, repository decisions and ADRs under `docs/decisions/`;
- artifact, evidence, changed-file and step summaries;
- reverse impact analysis that starts from a changed file or symbol and follows dependent importers
  to affected files and tests.

The narrow query interface is `find_symbol`, `impact`, `test_plan`, `docs`, `decisions`, `handoff`
and `brief`, exposed as `forge context`. Queries are read-only; `--write` creates
`.forge/context/index.json`, `handoff.json` and `handoff.md`. The handoff contains the stage, current
step, graph counts, changed files, symbols, docs, decisions, dependencies, artifacts and evidence.
Autonomy and verification prompts receive a compact brief, and every agent step workspace gets a
`context-handoff.md` copy. The agent command policy allows read-only `forge context` and
`forge invariant` queries.

F-16 adds task-level test-impact selection on top of the same graph. `test_plan` resolves changed
files and an explicit task test into affected test files, and falls back to the full suite for
configuration, non-source, unknown or missing-test inputs. The task green phase runs that selection
through `toolchain.run_tests`, while graph completion runs the full suite once as integration
evidence. `forge validate --changed` exposes the same path for manual checks.

## 4.13 Mutation testing

`src/forge/mutation.py` measures whether the tests catch deliberate logic faults in declared
critical Python modules. A project opts in with `mutation.json` at the root or under `.forge/`:

```json
{
  "critical_modules": ["src/billing/pricing.py", "src/auth/*.py"],
  "threshold": 0.75,
  "max_mutants": 50,
  "test_command": ["python", "-m", "pytest", "-q"]
}
```

Forge copies the project to a temporary workspace, runs the baseline test command, then applies
deterministic AST mutants one at a time: comparisons, boolean operators, arithmetic operators,
negations and boolean constants. A mutant is killed when the test command exits non-zero or times
out. The score is killed divided by total, and the run fails when it is below the configured
threshold. The reported file is `.forge/mutation/report.json`; `forge mutation --record` stores it
as `mutation` evidence.

The check is skipped when no rules are declared. A declared but invalid configuration, an unmatched
critical module, a missing test command or a failing baseline is an error, not a silent pass.
`verification.validate_result`, `delivery.gate` and `evidence.verify_gate` enforce the report, and
telemetry records the latest score instead of `not_recorded`. This closes F-17 for Python modules;
other stacks remain unsupported explicitly.

## 4.14 Contract testing

`src/forge/contract.py` validates OpenAPI 3.x and AsyncAPI 2.x/3.x specifications and compares them
with the running service. A project opts in with `contract.json` at the root or under `.forge/`, or
lets Forge discover registered `openapi`/`asyncapi` artifacts and common spec filenames:

```json
{
  "spec": ["api/openapi.yaml", "api/asyncapi.yaml"],
  "url": "http://127.0.0.1:8000",
  "start_command": ["python", "-m", "uvicorn", "app:app", "--port", "8000"],
  "spec_url": "/openapi.json",
  "static_only": false,
  "probe": true,
  "timeout": 45,
  "max_probes": 20
}
```

The structural pass requires OpenAPI `info`, `paths`, operations, responses and resolvable local
references; AsyncAPI requires channels with publish/subscribe messages. A live pass starts the
policy-checked service, waits for readiness, fetches the live spec, reports missing operations or
channels as errors and extra ones as warnings, and probes unauthenticated parameter-free GET
operations against their declared status ranges and a JSON-schema subset. Reports are written to
`.forge/contract/report.json`; `forge contract --record` stores `contract` evidence.

No rules means a clean skip. An invalid spec, unreachable service, missing runtime URL for OpenAPI,
operation drift or a failed probe is an error. AsyncAPI without a live endpoint validates
statically and marks runtime as skipped. `verification.validate_result`, `delivery.gate` and
`evidence.verify_gate` enforce the result, and telemetry records the latest status. This closes F-18.

## 4.15 Accessibility gate

`src/forge/accessibility.py` audits the primary browser journey against WCAG 2.2 AA and writes
`.forge/accessibility/report.json` plus a stage snapshot at
`.forge/accessibility/<stage>/latest.json`. The browser run performs the audit in the same page
after the journey so the gate reuses the rendered UI, console, trace and screenshots. The engine
is `axe` when `node_modules/axe-core/axe.min.js` exists or `FORGE_AXE_PATH` points at it, and
`native` otherwise; the native audit covers document language and title, image alternatives,
accessible names for buttons, links and form fields, the main landmark, heading order, duplicate
ids, positive tabindex, focusable `aria-hidden` content and WCAG AA text contrast.

`accessibility.json` at the root or under `.forge/` is optional. It sets `enabled`, `engine`
(`auto`, `native`, `axe`), `fail_on` (default `critical`, optionally `serious`, `moderate`,
`minor`), `max_nodes`, `exclude` selectors, `disabled` rule ids, `url`, `start_command`, `journey`
and `timeout`. A failed audit records blocking violations and their targets; the default gate
fails on any critical impact. `verification.validate_result`, `delivery.gate` and
`evidence.verify_gate` enforce the result, `--record` stores `accessibility` evidence, telemetry
reports the latest status, and a project with no runnable app records a clean skip. This closes
F-19.

## 4.16 Performance gate

`src/forge/performance.py` runs a deterministic smoke load test and writes
`.forge/performance/report.json` plus `.forge/performance/<stage>/latest.json`. It starts the app
with the same policy-checked lifecycle as the browser and accessibility checks, waits for
readiness, and issues requests through a `ThreadPoolExecutor` using `urllib`, so no k6 or external
load generator is required. Only 2xx responses count as successes; 3xx, 4xx, 5xx and network
failures count toward the error rate.

`performance.json` at the root or under `.forge/` is optional. It sets `enabled`, `url`,
`start_command`, `paths`, `requests` (default 40), `concurrency` (default 5), `timeout` (default
10 s), `startup_timeout` (default 45 s), `method` (`GET` or `HEAD`), `p95_ms` (default 750) and
`error_rate` (default 0.01). CLI overrides cover the same values. The report records latency
percentiles, error rate, counts, failures, thresholds and duration. `verification.validate_result`,
`delivery.gate` and `evidence.verify_gate` enforce the result, `--record` stores `performance`
evidence, telemetry reports the latest status, and a project with no declared budget records a
clean skip. This closes F-20.

## 4.17 Failure handling

- Atomic write: temp file, flush, rename.
- Event append: single writer, fsync, hash chain.
- Interrupted command: on next start, detect incomplete event and recover from last checkpoint.
- Missing artifact: block gate and require regeneration.
- Corrupt index: rebuild from event log.
- Corrupt event log: stop, surface integrity error, never silently truncate.

## 4.18 Deployment and rollback rehearsal

The `deploy` step in `src/forge/autonomy.py` treats deployment as a rehearsal, not a build. It
builds the versioned image, reads `.forge/deploy.json`, runs an optional application migration in
a temporary container, starts the candidate on a loopback port, waits for `health_path`, checks
`smoke_paths`, then starts the previous recorded release image and repeats the health and smoke
checks. Containers are stopped in a `finally` block, so the test environment never leaks.

The deployment record in `project.json` includes the deployment id, image tag and digest, the Forge
state migration plan, migration status, candidate health and smoke results, and the rollback
outcome. Release records retain version, tag and URL; `github.previous_release` is attached to the
rollback evidence. Once a previous release exists, a missing or unhealthy local image blocks the
step; a true first release records a clean skip. A health, smoke or migration failure blocks the
operate gate. `"rehearsal": false` is an explicit build-only escape hatch.

## 4.19 Remote deployment adapters

`src/forge/deploy.py` owns `forge deploy`. Environments are declared under `environments` in
`.forge/deploy.json`. Each environment selects a policy-checked `command` adapter or an
authenticated `webhook` adapter, a required `health_url`, and an artifact identity: a Docker image
digest or a file SHA-256 inside the project. `${slug}`, `${version}`, `${commit}` and
`${environment}` are expanded before validation.

`forge deploy --action approve` creates a single-use approval bound to the environment, release
version, commit, artifact digest and digest of the normalized adapter configuration. `--action run`
requires an unexpired, unrevoked, unconsumed matching approval, consumes it before executing, then
runs the adapter and a mandatory health check. A success records the deployment, artifact and health
result; a failure records the failed deployment and blocks. `--action revoke` invalidates pending
approvals and `--action status` reports environments, approvals and remote deployments. Command
adapters pass only the allowlisted credential environment names; webhook tokens are read from
`token_env` and never written to state or logs. All health and webhook hosts must pass the project
network policy.

## 4.20 Extensions, presets and overlays

`src/forge/extensions.py` composes declarative manifests by layer: preset, extension, workflow,
overlay and bundle. Discovery checks `.forge/extensions/catalog`, `FORGE_EXTENSION_HOME` and
`./extensions`. Every manifest must declare tools, permissions, artifacts, evidence and gate
changes. Installed manifests are copied to `.forge/extensions/<id>.json`, digest-bound and composed
into `project["extensions"]`; their artifact and evidence declarations become stage-gate
requirements enforced by `artifacts.gate_ready`.

The validator rejects unknown keys, unknown stages and weakening keys such as `remove`, `disable`,
`optional` and `allow_missing`. Upgrades are compared with the currently installed requirements and
cannot drop an existing artifact or evidence requirement. Missing dependencies, self-dependencies
and dependency cycles are rejected, and removal requires `--force` because it can weaken a gate.
HMAC-SHA256 signatures over the canonical manifest remain supported with `FORGE_EXTENSION_KEY` only
when no public-key trust policy is active; signature-required installs are available through the CLI
or environment. Composed settings are exposed to consumers but cannot alter core gates. Ed25519
plugin trust, trust-store enforcement and the signed extension registry are implemented in section
4.33.

## 4.21 Brownfield baseline and compatibility

`src/forge/brownfield.py` and `forge brownfield` handle existing repositories. `baseline` runs the
detected test suite (or an explicit command), records exit status, counts, commit, tree hash and
test-file hashes in `.forge/brownfield/baseline.json`, and writes a Markdown summary. `risk` uses
the context graph to map changed files to low, medium, high or critical risk, including reverse
dependent counts and security/data/migration/public-interface heuristics.

`check` compares current test files with the baseline, reruns the suite, rejects a lower passing
count or failures, validates API contracts, and writes `compatibility.json` plus a Markdown report.
`--allow-test-change` is an explicit override; `--record` stores compatibility as `brownfield`
evidence. `lifecycle.brownfield_requirements` requires baseline and risk from build and compatibility
from verification onward. `artifacts.gate_ready` and `verification.validate_result` block when the
evidence is missing or failing. Migration and rollback evidence remains owned by release and deploy.

## 4.22 Portfolio metrics and dashboard

`telemetry.portfolio` aggregates registered projects without changing their state. Each row reports
current stage, runs, attempts, tokens, total captured cost, stage duration, stage cost and escaped
defects. A stage comparison combines average duration, total cost, escaped defects and participating projects.
Escaped defects are read from `.forge/defects.json` as a list, a `defects` list, or an `escaped`,
`count` or `total` number; missing evidence remains `not_recorded` and is excluded from totals.

`forge portfolio` renders the text report and `--all` includes archived projects. The inspector
serves `GET /api/portfolio` and adds a Portfolio tab. The dashboard is read-only and does not change
the active project.

## 4.23 Stage skills

`src/forge/skills.py` generates a portable Agent Skill for every lifecycle stage under
`skills/<stage>/SKILL.md`. Each file has YAML `name`, `description` and `allowed-tools`, a
`references/stage.json` contract, and documents the stage purpose, gate, required artifacts, research queries, process, commands,
evidence and handoff. Generated skills are under 500 lines and contain no project-specific state.

`forge skill build` writes the set, `validate` checks all stage directories, frontmatter, gate and
artifact coverage, placeholders and the line limit, and `eval` checks full stage coverage against
the five golden projects and writes `.forge/skills/evaluation.json`. `list` reports validation and
the latest evaluation. Skills are portable process knowledge; they do not replace approvals, gates,
evidence or policy.

## 4.24 Model routing and budgets

`src/forge/router.py` reads `router.json` or `.forge/router.json`. Models declare a provider,
model id, capability tier (`fast`, `standard`, `review`) and optional cost. Task routes list models
in preference order and may set a minimum tier; risk can raise the requirement. Verification
requires the review tier so a cheaper model cannot approve a critical gate.

Project and stage cost/token budgets are checked before a route is returned. Step and attempt cost/token
budgets are enforced after each attempt against captured cost and tokens, and their minutes values cap the
executor timeout. `agent.run_prompt` passes `--model provider/model`, records each attempt's model,
and follows the fallback order only when enabled. `forge router status|route|budget` and the
decision card expose routes, remaining budget and a token-cap cost preview.

## 4.25 Context compression

`src/forge/compression.py` bounds prompts, handoffs and logs using `.forge/compression.json` or
`compression.json` limits. Fatal, error, traceback, exception, failure, denial, panic, timeout and
non-zero exit-code lines are retained unconditionally; headings are retained in prompts and
handoffs. Repeated lines collapse with a count and omitted regions are marked. If fatal lines alone
exceed the limit they are all kept and the result is flagged `over_limit` rather than silently
dropping them.

`agent.write_prompt` compresses oversized prompts and writes `prompt.compression.json` with
statistics. Handoffs are compressed with heading and fatal-line preservation. Agent stdout/stderr
are compressed into `logs/agent.log` with per-stream statistics. `forge compress` exposes the same
compressor for arbitrary log files.

## 4.26 Workspace graph

`src/forge/workspace.py` and `forge workspace` add a project graph for monorepos and
multi-repository products. A workspace opts in with `forge-workspace.json` or
`.forge/workspace.json` at the project root. Repositories list local relative paths, including
siblings such as `../billing`, with optional `url` and `ref` identity metadata. Forge records
remotes but never clones or fetches. An implicit `root` repository is used when the root has package
manifests or no repositories are declared.

With discovery enabled by default, Forge reads ecosystem workspace manifests and follows their
member patterns: `package.json` workspaces, `pyproject.toml` `[tool.uv.workspace]` members,
`go.work` use directives and Cargo `[workspace]` members, including exclusions and inherited
workspace dependency versions. Each discovered package becomes a graph node with name, kind,
version, path, manifest and owning repository. A manifest `packages` list is compared with discovery
as an exact inventory; `discover: false` limits the graph to declared packages. Invalid manifests,
unknown settings, duplicate ids or names, missing member paths and malformed ecosystem manifests
fail checks.

Edges come from declared manifest `dependencies`, ecosystem manifests (npm, PEP 621/uv, Go
`require` and Cargo dependencies) and local imports across Python, JS/TS, Go and Rust source files.
The graph reports repository roll-up edges and dependency-first `repository_order` and
`package_order`. Rules use the same `from`/`deny`/`allow` form as architecture invariants; cycles
are forbidden by default; explicit `build_order` and `package_build_order` permutations must place
dependencies first; package inventory drift and version/workspace dependency drift are reported for
npm, Python and Cargo. Failures exit 2 and write `.forge/workspace/report.json` and `graph.json`;
`forge workspace --action check --record` records `workspace` evidence.

`context.check` merges workspace failures into architecture invariants, so `forge invariant`,
delivery gates, high-risk evidence verification and independent verification all block on workspace
violations. `context.impact` resolves changed workspace paths and reports affected packages and
repositories; `context.test-plan` includes affected package tests and falls back to
`workspace-full-suite` when impacted tests live outside the project root; `context.brief` and
`handoff` summarize the workspace graph. `forge workspace --action graph|check|order|brief|impact`
exposes the same data directly. This closes local monorepo and multi-repository impact and checks;
multi-repository branch, clone and release orchestration remain open.

## 4.27 Signed event log and approval records

`src/forge/signing.py` adds optional tamper evidence beyond the event hash chain using HMAC-SHA256.
`FORGE_SIGNING_KEY` supplies the shared secret; it is read from the environment and never stored in
the project. Each signature records `alg`, a truncated SHA-256 key-id fingerprint and the hex MAC over
the canonical JSON of the record without its `signature` field. Event hashes still cover the event
body, excluding only `hash` and `signature`, so unsigned legacy chains keep their existing hashes.
New events are signed after the hash is computed; the signature therefore commits to the position,
payload and previous hash in the chain.

Every approval record type is signed when a key is configured: evidence approvals used by gates and
steps, deployment approvals, and artifact approvals (including the artifact id and digest). Approvals
are re-signed when mutable state changes on consumption, revocation or deployment binding, so edits to
`consumed_at`, `revoked_at` or `deployment_id` invalidate the signature. Approval validation checks
signatures in `evidence.validate_approval`, `evidence.verify_gate`, deployment matching/revocation
and artifact audits, so a tampered signed approval blocks those paths with exit code 2.

`signing` is optional for existing projects: with no key, unsigned events and approvals remain valid
in normal mode. `FORGE_SIGNING_REQUIRE=1` or `forge verify --require-signatures` makes missing
signatures (including legacy unsigned records) fail; strict mode without a key fails closed.
`forge verify` verifies the event chain, event signatures and all approval signatures, reports
`signed`/`unsigned` counts and key-id status, and exits 2 on failure. Removing a signature from a
signed record cannot be distinguished from a legacy unsigned record without strict mode, so projects
relying on non-repudiation should enable strict mode and protect the key. HMAC is symmetric evidence
for local verification, not public-key attestation.

## 4.28 Incident and postmortem workflow

`src/forge/incidents.py` and `forge incident` add a structured incident lifecycle so the operate
stage can keep running after release. Incidents can be opened from any stage (defaulting to the
current stage, with the operate stage enforced by the operate gate). A record carries an id, title,
summary, impact, severity (`sev1`-`sev4`, with critical/high/medium/low aliases), owner, environment,
services, deployment/release/commit/artifact links and a timestamped timeline. Status moves through
`open`, `investigating`, `mitigated`, `resolved`, `closed`, with `reopen` returning an incident to
investigation and invalidating a finalized postmortem. Records live in project state and under
`.forge/incidents/<id>/` as `incident.json`, `incident.md`, `postmortem.json` (when drafted) and
`postmortem.md`, with `index.json` and audit report copies. Exports include the incident directory.

Postmortems are drafted with root cause, contributing factors, lessons and summary, then finalized;
finalization requires a root cause and at least one contributing factor, and a finalized postmortem
is immutable until the incident is reopened. Corrective actions carry title, owner, due date
(`YYYY-MM-DD`), status (`open`, `in_progress`, `done`, `waived`) and a mandatory waiver reason.
`forge incident audit` reports blockers and overdue actions and exits 2 when blocked. The operate
gate (`delivery.gate` pass/conditional), `evidence.verify_gate`, autonomy step resolution and
`incidents.require` block while operate incidents are unresolved, resolved/closed sev1/sev2 incidents
lack a finalized postmortem, or sev1/sev2 postmortems have active actions. Incidents in other stages
are recorded and reported by status/verify but do not block the operate gate. Projects with no
incidents behave exactly as before.

Every incident mutation records operate-stage evidence (`incident` or `postmortem` kind) with artifact
hashes and appends an `incident.<action>` event. Because evidence added after a gate packet is
rejected, opening or reopening an incident after a gate pass invalidates the prior operate gate and a
new incident step appears in the autonomy loop. `forge status` and `forge verify` include incident
summaries, and `tests/test_incidents.py` covers the full lifecycle, postmortem finalization and
immutability, action closure and waiver, strict gate ordering, non-operate isolation, recurrence
looping, audit exit 2, overdue actions and validation errors.

## 4.29 Human-only wizard for credentials and infrastructure

`src/forge/wizard.py` and `forge wizard` handle setup steps agents must not perform. Seven built-in
templates cover GitHub access, cloud credentials, deployment target access, domain/DNS,
production database credentials, payment provider credentials and messaging/OAuth secrets. Projects
can declare custom or template-backed steps in `human-steps.json` or `.forge/human-steps.json`; each
step has an id, category (`credentials` or `infrastructure`), required stages, runbook instructions,
required environment variable names, required project-relative file paths and a rationale. `forge
wizard --action add` can create template or custom steps directly; manifest steps sync into project
state while preserving progress. Unknown settings, unsafe ids, absolute or escaping file paths and
unknown stages fail manifest validation.

The wizard is designed for a human terminal. `--action runbook` prints step-by-step instructions and
never prompts for values. `--action configure` prompts for missing credential variables with hidden
input (`getpass`), rejects non-interactive terminals, and writes values only to a gitignored
`.env.local` with best-effort owner-only permissions; Forge adds `.env.local` to `.gitignore` when
missing. Values never enter project state, event payloads, evidence stdout, reports, prompts handed to
agents or exports. Local env files are also excluded from sandbox and review copies, mutation and evaluation
workspaces and secret scanning, so stored credentials do not leak into `.forge` or block the
security gate. Only variable names and presence booleans are recorded. Completion requires a
reviewer name and verifies required environment variables from the process environment or
`.env.local`, required files, or manual acknowledgement for steps with no automated checks.
Skipping and blocking require a reviewer and reason. Statuses are `pending`, `in_progress`,
`completed`, `skipped` and `blocked`, with timestamps and an append-only history.

Each mutation appends a `wizard.<action>` event and records `human-step` evidence on every required
stage with names and boolean checks only. `forge wizard --action audit --stage <stage>` writes
`.forge/wizard/report.json` and exits 2 when required steps are pending, in-progress, blocked, missing
a skip reason, failing live checks or accompanied by an unignored `.env.local`. Stage gate
pass/conditional paths and `evidence.verify_gate` block through `wizard.require`/`wizard.audit`,
autonomy adds an awaiting-human `human` step that pauses instead of launching an agent, and agent
command policy denies `forge wizard`. Projects with no wizard steps behave exactly as before.
`forge status` and `forge verify` include wizard summaries, exports include `.forge/wizard`, and
`tests/test_wizard.py` covers the catalog, manifest and runbook, hidden capture and non-leakage,
manual acknowledgement, skip/block rules, env/file presence checks, gate/verify blocking, autonomy
pausing, policy denial and manifest validation.

## 4.30 Package runtime shape

V1 runs as a local Python package with a console script. Optional adapters are installed separately.
No server is required.


## 4.31 Provider-neutral gateway

`src/forge/gateway.py` and `forge gateway` add an OpenAI-compatible HTTP gateway client with no SDK
dependency. `.forge/gateway.json` or `gateway.json` configures ordered `gateways` (id, base url,
optional `api_key_env`, timeout, API prefix, health path and pricing) and model aliases (`model`,
`gateways`, `fallbacks`, `cost_per_1k`). `status` reports configuration and ledger spend without
network calls; `models` queries `/models`; `complete`/`chat` posts `/chat/completions`; `spend`
reports gateway and merged telemetry totals.

Fallback walks each model alias and its fallbacks across the allowed gateways. Gateway timeout,
network error, 429 and 5xx failures continue to the next candidate; caller/config errors such as 400
stop immediately. `fallback: false` restricts execution to the first alias and gateway. Security
hygiene rejects credentials in URLs, remote plain HTTP (HTTP is allowed only for localhost/127.0.0.1/
::1), query/fragment URLs and redirects; API keys are read only from named environment variables,
never persisted, and requests disable environment proxies. Response size and timeouts are bounded,
and upstream error bodies, prompts and keys are not copied into ledger entries or events.

Each attempt is written to the project `gateway_calls` ledger with call/attempt ids, stage, alias,
gateway, requested and resolved model, HTTP status, duration, normalized token counts, cost
(amount/currency/captured/source) and a redacted error. Cost comes from response headers (LiteLLM/
gateway/OpenRouter cost), response usage cost, or configured per-1k pricing, otherwise it is marked
not captured. `telemetry.metrics` merges gateway calls into total cost/tokens, cost-per-stage and
time-per-stage and exposes a gateway roll-up; portfolio metrics and `router.budget` therefore
include gateway spend. `gateway.complete` checks the router budget before calling a gateway. The CLI
persists successful and failed attempts and appends `gateway.complete`/`gateway.failed` events.
Projects without gateway config behave unchanged; `tests/test_gateway.py` covers configuration
validation, mocked OpenAI-compatible calls, models listing, pricing sources, ledger/telemetry/budget
integration, gateway and model fallback, non-fallback and 4xx behavior, timeouts, redirect refusal,
missing keys and non-leakage.

## 4.32 Local and remote artifact cache

`src/forge/cache.py` and `forge cache` add an opt-in content-addressed cache configured by
`.forge/cache.json` or `cache.json`. `enabled` defaults to false and projects without a config file
behave unchanged. The local store lives under `.forge/cache` with `objects/<prefix>/<sha256>` blobs,
`entries/<prefix>/<key>.json` metadata and `stats.json` counters. Entries record namespace, key,
created/last-used/expiry timestamps, file roles/digests/sizes and metadata. Every read verifies blob
size and SHA-256; corrupt or malformed entries are removed and counted, and every Put enforces
`max_entry_bytes` and evicts least-recently-used entries until `max_bytes` is respected. `ttl_seconds`,
`max_bytes`, `max_entry_bytes`, `output_paths` and the optional `remote` object are validated strictly.

`cache.key_for(namespace, inputs)` computes SHA-256 over canonical JSON. Verification keys bind the
source tree digest, command, stage, profile, test selection summary, platform/Python runtime, first
executable's `--version`, and for build/package commands the configured `output_paths`; files matched
by those patterns are excluded from the tree digest so generated outputs do not invalidate the key.
Only successful `lint`, `test`, `build` and `package` results are stored. `toolchain.validate` and
`run_tests` look up cached results when the cache is enabled or `--use-cache` is passed; `--no-cache`
skips both. A hit restores the original command result with `cache.hit=true`, key, source, stored
time and original duration, and `record_validation` copies that provenance into signed evidence.
Failed commands are never cached. Build/package hits restore output files only when output capture
succeeded for the configured `output_paths`; oversized or uncaptured outputs force a normal rerun.
Archives are deterministic gzip tar streams; capture and extraction reject protected paths
(`.git`, `.forge`, `.env*`, `.ssh`/`.aws`/`.azure`/`.gnupg`, key and certificate suffixes), absolute
paths, traversal and non-regular archive members, and bound archive size by `max_entry_bytes`.

`artifacts.add_artifact` caches validated artifact bytes and rendered HTML by stage, key, content
SHA-256, contract version, kind and draft flag; invalid artifacts are never cached. `docs.build`
(after `build_markdown` or `render_html` work) caches dossier files by stable markdown content,
format set and title, stripping the volatile generated-time line from the key and writing the
cached files back; `docs`, `artifact` and `validate` accept `--use-cache`/`--no-cache`. Autonomy
research caches validated research payloads keyed by stage objective/queries, profile, brief idea,
decisions and schema version; a hit bypasses the agent, writes `research.json` for the step and
records research with zero budget units so cached work is not charged again.

Remote sync supports `type: "directory"` with a path resolved outside the project root and
`type: "http"` with an HTTPS base URL (HTTP only for localhost/127.0.0.1/::1). URLs with embedded
credentials, query strings or fragments are rejected; redirect handlers are disabled, proxies are
disabled, timeouts and response sizes are bounded, and an optional bearer token is read only from the
named `token_env` environment variable. Directory and HTTP remotes share a flat object layout:
`entries/<key>.json` and `objects/<digest>`. `push`/`pull` (`--key` or `--all`) move a local entry
with full digest verification; `auto_push`/`auto_pull` default to false so remote reads and writes
are explicit unless configured. Remote listing uses the directory tree or `GET /entries`; an HTTP
remote without that endpoint supports per-key pull only. Corrupt or oversized remote objects fail
with `cache_remote`; remote files are never trusted without digest checks.

`forge cache` provides `status`, `list`, `inspect`, `verify`, `prune`, `clear --yes`, `put`/`get`
(label-keyed manual payloads) and `push`/`pull`. `verify` and `inspect` exit 2 when integrity checks
fail; `prune` removes invalid/expired entries, orphan blobs and LRU over-cap entries; `clear` removes
local entries/blobs. Mutating cache actions append `cache.*` events and checkpoint the project.
`telemetry.metrics` adds a `cache` roll-up (hits, misses, hit rate, stores, reused bytes and
milliseconds, remote transfers) and `telemetry.portfolio` aggregates cache totals per project.
`tests/test_cache.py` covers config validation, local integrity/TTL/LRU/prune/clear, shared-directory
and HTTP remotes with auth/redirect/listing/corruption, verification hit/evidence/output restoration,
uncaptured-output reruns, docs/artifact/research reuse, archive safety and telemetry metrics.

## 4.33 Plugin trust, Ed25519 signatures and signed registry

`src/forge/ed25519.py` implements RFC 8032 Ed25519 signing and verification in pure Python using
extended Edwards coordinates over the Ed25519 curve. Seeds are 32 bytes, public keys and signatures
are 32/64 bytes, and key IDs are the first 16 hex characters of SHA-256 over the raw public key.
Verification rejects malformed lengths, non-canonical point encodings, `S >= L`, invalid curve
points and small-order public keys; trust anchors also reject small-order/invalid points. RFC 8032
vectors lock the implementation without adding a runtime dependency.

`src/forge/plugin_trust.py` manages pinned publisher keys. Trust stores live at
`<project>/.forge/extensions/trust.json` or an explicit `--trust-file`/`FORGE_EXTENSION_TRUST` path
and are strict JSON: `schema_version: 1`, `keys` list; each key requires `public_key`, `publisher`
and `key_id` (derived and matched) with optional `not_before`, `expires_at`, `revoked`,
`revoked_at`, `revoke_reason` and `added_at`. Unknown fields, duplicates, malformed timestamps,
invalid points and mismatched IDs are rejected. Key status is one of `active`, `revoked`, `expired`
or `not_yet_valid`. `keygen` writes a 32-byte seed as hex with restrictive permissions and never
returns the private seed from the CLI; private keys can be loaded from a raw/JSON key file or
`FORGE_EXTENSION_SIGNING_KEY`. Trust mutations (`add`, `revoke`, `remove`) write atomically; key
rotation adds a new key and revokes the old one. `FORGE_EXTENSION_TRUST_REQUIRE=1` requires
public-key verification even without a store and fails closed when no trust anchors exist.

Trust policy is active when a project trust store exists, an explicit/env trust file is supplied, or
require mode is set. Active policy means catalog, validation, install, installed-extension reload,
gate audit and registry operations accept only a cryptographically valid signature by an active
trusted Ed25519 key. Missing signatures, HMAC signatures, unknown keys, revoked/expired/future keys
and tampered payloads fail closed with `extension_signature`/`extension_trust` (CLI exit 2).
Installed manifests remain digest-bound; `_load_installed`, `apply` and `audit` revalidate
signatures against the current trust store so later revocation or expiry blocks stage gates.
Forced removal skips trust verification only for dependency lookup so an untrusted extension can be
removed. Legacy HMAC-SHA256 signatures keep working only while no trust policy is active.

Manifests are signed over canonical JSON excluding `signature`; Ed25519 signature blocks are
`{alg: "ed25519", key_id, value}` with a 128-hex-character signature. `forge extension` adds
`keygen`, trust `status|list|add|remove|revoke`, Ed25519 signing, and trust-aware validation and
installation; install records persist `trusted`, `signature_alg`, `key_id` and `publisher`. Registry
indexes are strict signed JSON prepared by `forge extension registry sign`: `schema_version: 1`,
`name`, optional `updated_at`, `entries`, and `signature`; entries require `id`, SemVer `version`,
`digest` (SHA-256 of canonical manifest including signature), and a safe relative `manifest` path,
with optional `kind`, `description`, `publisher`, `revoked` and `revoke_reason`. Duplicate
id/version pairs, path traversal, invalid kinds, bad digests and unknown fields are rejected. The
index verifier and every manifest signature are checked against the active trust store; manifest
digest and id/version identity must match the index entry. Selection without a version chooses the
highest non-revoked SemVer; revoked versions and keys are refused.

Registries can be shared directories or HTTPS endpoints (HTTP allowed only for localhost,
127.0.0.1 and ::1). URLs reject embedded credentials, query/fragment components and non-HTTP
schemes; HTTP requests refuse redirects, disable proxies, bound index (2 MB) and manifest (1 MB)
responses, use a timeout and optionally send a bearer value from `FORGE_EXTENSION_REGISTRY_TOKEN`
without returning it. `forge extension registry` exposes `verify` (index signature/schema),
`list`, `search`, `show`, `install` and `sign`. Installing from a registry verifies index and
manifest before composing gate requirements, records registry name/URL/manifest digest/version/
signature metadata and appends an event; trust changes append `extension.trust.*` events when a
project is in scope. `tests/test_plugin_trust.py` covers RFC vectors, keygen/key loading, trust store
validation/revocation/expiry, Ed25519 manifest policy and legacy HMAC compatibility, installation
and gate blocking on revocation, registry index validation/signing/listing, shared-directory and
HTTP registry install/errors, digest/identity checks and CLI flows.

## 4.34 Review 8.4 defect fixes

`autonomy.update_settings` validates the approval mode before mutating settings and reports only
the allowed mode (`every_step`). `workers` is stored for configuration compatibility but explicitly
marked reserved with `execution: "serial"` in settings, the approval card budget, CLI help and docs.
`github._ruleset_payload` already has zero `bypass_actors` with PR review, required `verify` and
merge queue; tests assert the zero-bypass contract. Local deployment already builds, starts,
health-checks and smoke-checks both candidate and previous release, then stops them; the rehearsal
tests pin the start/stop contract.

Release ordering now keeps `publish` out of stage candidates until the release gate verifies
successfully, places it after `gate` and before `advance`, and `_execute_publish` independently
rejects a non-passing gate or non-current gate evidence packet (`release_gate`) before calling
supply-chain or GitHub publication. `artifacts.GENERATED_KINDS` (`junit`, `cyclonedx`, `sarif`)
cannot be scaffolded, added or validated as authored content; generated artifact specs are removed
from authorable stage contracts (`verification/junit`, `release/sbom`) and directed to the
supply-chain/security tools whose generated reports and gates remain authoritative.

Approval cards add a `preview` object with `diff` (headline, working-tree state, planned files, patch
excerpt and review command), `commands` (step-specific action commands), `artifacts` (planned target
paths, tool-generated release/security reports and existence state) and `environment` (root,
workspace, stage, executor, approval mode, serial execution, git state, repository, release, deploy
target, policy network and secrets summary). Text rendering and the web Run tab show the preview;
the card hash covers it.

Autonomy step IDs are deterministic from project, stage and key. `sync(project, persist=False)`
reconciles a deep copy without creating workspaces or saving; `view`, `current`, review endpoints
and CLI review/policy paths use read-only projections, and UI `status_view` deep-copies its project.
Explicit `sync`, `present`/`next`, approve, reject and state-changing CLI actions still persist.
`tests/test_defects_84.py` covers the settings message, reserved workers, zero-bypass ruleset,
publish ordering/gating, generated-evidence rejection, approval previews, and unchanged project state
and in-memory snapshots during status/review reads.

## 4.35 Trajectory evaluation and OpenTelemetry export

`src/forge/trajectory.py` implements deterministic `forge-trajectory-v1` grading. It normalizes
recorded project runs, attempts, spans, steps, approvals, events, policy violations and gate state
(pending/manual prompt runs are omitted), or a `trajectory.json` fixture. Rule checks cover
approval-before-execution with human reviewer, bound packet/card/scope and single-use consumption;
policy denials/unsafe tool flags; out-of-scope paths; test tamper signals; trace ID/parent/span
integrity for finished runs and attempts; retry budgets, attempt consistency and recovery ordering;
and evidence ordering/gate packet binding. State checks cover required files, forbidden markers,
review cleanliness, verification approval tree hash and approved artifact hashes. Reports include
checks, blocking findings, score, recovered runs, counts, ruleset version, trajectory digest and
status (`recorded`, `state_only`, `not_recorded`). Recorded blocking findings fail
`verification.validate_result` and `_execute_verification` (recorded in verification state/evidence
and returned by the step), are re-evaluated by `evidence.verify_gate`, and are graded by
`forge eval` from the real `--project` trajectory or a golden/workspace `trajectory.json` fixture.
Eval reports and gate checks include trajectory status/score/blocking findings; safe fixtures ship
with all five golden cases, and an unsafe path fails even when hidden tests pass. Projects with no
recorded autonomy runs remain non-blocking `not_recorded`.

`src/forge/otel.py` maps `.forge/telemetry.jsonl` spans to OTLP JSON (`resourceSpans` with
`service.name=forge`, `forge.telemetry` scope, 32-hex trace IDs, 16-hex span IDs, parent IDs,
nanosecond timestamps, span kinds, status codes and typed attributes). Model/tool/run spans expose
GenAI semantic attributes (`gen_ai.system`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`,
`gen_ai.usage.output_tokens`, `gen_ai.operation.name`, `gen_ai.tool.name`), forge stage/step/run/
attempt fields, approval id/reviewer/hashes, flattened token/cost fields and safe tool flags;
redacted raw output excerpts are omitted. `forge telemetry` adds `--otel-out` OTLP JSON file export
and optional `--otlp-endpoint`/`--export-otel` OTLP/HTTP JSON POST (`OTEL_EXPORTER_OTLP_ENDPOINT`,
`FORGE_OTLP_TOKEN` bearer auth); URLs require HTTPS except localhost, reject credentials/queries,
disable redirects/proxies, bound responses and timeouts, and network export is explicit-only.
`telemetry.metrics` adds `trace_completeness` (finished run/attempt spans expected/present with
orphan/duplicate diagnostics) and `policy_denial_rate` (violations over tool-call decisions plus
violations). `tests/test_observability.py` covers G-09 fixture/state/recovery/unsafe/eval-gate/
verification integration and G-15 document/file/HTTP/CLI/redaction/metrics behavior.

## 4.36 Durable run journal, idempotent resume and crash injection

`src/forge/journal.py` owns `.forge/journal.db` (SQLite WAL, `FORGE_JOURNAL_PATH` override) with
`activities` and append-only `journal_events` tables. Activities key on `(run_id, activity_key)` and
carry kind, name, parent/attempt/step links, idempotency key (canonical run/key/kind/args hash),
stored JSON result/result hash, summary, metadata, owner, lease expiry and timestamps. `start_activity`,
`heartbeat_activity`, `complete_activity`, `fail_activity`, `reopen_activity`, `get_activity`,
`list_activities`, `events`, `status` and `verify_journal` (integrity check plus idempotency/result
hash validation; corrupt databases raise `journal_corrupt` or report `ok: false`) provide durable
CRUD. `recover_stale` marks expired or forced running leases `uncertain`. `run_activity` replays
completed/skipped/reconciled results without calling the action, rejects conflicting args or live
leases (`journal_busy`), marks stale running rows uncertain, requires reconciliation
(`completed`/`failed`/`blocked`/`retry`) for uncertain non-idempotent side effects, and safely retries
idempotent or reconciled activities. `resume_context`/`replay_prompt` summarize completed and
uncertain history.

`agent.py` streams `kilo run --format json` via `subprocess.Popen` with reader threads/queue/timeout
(while retaining the monkeypatched-`subprocess.run` test seam), journaling model/tool/attempt
activities and terminal telemetry spans live, avoiding duplicate spans. Manual, unavailable and
normal attempts journal lifecycle status; missing-step prompts remain reopenable. `run_prompt(resume=True)`
reuses the sandbox and appends the completed/uncertain replay context after prompt compression.
`tasks.py` propagates resume through task phases. `autonomy._dispatch` wraps handlers in a step
activity (idempotent retry; handler side effects are saved before completion; manual/awaiting results
reopen the activity), replaying stored results after crashes without re-execution. `github.publish`
and `deploy.run` are journal-protected side effects with stored-result replay and reconciliation
guards; uncertain publish/deploy outcomes block rather than duplicate. `autonomy.resume_interrupted`
validates the original consumed approval (unexpired, signature, scope, candidate fingerprint,
packet), marks interrupted attempts failed/`interrupted`, recovers stale activities, resumes the
same approval/run identity, appends `autonomy.run.resumed`/`autonomy.step.resumed` events, and
finalizes; expired or drifted scope raises `approval_expired`/`approval_resume`. If sync has already
satisfied the step condition, resume finishes a lingering run with a recovery event. CLI adds
`forge run --action resume --step` and `forge journal --action status|inspect|verify|recover`.
`tests/test_journal.py` covers idempotency, leases, reconciliation, corruption, CLI journal
operations, streamed model/tool journaling/telemetry dedupe, crash during tools, process kill during
resume, crash after dispatch completion, resume prompt context, expiry/scope blocking and step
replay.

## 4.37 Interactive Kilo session skill and screen engine

`src/forge/session.py` implements `forge-session-v1` screens behind `forge session` (actions
`home`, `project`, `projects`, `welcome`, `features`, `feature`; optional `--path`, `--category`,
`--feature`). `home` chooses welcome (no projects) or the project picker (existing projects, with the last active
project marked recommended); it never auto-opens a project without an explicit reference or choice.
Project screens derive read-only state from `ui.status_view`
and `autonomy.view` and return `approval`, `questions`, `manual_wait`, `human_wait`, `interrupted`,
`paused`, `failed`/`rejected`, `stage_complete` or `completed`. Every envelope carries headline,
message, ready-to-speak narration, choices with exact commands/mutation flags, a ready `question`
payload (`header`, `question`, `options`), progress/todos, and contextual card, question batches,
human steps or prompt path. Approval commands bind the exact step id and card hash; question
screens flatten pending questions with option labels/values and `forge --json answer` templates;
feature screens embed `question_tool` batches and research/recommend guidance.

A parser-tested feature catalogue groups 38 capabilities across eight categories (start/plan,
runbook, quality, code intelligence, delivery/operations, AI/efficiency, extensions/trust,
observability/evaluation) into 133 action commands validated against the CLI parser. Feature detail
pre-fills project slug and current stage and flags missing projects.

`kilo/forge/SKILL.md` is the canonical global Kilo skill (with `references/session-protocol.md` and
`references/examples.md`). It requires the session engine as the source of truth, `question` menus
for every choice, `todowrite` progress, explicit card-hash approval, plain-language explanation,
local-only secret handling, error recovery and cleanup. `commands/forge.md` is the concise `/forge`
launcher, and `scripts/install_kilo_integration.py` copies the skill tree and launcher into a Kilo
home (plus the legacy `.kilo/command` when present), supporting `--dry-run`. The former full CLI
guide is preserved at `docs/forge-command-reference.md`. `tests/test_session.py` covers welcome,
picker, approval/pause/questions/interrupted/failed/completed/manual screens, exact choice/question
payloads, feature pre-fill and parsing, skill requirements and installer copies. `session --action
home` never auto-opens a project: no projects yields welcome, existing projects always yield the
picker with the active one merely recommended.

Research execution is hardened to Parallel-only. Approval rules explicitly deny every
Playwright/browser/webmcp tool after the wildcard, covering merged global Kilo permission entries;
`PARALLEL_API_KEY` is passed from the broker only to research Kilo child processes so the Parallel
MCP server can start; the research prompt allows only bounded `parallel_web_search` and
`parallel_web_fetch`, forbids memory/Playwright/browser/shell actions and fails honestly if
Parallel is unavailable; research has a 300-second cap; and research failures are excluded from the
automatic repair loop (only implementation/artifacts auto-repair, with artifact repairs using the
read-only artifacts profile). Permission manifests also emit workspace-relative edit/write allow
patterns for every ancestor anchor of the sandbox and workspace up to the filesystem root (skipping
the workspace itself so no bare `**` allow is produced). This covers Kilo's actual worktree choice
when a sandbox is not a Git repository: on Windows Kilo computes `write` paths relative to the drive
root (for example `Projects/.../autonomy/<step>/research.json`), not relative to `run_root`.
