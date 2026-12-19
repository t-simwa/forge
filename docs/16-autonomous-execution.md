# Autonomous execution

Forge 0.3.1 adds a step-approved autonomous runbook. The engine decides the next real engineering
step, presents it, executes only after approval, records evidence and resumes from the exact
checkpoint.

## Operating mode

| Decision | Default |
|---|---|
| Approval | Every step |
| Executor | Installed Kilo CLI (`FORGE_EXECUTOR=kilo`) |
| Repair | Up to three attempts |
| Workers | Three-worker cap; approval steps run in order |
| Stack | Auto-detect with Python/Node defaults |
| GitHub | Private repository, protections enabled |
| Spend | Free and local first; pause before paid spend |
| Deployment | Local Docker rehearsal in the runbook; approved remote `forge deploy` environments |
| Artifacts | Auto-author, validate and approve through the approved step |
| Interface | Web inspector and pywebview desktop window |

## Runbook

Forge computes the next step for the current stage:

| Step | What happens |
|---|---|
| `research` | Agent writes `research.json` from cited Parallel evidence. |
| `questions` | Agent/user researches recommendations; the user answers. |
| `implementation` | Task graph executes each task in an isolated worktree through red, green, review, commit and merge. |
| `artifacts` | Agent writes every required artifact; Forge validates, versions and approves. |
| `verification` | A separate verifier reviews the spec, code, tests and evidence in a read-only copy; a real browser journey runs when an app is detected, WCAG 2.2 AA accessibility is audited on that journey, a smoke load test enforces p95 and error-rate budgets, declared architecture invariants are checked against the code graph, contract specifications are validated against the running service, and mutation testing runs for declared critical modules. Critical findings, a failed journey, blocking accessibility violations, a performance budget breach, an invariant violation, contract drift, a mutation score below threshold or missing/failed brownfield compatibility evidence block. |
| `repository` | Git init, private GitHub repo bootstrap, PR-only ruleset, secret scanning and Dependabot. |
| `ci` | Stack-aware workflow, Dockerfile and ignore files; commit on a review branch, open a pull request and wait for approval plus green `verify`. |
| `supply-chain` | Generate and record the CycloneDX SBOM, JUnit report, coverage and in-toto provenance for the current commit; verify artifact hashes. |
| `publish` | Require current supply-chain evidence, open and merge a reviewed release pull request, fast-forward `main`, tag the merged commit, push the tag and create the GitHub release with the evidence assets attached. |
| `deploy` | Local Docker build, optional migration command, candidate health and smoke checks, then the previous release image is started and checked again to prove rollback; deployment id, image digest and results are recorded. Docker absence is an explicit skip. |
| `evidence` | Stack validation, deterministic security gates, contract validation against the running service, mutation testing for declared critical modules, the accessibility audit and the performance smoke test, or an artifact audit for documentation stages. |
| `gate` | Gate passes only with approved artifacts and evidence. |
| `advance` | Stage complete; checkpoint and move to the next stage. |

A step is never approved implicitly. Rejection pauses the project with a reason.

At the experience stage, the `questions` step asks for the critical journey, required interface
states, accessibility bar, usability evidence and human handoffs. The `artifacts` step then requires
`experience-design.md` to contain a numbered journey, information architecture, empty/loading/error/
recovery states, WCAG and keyboard accessibility, usability method/participants/findings, a service
blueprint with human handoffs and cited sources.

## Approval card

`forge run next <project>` renders the decision card for the current step and keeps the full
structure under `--json`. The card contains:

| Section | Content |
|---|---|
| Risk | Derived tier: publish and deploy are critical; implementation, verification, repository, CI and gate are high. |
| Acts on | Project root, branch, commit, workspace and working-tree state. |
| Changes | Planned tasks or artifacts, target files and the working-tree diff headline. |
| Runs | Commands the step will execute. |
| Evidence | Required artifacts and their status, validation evidence, security controls, browser journey and release supply-chain verification. |
| Policy | Profile, write scope, network, secrets and violation count. |
| Budget | Executor, repair attempts, workers and spend policy; token, cost and elapsed time are captured by run telemetry when the executor reports them. |
| Approval | Single use, 30-minute expiry, and the card hash, commit, tree and artifact hashes bound into the approval scope. |
| Recovery | What rejection preserves and what happens after a failed attempt. |

`forge review diff <project> --step <step-id>` prints the real working-tree patch, stat and
untracked files, explicitly labelled as a preview that may include unrelated changes.
`forge review evidence <project> --step <step-id>` prints the artifact/evidence/gate packet. The
web inspector renders the same card in the Run tab with Approve, Reject, Diff and Evidence controls
over `/api/run`.

## Run telemetry

Every approved run creates a run span, an attempt span per agent invocation, and model and tool spans
parsed from `kilo run --format json`. Spans share a trace ID and record duration, tokens, cost,
provider, model, prompt version, tool arguments hash, output hash, outcome and errors. They are
written to `.forge/telemetry.jsonl`; run and attempt lifecycle events are also mirrored into the
hash-chained `events.jsonl` and the project state (`runs`, `attempts`).

| Command | Purpose |
|---|---|
| `forge telemetry <project>` | Run, attempt and span totals with recorded metrics |
| `forge telemetry <project> --cost` | Tokens and cost by stage and by model |
| `forge telemetry <project> --traces` | Recent raw spans |
| `forge migrate <project> --dry-run` | Preview the schema 4 defaults, missing keys and backup path |

Metrics are computed from real telemetry: step success, first-pass verification, rework, approval
latency, approval reversal, cost per stage and time per stage. Mutation score is recorded from
`.forge/mutation/report.json` and contract status from `.forge/contract/report.json` when evidence
exists; accessibility status is read from `.forge/accessibility/report.json` and performance status
from `.forge/performance/report.json`. Escaped defects and
spec coverage remain `not_recorded` until their evidence exists. Manual runs and executors that do
not emit token or cost fields record `captured: false`; Forge never estimates
them.
The web inspector's Telemetry tab renders the same summary and calls `GET /api/telemetry`.

## Golden evaluation

`forge eval` keeps five representative projects under `tests/golden/`: an authenticated multi-tenant
API, a full-stack primary journey, a brownfield order-pricing change, a security fix for document
access and an accessible responsive UI. Each case separates the visible `candidate/` from the
`hidden/` acceptance tests, which are copied in only at evaluation time.

| Command | Purpose |
|---|---|
| `forge eval list` | Show the cases, kinds and baselines |
| `forge eval run` | Run candidates and write a report under `.forge/eval/` |
| `forge eval gate` | Run and compare worst-repeat metrics with committed baselines; exit 2 on regression |
| `forge eval report` | Read the latest report |
| `forge eval gate <case> --workspace <path> --project <path>` | Evaluate a real project and attach its telemetry cost and interventions |

The report records hidden-test pass rate, requirement coverage, review findings from secret/SAST
controls, required-artifact quality, duration, cost when captured, human interventions and
`not_recorded` mutation score and escaped defects. `--repeat N` adds mean, min, max and standard
deviation. The gate checks hidden-test count, pass rate, requirement coverage, artifact quality,
critical/high/medium/low review findings and duration; `--allow-regression` reports without a failing
exit. Repeated failures are emitted as regression candidates. Mutation score, escaped defects and
trajectory evaluation remain `not_recorded`; G-09 owns trajectory and state grading.

## Task graph and TDD

The build implementation is not one large prompt. Forge loads the approved delivery tasks and
executes them as a dependency graph:

1. Create a branch and worktree for the task.
2. The RED phase writes a failing test and proves it fails for the expected reason.
3. The GREEN phase implements the minimum behavior, proves the red test passes, then runs the
   affected tests selected from the changed-file import graph.
4. A separate reviewer checks the task against the specification and diff.
5. Forge commits the reviewed task and merges the worktree branch into the base.
6. The next task starts from the updated base.
7. After the last task merges, Forge runs the full suite once as integration evidence.

A failed test, a missing review or a merge conflict blocks the task. Worktrees are isolated, so a
failed task does not corrupt the base branch. The task's red, green, affected-test, review and merge
steps are recorded as evidence. Configuration, non-source, unknown or missing-test changes fall
back to the full suite so selection never hides a risk.

## Commands

```powershell
forge run next <project>
forge run <project> --action approve --step <step-id> --card-hash <card-hash>
forge run <project> --action reject --step <step-id> --reason "<reason>"
forge run <project> --action status
forge run <project> --action settings --executor manual --repair-attempts 3
forge review diff <project> --step <step-id>
forge review evidence <project> --step <step-id>
forge policy <project> --step <step-id>
forge telemetry <project> --cost --traces
forge eval gate
forge migrate <project> --dry-run
```

```powershell
forge stack <project> --action detect
forge stack <project> --action baseline
forge github <project> --action status
forge github <project> --action setup --dry-run
forge github <project> --action sync
forge validate <project> --stage build --record
forge invariant <project> --stage build --record
forge context <project> --action find --query <symbol>
forge context <project> --action impact --changed <path>
forge context <project> --action test-plan --changed <path>
forge validate <project> --stage build --changed <path>
forge context <project> --action docs --query <topic>
forge context <project> --action handoff --write
forge security <project> --stage build --record
forge mutation <project> --stage build --record
forge contract <project> --stage build --record
forge supply-chain <project> --stage release --record
forge supply-chain <project> --stage release --verify
forge browser <project> --stage build --record
forge desktop --project <project>
```

## Context plane

Every agent step gets a compact context brief instead of the whole repository. The brief is built
from the import graph, symbol index, docs index, recorded decisions, dependency manifests, artifacts,
changed files and evidence, and it ends with the exact queries the agent may run.

```powershell
forge context <project> --action graph
forge context <project> --action find --query <symbol>
forge context <project> --action impact --changed <path>
forge context <project> --action test-plan --changed <path>
forge validate <project> --stage build --changed <path>
forge context <project> --action docs --query <topic>
forge context <project> --action decision --query <topic>
forge context <project> --action brief
forge context <project> --action index --write
forge context <project> --action handoff --write
```

`find` returns symbols with file, line, qualified name, kind, signature and docstring. `impact`
resolves files or symbols and walks reverse import edges into dependent files and tests. `test-plan`
selects the affected test files from changed source plus an explicit task test, with a full-suite
fallback for configuration, unknown, non-source or missing-test inputs. `docs` and `decision` search
the documentation index and recorded decisions. `handoff` writes
`.forge/context/handoff.md` and `.json`; every step workspace also receives a `context-handoff.md`
copy. Query commands are read-only and are allowed by the agent command policy. Only `--write`
creates index or handoff files.

## Executor protocol

The default executor launches:

```text
kilo run --format json --title "Forge: <step>" "<step prompt path>"
```

`--auto` is not used. Forge injects a per-step `KILO_PERMISSION` manifest with exact read,
write, command and network tool rules. Kilo evaluates the tool call before execution; any call
outside the manifest remains unapproved and is rejected by the headless runner. The manifest hash
and full rules are written to `.forge/autonomy/<step-id>/approval.json` and the agent log.

The prompt is written to `.forge/autonomy/<step-id>/prompt.md`. The agent must write outputs into
the same workspace and must not mutate `.forge/project.json`, the event log or the artifact
registry. Forge validates the outputs and owns all state transitions.

Manual mode writes the prompt without launching an agent. Approving the step again consumes the
manual output.

## Policy and sandbox

Every agent step has a policy profile:

| Profile | Kinds | Effect |
|---|---|---|
| `read-only` | research, artifacts, verification, review | Read source and run read-only checks; no real project writes. |
| `implement` | implementation, task red/green, repair | Write only the task worktree or step sandbox. |

- Research and artifact prompts run in `.forge/sandbox/<step-id>`, a copy that excludes `.git`,
  `.env*`, caches and build output.
- Task red/green/repair phases run in their isolated git worktree.
- The agent environment is scrubbed of ambient credentials unless the project policy explicitly
  allows a variable pattern.
- Forge records a `policy_violations` entry when a path, command, host or GitHub action is denied.
- Forge commands are checked against a destructive-command denylist and an allowlist.
- Each agent step gets a `KILO_PERMISSION` manifest with exact write roots, command prefixes and
  tool permissions; `--auto` is not used.
- Network policy denies all hosts except loopback and the configured allowlist.
- GitHub writes are scoped to the repository and allowed action; read actions are always allowed.
- The agent prompt points at the sandbox root, and the real project hash is checked after every
  run. A change outside the sandbox fails the step with `sandbox_escape`.

Inspect the effective policy:

```powershell
forge policy <project> --step <step-id>
forge policy <project> --kind research
```

## Artifacts and evidence

- Artifacts are immutable versions with SHA-256 provenance.
- Required Markdown sections and typed formats are validated.
- Approval is recorded against the approved step and reviewer.
- Documentation stages record an artifact audit as evidence.
- Build, verification, production, release and operate run the stack commands and deterministic security gates.
- Secret, SAST, dependency, licence and IaC findings are written to `.forge/security` as JSON and SARIF; high or critical findings block the stage.
- Release evidence is generated, not authored: `.forge/release/evidence/` holds the CycloneDX SBOM, JUnit report, normalised coverage, in-toto Statement v1 attestation and hash manifest.
- The release gate requires current supply-chain evidence bound to `git rev-parse HEAD`; missing, tampered or stale artifacts block the gate and publish.
- A gate requires approved artifacts and evidence.
- Gates and step approvals are bound to an evidence packet containing the commit, tree hash, artifact
  hashes, environment, command checks, reviewer and expiry. A changed artifact, stale commit or
  expired/consumed approval is rejected.
- The build stage runs an independent verifier after artifacts. It receives a read-only copy of the
  project and the spec, tests and evidence, not the implementer's narrative. Critical findings block
  the gate. Any modification to the review copy invalidates the verification.
- Verification also runs a headless browser journey for runnable apps. Forge auto-detects Vite, Next,
  generic Node dev servers, Django and static sites, or accepts `--url`, `--start-command` and
  `--journey`. The journey is declarative JSON with a smoke default; trace, console log, accessibility
  snapshot and screenshots land in `.forge/browser/<stage>/`. A failed journey blocks the gate, and a
  project with no runnable app records a clean skip.
- Architecture invariants are checked against a deterministic import graph. Rules live in
  `architecture-invariants.json`; denied edges, allow-list violations, cycles or malformed rules fail
  `forge invariant` and the build-onward gate. The report is written to
  `.forge/architecture/report.json` and can be recorded as evidence with `--record`.
- Contract testing runs when `contract.json` declares OpenAPI/AsyncAPI specs or a generated artifact
  is discovered. Forge validates the document, starts the policy-checked service, compares declared
  operations or channels with the live spec and probes unauthenticated parameter-free GET
  operations. Reports are written to `.forge/contract/report.json`, can be recorded as `contract`
  evidence with `forge contract --record`, and are rechecked by the gate, advanced gate and
  verifier. No rules means a clean skip.
- Accessibility is audited on the same primary browser journey against WCAG 2.2 AA when `enabled`
  is not false. The audit uses axe-core when available and a native fallback otherwise. Critical
  impacts block by default and `fail_on` can promote serious, moderate or minor impacts. Reports are
  written to `.forge/accessibility/report.json`, can be recorded as `accessibility` evidence with
  `forge accessibility --record`, and are rechecked by the gate, advanced gate, verifier and
  telemetry. No runnable app means a clean skip.
- Performance runs a deterministic smoke load test when `performance.json` declares a URL or start
  command, or when a budget/URL is passed on the CLI. It enforces p95 latency and error-rate
  thresholds with only 2xx responses counted as successes. Reports are written to
  `.forge/performance/report.json`, can be recorded as `performance` evidence with
  `forge performance --record`, and are rechecked by the gate, advanced gate, verifier and
  telemetry. No declared budget means a clean skip.
- Deployment runs in the operate stage when Docker is available. It builds the versioned image,
  runs `migrate_command` from `.forge/deploy.json` when configured, starts the candidate on a
  loopback port, waits for the health path, checks the smoke paths, then starts the previous
  recorded release image and repeats the checks. The deployment record includes the image digest,
  migration status, health, smoke and rollback result; a previous release without a local image or
  an unhealthy image blocks the step. A true first release records a clean rollback skip and Docker
  absence remains an explicit skip.
- Remote deployment is a separate CLI path. `forge deploy --action approve` binds a single-use
  approval to the environment, release version, commit, artifact digest and normalized adapter
  configuration; `--action run` consumes it before executing a policy-checked command or
  authenticated webhook, requires a successful health check, and records success or failure.
  Missing, expired, revoked, consumed, artifact-mismatched or configuration-stale approvals are
  rejected. `--action revoke` invalidates pending approvals and `--action status` reports the
  configured environments and recent remote deployments.
- Extensions compose preset, extension, workflow, overlay and bundle manifests from a local
  catalog. Installed manifests are digest-bound and add artifact or evidence requirements to the
  relevant stage gates without core edits. Gate weakening, requirement-dropping upgrades, missing
  dependencies and modified manifests are rejected; removal requires an explicit `--force`.
  Legacy HMAC signatures use `FORGE_EXTENSION_KEY` only when no public-key trust policy is active.
- Plugin trust uses pure-Python Ed25519 signatures and pinned publisher keys in
  `.forge/extensions/trust.json`, explicit `--trust-file`, or `FORGE_EXTENSION_TRUST`. An active
  trust store makes Ed25519 mandatory for catalog, validation, install, installed-extension reload,
  gate audit and registry operations; revoked, expired, not-yet-valid, unknown-key, HMAC, unsigned
  and tampered manifests fail closed. `forge extension keygen` writes a private seed file;
  `trust` manages status/list/add/revoke/remove and rotation; installed records keep trusted key,
  publisher and algorithm metadata, while revocation blocks gates and still allows forced removal.
- A signed extension registry is distributed as a shared directory or HTTPS endpoint (localhost HTTP
  allowed). `index.json` is Ed25519-signed over canonical JSON and lists SemVer versions with
  canonical manifest digests and safe relative manifest paths; revoked versions are skipped or
  refused. `forge extension registry` verifies, lists, searches, shows, signs and installs entries;
  index and manifest signatures are checked against trusted keys, manifest digest and id/version
  identity are enforced before install, HTTP redirects/proxies/oversized responses are refused, and
  optional bearer auth comes from `FORGE_EXTENSION_REGISTRY_TOKEN` without entering results.
- Brownfield mode captures a passing baseline before changes, maps changed files and reverse
  dependents to risk, preserves baseline test digests, reruns the suite, checks contracts and records
  compatibility evidence. Baseline and risk are required from build and compatibility from
  verification onward; missing or failed evidence blocks the gate and independent verification.
- Portfolio metrics aggregate registered projects without changing their state. Stage duration,
  total cost, runs and recorded escaped defects are compared by `forge portfolio` and the
  inspector Portfolio tab; missing defect evidence is excluded rather than treated as zero.
- Stage skills package every lifecycle playbook as a portable `SKILL.md` with declared tools, gate,
  artifacts and handoff. `forge skill validate` checks structure and coverage; `forge skill eval`
  checks the skill set against the five golden projects and records the report under `.forge/skills`.
- Model routing selects a model by task and risk tier, blocks project or stage budget exhaustion,
  enforces step cost/token limits after an attempt, caps the timeout from step minutes, and follows
  the configured fallback order with `--model` on the executor. Verification requires the review
  tier. The decision card shows the selected model and remaining budget.
- Context compression bounds prompts, handoffs and agent logs while unconditionally retaining fatal,
  error, traceback, failure, denial and timeout lines. Repeated lines are deduplicated, omissions
  are marked, and fatal-only over-limit results are flagged instead of losing fatal evidence.
- Workspace graphs cover monorepos and multiple local repositories through `forge-workspace.json` or
  `.forge/workspace.json`. Discovery reads npm workspaces, uv/pyproject, go.work and Cargo members;
  edges come from dependency manifests and local imports. Checks enforce boundaries, cycles, build
  order, package inventory and version drift, and workspace failures block invariant, delivery gate
  and verification paths. Context brief, handoff, impact and test-plan are workspace-aware.
- Signed event logs and approval records use optional HMAC-SHA256 with `FORGE_SIGNING_KEY`. New
  events are signed after hashing; gate/step, deployment and artifact approvals are signed and
  re-signed as their state changes. `forge verify` checks the chain, event signatures and approval
  signatures and exits 2 on failure; `FORGE_SIGNING_REQUIRE=1` or `--require-signatures` rejects
  unsigned records, while normal mode keeps legacy unsigned records valid. Tampered signed approvals
  block gate, deployment and artifact validation.
- Incident and postmortem workflow keeps operate live after release. Incidents track severity,
  owner, timeline, impact and deployment links; postmortems record root cause, contributing factors
  and lessons; corrective actions track owner, due date, status and waivers. Operate gate pass,
  verify_gate and autonomy block on unresolved operate incidents, missing sev1/sev2 postmortems and
  active sev1/sev2 actions. Incident evidence invalidates an earlier gate packet so recurrence
  reopens the operate loop; status and verify show incident summaries.
- Human-only credential and infrastructure wizard uses built-in templates plus custom
  `human-steps.json` steps. A human runs runbook, hidden-input configure and completion in their own
  terminal; values go only to gitignored `.env.local`, never into state, prompts, events, evidence or
  reports. Completion checks env/file presence or manual acknowledgement with a reviewer. Required
  steps block stage gates and verify_gate, autonomy pauses with an awaiting-human step, and agent
  command policy denies `forge wizard`.
- Provider-neutral model gateway calls OpenAI-compatible endpoints from `.forge/gateway.json`
  (LiteLLM or equivalent). Ordered gateways and model aliases fall back on timeout, network errors,
  429 and 5xx; URLs, redirects, keys, response size and timeouts are constrained. Every attempt is
  recorded in `gateway_calls` with tokens, normalized cost and source, merged into telemetry totals,
  cost-per-stage, portfolio metrics and router budgets. No configured gateway leaves existing
  behavior unchanged.
- Local and remote artifact cache is opt-in through `.forge/cache.json`. A content-addressed store
  under `.forge/cache` reuses successful lint/test/build results for the same tree, command, stage,
  profile, selection, platform/tool version and configured outputs, restores configured build outputs
  on a hit, and records cache provenance in evidence; failures are never cached. Artifact rendering,
  dossiers and research payloads reuse cached bytes, and a research hit charges no budget units.
  Entries have TTL, entry and total size limits, LRU eviction and digest-verified reads. A configured
  shared directory (outside the project root) or HTTPS HTTP remote supports explicit push/pull or
  opt-in `auto_pull`/`auto_push`, with bearer tokens read only from a named environment variable,
  redirect/proxy/size/timeout constraints and full blob digest verification. `forge cache` exposes
  status, list, inspect, verify, prune, clear, put, get, push and pull; stats merge into telemetry and
  portfolio metrics. `validate`, `docs` and `artifact` accept `--use-cache`/`--no-cache`.
- Mutation testing runs only for critical Python modules declared in `mutation.json`. Forge copies
  the project, runs the baseline tests, applies deterministic AST mutants and fails when the killed
  share is below the configured threshold. Scores are written to `.forge/mutation/report.json`, can
  be recorded as `mutation` evidence with `forge mutation --record`, and are rechecked by the gate,
  advanced gate and verifier. No rules means a clean skip.

## GitHub and CI

The repository step creates a private repository and applies:

- default-branch deletion and force-push protection;
- required pull request with one approval, resolved review threads and approval of the latest push;
- required `verify` status check on the latest base;
- merge queue with squash merges and all-green required checks;
- no admin bypass in steady state;
- secret scanning and push protection;
- Dependabot vulnerability alerts and automated security fixes.

Forge never pushes later changes directly to `main`. It commits to a `forge/*` branch, pushes that
branch, opens a pull request and requests review from `FORGE_PR_REVIEWER` when configured. The merge
guard refuses to queue the pull request unless it is approved, targets `main`, has no conflicts and
reports a green `verify` check. Merge uses `gh pr merge --auto --squash` and never `--admin`.

The generated CI job is named `verify`, so the ruleset context is stable. Stack workflows cover
Python, Node, Go, Rust, Java, .NET and a generic fallback.

## Failure and repair

1. Forge records the failure and increments the step attempt.
2. Agent steps receive a repair prompt with the exact failure.
3. Forge re-runs the step and validation.
4. After three failures, the step is `failed` and the project stays on that step.

Rejecting a step pauses the project. `run --action approve` on a failed or rejected step retries it.

## Security

- Secret scan before commit and push.
- Secret, SAST, SCA, licence and IaC gates run before build, verification, release and operate gates.
- Release provenance is an unsigned in-toto statement by default; `cosign` signs only when `FORGE_COSIGN_KEY` is configured.
- High or critical findings block; medium and low findings are recorded for review.
- No committed real credentials.
- Private repositories only unless a separate approval changes visibility.
- Spend, secret creation, public publishing and cloud deployment require explicit approval.
- The desktop window loads only the local inspector.
- The inspector binds to `127.0.0.1`.

## Verification

```powershell
python -m pytest -q
python -m ruff check src tests
python -m mypy src
forge doctor
forge desktop --check
```

Expected: 247 tests pass, Ruff and mypy are clean, GitHub is authenticated, pywebview is available,
and Docker is reported when installed.

## Rollback

- Rejecting a step leaves the last checkpoint intact.
- `forge pause` and `forge resume` keep the event log.
- `forge verify` checks the hash/signature chain, approval signatures and manifest.
- Git commits are checkpointed before repository and CI steps.
- A failed release does not move the stage gate.
- Delete a generated repository only with explicit user approval.
