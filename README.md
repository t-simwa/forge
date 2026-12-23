<p align="center">
  <img src="assets/forge-banner.svg" alt="Forge — research-first product engineering" width="100%">
</p>

<p align="center">

[![License](https://img.shields.io/badge/license-Apache--2.0-0F2039.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-0F2039.svg)](pyproject.toml)
[![Status](https://img.shields.io/badge/status-private%20alpha-B7862F.svg)](#status)

**Research-first. Spec-driven. Evidence-gated. Resumable.**

[User guide](docs/forge-user-guide.html) · [Architecture](docs/04-architecture.md) · [Lifecycle](docs/03-lifecycle-and-gates.md) · [CLI](#cli) · [Contributing](CONTRIBUTING.md)

</p>

---

Forge is a local-first, single-user engineering engine for taking a software product from an idea to a production-grade release. It replaces prompt-and-hope with a stateful lifecycle: every answer, research result, recommendation, decision, artifact and gate is recorded, hash-chained and resumable from a new session.

Use it through the `forge` CLI or the `/forge` Kilo command.

## The difference

| Most coding agents | Forge |
|---|---|
| Conversation is the state | Append-only event log is the state |
| Answers from model memory | Research is recorded before judgement |
| Every valid option looks equal | Only project-specific options are recommended |
| “Done” is self-reported | Gates require named evidence |
| Restart loses context | Resume reconstructs the exact next action |
| Prompt-driven delivery | Spec-driven, traceable delivery |
| Flat chat history | Stage, gate and decision architecture |

## Capabilities

| Capability | What it does |
|---|---|
| **Interactive Kilo session** | The global `forge` skill and `/forge` launcher turn any Kilo session into a guided Forge operator: plain-language screens from `forge --json session`, `question` menus, `todowrite` progress, explicit card-hash approvals, stage questions, crash recovery and a full browsable feature hub for every capability. |
| **Adaptive lifecycle** | Seventeen stages, from intake to operations, including an explicit experience and service-design stage, with prototype, product, regulated and brownfield profiles. |
| **Research protocol** | Parallel search, source ledger, contradictions, confidence and budget approval before questions. |
| **Batch recommendations** | Research each question batch and recommend only the options that fit this product. |
| **Spec-driven development** | EARS requirements, correctness properties, traceability and Spec Kit/OpenSpec interop. |
| **Evidence gates** | Pass, conditional pass, fail or waive — never without a reason and receipt. |
| **Security gates** | Deterministic secret, SAST, dependency, licence and IaC scans in JSON and SARIF; high or critical findings block. |
| **Supply-chain evidence** | Generates a CycloneDX SBOM, JUnit report, coverage and in-toto provenance for the release commit, verifies their hashes and attaches them to the GitHub release; optional cosign signing. |
| **Browser verification** | Runs a headless journey against Vite, Next, Node, Django or static apps and records trace, console, accessibility and screenshot evidence; a failed journey blocks verification. |
| **Accessibility gate** | Runs WCAG 2.2 AA checks on the primary browser journey with axe-core when installed and a deterministic native audit otherwise; critical violations block verification and gates. |
| **Performance gate** | Runs a deterministic smoke load test with p95 latency and error-rate budgets, records the report and refuses to pass verification or a gate when the budget is exceeded. |
| **Deployment rehearsal** | Builds the release image, runs migrations, starts a candidate container, checks health and smoke paths, repeats the checks on the previous release image and records the deployment, rollback proof and image digest. |
| **Remote deployment** | Runs approved staging or production deployments through a policy-checked command or authenticated webhook adapter, binds a single-use approval to environment, release, commit and artifact digest, requires a health check, and records the deployment result. |
| **Extensions and presets** | Composes declarative preset, extension, workflow, overlay and bundle manifests from a validated catalog; installs new gate requirements without core edits; detects tampering; supports optional HMAC signatures; and refuses gate weakening or unforced removal. |
| **Brownfield mode** | Captures a passing baseline, maps changed files and reverse dependents to risk, preserves baseline tests, reruns the suite, checks API contracts, records compatibility evidence and blocks brownfield gates when any evidence is missing. |
| **Portfolio dashboard** | Aggregates stage duration, cost, runs and recorded escaped defects across registered projects through `forge portfolio` and the inspector Portfolio tab. |
| **Stage skills** | Generates a portable Agent Skill per lifecycle stage with declared tools, gate, artifacts and process, validates metadata and structure, and evaluates coverage against the five golden projects. |
| **Model router** | Selects models by task, risk and capability tier, enforces project, stage, step and attempt budgets, applies fallback on failed attempts, and exposes the route, remaining budget and cost preview in the decision card. |
| **Context compression** | Bounds prompts, handoffs and agent logs while deterministically preserving fatal, error, traceback and failure lines, with configurable limits and a `forge compress` utility. |
| **Workspace graph** | Maps monorepo packages and multiple local repositories from a workspace manifest plus npm, uv/pyproject, go.work and Cargo discovery; checks dependency rules, cycles, build order and drift, makes context impact/test-plan workspace-aware, and blocks gates on violation. |
| **Signed audit trail** | Optionally signs the event hash chain and gate/step, deployment and artifact approvals with HMAC-SHA256 (`FORGE_SIGNING_KEY`), records key-id fingerprints, re-signs mutable approval state, rejects tampered signed records in gates and verification, and supports strict mode via `FORGE_SIGNING_REQUIRE=1` or `forge verify --require-signatures`. |
| **Incident and postmortem workflow** | Tracks open/investigating/mitigated/resolved/closed incidents with severity, owner, timeline and deployment links; drafts/finalizes postmortems with root cause, contributing factors, lessons and corrective actions; blocks the operate gate while incidents are unresolved, high-severity postmortems are missing or high-severity actions remain open; reopens the operate loop on recurrence. |
| **Human-only wizard** | Guides a person through credential and infrastructure steps with a built-in catalog plus custom `human-steps.json`; hidden terminal input writes only to gitignored `.env.local` and never into prompts, state, events or evidence; completion checks env/file presence or manual acknowledgement, blocks stage gates on incomplete required steps and pauses autonomy with an awaiting-human step. |
| **Provider-neutral gateway** | OpenAI-compatible HTTP client for LiteLLM/OpenRouter/vLLM/Ollama-style gateways configured in `.forge/gateway.json`; ordered gateway/model fallback, strict URL/key handling, no redirects, bounded responses, and a gateway spend ledger merged into telemetry totals, cost-per-stage, portfolio metrics and router budgets. |
| **Local and remote artifact cache** | Enabled by `.forge/cache.json`; a content-addressed local store with TTL, size bounds and LRU eviction reuses successful validation results, restores configured build outputs, caches rendered artifact/docs and research payloads, and syncs explicitly with a shared directory or HTTPS object cache. Cache hits still record provenance in evidence and telemetry. |
| **Plugin trust and signed registry** | Ed25519 publisher keys pinned in `.forge/extensions/trust.json` or an explicit trust store; trusted, revoked, expired and unknown-key states fail closed, a trust store makes Ed25519 signatures mandatory, and a signed registry index plus digest-verified manifests work from a shared directory or HTTPS endpoint. |
| **Architecture invariants** | Builds a deterministic import graph for Python, JS/TS and Go, checks declared module boundaries, allow-lists and acyclic dependencies, and blocks high-risk gates on violation. |
| **Context plane** | Indexes source symbols, documentation, dependency versions, decisions, artifacts and changed files; `forge context` answers symbol, impact, docs, decision, test-plan and handoff queries without dumping the whole repository. |
| **Exact resume and durable run journal** | Project checkpoints after every answer, research result, recommendation, task, evidence record and gate; a local SQLite journal records run/attempt/model/tool/side-effect activities, replays without duplicate side effects after a crash, and requires original unexpired approval scope for resume. |
| **Delivery waves** | Reviewable task contracts with validation commands and stop conditions. |
| **Project dossier** | Markdown, HTML and PDF generated from state, sources, decisions and evidence. |
| **Repository intelligence** | 500 buildable repositories plus relevant outside-top-500 supplements. |
| **Step-approved autonomy** | A resumable runbook for research, questions, implementation, artifacts, repository, CI, release, deploy, evidence, gate and advance. Every step requires approval. |
| **Approval card** | Shows the action, risk, acts-on scope, planned changes, working-tree diff preview, command list, artifact list, environment preview, evidence, policy, budget state (including reserved workers), expiry and recovery; `forge review` exposes full diff and evidence. |
| **Run telemetry and OpenTelemetry export** | Every run, attempt, model step and tool call gets a trace ID with duration, tokens, cost, outcome and error; `forge telemetry` and the web inspector report successes, rework, approval latency, cost per stage, trace completeness and policy-denial rate, and can export OTLP JSON to a file or POST it to a collector. |
| **Golden evaluation and trajectory grading** | Five hidden-test projects cover API tenancy, a full-stack journey, a brownfield change, a security fix and an accessible UI; `forge eval` reports coverage, pass rate, review findings, artifacts, variance, cost-quality Pareto, strict regression gate, and deterministic trajectory/state/recovery evaluation using real project traces or golden fixtures. |
| **Task-graph TDD** | Each delivery task runs in an isolated git worktree through red, green, affected-test validation, independent review, commit and merge; the full suite runs once at integration. |
| **Private GitHub delivery** | Creates private repositories, ships changes through reviewed pull requests, enforces a green `verify` check and merge queue, and enables secret scanning, push protection and Dependabot. |
| **Stack-aware delivery** | Detects Python, Node, Go, Rust, Java, .NET or generic projects and generates the matching CI, Docker and validation baseline. |
| **Web and desktop** | A live web inspector and a native desktop window over the same project state. |
| **Document intake** | MarkItDown for PDF, Office, HTML, CSV and EPUB inputs. |

## Architecture

```mermaid
flowchart LR
    U[Kilo /forge] --> A[Active Kilo model]
    A --> R[Research requests]
    A --> Q[Question batches]
    A --> S[Spec and tasks]
    R --> E[Evidence ledger]
    Q --> D[Recommendations]
    S --> W[Delivery waves]
    E --> G[Gates]
    D --> G
    W --> G
    G --> P[Project dossier]
    E --> L[(Hash-chained event log)]
    D --> L
    G --> L
    L --> C[Checkpoints and resume]
```

The event log is authoritative. Every projection is rebuildable. External side effects require receipts.

## Quick start

```powershell
git clone https://github.com/t-simwa/forge.git
cd forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,intake,pdf,desktop]"
forge doctor
```

Create a product:

```powershell
forge idea "A multi-tenant invoicing and reconciliation product" `
  --name "Acme Books" --profile product
forge next "Acme Books"
```

The next response gives you a stage research request, adaptive question batches and the stage
navigator. Research, record, answer, gate, advance.

```powershell
forge research "Acme Books" --stage intake --file research.json
forge recommend "Acme Books" --stage intake --batch 1 --file recommendations.json
forge answer "Acme Books" --stage intake --question profile --value product
forge evidence "Acme Books" --stage intake --file evidence.json
forge gate "Acme Books" --stage intake --action pass
forge stage "Acme Books" --stage intake --action next
forge docs "Acme Books" --format md,html,pdf
```

Use `--json` for machine-readable output. In Kilo you normally do not type these commands at all:
open any session and run `/forge` (or say “Use Forge to build/continue …”). The globally installed
`forge` skill drives the CLI through `forge --json session`, asks every choice with the `question`
tool, tracks progress with `todowrite`, and keeps approvals explicit. Install or refresh the skill
and launcher with:

```powershell
python D:\Projects\forge\scripts\install_kilo_integration.py
```

The detailed manual command reference is in
[`docs/forge-command-reference.md`](docs/forge-command-reference.md); the interactive launcher is
[`commands/forge.md`](commands/forge.md) and the skill source is [`kilo/forge/SKILL.md`](kilo/forge/SKILL.md).

## Interactive Forge in any Kilo session

The `forge` skill is auto-discovered by Kilo sessions after installation. Invoke it by saying
“Use Forge to …”, “continue my Forge project”, “what's next in Forge?”, or by running `/forge`.
The skill calls the deterministic session engine:

```powershell
forge --json session
forge --json session "Acme Books" --action project
forge --json session --action features
forge --json session --action feature --feature validate --path D:\Projects\forge-projects\acme-books
```

The engine returns `forge-session-v1` screens (`welcome` when no projects exist, otherwise always
`project_picker` with the last active project merely marked recommended; then `approval`,
`questions`, `manual_wait`, `human_wait`, `interrupted`, `paused`, `failed`, `rejected`,
`stage_complete`, `completed`, `feature_hub`, `feature_category`, `feature_detail`) containing
ready-to-speak `narration`, `choices`, a `question` payload, `progress.todos`, approval cards and
pre-filled feature commands. The skill explains each screen simply, asks one decision at a time
with `question`, runs only the chosen exact command, updates `todowrite`, and refreshes the session.
Every mutating action still requires explicit user approval; approvals stay single-use, 30-minute,
card-hash-bound and subject to the same gates. Research steps are restricted to Parallel
`parallel_web_search`/`parallel_web_fetch` only (no Playwright/browser/shell tools), receive the
broker-held `PARALLEL_API_KEY` only for that research run, cap at 300 seconds, and are not
auto-repaired into repeated loops on failure. If a Forge action needs a value or secret, the skill
asks or directs the user to the hidden local wizard — secrets never enter chat.

## Step-approved autonomy

Forge can run the full product lifecycle itself, one approved step at a time:

```powershell
forge run next "Acme Books"
forge review diff "Acme Books" --step <step-id>
forge review evidence "Acme Books" --step <step-id>
forge run "Acme Books" --action approve --step <step-id> --card-hash <card-hash>
```

The runbook covers research, questions, implementation, artifacts, private GitHub repository setup,
CI and security, supply-chain evidence, browser verification, release, local Docker deployment with
migration, health, smoke and rollback rehearsal, evidence, gates and stage advance. Every step is shown as a decision card before it runs, with its
scope, planned changes, diff/command/artifact/environment previews, evidence, policy and failure
recovery. `workers` is a reserved setting and execution is serial. Publication runs only after the
release gate passes with current evidence. JUnit, CycloneDX SBOM and SARIF reports are produced by
tools (supply-chain/security) and rejected as hand-authored artifact files. Status/review views are
read-only projections; only explicit mutations persist state. A rejection pauses the project with a
reason.

```powershell
forge run "Acme Books" --action status
forge run "Acme Books" --action reject --step <step-id> --reason "not acceptable"
forge run "Acme Books" --action settings --executor manual
forge validate "Acme Books" --stage build --record
forge invariant "Acme Books" --stage build --record
forge context "Acme Books" --action find --query <symbol>
forge context "Acme Books" --action impact --changed <path>
forge context "Acme Books" --action test-plan --changed <path>
forge validate "Acme Books" --stage build --changed <path> --record
forge context "Acme Books" --action handoff --write
forge workspace "Acme Books" --action check
forge workspace "Acme Books" --action graph
forge security "Acme Books" --stage build --record
forge supply-chain "Acme Books" --stage release --record
forge supply-chain "Acme Books" --stage release --verify
forge browser "Acme Books" --stage build --record
forge accessibility "Acme Books" --stage build --record
forge performance "Acme Books" --stage build --url http://127.0.0.1:4174 --record
forge deploy "Acme Books" --action approve --environment staging --reviewer <name>
forge deploy "Acme Books" --action run --environment staging
forge deploy "Acme Books" --action status
forge extension catalog
forge extension keygen --out C:\keys\acme-publisher.key
forge extension trust "Acme Books" --trust-action add --public-key <public-key> --publisher "Acme"
forge extension sign --path acme-performance.json --key-file C:\keys\acme-publisher.key
forge extension validate "Acme Books" --path acme-performance.json --require-signature
forge extension install "Acme Books" --source acme-performance.json --require-signature
forge extension registry "Acme Books" --registry https://plugins.example.com --registry-action list
forge extension registry "Acme Books" --registry https://plugins.example.com --registry-action install --id acme.performance --version 1.0.0
forge extension list "Acme Books"
forge brownfield "Acme Books" --action baseline
forge brownfield "Acme Books" --action risk --changed src/api/orders.py
forge brownfield "Acme Books" --action check --record
forge portfolio
forge skill build --output skills
forge router status "Acme Books"
forge compress --path build.log --limit 12000
forge cache "Acme Books" --action status
forge validate "Acme Books" --stage build --use-cache
forge cache "Acme Books" --action push --all
forge cache "Acme Books" --action pull --key <key>
forge cache "Acme Books" --action verify
forge stack "Acme Books" --action baseline
forge github "Acme Books" --action status
forge desktop --project "Acme Books"
```

The executor is the installed Kilo CLI by default. Set `FORGE_EXECUTOR=manual` to prepare prompts
without launching an agent. Free and local tools are preferred; Forge pauses before spend, secrets,
public publishing and cloud deployment.

Set `FORGE_SIGNING_KEY` to sign new events and approval records with HMAC-SHA256. The key is never
stored in the project; reports show only its key-id fingerprint. `FORGE_SIGNING_REQUIRE=1` or
`forge verify --require-signatures` requires signatures on all records, while normal mode keeps
legacy unsigned events and approvals valid.

Human-only credential steps are handled by `forge wizard`. Hidden input is written only to a
gitignored `.env.local`; project state, prompts, events, evidence and reports keep only variable names
and presence booleans. Required steps block stage gates and pause autonomy until a person completes
them.

Model calls can go through a provider-neutral OpenAI-compatible gateway (LiteLLM proxy, OpenRouter,
vLLM, Ollama and similar) configured in `.forge/gateway.json`. API keys are referenced by environment
variable name only. Ordered gateways and model aliases fall back on timeout, network errors, 429 and
5xx; gateway cost and tokens are recorded in `gateway_calls` and merged into telemetry, portfolio
metrics and router budgets.

`.forge/cache.json` enables a local and remote artifact cache. Successful lint, test and build
results are reused only for the same source tree, command, stage, profile, toolchain and output
configuration; configured `output_paths` build outputs are restored on a hit. Validation cache hits
still write evidence with the cache key, source and original duration. Artifact rendering, project
dossiers and research payloads are cached by content digest, and `forge cache` exposes
`status|list|inspect|verify|prune|clear|put|get|push|pull`. Remote sync is explicit or controlled by
`auto_pull`/`auto_push` and supports a shared directory outside the project root or an HTTPS HTTP
endpoint; token values come only from a named environment variable. `--use-cache` and `--no-cache`
override the configured default on `validate`, `docs` and `artifact`.

Extension trust uses Ed25519 public-key signatures. `forge extension keygen` writes a private seed
outside the project; `forge extension trust` pins publisher public keys and supports expiry,
revocation, removal, key rotation and status/list inspection. When a trust store exists for the
project, is supplied with `--trust-file`, or is named by `FORGE_EXTENSION_TRUST`, catalog,
validation, install, installed-extension reload, gate audit and registry operations require a valid
trusted Ed25519 signature; revoked, expired, not-yet-valid or unknown keys and tampered manifests
fail closed. Legacy HMAC signatures (`FORGE_EXTENSION_KEY`) still work only when no trust policy is
active. A signed registry index (Ed25519) lists extension versions with canonical manifest digests
and relative manifest paths; `forge extension registry` supports verify, list, search, show, install
and sign, with HTTPS (localhost HTTP allowed), bounded responses, no redirects and digest-verified
manifests. Registry output carries the signing key and publisher; private keys are never written to
project state.

G-09 trajectory evaluation grades every recorded run's approval binding, policy/scope/test
integrity, trace integrity, retry/recovery state and evidence ordering, plus state checks for
required files, forbidden markers, verification tree binding and approved artifact hashes. Recorded
violations block independent verification, stage gates and `forge eval` even when hidden tests pass;
projects with no autonomy runs report `not_recorded` and stay non-blocking. Golden reference cases
include safe trajectory fixtures; `--project` grades the real Forge project trajectory.

G-15 OpenTelemetry export maps existing run, attempt, model and tool spans to OTLP JSON with GenAI
semantic attributes, trace/span IDs, timestamps, statuses, approval and cost metadata. Use
`forge telemetry <project> --otel-out traces.json` for local export or `--otlp-endpoint <url>`
(`--export-otel` reads `OTEL_EXPORTER_OTLP_ENDPOINT`) for optional OTLP/HTTP JSON POST. HTTPS is
required except localhost; credentials/query URLs, redirects and proxies are refused, responses are
bounded, and `FORGE_OTLP_TOKEN` optionally supplies a bearer value without appearing in results.
Network export is never implicit. Telemetry metrics add `trace_completeness` and
`policy_denial_rate`.

## Lifecycle

<details>
<summary><b>Seventeen stages and gates</b></summary>

| # | Stage | Gate |
|---|---|---|
| 0 | Intake and framing | G0 |
| 1 | Opportunity and market research | G1 |
| 2 | Users, jobs and domain evidence | G2 |
| 3 | Experience and service design | G2.5 |
| 4 | Feasibility and constraints | G3 |
| 5 | Business case and success metrics | G4 |
| 6 | Product constitution | G5 |
| 7 | Requirements and acceptance properties | G6 |
| 8 | Domain model and architecture | G7 |
| 9 | Security, privacy and compliance | G8 |
| 10 | Data and integration design | G9 |
| 11 | Delivery plan and backlog | G10 |
| 12 | Implementation waves | G11 |
| 13 | Verification and evaluation | G12 |
| 14 | Production readiness | G13 |
| 15 | Release and migration | G14 |
| 16 | Operate, learn and evolve | G15 |

</details>

## CLI

<details>
<summary><b>Command reference</b></summary>

| Command | Purpose |
|---|---|
| `forge init` | Initialise local configuration |
| `forge idea` | Create a project from text, document or repository |
| `forge projects` | List or rebuild the registry |
| `forge next` | Show research request, question batches and navigator |
| `forge session` | Return the next interactive `forge-session-v1` screen (welcome, project dashboard, approval, questions, recovery, feature hub/category/detail) for the Kilo skill |
| `forge run` | Present the step card, approve, reject, resume an interrupted run or inspect the autonomous runbook |
| `forge journal` | Inspect, verify, recover or clear stale activities in the durable SQLite run journal |
| `forge review` | Show the working-tree diff or the evidence packet for a step |
| `forge telemetry` | Show run, attempt and span telemetry with tokens, cost, trace/policy metrics; export OTLP JSON with `--otel-out` or POST with `--otlp-endpoint`/`--export-otel` |
| `forge eval` | List, run, report or gate the golden evaluation suite and a real project workspace |
| `forge migrate` | Preview or apply a state schema migration with a backup |
| `forge stack` | Detect the stack or write the CI/Docker baseline |
| `forge github` | Check, create, sync or publish the private repository |
| `forge validate` | Run the stack-aware validation commands; `--changed` limits tests to affected tests and `--full` forces the suite |
| `forge invariant` | Build the code graph and check architecture boundaries, allow-lists and cycles |
| `forge context` | Query symbols, docs, dependencies, decisions, impact, test plans and handoff; `index --write` persists them |
| `forge workspace` | Map monorepo packages and multi-repository dependencies; check rules, cycles, build order and drift; query workspace impact and brief |
| `forge security` | Run secret, SAST, SCA, licence and IaC gates; record JSON/SARIF evidence |
| `forge mutation` | Measure the mutation score of declared critical Python modules and enforce the threshold |
| `forge contract` | Validate OpenAPI/AsyncAPI specifications and compare them with a running service |
| `forge supply-chain` | Generate, record or verify the SBOM, JUnit, coverage and provenance attestation |
| `forge browser` | Run a headless journey and record trace, console, accessibility and screenshot evidence |
| `forge accessibility` | Audit the primary journey against WCAG 2.2 AA; critical violations block the gate |
| `forge performance` | Run a smoke load test against p95 and error-rate budgets; a breach blocks the gate |
| `forge deploy` | Approve, run, revoke or inspect remote staging and production deployments |
| `forge extension` | Discover, validate, keygen, trust-manage, sign, install, list or remove extension manifests; browse or install from a signed shared-directory or HTTPS registry |
| `forge brownfield` | Capture a baseline, map risk and prove compatibility for an existing project |
| `forge portfolio` | Compare stage duration, cost and escaped defects across registered projects |
| `forge skill` | Build, validate, list or evaluate portable stage skills against the golden suite |
| `forge router` | Inspect model routes and budgets, or resolve a route for a task and risk |
| `forge compress` | Compress a log or output file while preserving fatal lines |
| `forge desktop` | Open the native desktop inspector |
| `forge research` | Record stage research |
| `forge recommend` | Record evidence-backed recommendations |
| `forge answer` | Record an answer |
| `forge evidence` | Record a validation receipt |
| `forge gate` | Open, pass, conditionally pass, fail or waive |
| `forge stage` | Advance, skip, redo, pause or resume |
| `forge spec` | Derive, validate, export or import |
| `forge plan` | Create the delivery plan |
| `forge task` | Start, complete or block a task |
| `forge docs` | Generate the dossier |
| `forge repo` | Query or refresh repository intelligence |
| `forge budget` | Check or approve research budget |
| `forge export` / `forge import` | Move a project |
| `forge verify` | Verify the event hash/signature chain, approval signatures and artifacts; exits 2 on failure; `--require-signatures` rejects unsigned legacy records |
| `forge incident` | Open, update, mitigate, resolve, close or reopen incidents; author postmortems, track corrective actions and audit operate gate readiness |
| `forge wizard` | Run the human-only credential/infrastructure wizard, print runbooks, configure hidden local secrets, complete/skip/block steps and audit gate readiness |
| `forge gateway` | Inspect OpenAI-compatible gateway config/spend, list gateway models, run chat completions with fallback and record normalized cost/tokens |
| `forge cache` | Inspect, verify, prune or clear the local content-addressed cache; store or retrieve payloads; push or pull entries to a configured shared-directory or HTTPS remote |
| `forge artifact` | Audit, scaffold, add or approve authored stage artifacts; machine JUnit/SBOM/SARIF evidence is tool-generated and rejected from scaffold/add |
| `forge upgrade` | Migrate and re-audit an existing project |
| `forge serve` | Run the live web inspector and event stream |
| `forge active` | Select the active project |
| `forge doctor` | Check local capabilities |

</details>

## Live Run Inspector

![Forge Run Inspector](docs/forge-inspector-preview.png)

![Forge Artifact Library](docs/forge-artifacts-tab.png)

```powershell
forge serve --project "Acme Books"
forge desktop --project "Acme Books"
```

Open `http://127.0.0.1:8766/`. The dashboard is derived from the Forge event log and always shows
the current stage, gate, research progress, question batches, approval step and next action. Approve
or reject the current step directly from the inspector. The **Telemetry** tab shows recent runs and
attempts, token and cost totals, per-stage cost, and success, first-pass, rework and approval
metrics. The Kilo todo list is not used for Forge stages.

## State layout

```text
<project>/.forge/
  project.json
  events.jsonl          hash-chained append-only history
  telemetry.jsonl       run, attempt, model and tool spans
  journal.db            durable SQLite run/attempt/model/tool/side-effect journal
  mutation/report.json  latest mutation score and survivors
  contract/report.json  latest contract validation, drift and probe results
  accessibility/report.json  latest WCAG audit, violations and blocking count
  performance/report.json  latest smoke load test, latency percentiles and error rate
  deploy.json           deployment port, health path, smoke paths and migration command
  state/checkpoints/
  stages/<stage>/
  spec/
  delivery/
  docs/
  artifacts/
  cache/                objects/, entries/ and stats.json (gitignored under .forge)
  manifests/
```

```powershell
forge pause "Acme Books" --reason "end of day"
forge resume "Acme Books"
forge run "Acme Books" --action resume --step <step-id>
forge journal "Acme Books" --action status
forge journal "Acme Books" --action inspect --run <run-id>
forge journal "Acme Books" --action verify
forge journal "Acme Books" --action recover --force
forge verify "Acme Books" --require-signatures
forge incident "Acme Books" --action open --title "Checkout outage" --severity sev1 --owner alice --impact "Checkout errors"
forge incident "Acme Books" --action resolve --incident <incident-id> --note "Failover restored service"
forge incident "Acme Books" --action postmortem --incident <incident-id> --root-cause "Provider timeout" --factor "No timeout budget" --finalize
forge incident "Acme Books" --action action-add --incident <incident-id> --title "Add timeout budget" --owner bob --due 2026-12-31
forge incident "Acme Books" --action audit --stage operate
forge wizard "Acme Books" --action status
forge wizard "Acme Books" --action runbook --step github-auth
forge wizard "Acme Books" --action configure --step github-auth
forge wizard "Acme Books" --action complete --step github-auth --reviewer "Alice"
forge wizard "Acme Books" --action audit --stage release
forge gateway "Acme Books" --action status
forge gateway "Acme Books" --action models
forge gateway "Acme Books" --action complete --model fast --prompt "Summarise the release notes"
forge gateway "Acme Books" --action spend
```

Resume works in a fresh process with no chat history. For an interrupted execution, the durable
SQLite journal (`.forge/journal.db`, override with `FORGE_JOURNAL_PATH`) streams Kilo model/tool
events live, records attempt and step activities with idempotency keys, and replays completed step
results without re-executing handlers. Completed tool/model activities are included in the resume
prompt; uncertain in-flight activities are listed for reconciliation before retry. Resume requires
the original consumed approval to remain unexpired with unchanged card/tree/artifact/packet binding
and records `autonomy.run.resumed`/`autonomy.step.resumed` events. Step dispatch, GitHub publish
and deploy run use the journal's stored-result/reconciliation semantics.

## Quality

| Check | Result |
|---|---|
| Unit and integration tests | 276 passing, including the full 17-stage lifecycle, experience/service-design validation, architecture invariants, context-plane queries and handoff, workspace/monorepo and multi-repository graphs, signed event logs and approval records, incident/postmortem workflow, human-only credential/infrastructure wizard, provider-neutral model gateway, local/remote artifact cache, plugin Ed25519 trust/signature verification and signed registry, review 8.4 defect fixes, trajectory/state/recovery evaluation, OpenTelemetry OTLP export and observability metrics, durable run journal and crash-safe idempotent resume, interactive Kilo session skill and screen engine, Parallel-only research hardening, affected-test selection, task-graph TDD, evidence binding, independent verification, mutation testing, contract testing, the accessibility gate, the performance gate, local deployment/rollback rehearsal, remote deployment adapters, the extension/preset/overlay catalog, brownfield compatibility mode, the portfolio dashboard, stage-skill packaging/evaluation, model routing/budgets and context compression |
| Lint and format | Ruff clean |
| Types | mypy clean |
| Packaging | Wheel and sdist build |
| Verification | Local pre-push fast checks: Ruff, format and mypy; full verify (pytest, build, secret scan) before releases |
| Security | Local full-history secret scan, Dependabot alerts, private vulnerability reporting |
| Desktop | pywebview 5.x with WebView2 on Windows |

## Documentation

| Document | Description |
|---|---|
| [User guide](docs/forge-user-guide.html) · [PDF](docs/forge-user-guide.pdf) | Install, commands, workflows and troubleshooting |
| [Blueprint](docs/forge-blueprint.html) · [PDF](docs/forge-blueprint.pdf) | Requirements and architecture |
| [Artifact system](docs/15-artifact-system.md) | Required artifacts, validation and UI |
| [Autonomous execution](docs/16-autonomous-execution.md) | Runbook, approvals, executor, GitHub, CI, deploy and rollback |
| [Autonomy and architecture review](docs/forge-autonomy-review-2026-12-09-v1.1.pdf) | Independent audit, 70-repository benchmark, target design, backlog and 30/60/90 plan |
| [Implementation status](docs/13-implementation-status.md) | Requirement-to-module trace |
| [Installation verification](docs/14-installation-verification.md) | Tool versions and verified checks |
| [Local verification](docs/17-local-verification.md) | Pre-push checks and secret scan without GitHub Actions |
| [Research protocol](docs/06-research-and-question-protocol.md) | Parallel research and question contract |
| [Repository integration](docs/07-repository-integration.md) | Capability matrix and integration decisions |
| [Repository matrix](docs/repo-integration/forge-repo-capability-matrix.csv) | All 500 repository decisions |

## Repository standards

- Apache-2.0 licence, NOTICE and security policy
- Conventional Commits and focused pull requests
- Issue forms, PR template and Dependabot alerts
- GitHub Actions disabled; verification runs locally before push
- Secret scanning runs locally over full git history
- No secrets, credentials or project exports committed
- Architecture decisions recorded as ADRs
- Release history in [CHANGELOG.md](CHANGELOG.md)

## Status

Private alpha, version `0.3.1`. Forge is single-user, local-first software. It now orchestrates a
step-approved autonomous runbook, while the active Kilo model or manual executor performs research,
artifact authoring, implementation and repair. Forge owns state, evidence, gates, repository setup,
CI, release and repeatable delivery.

## Licence

Apache-2.0. See [LICENSE](LICENSE).





