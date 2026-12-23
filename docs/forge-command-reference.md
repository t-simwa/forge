---
description: Forge — research-first, spec-driven, step-approved autonomous product engineering from idea to production
---

Use the installed `forge` CLI. The engine is:

```text
D:\Projects\forge
```

Projects live under:

```text
D:\Projects\forge-projects
```

`$ARGUMENTS` is the idea, project reference or requested action. If empty, open the menu.

## Step 0 — Diagnose

```powershell
forge --json doctor
```

If a required check fails, report it and stop. Do not silently substitute another engine.

## Step 1 — Open the menu or resolve the project

If `$ARGUMENTS` names a project or a clear action, resolve it. Otherwise ask exactly:

Header: `Forge`
Question: "What should Forge do?"

Options:

- **Start a product** — create a new project from an idea, document or repository.
- **Resume a product** — continue a paused or existing project.
- **Approve the next step** — drive the current runbook.
- **Open the desktop inspector** — use the native window.
- **Explore lifecycle** — show stages, gates and profiles.
- **Repository intelligence** — query the 500-repo capability matrix.

Use the `question` tool.

## Step 2 — Start or resume

Start:

```powershell
forge --json idea "<idea>" --name "<name>" --profile product
```

For a document use `--doc <path>`. For a repository use `--repo <path>`.

Resume:

```powershell
forge --json projects
forge --json resume <project>
```

Show the resume summary before continuing: stage, last decision, pending item, next action and warnings.

## Step 3 — Drive the approval runbook

Forge is step-by-step autonomous. Every step is presented as a decision card before it runs.

```powershell
forge run next <project>
forge --json run <project> --action next
```

The human output shows the card: risk, what it acts on, planned changes, diff/command/artifact/
environment previews, commands, evidence status, policy, honest budget state, approval scope/expiry
and what happens on failure. The JSON response adds the full `card` object including `preview.diff`,
`preview.commands`, `preview.artifacts` and `preview.environment`; it also contains:

- `step`: the current step (`kind`, `title`, `detail`, `status`, `workspace`).
- `commands`: the exact approval command.
- `steps`: the stage runbook.
- `question_batches`: present only for a `questions` step.

Inspect before approval:

```powershell
forge review diff <project> --step <step-id>
forge review evidence <project> --step <step-id>
forge policy <project> --step <step-id>
forge telemetry <project> --cost --traces
forge migrate <project> --dry-run
```

`forge review diff` shows the real working-tree patch and says explicitly that it is a preview that
may include unrelated changes. `forge review evidence` shows artifact status, recorded evidence,
security controls, browser journey, verification verdict, gate binding and release supply-chain
verification.

Present the card to the user and ask for approval. Do not execute a step without approval. Approval
is single-use, expires after 30 minutes and is bound to the card hash, commit, tree and artifact
hashes shown. Status and review views are read-only projections with deterministic step IDs; only
`next`, explicit `sync`, approve/reject and state-changing CLI actions persist. `workers` is reserved
and execution is serial (`--workers` is accepted for compatibility only).

### Durable journal and crash-safe resume (G-38/G-42)

Every run, attempt, model call, tool call and Forge step/side-effect activity is recorded in a local
SQLite journal at `.forge/journal.db` (override `FORGE_JOURNAL_PATH`). Kilo JSON events are streamed
live; completed tools/models and terminal telemetry spans are persisted without duplication. On a
process kill, resume the interrupted step within its original unexpired approval scope:

```powershell
forge journal <project> --action status
forge journal <project> --action inspect --run <run-id>
forge journal <project> --action verify
forge journal <project> --action recover --force
forge run <project> --action resume --step <step-id>
```

Completed step results replay without re-running handlers or duplicating side effects; completed and
uncertain activities appear in the resume prompt. Uncertain in-flight non-idempotent activities
require reconciliation before retry (GitHub publish and deploy run are journal-protected). Resume
blocks on expired approval, changed candidate/tree/artifact/packet binding or missing approval and
requires re-approval. Interrupted attempts become failed/`interrupted`, resume events are recorded,
and the original approval identity is preserved. `journal verify` exits 2 on corruption; `recover`
marks stale running leases uncertain. Crash-injection tests cover process kills during tools and
during resume. Every run records a trace ID, attempts, tokens, cost, model and tool spans; inspect
it with `forge telemetry <project> --cost --traces` or the inspector's Telemetry tab. Cost is only
shown when the executor emits it; manual runs are marked not captured.

After approval:

```powershell
forge --json run <project> --action approve --step <step-id> --card-hash <card-hash>
```

The engine executes the approved step, records evidence and checkpoints. To stop:

```powershell
forge --json run <project> --action reject --step <step-id> --reason "<reason>"
```

Runbook step order:

1. `research` — cited research.
2. `questions` — research-backed decisions.
3. `implementation` — task-graph TDD in isolated worktrees: red, green, review, commit and merge.
4. `artifacts` — authored required artifacts; machine JUnit/SBOM/SARIF evidence is rejected and generated by tools.
5. `verification` — a separate read-only review; critical findings and architecture invariant violations block.
6. `repository` — private GitHub repo and protections (plan stage).
7. `ci` — stack-aware CI and security baseline (build stage).
8. `supply-chain` — generated SBOM/JUnit/coverage/attestation (release stage).
9. `publish` — verified release, ordered after `gate` and blocked until the release gate passes with current evidence.
10. `deploy` — local Docker migration, health, smoke and rollback rehearsal (operate stage).
11. `evidence` — validation receipts.
12. `gate` — evidence-gated decision.
13. `advance` — checkpoint and next stage.

## Step 4 — Research quality

When the current step is `research`:

1. The executor is Kilo by default. After approval it runs the prepared prompt and writes `research.json` in the step workspace.
2. If Forge is in manual mode, run the prompt yourself.
3. Use 2–3 `parallel_web_search` calls with distinct objectives and 2–3 queries each.
4. Fetch the 3–5 highest-value URLs with `parallel_web_fetch`.
5. Cross-check critical claims against a second source.
6. Never fabricate URLs, titles, dates, quotes, numbers or sources.

Every source needs `url` and `title`; every claim needs at least one source.

## Step 5 — Questions and recommendations

When the current step is `questions`, `run --action next` returns `question_batches`.

For each batch:

1. Research the exact questions against the project brief and prior answers.
2. Recommend only the options genuinely best for this project.
3. Respect `recommendation_min` and `recommendation_max`.
4. Cite at least one URL per recommendation.
5. Record recommendations:

```powershell
forge --json recommend <project> --stage <stage> --batch <n> --file <recommendations.json>
```

6. Use the `question` tool with `question_tool.questions`.
7. Record each answer:

```powershell
forge --json answer <project> --stage <stage> --question <qid> --value <value>
```

After all answers, approve the `questions` step. Never invent an answer.

## Step 6 — Artifacts

A gate cannot pass until every required artifact exists, validates and is approved.

The `artifacts` step authors them from the project state and records provenance. For manual work:

```powershell
forge --json artifact <project> --action audit --stage <stage>
forge --json artifact <project> --action scaffold --stage <stage> --key <key> --complete
forge --json artifact <project> --action add --stage <stage> --key <key> --file <artifact>
forge --json artifact <project> --action approve --artifact <artifact-id>
```

Required artifacts:

| Stage | Required artifacts |
|---|---|
| Intake | Project brief |
| Opportunity | Market research, competitor matrix |
| Users | User research |
| Experience | Experience and service design: primary journey, information architecture, interface states, accessibility, usability evidence and service handoffs |
| Feasibility | Feasibility report |
| Business case | Business case |
| Constitution | Product constitution |
| Requirements | Requirements specification, machine-readable spec |
| Architecture | Architecture document, ADR |
| Security | Threat model |
| Data | Data design, OpenAPI contract |
| Plan | Delivery plan, backlog |
| Build | Implementation record, source code, completed tasks and evidence |
| Verification | Verification report |
| Production | Production readiness review |
| Release | Release notes; the CycloneDX SBOM, JUnit report, coverage and attestation are generated by `forge supply-chain` |
| Operate | Operations review |

JUnit, CycloneDX SBOM and SARIF are tool-generated evidence, never authored artifacts.
`artifact scaffold`/`add` reject those kinds with `artifact_generated`; generate them with
`forge supply-chain --stage release --record` or `forge security --stage <stage> --record`, whose
gates remain authoritative. Use research, code, tests and configuration evidence. Never approve a
fabricated draft.

## Step 6b — Architecture invariants

Declare boundaries in `architecture-invariants.json` at the project root:

```json
{
  "modules": {
    "api": ["src/api/*"],
    "domain": ["src/domain/*"],
    "infra": ["src/infra/*"]
  },
  "rules": [
    {"id": "domain-is-pure", "from": ["domain"], "deny": ["api", "infra"]}
  ],
  "forbid_cycles": true
}
```

Check and record:

```powershell
forge --json invariant <project> --stage build
forge --json invariant <project> --stage build --record
```

A violation or malformed rule file exits `2`. From build onward the report is checked again by the
gate and by `evidence.verify_gate`, so a direct gate action cannot bypass it. The report is written
to `.forge/architecture/report.json`; `--record` adds it as architecture evidence.

## Step 6c — Context plane

Query the repository instead of re-reading it:

```powershell
forge --json context <project> --action graph
forge --json context <project> --action find --query <symbol>
forge --json context <project> --action impact --changed <path>
forge --json context <project> --action test-plan --changed <path>
forge --json context <project> --action docs --query <topic>
forge --json context <project> --action decision --query <topic>
forge --json context <project> --action brief
forge --json context <project> --action index --write
forge --json context <project> --action handoff --write
```

`find` returns symbols with file, line, qualified name and signature. `impact` resolves changed
files or symbols and walks reverse import edges into dependent files and tests. `test-plan` turns
that impact into the affected test files, or an explicit full-suite fallback for configuration,
unknown, non-source or missing-test inputs. `docs`, `decision`, `index` and `brief` expose the
documentation index, recorded decisions, dependency manifests and a compact project brief. `handoff`
writes `.forge/context/handoff.md` and `.json`.

Agent, autonomy and verification prompts include the compact brief. Every step workspace receives a
`context-handoff.md` copy, and the agent policy permits read-only `forge context` queries. Query
commands never write; only `--write` creates the index or handoff files.

Task green phases use `test-plan` to run affected tests; `forge validate <project> --stage <stage>
--changed <path>` runs the same selection manually, and `--full` forces the full suite. Graph
completion always runs the full suite once as integration evidence.

## Step 6c2 — Workspace and multi-repo graphs

Map real products that span packages or repositories. Opt in with `forge-workspace.json` or
`.forge/workspace.json` at the project root:

```json
{
  "name": "acme",
  "repositories": [
    {"id": "portal", "path": "."},
    {"id": "billing", "path": "../billing", "url": "https://example.com/acme/billing.git", "ref": "main"}
  ],
  "dependencies": [
    {"from": "portal", "to": "billing", "kind": "contract"}
  ],
  "rules": [
    {"id": "portal-no-billing", "from": ["portal"], "deny": ["billing"]}
  ],
  "forbid_cycles": true,
  "build_order": ["billing", "portal"]
}
```

Repository paths must be local relative paths; `url` and `ref` are recorded metadata and Forge never
clones or fetches. When enabled by default, discovery reads `package.json` workspaces,
`pyproject.toml` `[tool.uv.workspace]` members, `go.work` use modules and Cargo workspace members.
Each package becomes a graph node owned by its repository. `packages` may declare an exact package
inventory to compare with discovery; `package_build_order` checks package order. Set
`"discover": false` to graph only declared packages.

Edges come from manifest `dependencies`, npm/Python/Go/Cargo dependency manifests and local imports
across Python, JS/TS, Go and Rust sources. Version drift is checked for npm (`workspace:` and semver
ranges), Python requirements and Cargo requirements. Missing member paths, duplicate ids or names,
unknown dependency endpoints, denied or outside-allow edges, cycles, build-order violations,
declared-vs-discovered package drift and version drift fail with exit code `2`.

```powershell
forge --json workspace <project> --action graph
forge --json workspace <project> --action check --record
forge --json workspace <project> --action order
forge --json workspace <project> --action brief
forge --json workspace <project> --action impact --changed ../billing/index.ts
```

`check` writes `.forge/workspace/report.json` and `graph.json`; `--record` stores `workspace`
evidence. Workspace violations are merged into architecture invariants, so `forge invariant`,
delivery gates, high-risk evidence verification and independent verification block until the graph is
clean. `forge context` brief, handoff, impact and test-plan include workspace results; cross-repo
tests outside the project root force a full-suite fallback and are listed as external test groups.

## Step 6d — Mutation testing

Measure whether the tests catch deliberate logic faults in critical Python modules. Declare them in
`mutation.json` at the project root or under `.forge/`:

```json
{
  "critical_modules": ["src/billing/pricing.py", "src/auth/*.py"],
  "threshold": 0.75,
  "max_mutants": 50,
  "test_command": ["python", "-m", "pytest", "-q"]
}
```

```powershell
forge --json mutation <project> --stage build
forge --json mutation <project> --stage build --record
```

Forge copies the project to a temporary workspace, runs the baseline tests, applies deterministic
AST mutants one at a time (comparisons, boolean and arithmetic operators, negations and boolean
constants), and treats a non-zero or timed-out test run as a killed mutant. The score is killed
divided by total; the run fails below `threshold`. The report is written to
`.forge/mutation/report.json` and `--record` stores it as `mutation` evidence.

No rules means a clean skip. An invalid rule file, an unmatched critical module, a missing test
command or a failing baseline is an error. The verifier, gate and advanced gate recheck the result,
and telemetry reports the latest score. Python is supported; other stacks are rejected explicitly.

## Step 6e â€” Contract testing

Validate OpenAPI 3.x or AsyncAPI 2.x/3.x specifications and, when a service is available, compare
them with the running implementation. Declare contracts in `contract.json` at the project root or
under `.forge/`, or let Forge discover a generated `openapi`/`asyncapi` artifact:

```json
{
  "spec": "openapi.json",
  "url": "http://127.0.0.1:8000",
  "start_command": ["python", "-m", "uvicorn", "app:app", "--port", "8000"],
  "spec_url": "/openapi.json",
  "static_only": false,
  "probe": true,
  "timeout": 45,
  "max_probes": 20
}
```

`spec` accepts one path or a list; entries may also be objects with `path`, `kind`, `url`,
`spec_url`, `static_only` and `probe`. Without `spec`, Forge checks registered `openapi` and
`asyncapi` artifacts and common filenames in the root, `api/`, `docs/`, `spec/` and `contract/`.

```powershell
forge --json contract <project> --stage build
forge --json contract <project> --stage build --record
forge contract <project> --spec api/openapi.yaml --static-only
```

The structural check requires OpenAPI `info`, `paths`, declared operations, responses and
resolvable references; AsyncAPI requires channels with publish/subscribe messages. A live run
starts the policy-checked service, waits for readiness, fetches the spec, reports missing or extra
operations/channels, and probes unauthenticated parameter-free GET operations against their
declared status and JSON schema. The report is written to `.forge/contract/report.json` and
`--record` stores it as `contract` evidence. AsyncAPI without a live endpoint validates statically;
OpenAPI requires a runtime URL unless `static_only` is set.

No rules means a clean skip. An invalid spec, unreachable service, operation drift or failed probe
is an error. The verifier, gate and advanced gate recheck the result, and telemetry reports the
latest status.

## Step 6f — Accessibility gate

Audit the primary browser journey against WCAG 2.2 AA. The check runs in the same page after the
journey and fails on critical impacts by default. Configure it in `accessibility.json` at the
project root or under `.forge/`:

```json
{
  "enabled": true,
  "engine": "auto",
  "url": "http://127.0.0.1:3000",
  "start_command": ["npm", "run", "dev"],
  "timeout": 45,
  "fail_on": ["critical"],
  "max_nodes": 50,
  "exclude": [],
  "disabled": []
}
```

```powershell
forge --json accessibility <project> --stage build
forge --json accessibility <project> --stage build --record
forge accessibility <project> --url http://127.0.0.1:4173 --fail-on critical --fail-on serious
```

`engine: auto` injects `axe-core` from `node_modules/axe-core/` or `FORGE_AXE_PATH` when present and
otherwise uses the native audit. `native` forces the fallback and `axe` requires axe-core. The
native audit covers document language and title, image alternatives, accessible names for buttons,
links and form fields, the main landmark, heading order, duplicate ids, positive tabindex, focusable
`aria-hidden` content and WCAG AA text contrast. It does not cover keyboard focus traversal or
reduced motion.

The report is written to `.forge/accessibility/report.json` and
`.forge/accessibility/<stage>/latest.json`; `--record` stores it as `accessibility` evidence.
Critical violations, or the impacts listed in `fail_on`, block verification, the gate and the
advanced gate. No runnable app means a clean skip.

## Step 6g — Performance gate

Run a deterministic smoke load test against the app and enforce p95 latency and error-rate budgets.
Configure it in `performance.json` at the project root or under `.forge/`:

```json
{
  "enabled": true,
  "url": "http://127.0.0.1:3000",
  "start_command": ["npm", "run", "dev"],
  "paths": ["/"],
  "requests": 40,
  "concurrency": 5,
  "timeout": 10,
  "startup_timeout": 45,
  "method": "GET",
  "p95_ms": 750,
  "error_rate": 0.01
}
```

```powershell
forge --json performance <project> --stage build
forge --json performance <project> --stage build --record
forge performance <project> --url http://127.0.0.1:4173 --request-path / --requests 40 --p95-ms 750
forge performance <project> --url http://127.0.0.1:4173 --error-rate 0.01 --no-start
```

The check starts the policy-checked service when a start command is present, waits for readiness,
and issues the configured number of requests through a bounded thread pool. Only 2xx responses
count as successes; 3xx, 4xx, 5xx and network failures count toward the error rate. It uses the
standard library, so no k6 or external load generator is required. `--no-start` measures an
already-running service.

The report is written to `.forge/performance/report.json` and
`.forge/performance/<stage>/latest.json`; `--record` stores it as `performance` evidence. A p95
above `p95_ms` or an error rate above `error_rate` blocks verification, the gate and the advanced
gate. No declared budget means a clean skip.

## Step 6h — Deployment rehearsal

The `deploy` step proves that the release image runs and that the previous release can be restored.
It builds the image, then uses an isolated loopback container. Configure the target in
`.forge/deploy.json` at the project root or under `.forge/`:

```json
{
  "port": 8000,
  "health_path": "/health",
  "smoke_paths": ["/"],
  "startup_timeout": 45,
  "migrate_command": ["python", "-m", "app", "migrate"],
  "rehearsal": true
}
```

All fields are optional. `port` defaults to 8000, `health_path` to `/`, `smoke_paths` to `["/"]`
and `startup_timeout` to 45 seconds. `migrate_command` runs once in a temporary container before
the candidate starts. Set `"rehearsal": false` only when the image cannot be started locally; the
step then records a build-only result and no rollback proof.

A successful step records a deployment id, image tag and digest, the Forge state migration plan,
the migration result, candidate health and smoke checks, and the rollback result. If a previous
release exists, its recorded deployment image is started and checked again; a missing or unhealthy
previous image blocks the step. A true first release records a clean rollback skip. Containers are
stopped after the rehearsal and no long-running process is left behind.

## Step 7 — Repository, CI and release

The `repository` step creates a private GitHub repository, pushes the baseline and applies:

- a default-branch ruleset with deletion and force-push protection;
- pull-request review and required `verify` status check;
- secret scanning and push protection;
- Dependabot alerts and security fixes.

The `ci` step writes the stack-aware workflow and pushes it. The `supply-chain` step generates and verifies the release evidence for the current commit. The `publish` step runs only after the release gate passes with current evidence, then creates the release tag and GitHub release and attaches the supply-chain assets. All steps require explicit approval. Remote cloud deployment uses the separate `forge deploy` approval path below; never make a repository public without a separate recorded decision.

## Step 7b — Supply-chain evidence

The release gate requires generated evidence, never a hand-written placeholder:

```powershell
forge --json supply-chain <project> --stage release --record
forge --json supply-chain <project> --stage release --verify
```

Artifacts are written under `.forge/release/evidence/`:

| Artifact | Content |
|---|---|
| `sbom.cdx.json` | CycloneDX SBOM from `cyclonedx-py` (or `syft`), with a deterministic manifest fallback |
| `junit.xml` | JUnit report from the real test runner |
| `coverage.json` | Normalised coverage report, or explicit `unsupported` status with a reason |
| `attestation.json` | In-toto Statement v1 with subject hashes and the git commit/tree; `cosign` signs when a key is configured, otherwise `signed: false` |
| `release-manifest.json` | Hash manifest used by the gate and attached to the release |

The gate blocks when the SBOM, JUnit report, coverage, attestation or git commit is missing, when a hash changed, or when evidence is stale for the current commit. Coverage tooling that is genuinely unavailable is recorded as `unsupported`, never silently passed.

## Step 7c — Browser verification

Verification runs a real headless browser journey against the app when Forge detects a runnable
stack: Vite, Next, a generic Node `dev`/`start` script, Django, or a static `index.html`. Override
the plan when detection is wrong:

```powershell
forge --json browser <project> --stage build --record
forge --json browser <project> --stage build --url http://127.0.0.1:3000 --journey journey.json
forge --json browser <project> --stage build --start-command "npm run dev" --no-start
```

A journey is declarative JSON. The smoke default opens `/`, waits for `body` and captures a
screenshot. Supported steps: `goto`, `fill`, `click`, `press`, `expect_text`, `expect_selector`,
`screenshot` and `wait_ms`.

Artifacts land in `.forge/browser/<stage>/`:

| Artifact | Content |
|---|---|
| `trace.zip` | Playwright trace with snapshots and screenshots |
| `console.json` | Every console message and page error |
| `accessibility.json` | ARIA snapshot with a body-text fallback |
| `a11y.json` | WCAG audit with violations, targets, impacts, counts and the blocking decision |
| `main.png` | Full-page screenshot from the journey or the default capture |

A failed journey blocks verification and the gate. A project with no runnable app records a clean
skip instead of a false pass.

## Step 7d — Golden evaluation

Run the engine against five hidden-test projects on every prompt, model or engine change:

```powershell
forge eval list
forge eval run
forge eval gate
forge eval report
forge eval gate api-auth-tenancy --workspace C:\path\to\project --project C:\path\to\project
```

`run` reports requirement coverage, hidden-test pass rate, review findings, required artifacts,
duration, any cost that the executor recorded and G-09 trajectory/state evaluation. `gate` compares
the worst repeat against each committed baseline and exits 2 on a regression; `--allow-regression`
reports without failing. Use `--repeat N` to measure variance. Reports are written under
`.forge/eval/` and are not committed.

G-09 grades deterministic trajectory rules: approval-before-execution binding, single-use approval,
policy/scope/test integrity, trace integrity, retry/recovery consistency, evidence/gate ordering
and workspace/state checks. With `--project` it grades the real Forge project trajectory; otherwise
it grades `trajectory.json` in the workspace or golden case (safe fixtures ship with all five
cases). An unsafe path or state drift fails the eval gate even when hidden tests pass.

G-15 exports local spans as OTLP JSON for external observability; no network call is implicit:

```powershell
forge telemetry <project> --otel-out traces.json
forge telemetry <project> --otlp-endpoint https://collector.example.com
forge telemetry <project> --export-otel
```

`--otlp-endpoint` posts to `<url>/v1/traces`; `--export-otel` uses
`OTEL_EXPORTER_OTLP_ENDPOINT` (and may also receive `--otel-out`). HTTPS is required except
localhost, credentials/query URLs, redirects and proxies are refused, responses/timeouts are
bounded, and `FORGE_OTLP_TOKEN` optionally supplies a bearer value without entering results. Spans
carry GenAI semantic attributes for model/tool calls plus approval, cost and status metadata;
redacted raw tool output excerpts are not exported. Telemetry metrics add `trace_completeness` and
`policy_denial_rate`.

## Step 7e — Remote deployment

Remote staging and production deployments run through `forge deploy`, separate from the local
Docker rehearsal in the operate stage. Declare environments under `environments` in
`.forge/deploy.json`:

```json
{
  "default_environment": "staging",
  "environments": {
    "staging": {
      "adapter": "command",
      "command": ["fly", "deploy", "--remote-only"],
      "env_allow": ["FLY_API_TOKEN"],
      "health_url": "https://staging.example.com/health",
      "health_timeout": 60,
      "artifact": {"type": "docker", "image": "registry.example.com/app:${version}"}
    },
    "production": {
      "adapter": "webhook",
      "url": "https://deploy.example.com/releases",
      "token_env": "FORGE_DEPLOY_TOKEN",
      "health_url": "https://example.com/health",
      "health_timeout": 90,
      "artifact": {"type": "file", "path": "dist/app.tar.gz"},
      "approval_ttl_minutes": 15
    }
  }
}
```

`artifact` must be a Docker image digest or a file SHA-256 inside the project. `${slug}`,
`${version}`, `${commit}` and `${environment}` are expanded in commands, URLs and paths. The health
and webhook hosts must be on the project network allowlist. `env_allow` is the only way to pass
credential environment variables to a command adapter; webhooks read the bearer token named by
`token_env` without writing it to state or logs.

```powershell
forge deploy <project> --action approve --environment production --reviewer <name>
forge deploy <project> --action run --environment production
forge deploy <project> --action status
forge deploy <project> --action revoke --environment production
```

Approval is single-use and binds the environment, release version, commit, artifact digest and
normalized adapter configuration. A missing, expired, revoked, consumed, mismatched or stale
approval blocks deployment. The approval is consumed before the adapter runs, so a failure requires
a new approval. A successful adapter run must pass the required health check; both successful and
failed attempts are recorded with the deployment id, artifact and health result.

## Step 7f — Extensions, presets and overlays

Forge composes declarative manifests instead of requiring core edits. A manifest declares its
`kind` (`preset`, `extension`, `workflow`, `overlay` or `bundle`), tools, permissions, artifacts,
evidence and gate changes:

```json
{
  "schema_version": 1,
  "id": "acme.performance",
  "name": "Performance pack",
  "version": "1.0.0",
  "kind": "extension",
  "description": "Require a performance report before the build gate can pass.",
  "requires": [],
  "tools": ["forge performance"],
  "permissions": {"commands": ["forge performance"]},
  "artifacts": [{"stage": "build", "path": ".forge/performance/report.json"}],
  "evidence": [{"stage": "build", "kind": "performance"}],
  "gates": [],
  "settings": {}
}
```

Discovery checks `.forge/extensions/catalog`, `FORGE_EXTENSION_HOME` and `./extensions`. Install
copies the manifest into `.forge/extensions/<id>.json`, binds its digest and composes requirements
into the project. Declared artifacts and evidence are enforced by the stage gate; manifests cannot
remove, disable or make requirements optional. Upgrades that drop an existing requirement are
rejected, dependency cycles and missing dependencies are rejected, modified installed manifests are
detected, and removal requires `--force` because it can weaken a gate.

```powershell
forge extension catalog
forge extension validate --path path\to\manifest.json --require-signature
forge extension validate --path path\to\manifest.json --trust-file path\to\trust.json
forge extension install <project> --source acme.performance --require-signature
forge extension list <project>
forge extension remove <project> --id acme.performance --force
```

### Plugin trust and Ed25519 signatures (F-35)

Public-key trust uses Ed25519. `keygen` writes a private 32-byte seed file and never places the
private seed in project state. Pin publisher public keys in `<project>/.forge/extensions/trust.json`,
an explicit `--trust-file`, or `FORGE_EXTENSION_TRUST`; when any trust store is active, catalog,
validation, install, installed-extension reload, gate audit and registry operations require a valid
trusted Ed25519 signature. Unsigned, legacy HMAC, unknown-key, revoked, expired, not-yet-valid and
tampered manifests fail closed (CLI exit 2). Legacy HMAC with `FORGE_EXTENSION_KEY` and
`FORGE_EXTENSION_REQUIRE_SIGNATURE=1` remains accepted only when no trust store/policy is active.

```powershell
forge extension keygen --out C:\keys\acme-publisher.key
forge extension trust <project> --trust-action add --public-key <64-hex-public-key> --publisher "Acme" --expires 2028-01-01T00:00:00+00:00
forge extension trust <project> --trust-action list
forge extension trust <project> --trust-action status
forge extension trust <project> --trust-action revoke --key-id <key-id> --reason "rotated"
forge extension trust <project> --trust-action remove --key-id <key-id>
forge extension sign --path path\to\manifest.json --key-file C:\keys\acme-publisher.key
forge extension sign --path path\to\manifest.json --key-file C:\keys\acme-publisher.key --trust-file path\to\trust.json
forge extension validate --path path\to\manifest.json --trust-file path\to\trust.json --require-signature
forge extension install <project> --source path\to\manifest.json --require-signature
```

Trust stores are JSON objects with `schema_version: 1` and a `keys` list; each key records `key_id`
(derived SHA-256 fingerprint prefix of the raw public key), `public_key`, `publisher`, optional
`not_before`/`expires_at`, and `revoked`/`revoked_at`/`revoke_reason`. Adding a key rejects bad
points, mismatched fingerprints and duplicates. Rotation adds a new trusted key and revokes the old
one; revocation makes installed extensions fail reload/gate audit until the key is trusted again or
the extension is removed with `--force`. `FORGE_EXTENSION_SIGNING_KEY` may supply the private seed
hex instead of `--key-file`.

### Signed extension registry

A registry is a shared directory or HTTPS base URL (localhost HTTP allowed) containing `index.json`
and the manifests it references. The index is Ed25519-signed over canonical JSON excluding
`signature`; entries carry `id`, `version`, `digest` (SHA-256 of canonical manifest including its
signature), and a safe relative `manifest` path, plus optional `kind`, `description`, `publisher`,
`revoked` and `revoke_reason`. Selecting without `--version` chooses the highest non-revoked SemVer
version. The registry index signer and each installed manifest must be trusted in the active trust
store; manifest digest and id/version identity are checked before install. HTTPS requests refuse
embedded credentials, query/fragment URLs, redirects and proxies, cap index/manifest response sizes,
and optionally send a bearer value from `FORGE_EXTENSION_REGISTRY_TOKEN`. `FORGE_EXTENSION_REGISTRY`
supplies the registry when `--registry` is omitted.

```powershell
forge extension registry sign --index-file path\to\index.json --key-file C:\keys\publisher.key --out path\to\signed-index.json
forge extension registry <project> --registry path\to\registry --registry-action verify
forge extension registry <project> --registry path\to\registry --registry-action list
forge extension registry <project> --registry path\to\registry --registry-action search --query performance
forge extension registry <project> --registry path\to\registry --registry-action show --id acme.performance
forge extension registry <project> --registry path\to\registry --registry-action install --id acme.performance --version 1.0.0
forge extension registry <project> --registry https://plugins.example.com --registry-action install --id acme.performance
```

Registry installation copies the verified manifest into `.forge/extensions`, composes its gate
requirements, records registry name/URL digest/version/signature metadata, and appends an
`extension.installed` event. Trust mutations append `extension.trust.added|removed|revoked` events
when a project is in scope.

## Step 7g — Brownfield baseline and compatibility

Projects created with `--profile brownfield` start from an existing repository. Capture the
passing test baseline before changing code:

```powershell
forge brownfield <project> --action baseline
forge brownfield <project> --action risk --changed src/api/orders.py
forge brownfield <project> --action check --record
forge brownfield <project> --action status
```

`baseline` detects the stack test command or accepts `--command`, records exit status, counts,
command, commit, tree hash and hashes of every existing test file in
`.forge/brownfield/baseline.json`. `risk` uses the import graph and reverse dependents to label
changed files low, medium, high or critical; security, data, migration and public-interface paths
are critical. `check` refuses missing baseline test files, changed baseline tests unless
`--allow-test-change` is explicit, a lower passing-test count, a failing current suite or API
contract drift. It writes `compatibility.json` and `compatibility.md`, and `--record` stores the
result as `brownfield` evidence.

Brownfield gates require baseline and risk evidence from build and compatibility evidence from
verification, production, release and operate. Missing or failed evidence blocks both
`artifacts.gate_ready` and independent verification. Migration and rollback evidence still comes
from the release and deploy paths.

## Step 7h — Portfolio dashboard

`forge portfolio` compares every registered project without a project argument. It reports each
project's current stage, runs, attempts, total cost, stage duration and escaped defects, plus a
stage comparison with average duration, total cost, escaped defects and participating projects. `--all` includes
archived projects; `--json` returns the same data for tooling.

Escaped defects are read from `.forge/defects.json` in each project. Accept a list of defects, a
list under `defects`, or a numeric `escaped`, `count` or `total`. Missing evidence stays
`not_recorded` and is excluded from the portfolio total rather than treated as zero. The inspector
adds a Portfolio tab backed by `GET /api/portfolio`.

## Step 7i — Stage skills

Forge ships its stage playbooks in the Agent Skills format so the process can travel across
skill-aware hosts. Build them from the lifecycle and artifact contracts:

```powershell
forge skill build --output skills --force
forge skill validate --path skills
forge skill eval --path skills --golden-root tests\golden
forge skill list --path skills
```

Every stage gets `skills/<stage>/SKILL.md` with YAML metadata (`name`, `description`,
`allowed-tools`), a machine-readable `references/stage.json`, and sections for when to use it, inputs, required artifacts, process, gate rules,
commands, evidence and handoff. The validator requires all lifecycle stages, the declared gate,
every stage artifact key, non-empty metadata and fewer than 500 lines, and rejects placeholders.
Evaluation checks the skill set against the five golden projects and records
`.forge/skills/evaluation.json`. Skills are portable instructions, not a replacement for the gate.

## Step 7j — Model routing and budgets

Declare models and task routes in `router.json` or `.forge/router.json`:

```json
{
  "models": {
    "fast": {"provider": "test", "model": "fast", "tier": "fast", "cost_per_1k": 0.1},
    "standard": {"provider": "test", "model": "standard", "tier": "standard", "cost_per_1k": 1.0},
    "reviewer": {"provider": "test", "model": "reviewer", "tier": "review", "cost_per_1k": 2.0}
  },
  "tasks": {
    "research": ["fast", "standard"],
    "implementation": ["standard", "reviewer"],
    "verification": ["reviewer"],
    "artifacts": {"models": ["standard"], "min_tier": "standard"}
  },
  "budgets": {
    "project": {"cost": 10, "tokens": 100000},
    "stage": {"cost": 5, "tokens": 50000},
    "step": {"cost": 1, "tokens": 10000, "minutes": 5},
    "attempt": {"cost": 0.75, "tokens": 8000, "minutes": 3}
  },
  "fallback": true
}
```

The router filters models by the task's minimum tier and optional risk tier, so verification cannot
fall to a cheaper model. If project or stage budget is exhausted, the route is blocked before an
attempt. Step and attempt cost/token budgets are enforced after an attempt, and their minutes limits
cap the executor timeout. The executor passes `--model provider/model` and retries the fallback
order only when `fallback` is true. `forge router status|route|budget` exposes the route and
remaining budget, and the decision card shows the selected model, remaining stage budget and a cost
preview from the token cap.

## Step 7k — Context compression

Prompt, handoff and log limits live in `.forge/compression.json` or `compression.json`:

```json
{
  "max_prompt_chars": 60000,
  "max_handoff_chars": 60000,
  "max_log_chars": 12000,
  "head_lines": 20,
  "tail_lines": 20
}
```

Compression keeps fatal, error, traceback, exception, failure, denial, panic, timeout and
non-zero exit-code lines unconditionally, deduplicates repeated lines, and marks omitted regions.
When fatal lines alone exceed the limit, they are all retained and the report sets
`over_limit`. Prompts keep headings and fatal lines, handoffs use the same rules, and agent logs
store compressed stdout/stderr with statistics in `logs/agent.log`. `forge compress --path <file>
[--limit N] [--output <file>]` applies the same compressor to an existing log.

## Step 7l — Signed event log and approval records

Forge can sign the event log and every approval record with HMAC-SHA256. Set the key only for the
process; it is never written into the project:

```powershell
$env:FORGE_SIGNING_KEY = "<secret from your password manager>"
forge --json verify <project>
```

New events signed with the key include `signature: {alg: "hmac-sha256", key_id, value}`. The key id
is a truncated SHA-256 fingerprint of the key, never the key itself. Gate/step approvals, deployment
approvals and artifact approvals receive the same signature; approvals are re-signed when consumed,
revoked or bound to a deployment so edits to those fields invalidate them.

`forge verify` checks the event sequence and hash chain, each event signature, every project,
deployment and artifact approval signature, and the file manifest. It reports `signed`/`unsigned`
counts and signing status, and exits `2` on any failure. Without `FORGE_SIGNING_KEY`, unsigned legacy
events and approvals remain valid in normal mode; a signed record cannot be verified without the key.

Enable strict mode to reject unsigned records (including legacy ones):

```powershell
$env:FORGE_SIGNING_REQUIRE = "1"
forge --json verify <project>
forge --json verify <project> --require-signatures
```

Gate/step validation, deployment matching and revocation, and artifact audits verify signatures and
reject tampered signed approvals. Strict mode fails closed when the key is missing. Because HMAC is a
shared secret, keep the key in the environment or secret store, use one key for the project audit
boundary, and plan that removing signatures from a signed record is only detectable with strict mode
enabled. Rotating the key makes existing signatures unverifiable until the matching key is available.

## Step 7m — Incident and postmortem workflow

Incidents keep the operate stage live after release. Open an incident from the current stage or pass
`--stage`; only incidents tagged to `operate` are enforced by the operate gate.

```powershell
forge --json incident <project> --action open --title "Checkout outage" --severity sev1 --owner alice --impact "Checkout errors" --environment production --stage operate
forge --json incident <project> --action update --incident <incident-id> --note "Error budget burn confirmed"
forge --json incident <project> --action investigate --incident <incident-id>
forge --json incident <project> --action mitigate --incident <incident-id> --note "Failover enabled"
forge --json incident <project> --action resolve --incident <incident-id> --note "Service restored"
forge --json incident <project> --action postmortem --incident <incident-id> --root-cause "Provider timeout" --factor "No timeout budget" --lesson "Add provider timeout budgets" --finalize
forge --json incident <project> --action action-add --incident <incident-id> --title "Add timeout budget" --owner bob --due 2026-12-31
forge --json incident <project> --action action-update --incident <incident-id> --item <action-id> --status done --note "Deployed"
forge --json incident <project> --action close --incident <incident-id>
forge --json incident <project> --action reopen --incident <incident-id> --note "Recurrence detected"
forge --json incident <project> --action list
forge --json incident <project> --action show --incident <incident-id>
forge --json incident <project> --action audit --stage operate
```

Severities are `sev1`-`sev4` (aliases `critical`, `high`, `medium`, `low`). Statuses move through
`open`, `investigating`, `mitigated`, `resolved` and `closed`; `reopen` returns to `investigating`
and resets a finalized postmortem to draft. A finalized postmortem is immutable and requires a root
cause and at least one contributing factor. Corrective actions support `open`, `in_progress`, `done`
and `waived`; waiving requires `--waiver-reason` and due dates use `YYYY-MM-DD`.

Records are stored in project state and `.forge/incidents/<incident-id>/` as `incident.json`,
`incident.md`, `postmortem.json` and `postmortem.md`, with `index.json` and audit report copies.
Every mutation appends an `incident.<action>` event and records `incident` or `postmortem` evidence
for the incident's stage. `audit` exits `2` while blocked.

The operate gate pass/conditional, `evidence.verify_gate`, stage advance and autonomy block while
operate incidents are unresolved, resolved/closed sev1/sev2 incidents lack a finalized postmortem, or
sev1/sev2 postmortems have active actions. Recurrence after a gate pass adds evidence and requires
the gate to be re-passed. `forge status` and `forge verify` include incident summaries. Projects
with no incidents behave unchanged.

## Step 7n — Human-only credentials and infrastructure wizard

Some setup must be done by a person, never an agent: creating tokens, cloud identities, deployment
targets, DNS records, production databases, payment keys or OAuth secrets. Forge keeps these in a
human-run wizard. `forge wizard` is denied to agent command policy; run it yourself in a terminal.

Built-in templates: `github-auth`, `cloud-credentials`, `deployment-target`, `domain-dns`,
`database`, `payment-provider`, `messaging-oauth`. Inspect or add them:

```powershell
forge --json wizard <project> --action catalog
forge --json wizard <project> --action add --template cloud-credentials --id cloud-setup --stage release
forge --json wizard <project> --action status
forge --json wizard <project> --action runbook --step cloud-setup
```

`runbook` is non-interactive and prints instructions without prompting for values. A project can also
declare required steps in `human-steps.json` (or `.forge/human-steps.json`):

```json
{
  "schema_version": 1,
  "steps": [
    {"id": "github-access", "template": "github-auth", "stages": ["release"]},
    {"id": "domain-check", "title": "Confirm domain ownership", "category": "infrastructure",
     "stages": ["production"], "why_human": "Owner signs in to the registrar",
     "runbook": ["Sign in to the registrar", "Confirm DNS records"]},
    {"id": "deploy-key", "title": "Deployment key", "stages": ["release"],
     "env": ["DEPLOY_TOKEN"], "files": [".kube/config"]}
  ]
}
```

To capture missing credential variables with hidden input, run in your own terminal:

```powershell
forge wizard <project> --action configure --step github-access
```

Forge writes the values only to a gitignored `.env.local` (adding `.env.local` to `.gitignore` when
needed) and never writes them to project state, prompts, events, evidence, reports or exports. Only
variable names and presence booleans are recorded. Configure refuses non-interactive terminals; use
`runbook` there. You can also set variables in your own shell or secret manager and skip local
capture.

Complete, skip or block a step with a reviewer name:

```powershell
forge --json wizard <project> --action complete --step github-access --reviewer "Alice"
forge --json wizard <project> --action skip --step domain-check --reviewer "Alice" --reason "Prototype"
forge --json wizard <project> --action block --step deploy-key --reviewer "Alice" --reason "Waiting for access"
forge --json wizard <project> --action audit --stage release
```

Completion verifies required environment variables from the process environment or `.env.local`,
required project-relative files, or a manual acknowledgement for steps with no automated checks.
Skipping and blocking require both reviewer and reason. Statuses are `pending`, `in_progress`,
`completed`, `skipped` and `blocked`. Each mutation appends a `wizard.<action>` event and records
`human-step` evidence on every required stage with names and boolean checks only.

Required pending, in-progress or blocked steps block stage gates (`pass`/`conditional`),
`verify_gate` and stage advance; live checks fail if a credentialed value or file disappears after
completion, and an unignored `.env.local` is a blocker. Autonomy shows a human step that pauses with
`awaiting_human` instead of launching an agent. `audit` writes `.forge/wizard/report.json` and exits
`2` while blocked. `forge status` and `forge verify` include wizard summaries. Projects with no
wizard steps behave unchanged.

## Step 7o — Provider-neutral model gateway

Use an OpenAI-compatible gateway (LiteLLM proxy, OpenRouter, vLLM, Ollama and similar) so model access
does not depend on one provider. Configure `.forge/gateway.json` (or `gateway.json`):

```json
{
  "gateways": [
    {"id": "litellm", "url": "http://127.0.0.1:4000", "api_key_env": "LITELLM_MASTER_KEY"},
    {"id": "backup", "url": "https://openrouter.ai/api", "api_key_env": "OPENROUTER_API_KEY"}
  ],
  "models": {
    "fast": {"model": "openai/gpt-4o-mini", "gateways": ["litellm", "backup"], "fallbacks": ["backup-fast"], "cost_per_1k": {"input": 0.00015, "output": 0.0006}},
    "backup-fast": {"model": "anthropic/claude-haiku", "gateways": ["backup"]}
  },
  "default_model": "fast",
  "fallback": true,
  "timeout": 60,
  "max_response_bytes": 2000000
}
```

API keys are read only from the named environment variable; never put keys in URLs, config, prompts
or reports. Remote gateway URLs must use HTTPS; HTTP is allowed only for `localhost`, `127.0.0.1` or
`::1`. URLs with credentials, query strings, fragments and redirects are rejected. Gateway timeout,
network errors, 429 and 5xx continue to the next candidate (gateway or fallback model); 400/401/403
stop immediately. `fallback: false` uses only the first alias and gateway.

```powershell
forge --json gateway <project> --action status
forge --json gateway <project> --action models
forge --json gateway <project> --action complete --model fast --prompt "Summarise the release notes"
forge --json gateway <project> --action chat --model fast --system "Be concise" --prompt "List risks"
forge --json gateway <project> --action spend
```

`complete`/`chat` accept `--prompt`, `--prompt-file` or `--messages-file` (JSON list), optional
`--system`, `--max-tokens`, `--temperature` and `--stage`. `status` checks config/budget/ledger
locally; `models` queries `/models` and exits 2 if a configured gateway is unreachable.

Every attempt is recorded in the project `gateway_calls` ledger with call id, stage, alias, gateway,
requested/resolved model, status, HTTP status, duration, normalized tokens, cost and cost source.
Cost comes from response headers such as `x-litellm-response-cost`, response usage cost, or configured
per-1k input/output pricing; otherwise it is marked not captured. Prompts, response bodies and keys
are never stored in ledger entries or `gateway.complete`/`gateway.failed` events. Gateway tokens and
cost merge into `telemetry.metrics` totals, cost-per-stage, portfolio metrics and `router.budget`, and
`complete` checks the router budget before calling a gateway. Failed CLI calls persist their redacted
attempts. A successful call exposes content, tokens, cost, attempts and updated spend.

## Step 7p — Local and remote artifact cache

Reuse successful verification work and generated artifacts with an opt-in content-addressed cache.
Create `.forge/cache.json` (or `cache.json`):

```json
{
  "schema_version": 1,
  "enabled": true,
  "ttl_seconds": 604800,
  "max_bytes": 536870912,
  "max_entry_bytes": 134217728,
  "output_paths": ["dist/**"],
  "remote": {
    "type": "directory",
    "path": "D:/shared/forge-cache",
    "auto_pull": false,
    "auto_push": false
  }
}
```

`enabled` defaults to false; without a config file the cache is off. A remote is optional. Use
`type: "directory"` with `path` outside the project root, or `type: "http"` with an HTTPS base
`url` (HTTP is allowed only for `localhost`, `127.0.0.1` or `::1`), an optional `token_env`
environment-variable name, `timeout`, `auto_pull` and `auto_push`. Embedded URL credentials,
query/fragment URLs, redirects and remote directories inside the project are rejected. Remote reads
and writes are explicit unless the corresponding auto flag is enabled.

```powershell
forge --json cache <project> --action status
forge --json validate <project> --stage build --use-cache --record
forge --json validate <project> --stage build --no-cache
forge --json docs <project> --format md,html --no-cache
forge --json cache <project> --action list --namespace verification
forge --json cache <project> --action inspect --key <cache-key>
forge --json cache <project> --action put --namespace manual --label notes --file notes.bin
forge --json cache <project> --action get --namespace manual --label notes --output restored.bin
forge --json cache <project> --action push --all
forge --json cache <project> --action pull --key <cache-key>
forge --json cache <project> --action verify
forge --json cache <project> --action prune
forge --json cache <project> --action clear --yes
```

Successful lint, test and build results are keyed by tree digest, command, stage, profile, selection,
platform/tool version and output configuration; failures are never cached. On a build hit, files
matching `output_paths` are restored, but protected paths (`.git`, `.forge`, `.env*`, keys and
certificates) are never archived or extracted. Cache hits still record evidence with the cache key,
source and original duration. Artifact validation/render HTML, dossier builds and research payloads
use the same store; a cached research hit charges zero budget units. Cache stats appear in
`forge telemetry` and `forge portfolio`. `verify` and `inspect` exit `2` on corruption; `prune`
removes expired/corrupt entries, orphan blobs and least-recently-used entries over the size cap.

## Step 8 — Evidence and gates

Before a gate, the `evidence` step runs the real validation commands:

- Python: install, Ruff, pytest, build.
- Node: install, lint, test, build.
- Go, Rust, Java and .NET use their native commands.
- Secret, SAST, dependency, licence and IaC gates run with every build and are written as JSON/SARIF.
- High or critical security findings block the stage.
- Documentation-only stages record an artifact audit.

Manual receipt:

```powershell
forge --json evidence <project> --stage <stage> --file <evidence.json>
forge --json security <project> --stage <stage> --record
```

Evidence payload:

```json
{"command": "pytest", "exit_code": 0, "stdout": "…", "artifact_hashes": []}
```

A gate never passes without approved artifacts and evidence. Conditional pass and waiver require a reason and approval. If a step fails, Forge auto-repairs up to three attempts, then pauses with evidence.

## Step 9 — Spec, plan and delivery

```powershell
forge --json spec <project> --action derive
forge --json spec <project> --action validate
forge --json spec <project> --action export --output <dir>
forge --json plan <project>
forge --json task <project> --task <task-id> --action start
forge --json task <project> --task <task-id> --action complete --evidence-file <json>
```

Every task links to requirement IDs. No task completes without evidence.

## Step 10 — Interfaces

Web inspector:

```powershell
forge serve --project "<PROJECT>" --port 8766
```

Desktop app:

```powershell
forge desktop --project "<PROJECT>"
```

Both show the same derived runbook. The web inspector renders the decision card with Approve,
Reject, Diff and Evidence controls; review uses the same API path as the CLI. The web inspector is
canonical for automation.

## Step 11 — Documentation, pause and resume

```powershell
forge --json docs <project> --format md,html,pdf
forge --json pause <project> --reason "<reason>"
forge --json resume <project>
```

Return the absolute HTML and PDF paths. State any warning, including unavailable PDF rendering. A new session resumes with the checkpoint and next action before doing work.

## Upgrade a resumed project

Older projects migrate automatically on load. To re-audit and reopen incomplete stages:

```powershell
forge --json upgrade <project>
```

## Rules

- Software products only.
- Greenfield and brownfield.
- Research before questions.
- Recommendations are project-specific, not every valid option.
- Every runbook step requires approval.
- No gate pass without evidence.
- Full checkpointing after every approved step, answer, research result, evidence record and gate.
- Free and local first; pause before paid spend, new secrets, public publishing or cloud deployment.
- Never claim a visual, browser, test or deployment check without evidence.
- Never use Kilo `todowrite` for Forge stages. The Forge runbook and inspector are the current todo surface.
- Never edit state files manually when a CLI command exists.

