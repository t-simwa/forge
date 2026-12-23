# Forge user guide

## 1. What Forge does

Forge drives a software product through seventeen stages, from intake to operations. At each stage it:

1. Presents one real engineering step at a time.
2. Asks for research before questions.
3. Turns research into project-specific recommendations.
4. Records the user's answers.
5. Creates the code, artifacts, private repository, CI and release.
6. Requires evidence before a gate can pass.
7. Checkpoints every step.
8. Produces documentation from the recorded state.

## 2. Install and verify

```powershell
cd D:\Projects\forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,intake,pdf,desktop]"
forge doctor
```

`forge doctor` reports Python, MarkItDown, Archify, Playwright, Edge, GitHub authentication, desktop
support and the stack toolchain.

### Interactive Forge inside any Kilo session

Install the global skill and `/forge` launcher once:

```powershell
python D:\Projects\forge\scripts\install_kilo_integration.py
```

Then open any Kilo session and either run `/forge` or simply say “Use Forge to build …”, “continue
my Forge project”, or “what is next in Forge?”. The skill drives the deterministic session engine
(`forge --json session`), explains each screen in plain language, uses the `question` tool for every
choice, tracks the runbook with `todowrite`, and runs only the exact command for the chosen option.
Start, approve, review diff/evidence, answer stage questions, complete human/manual steps, recover
interrupted runs and browse all features by category — or ask for a feature naturally. Every
mutating step still needs your explicit approval and the exact card hash; secrets stay in the hidden
local wizard. The detailed manual command reference is at `docs/forge-command-reference.md`.

## 3. Create a project

```powershell
forge --json init
forge --json idea "A multi-tenant invoicing and reconciliation product for Kenyan SMEs" `
  --name "Biashara" --profile product
```

Input variants:

```powershell
# Document intake through MarkItDown
forge idea --name "Biashara" --doc "D:\plans\biashara.pdf"

# Existing repository as brownfield input
forge idea --name "Existing" --repo "D:\Projects\existing" --profile brownfield

# Explicit root
forge idea "Internal billing tool" --name "Billing" --root "D:\Projects\forge-projects\billing"
```

## 4. Inspect the next action

```powershell
forge --json next "Biashara"
```

The response contains:

- `stage_research_request`;
- `question_batches`;
- `batch_research_required`;
- `navigator`;
- `next`.

## 4b. Autonomous runbook

```powershell
forge run next "Biashara"
forge review diff "Biashara" --step <step-id>
forge review evidence "Biashara" --step <step-id>
forge telemetry "Biashara" --cost --traces
forge migrate "Biashara" --dry-run
forge run "Biashara" --action approve --step <step-id> --card-hash <card-hash>
forge run "Biashara" --action reject --step <step-id> --reason "Needs rework"
```

The runbook presents research, questions, implementation, artifacts, repository, CI, supply-chain,
gate, publish, deploy, evidence and advance in order; publication is blocked until the release gate
passes with current evidence. `workers` is a reserved setting and execution is serial. Verification
also runs a real browser journey
when the app can be started, checks declared architecture invariants, validates API contracts
against the running service, enforces mutation thresholds for critical modules, audits WCAG 2.2 AA
accessibility on the primary journey and enforces p95 and error-rate budgets with a smoke load
test. Verification also runs deterministic G-09 trajectory/state/recovery grading over recorded
runs, approvals, spans, events, policy violations and artifacts; blocking findings fail
verification and gates with `trajectory evaluation failed` and are stored in verification evidence.
The deploy step builds the release image, runs the optional migration command, starts a
candidate container, checks health and smoke paths, and then starts the previous release image to
prove rollback. Configure the port, health path, smoke paths and migration in `.forge/deploy.json`.
No step executes without approval.

Remote staging and production deployments use the separate `forge deploy` command. Declare
`environments` in `.forge/deploy.json`, approve one with `forge deploy --action approve
--environment <name> --reviewer <name>`, then run it with `forge deploy --action run
--environment <name>`. The approval is single-use and binds the environment, release, commit,
artifact digest and adapter configuration. A command or authenticated webhook adapter performs the
deployment and a required health check records the result. Use `--action revoke` to invalidate a
pending approval and `--action status` to inspect environments and recent deployments.

Extensions and presets are declarative manifests discovered from `.forge/extensions/catalog`,
`FORGE_EXTENSION_HOME` or `./extensions`. Install one with `forge extension install <project>
--source <id-or-path>`; its declared artifacts and evidence become enforced gate requirements.
`forge extension catalog`, `validate`, `list` and `remove` manage the set. Gate weakening,
requirement-dropping upgrades and unforced removal are refused.

### Plugin trust, Ed25519 signatures and signed registry

For public-key trust, generate an Ed25519 publisher key and pin its public half in the project trust
store. The private seed file is written outside the project; keep it private.

```powershell
forge --json extension keygen --out C:\keys\acme-publisher.key
forge --json extension trust "Biashara" --trust-action add --public-key <64-hex-public-key> --publisher "Acme"
forge --json extension sign --path acme-performance.json --key-file C:\keys\acme-publisher.key
forge --json extension validate "Biashara" --path acme-performance.json --require-signature
forge --json extension install "Biashara" --source acme-performance.json --require-signature
```

When a trust store exists at `<project>/.forge/extensions/trust.json`, is passed with
`--trust-file`, or is named by `FORGE_EXTENSION_TRUST`, catalog/validation/install/installed reload/
gate audit/registry operations require a valid Ed25519 signature from an active trusted key. Legacy
HMAC (`FORGE_EXTENSION_KEY`) and `--require-signature` remain only for projects without a trust
store. Revoked, expired, not-yet-valid, unknown-key, unsigned, HMAC and tampered manifests fail
closed (CLI exit 2). `FORGE_EXTENSION_TRUST_REQUIRE=1` requires public-key trust without a store and
fails closed when no trust anchors are configured. `FORGE_EXTENSION_SIGNING_KEY` can supply the
private seed hex instead of `--key-file`, but key files are preferred.

```powershell
forge --json extension trust "Biashara" --trust-action status
forge --json extension trust "Biashara" --trust-action list
forge --json extension trust "Biashara" --trust-action revoke --key-id <key-id> --reason "rotated"
forge --json extension trust "Biashara" --trust-action remove --key-id <key-id>
```

Add a new key before revoking the old one for rotation. Revoking or expiring a key makes installed
extensions signed by it fail reload and gate audit; remove them explicitly with
`forge extension remove <project> --id <id> --force` if they should no longer be installed. Trust
changes append `extension.trust.added|removed|revoked` audit events.

A signed registry is a directory or HTTPS URL (localhost HTTP is allowed for local testing)
containing `index.json` and referenced manifests. The index is Ed25519-signed; each entry carries a
SemVer version, canonical manifest digest, safe relative manifest path and optional revocation
fields. Registry index and manifest signatures must both be trusted; manifest digest and id/version
identity are verified before install. Without `--version`, the newest non-revoked SemVer is chosen.

```powershell
forge --json extension registry sign --index-file index.json --key-file C:\keys\publisher.key --out index.signed.json
forge --json extension registry "Biashara" --registry path\to\registry --registry-action verify
forge --json extension registry "Biashara" --registry path\to\registry --registry-action list
forge --json extension registry "Biashara" --registry path\to\registry --registry-action search --query performance
forge --json extension registry "Biashara" --registry path\to\registry --registry-action show --id acme.performance
forge --json extension registry "Biashara" --registry path\to\registry --registry-action install --id acme.performance --version 1.0.0
```

HTTP registries reject embedded credentials, query/fragment URLs, redirects, proxies and oversized
responses; `FORGE_EXTENSION_REGISTRY_TOKEN` optionally supplies a bearer value for private registries
and never appears in results. `FORGE_EXTENSION_REGISTRY` selects the registry when `--registry` is
omitted. `registry verify` checks the signed index and schema; `install` verifies the selected
manifest. Registry installs record registry digest, version and signature metadata alongside the
normal installed-extension record.

Brownfield projects start with `forge brownfield <project> --action baseline` before code changes.
That records the passing test baseline, counts, commit and test-file hashes. Use `risk` to map
changed files and reverse dependents, then `check` to rerun the suite, detect baseline test drift
and validate contracts. `--record` stores compatibility evidence. Brownfield gates require baseline
and risk from build and compatibility from verification onward.

`forge portfolio` compares registered projects by current stage, runs, captured cost, stage
duration and recorded escaped defects. Add defects from `.forge/defects.json`; missing evidence is
shown as not recorded and excluded from totals. The inspector adds the same data under the
Portfolio tab via `GET /api/portfolio`.

`forge skill build --output skills` writes a portable `SKILL.md` for every lifecycle stage.
`forge skill validate` checks metadata, gates, artifacts, placeholders and the 500-line limit;
`forge skill eval --golden-root tests\golden` checks full stage coverage against the golden suite.
Skills are portable instructions and do not replace approvals, evidence or gates.

Model routes live in `router.json` or `.forge/router.json`. `forge router status` shows models,
tasks and remaining budget; `forge router route --kind implementation` shows the selected model
and fallbacks. The executor passes the selected model and retries fallback models when enabled.
Project and stage budgets block a route when exhausted, and step or attempt cost/token overruns fail the
attempt. Verification always requires the review tier.

Context limits live in `.forge/compression.json`. Oversized prompts, handoffs and agent logs are
compressed while fatal, error, traceback and failure lines are preserved. `forge compress --path
app.log --limit 12000` applies the same compressor to any log.

`forge run next` prints the decision card: risk, acts-on scope, planned changes, diff preview
(patch excerpt and review command), command list, artifact list, environment preview (root,
workspace, branch, commit, executor, approval mode, repository, release, deploy target, policy),
evidence, policy, budget state (workers reserved; serial execution), 30-minute approval expiry and
failure recovery. `forge review diff` shows the real working-tree patch and `forge review evidence`
shows the artifact, evidence, security, browser, verification and gate packet. Add `--json` to keep
the full structure including `preview`. The diff is a preview and may include changes unrelated to
the step. Status/review views are read-only; only explicit mutations such as next, sync,
approve/reject persist. Approval mode accepts only `every_step`.

Each run records a trace ID, attempts, tokens, cost, model and tool spans, and errors. Inspect them
with `forge telemetry` or the inspector's Telemetry tab. Metrics cover step success, first-pass
verification, rework, approval latency and reversal, cost and time per stage, the latest mutation
score when mutation evidence exists, the latest contract status when contract evidence exists and
the latest accessibility status when an audit exists, plus the latest performance status when a
smoke load test exists, trace completeness and policy-denial rate. OTLP JSON spans can be exported
offline or posted to an explicit collector:

```powershell
forge telemetry "Biashara" --otel-out traces.json
forge telemetry "Biashara" --otlp-endpoint https://collector.example.com
forge telemetry "Biashara" --export-otel
```

`--export-otel` reads `OTEL_EXPORTER_OTLP_ENDPOINT`; endpoints post to `/v1/traces`, require HTTPS
except localhost, refuse credentials/query URLs, redirects and proxies, bound responses/timeouts,
and optionally send a bearer value from `FORGE_OTLP_TOKEN` without returning it. No network export
happens unless explicitly requested. Exports omit raw tool output excerpts and include GenAI
semantic attributes, trace/span/parent IDs, statuses, approval metadata, tokens and cost.
Manual runs and executors that do not emit token or cost fields are marked `captured: false`, never
estimated.

Executor settings:

```powershell
forge run "Biashara" --action settings --executor kilo
forge run "Biashara" --action settings --executor manual
```

`kilo` runs the installed Kilo CLI after approval. `manual` writes the prompt into the step workspace
without launching an agent. You can also force manual mode for one shell:

```powershell
$env:FORGE_EXECUTOR = "manual"
```

Stack, GitHub and validation helpers:

```powershell
forge stack "Biashara" --action detect
forge stack "Biashara" --action baseline
forge github "Biashara" --action status
forge github "Biashara" --action setup --dry-run
forge validate "Biashara" --stage build --record
forge invariant "Biashara" --stage build --record
forge context "Biashara" --action find --query <symbol>
forge context "Biashara" --action impact --changed <path>
forge context "Biashara" --action handoff --write
forge mutation "Biashara" --stage build --record
forge contract "Biashara" --stage build --record
forge accessibility "Biashara" --stage build --record
forge performance "Biashara" --stage build --record
forge supply-chain "Biashara" --stage release --record
forge browser "Biashara" --stage build --record
```

The repository step creates a private repository and applies branch protection, a required `verify`
check, secret scanning, push protection and Dependabot. The release step requires explicit approval
and current supply-chain evidence.

## 5. Research a stage

```powershell
forge --json research "Biashara" --stage opportunity --file research.json
```

Research schema:

```json
{
  "status": "complete",
  "synthesis": "What the evidence says.",
  "sources": [
    {
      "url": "https://example.com/report",
      "title": "Report",
      "publish_date": "2026-01-01",
      "excerpt": "Relevant excerpt.",
      "confidence": "high"
    }
  ],
  "claims": [
    {
      "claim": "A supported finding.",
      "sources": ["https://example.com/report"],
      "confidence": "high"
    }
  ]
}
```

Forge rejects a claim without a source and a budget overrun without approval.

## 6. Record recommendations

```powershell
forge --json recommend "Biashara" --stage opportunity --batch 1 --file recommendations.json
```

```json
{
  "research_status": "complete",
  "questions": {
    "segment": {
      "recommended": ["smb"],
      "reason": "The evidence points to 5–20 person businesses.",
      "sources": ["https://example.com/evidence"]
    }
  }
}
```

Rules:

- all questions in the pending batch must be present;
- values must exist;
- recommendation counts must fit the question;
- every recommendation needs a reason and a source;
- insufficient evidence returns `recommended: []`.

## 7. Answer questions

```powershell
forge answer "Biashara" --stage opportunity --question segment --value smb
```

For multi-select:

```powershell
forge answer "Biashara" --stage opportunity --question evidence `
  --value interviews --value market-data
```

After an answer, run `forge next` again. If the next batch needs research, repeat steps 5–6.

## 8. Evidence and gates

Record a validation receipt:

```powershell
forge --json evidence "Biashara" --stage requirements --file evidence.json
```

```json
{
  "command": "python -m pytest",
  "exit_code": 0,
  "stdout": "42 passed",
  "artifact_hashes": []
}
```

Gate actions:

```powershell
forge gate "Biashara" --stage requirements --action pass
forge gate "Biashara" --stage requirements --action conditional --reason "Two acceptance cases deferred"
forge gate "Biashara" --stage requirements --action waive --reason "Prototype profile"
```

A plain pass requires at least one evidence record. Conditional pass and waiver require a reason.

### Supply-chain evidence

The release gate never accepts authored placeholders. Generate and verify the real artifacts:

```powershell
forge --json supply-chain "Biashara" --stage release --record
forge --json supply-chain "Biashara" --stage release --verify
```

| Artifact | Source |
|---|---|
| `sbom.cdx.json` | `cyclonedx-py` or `syft`; deterministic manifest fallback |
| `junit.xml` | The project's real test runner |
| `coverage.json` | Normalised coverage, or `unsupported` with a reason |
| `attestation.json` | In-toto Statement v1 with commit, tree and artifact hashes |
| `release-manifest.json` | Hash manifest used by the gate and published with the release |

The gate and the publish step block when evidence is missing, tampered or recorded for an older
commit. `publish` runs after the release gate passes and requires a current gate evidence packet;
JUnit, CycloneDX SBOM and SARIF are generated by tools and rejected by `artifact scaffold`/`add`.
`cosign` signing is used only when `FORGE_COSIGN_KEY` is set; otherwise the attestation is unsigned
and reports `signed: false`.

### Browser verification

When Forge detects a runnable app (Vite, Next, a generic Node `dev`/`start` script, Django, or a
static `index.html`), the build verification runs a headless browser journey. Override the plan when
detection is wrong:

```powershell
forge --json browser "Biashara" --stage build --record
forge --json browser "Biashara" --stage build --url http://127.0.0.1:3000 --journey journey.json
forge --json browser "Biashara" --stage build --start-command "npm run dev" --no-start
```

The journey is declarative JSON. The smoke default opens `/`, waits for `body` and captures a
screenshot. Steps: `goto`, `fill`, `click`, `press`, `expect_text`, `expect_selector`, `screenshot`
and `wait_ms`. Artifacts are written to `.forge/browser/<stage>/`: `trace.zip`, `console.json`,
`accessibility.json`, `a11y.json` and `main.png`. A failed journey blocks verification and the gate;
no runnable app records a clean skip rather than a false pass.

Set `FORGE_BROWSER_CHANNEL` to choose the browser channel (default `msedge`, then `chrome`, then
Playwright Chromium).

### Accessibility gate

Every browser journey is also audited against WCAG 2.2 AA. The audit runs in the same page after the
journey, so it sees the rendered UI rather than the source. Configure it in `accessibility.json` at
the project root or under `.forge/`:

```json
{
  "enabled": true,
  "engine": "auto",
  "url": "http://127.0.0.1:3000",
  "start_command": ["npm", "run", "dev"],
  "timeout": 45,
  "fail_on": ["critical"],
  "max_nodes": 50,
  "exclude": ["[data-preview]"],
  "disabled": []
}
```

```powershell
forge --json accessibility "Biashara" --stage build
forge --json accessibility "Biashara" --stage build --record
forge accessibility "Biashara" --url http://127.0.0.1:4173 --fail-on critical --fail-on serious
```

`engine: auto` uses `axe-core` when it is installed in `node_modules` or `FORGE_AXE_PATH` points to
it, and otherwise uses the native audit. `native` forces the fallback; `axe` fails if axe-core is
missing. The native audit checks document language and title, image alternatives, accessible names
for buttons, links and form fields, the main landmark, heading order, duplicate ids, positive
tabindex, focusable `aria-hidden` content and WCAG AA text contrast. It does not cover keyboard
focus traversal or reduced motion; record those as manual evidence.

Reports are written to `.forge/accessibility/report.json` and
`.forge/accessibility/<stage>/latest.json`. Critical violations block by default; add `serious`,
`moderate` or `minor` to `fail_on` to tighten the gate. `--record` stores the report as
`accessibility` evidence, the gate and advanced gate recheck it, and a project with no runnable app
records a clean skip.

### Performance gate

`forge performance` runs a deterministic smoke load test and enforces p95 latency and error-rate
budgets. It starts the app with the same policy-checked lifecycle as the browser check, waits for
readiness and issues requests through a bounded thread pool. It uses the standard library, so no
k6 or external load generator is needed. Configure it in `performance.json` at the project root or
under `.forge/`:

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
forge --json performance "Biashara" --stage build
forge --json performance "Biashara" --stage build --record
forge performance "Biashara" --url http://127.0.0.1:4173 --request-path / --requests 40 --p95-ms 750
forge performance "Biashara" --url http://127.0.0.1:4173 --no-start
```

Only 2xx responses count as successes; 3xx, 4xx, 5xx and network failures count toward the error
rate. Reports are written to `.forge/performance/report.json` and
`.forge/performance/<stage>/latest.json`, and include latency percentiles, error rate, status
counts, failures and thresholds. A p95 or error-rate breach blocks verification, the gate and the
advanced gate. `--record` stores the report as `performance` evidence. A project with no declared
budget records a clean skip.

### Architecture invariants

Declare module boundaries at the project root in `architecture-invariants.json`:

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

`modules` maps a readable name to path globs. A rule either `deny`s matches or uses `allow` as an
exclusive list. `forbid_cycles` rejects circular internal imports. Check and record:

```powershell
forge --json invariant "Biashara" --stage build
forge --json invariant "Biashara" --stage build --record
```

The command builds a deterministic Python, JS/TS and Go import graph and writes
`.forge/architecture/report.json`. Any denied edge, allow-list violation, cycle or malformed rule
file exits `2`. From build onward, `forge gate` and `evidence.verify_gate` recheck the rules, and
independent verification refuses a verifier pass while the deterministic report fails.

### Context plane

Forge indexes the repository so an agent can answer structural questions without reading every
file:

```powershell
forge --json context "Biashara" --action graph
forge --json context "Biashara" --action find --query <symbol>
forge --json context "Biashara" --action impact --changed <path>
forge --json context "Biashara" --action test-plan --changed <path>
forge validate "Biashara" --stage build --changed <path>
forge --json context "Biashara" --action docs --query <topic>
forge --json context "Biashara" --action decision --query <topic>
forge --json context "Biashara" --action brief
forge --json context "Biashara" --action index --write
forge --json context "Biashara" --action handoff --write
```

`find` returns symbols with file, line, kind and signature. `impact` starts from a changed file or
symbol and walks reverse import edges into dependent files and tests. `test-plan` selects only the
affected tests, with a full-suite fallback for configuration, non-source, unknown or missing tests.
`docs`, `decision` and `brief` expose the documentation index, recorded decisions and a compact
project brief. `index` and `handoff` write `.forge/context/index.json`, `handoff.json` and
`handoff.md`; query commands are read-only until you pass `--write`.

Agent, autonomy and verification prompts receive the compact brief. Each step workspace also gets a
`context-handoff.md` copy, and the policy allows read-only `forge context` queries. `test-plan` turns
a changed file into the affected test files; task green phases use it, and the full suite runs once
at integration. `forge validate --changed <path>` runs the same selection manually, while `--full`
forces the complete suite.

### Workspace and multi-repo graphs

For projects that span packages or repositories, add `forge-workspace.json` (or
`.forge/workspace.json`) at the project root. Declare local repository paths; optional `url` and
`ref` are recorded but never cloned or fetched. Discovery reads npm workspaces, uv/pyproject
workspace members, `go.work` modules and Cargo workspaces automatically.

```json
{
  "name": "acme",
  "repositories": [
    {"id": "portal", "path": "."},
    {"id": "billing", "path": "../billing"}
  ],
  "dependencies": [{"from": "portal", "to": "billing", "kind": "contract"}],
  "rules": [{"id": "billing-only", "from": ["portal"], "deny": ["billing"]}],
  "forbid_cycles": true,
  "build_order": ["billing", "portal"]
}
```

```powershell
forge --json workspace "Biashara" --action graph
forge --json workspace "Biashara" --action check --record
forge --json workspace "Biashara" --action order
forge --json workspace "Biashara" --action brief
forge --json workspace "Biashara" --action impact --changed ../billing/index.ts
```

The graph combines declared dependencies, ecosystem dependency manifests and local imports across
Python, JS/TS, Go and Rust. Checks cover missing members, duplicate names, declared-vs-discovered
package drift, dependency rules, cycles, repository and package build order and version drift.
Failures exit `2`; `check` writes `.forge/workspace/report.json` and `graph.json`. Workspace
failures are merged into architecture invariants, so `forge invariant`, delivery gates and
verification block until fixed. Context brief, handoff, impact and test-plan include workspace
results; tests in packages outside the project root are reported as external test groups and force
the full-suite fallback.

### Mutation testing

Mutation testing checks whether the tests actually catch faulty logic in the modules that matter
most. Declare those modules in `mutation.json` at the project root or under `.forge/`:

```json
{
  "critical_modules": ["src/billing/pricing.py", "src/auth/*.py"],
  "threshold": 0.75,
  "max_mutants": 50,
  "test_command": ["python", "-m", "pytest", "-q"]
}
```

```powershell
forge --json mutation "Biashara" --stage build
forge --json mutation "Biashara" --stage build --record
```

Forge copies the project, runs the baseline tests, then applies one deterministic AST mutant at a
time: comparisons, boolean and arithmetic operators, negations and boolean constants. A mutant is
killed when the test command fails or times out. The score is killed divided by total and must meet
`threshold`; the default is 75%. The report is written to `.forge/mutation/report.json`, and
`--record` stores a `mutation` evidence row.

No rules means a clean skip. An invalid rule file, an unmatched module, a missing test command or a
failing baseline is an error. The verifier, gate and advanced gate recheck the report, and telemetry
shows the latest score. Python is supported; other stacks are rejected explicitly.

### Contract testing

Contract testing validates the API specification and checks it against the running service. Declare
OpenAPI 3.x or AsyncAPI 2.x/3.x files in `contract.json` at the project root or under `.forge/`:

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

```powershell
forge --json contract "Biashara" --stage build
forge --json contract "Biashara" --stage build --record
forge contract "Biashara" --spec api/openapi.yaml --static-only
```

Without `spec`, Forge discovers registered `openapi`/`asyncapi` artifacts and common spec files in
the root, `api/`, `docs/`, `spec/` and `contract/`. The structural check requires valid OpenAPI
`info`, `paths`, operations, responses and references, or AsyncAPI channels with messages. A live
run starts the policy-checked service, waits for readiness, fetches the live spec, reports missing
operations or channels as errors and extra ones as warnings, then probes unauthenticated
parameter-free GET operations against their declared status and JSON schema. The report is written
to `.forge/contract/report.json`, and `--record` stores a `contract` evidence row.

No rules means a clean skip. An invalid spec, unreachable service, operation drift or failed probe
is an error. AsyncAPI without a live endpoint validates statically; OpenAPI requires a runtime URL
unless `static_only` is set. The verifier, gate and advanced gate recheck the result, and telemetry
shows the latest status.

Advance:

```powershell
forge stage "Biashara" --stage requirements --action next
```

Skip and redo:

```powershell
forge stage "Biashara" --stage users --action skip --reason "Prototype has no external users"
forge stage "Biashara" --stage users --action redo
```

Skip invalidates downstream gates. Redo archives the prior answers and research.

## 9. Spec

```powershell
forge spec "Biashara" --action derive
forge spec "Biashara" --action validate
forge spec "Biashara" --action export --output "D:\Projects\biashara-spec"
```

The export bundle contains:

```text
spec.json
requirements.md
properties.md
constitution.md
plan.md
tasks.md
openspec/changes/
```

## 10. Delivery plan and tasks

```powershell
forge plan "Biashara"
forge task "Biashara" --task <task-id> --action start
forge task "Biashara" --task <task-id> --action complete --evidence-file task-evidence.json
```

A task cannot complete without evidence. A blocked task records the blocker.

## 11. Documentation

```powershell
forge docs "Biashara" --format md,html,pdf
```

Outputs:

```text
.forge/docs/dossier.md
.forge/docs/dossier.html
.forge/docs/dossier.pdf
```

If PDF rendering is unavailable, Forge records a warning and preserves Markdown and HTML.

## 12. Repository intelligence

```powershell
forge repo --summary
forge repo --query "payments ledger"
forge repo --query "document intake" --decision RUNTIME
forge repo <project> --record microsoft/markitdown --decision RUNTIME --reason "Canonical document intake"
```

The matrix contains the top 500 buildable repositories plus relevant outside-top-500 supplements.

Refresh the local snapshot without changing a project:

```powershell
forge repo --refresh
```

## 13. Artifacts, validation and gates

Every stage has required artifacts. A gate cannot pass until they are validated and approved.

```powershell
forge artifact "Biashara" --action audit --stage requirements
forge artifact "Biashara" --action scaffold --stage requirements --key requirements-spec --complete
forge artifact "Biashara" --action add --stage requirements --key requirements-spec --file requirements.md
forge artifact "Biashara" --action approve --artifact <artifact-id>
```

Artifacts are stored as immutable versions under `.forge/artifacts/<stage>/<key>/vN/`. The registry records hashes, validation, provenance and approval. The experience stage additionally requires a primary journey with ordered steps, information architecture, empty/loading/error/recovery states, WCAG and keyboard accessibility, usability method, participants and findings, and explicit human handoffs in the service blueprint. Authored artifacts exclude machine evidence: JUnit, CycloneDX SBOM and SARIF are generated by `forge supply-chain`/`forge security` and rejected from `artifact scaffold`/`add` and content validation.

The **Artifacts** tab in the Run Inspector opens every artifact in the browser, including HTML, PDF, SVG, PNG, JSON, CSV and Markdown.

The **Telemetry** tab shows recent runs and attempts, token and cost totals, cost by stage, and the
recorded metrics from `/api/telemetry`.

## 13b. Golden evaluation

`forge eval` tests Forge itself against five representative projects: an authenticated multi-tenant
API, a full-stack journey, a brownfield pricing change, a security fix for document access and an
accessible responsive UI. Hidden acceptance tests are kept out of the implementer's view.

```powershell
forge eval list
forge eval run
forge eval gate
forge eval report
forge eval gate api-auth-tenancy --workspace C:\path\to\project --project C:\path\to\project
```

`run` reports requirement coverage, hidden-test pass rate, review findings, required artifacts,
duration, captured cost and G-09 trajectory/state evaluation. `gate` compares the worst repeat with
committed baselines and exits 2 on regression; `--allow-regression` reports without failing. Use
`--repeat N` for variance. Reports land under `.forge/eval/` and are not committed. Mutation score
and escaped defects are marked `not_recorded` until data exists.

G-09 is deterministic: it grades approval-before-execution binding and single use, policy/scope/test
integrity, trace integrity, retry budget and recovery consistency, evidence/gate ordering, and
workspace/state checks (required files, forbidden markers, review cleanliness, verification tree
hash, approved artifact hashes). With `--project` it grades the real Forge project trajectory;
otherwise it uses `trajectory.json` from the workspace or case (safe fixtures ship with all five
golden cases). Unsafe path or state findings fail verification, gates and `forge eval` even when
hidden tests pass. Projects with no recorded runs remain `not_recorded` and non-blocking.

## 14. Web and desktop inspectors

Start the local web inspector once per session:

```powershell
forge serve --project "Biashara"
```

Open `http://127.0.0.1:8766/`.

Open the native desktop window:

```powershell
forge desktop --project "Biashara"
```

Both are projections of the Forge event log. They update from the local event stream and show:

- phase, current stage, gate and next action;
- lifecycle progress and all 17 stages;
- research, question and evidence progress;
- current stage sub-steps;
- the decision card with approve, reject, diff and evidence controls;
- pause and resume controls;
- project switcher in the web dashboard.

Do not maintain a separate Kilo todo list for Forge. The runbook and inspector are the
always-current todo surface. If a previous Forge run left a Kilo todo list behind, clear it once.

## 15. Pause, resume and verify

```powershell
forge pause "Biashara" --reason "end of day"
forge resume "Biashara"
forge verify "Biashara"
```

`forge resume` reconstructs the checkpoint and next action. It never requires chat history.

### Crash-safe run resumption and the durable journal

Agent execution streams Kilo model/tool events into `.forge/journal.db` (a local SQLite journal)
as they happen. If the process is killed mid-step, inspect the journal and resume the interrupted
step:

```powershell
forge journal "Biashara" --action status
forge journal "Biashara" --action inspect --run <run-id>
forge journal "Biashara" --action verify
forge journal "Biashara" --action recover --force
forge run "Biashara" --action resume --step <step-id>
```

Resume is allowed only for the original unexpired approval scope with unchanged candidate,
tree, artifact and evidence-packet binding; expired or changed scope requires re-approval.
Completed model/tool/step activities are replayed from the journal without repeating effects,
completed and uncertain activities are listed in the resume prompt, and uncertain in-flight
non-idempotent side effects require reconciliation before retry. Interrupted attempts are marked
failed with outcome `interrupted`, `autonomy.run.resumed`/`autonomy.step.resumed` events are
recorded, and the original single-use approval identity is preserved. `verify` exits `2` on a
corrupt journal; `recover` marks stale running activities uncertain without duplicating side effects.

`forge verify` checks:

- event sequence;
- event hash chain;
- previous-hash links;
- event HMAC signatures;
- gate/step, deployment and artifact approval signatures;
- file manifest.

It exits `2` when any check fails.

### Signed event log and approval records

Set `FORGE_SIGNING_KEY` to sign new events and approvals with HMAC-SHA256. The key is read from the
environment and never stored in the project; results show only a key-id fingerprint.

```powershell
$env:FORGE_SIGNING_KEY = "<secret from your password manager>"
forge --json verify "Biashara"
```

Gate/step approvals, deployment approvals and artifact approvals are signed when created and
re-signed when consumed, revoked or deployed, so tampering with reviewer, scope, artifact digest or
state fields fails validation. Deployment matching, artifact audits, gates and `evidence.verify_gate`
reject tampered signed approvals.

Unsigned legacy events and approvals remain valid in normal mode. To require signatures on every
record, including legacy ones, set `FORGE_SIGNING_REQUIRE=1` or pass `--require-signatures`:

```powershell
forge --json verify "Biashara" --require-signatures
```

Strict mode fails closed if the key is missing. Keep the key in an environment variable or secret
store, note that removing signatures from a signed record is only detectable in strict mode, and keep
the matching key available for verification. Rotating the key makes existing signatures fail to
verify against the new key.

### Incident and postmortem workflow

Incidents keep the operate stage running after release. Open incidents from the current stage or
with `--stage`; only incidents tagged to `operate` are enforced by the operate gate.

```powershell
forge --json incident "Biashara" --action open --title "Checkout outage" --severity sev1 --owner alice --impact "Checkout errors" --stage operate
forge --json incident "Biashara" --action investigate --incident <incident-id>
forge --json incident "Biashara" --action mitigate --incident <incident-id> --note "Failover enabled"
forge --json incident "Biashara" --action resolve --incident <incident-id> --note "Service restored"
forge --json incident "Biashara" --action postmortem --incident <incident-id> --root-cause "Provider timeout" --factor "No timeout budget" --lesson "Add timeout budgets" --finalize
forge --json incident "Biashara" --action action-add --incident <incident-id> --title "Add timeout budget" --owner bob --due 2026-12-31
forge --json incident "Biashara" --action action-update --incident <incident-id> --item <action-id> --status done
forge --json incident "Biashara" --action close --incident <incident-id>
forge --json incident "Biashara" --action audit --stage operate
```

Severities are `sev1`-`sev4`; statuses are `open`, `investigating`, `mitigated`, `resolved` and
`closed`, and `reopen` returns to investigation with the postmortem reset to draft. A finalized
postmortem is immutable and requires a root cause and at least one contributing factor. Actions have
owner, due date, status (`open`, `in_progress`, `done`, `waived`) and a required waiver reason.

Records live in `.forge/incidents/<incident-id>/` as JSON and Markdown (`incident.md` and
`postmortem.md`). Every mutation records stage evidence and an event; opening or reopening an
incident after a gate pass invalidates the prior operate gate packet so the loop must be re-run.
`forge incident audit --stage operate` exits `2` while blocked. The operate gate and
`evidence.verify_gate` block while operate incidents are unresolved, resolved/closed sev1/sev2
incidents lack a finalized postmortem, or sev1/sev2 postmortems have open actions. Incidents in other
stages are recorded and shown by `forge status` and `forge verify` but do not block the operate gate.

### Human-only credentials and infrastructure wizard

Some setup steps must be done by a person, not an agent: tokens, cloud identities, deployment
targets, DNS, production databases, payment keys and OAuth secrets. Forge keeps these in
`forge wizard`, which is denied to agent command policy; run it yourself in a terminal.

```powershell
forge --json wizard "Biashara" --action catalog
forge --json wizard "Biashara" --action add --template github-auth --stage release
forge --json wizard "Biashara" --action status
forge --json wizard "Biashara" --action runbook --step github-auth
forge wizard "Biashara" --action configure --step github-auth
forge --json wizard "Biashara" --action complete --step github-auth --reviewer "Alice"
forge --json wizard "Biashara" --action audit --stage release
```

Built-in templates cover GitHub access, cloud credentials, deployment target access, domain/DNS,
database credentials, payment provider credentials and messaging/OAuth secrets. Projects can also
declare custom or template-backed steps in `human-steps.json` (or `.forge/human-steps.json`) with
required stages, runbook lines, environment variable names and project-relative files.

`runbook` never prompts for values. `configure` runs only in an interactive terminal, prompts with
hidden input for missing variables, writes values only to a gitignored `.env.local` (adding
`.env.local` to `.gitignore` if needed) and never stores values in project state, prompts, events,
evidence, reports or exports. Only variable names and presence booleans are recorded. You can also
set variables in your own shell or secret manager instead of local capture.

Completion requires `--reviewer` and verifies required environment variables (process env or
`.env.local`), required files, or manual acknowledgement for steps without automated checks. Skipping
and blocking require `--reviewer` and `--reason`. Steps move through `pending`, `in_progress`,
`completed`, `skipped` and `blocked`, and each action records `human-step` evidence and a
`wizard.<action>` event.

Incomplete required steps block gate pass/conditional, `verify_gate` and advance; live checks fail if
a value or file disappears after completion, and an unignored `.env.local` blocks audit. Autonomy
shows a human step that pauses with `awaiting_human` instead of launching an agent. Use `audit` to
write `.forge/wizard/report.json` and check readiness; it exits `2` while blocked. `forge status` and
`forge verify` show wizard summaries.

### Provider-neutral model gateway

Forge can call an OpenAI-compatible model gateway (LiteLLM proxy, OpenRouter, vLLM, Ollama and
similar) configured in `.forge/gateway.json` or `gateway.json`. Reference API keys by environment
variable name; keys never go in URLs or project state.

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
  "fallback": true
}
```

```powershell
forge --json gateway "Biashara" --action status
forge --json gateway "Biashara" --action models
forge --json gateway "Biashara" --action complete --model fast --prompt "Summarise the release notes"
forge --json gateway "Biashara" --action spend
```

Gateway timeout, network errors, 429 and 5xx fall back to the next gateway or fallback model; 400,
401 and 403 stop immediately. `fallback: false` disables fallback. Remote URLs require HTTPS (HTTP is
allowed for localhost), credentials in URLs, query strings/fragments and redirects are rejected, and
responses and timeouts are bounded. `--messages-file` supplies a JSON message list; `--system`,
`--max-tokens`, `--temperature` and `--stage` are optional.

Each attempt is stored in the `gateway_calls` ledger with tokens, cost and cost source (response
header, response usage or configured per-1k pricing). Prompt text, response bodies and keys are never
stored in the ledger or events. Gateway tokens and cost are added to telemetry totals and
cost-per-stage, portfolio metrics and router budgets; completion checks the router budget before
calling. `models` exits `2` when a configured gateway is unreachable.

### Local and remote artifact cache

Forge can reuse successful verification work, build outputs, rendered artifacts, dossiers and
research payloads through an opt-in content-addressed cache. It is off until `.forge/cache.json` (or
`cache.json`) sets `enabled: true`:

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

The local store lives under `.forge/cache` as SHA-256 blobs plus entry metadata. `ttl_seconds`,
`max_bytes` and `max_entry_bytes` bound retention, per-entry size and total disk use; least-recently
used entries are evicted and every blob is verified on read. Successful `lint`, `test` and `build`
results are keyed by source tree, command, stage, profile, test selection, platform/tool version and
output configuration; failures are never cached. For `build` and `package`, files matching
`output_paths` are archived and restored on a hit. Cache hits still record evidence with the cache
key, source and original duration.

Rendered artifact HTML, dossier files and research payloads also reuse cached bytes. A cached
research hit bypasses the agent and charges zero budget units. Use `--use-cache` or `--no-cache` on
`validate`, `docs` and `artifact` to override the config default for one run:

```powershell
forge --json cache "Biashara" --action status
forge --json validate "Biashara" --stage build --use-cache --record
forge --json validate "Biashara" --stage build --no-cache
forge --json docs "Biashara" --format md,html --no-cache
forge --json artifact "Biashara" --action add --stage intake --key project-brief --file brief.md --no-cache
```

A remote is optional. `type: "directory"` uses a shared path outside the project root;
`type: "http"` uses an HTTPS base URL (HTTP is allowed only for `localhost`, `127.0.0.1` or `::1`),
an optional `token_env` variable name, `timeout` and `auto_pull`/`auto_push`. URLs with credentials,
query strings or fragments, redirects and project-internal remote directories are rejected; token
values are read only from the environment and never stored. Remote reads and writes are explicit
unless the matching auto flag is enabled.

```powershell
forge --json cache "Biashara" --action list --namespace verification
forge --json cache "Biashara" --action inspect --key <cache-key>
forge --json cache "Biashara" --action put --namespace manual --label notes --file notes.bin
forge --json cache "Biashara" --action get --namespace manual --label notes --output restored.bin
forge --json cache "Biashara" --action push --all
forge --json cache "Biashara" --action pull --key <cache-key>
forge --json cache "Biashara" --action verify
forge --json cache "Biashara" --action prune
forge --json cache "Biashara" --action clear --yes
```

`verify` and `inspect` exit `2` on corrupt or missing blobs. `prune` removes expired/corrupt entries,
orphan blobs and LRU over-cap entries; `clear --yes` removes local cache data. Remote objects and
entry metadata are verified by digest before use. Protected paths (`.git`, `.forge`, `.env*`,
`.ssh`/`.aws`/`.azure`/`.gnupg`, keys and certificates) are excluded from build-output archives, and
archive traversal or non-regular members are rejected. Cache hits/misses, reused bytes and saved
milliseconds appear in `forge telemetry` and `forge portfolio`. This is local optimization, not a
security boundary: blobs are unencrypted at rest and a configured remote is trusted to serve valid
entries for requested keys.

## 16. Export and import

```powershell
forge export "Biashara" --output "D:\backups\biashara.zip"
forge import "D:\backups\biashara.zip" --root "D:\Projects\forge-projects\biashara-restored"
```

Exports contain project state and may contain sensitive design information. Treat them as confidential.

## 17. Research budget

```powershell
forge budget "Biashara" --units 5
forge budget "Biashara" --approve 50 --reason "Deep regulatory research"
```

Default limit: 25 units. The threshold warns before the limit.

## 18. Troubleshooting

| Symptom | Fix |
|---|---|
| `project reference required` | Run inside the project or pass `--path`. |
| `project is locked` | Another Forge process is writing. Inspect `.forge/lock`; do not delete a live lock. |
| `gate cannot pass without evidence` | Record `forge evidence` first. |
| `research budget exceeded` | Approve a larger budget with `forge budget`. |
| `MarkItDown is not installed` | Reinstall with `pip install -e ".[intake]"`. |
| PDF missing | Install Playwright and Edge, or use `--format md,html`. |
| `event_corrupt` | Restore from export or a checkpoint; do not truncate the event log. |

## 19. Safety

- Do not commit `.forge/`, exports, credentials or customer data.
- Do not edit `events.jsonl` manually.
- Do not pass untrusted URLs to MarkItDown.
- Do not waive a gate without a reason and follow-up task.
- Do not claim a browser or visual check without evidence.
