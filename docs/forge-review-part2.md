
---

## 8. Prioritized improvement backlog

Effort is estimated in engineer-days for one experienced developer. Risk is delivery risk, not product risk.

### 8.1 P0 — required for a credible v1.0

| ID | Change | Files | Effort | Risk | Acceptance |
|---|---|---|---|---|---|
| F-01 | Bind approvals and gates to an evidence packet with commit, tree, artifact hashes, environment, command set, reviewer and expiry | `src/forge/evidence.py` (new), `delivery.py`, `artifacts.py`, `autonomy.py` | 3 | Medium | Gate rejects stale commit, changed artifact, expired approval or missing check |
| F-02 | Add an independent verifier step after implementation and before the gate | `src/forge/verification.py` (new), `autonomy.py`, `agent.py` | 3 | Medium | Implementer and verifier are different runs; verifier has read-only tools; critical findings block |
| F-03 | Replace one implementation prompt with a task graph, TDD loop and worktree isolation | `src/forge/tasks.py` (new), `autonomy.py`, `agent.py`, `delivery.py` | 7 | High | Each task has a failing test, green test, commit and review; worktrees merge cleanly |
| F-04 | Add a policy engine and sandbox for filesystem, network, commands, secrets and GitHub | `src/forge/policy.py`, `src/forge/sandbox.py` (new), `agent.py` | 5 | High | Agent cannot write outside the worktree, reach unapproved hosts or run denied commands |
| F-05 | Remove `--auto` broad approvals; approve the exact tool call and parameters | `agent.py`, `policy.py` | 2 | Medium | Each consequential tool call is checked outside the model |
| F-06 | Replace direct GitHub pushes with branch + PR + review + required check + merge queue | `github.py`, `autonomy.py` | 4 | Medium | Forge cannot merge to main without a PR, review and green verify |
| F-07 | Add deterministic security gates: secret scan, SAST, SCA, licence and IaC | `toolchain.py`, `stacks.py`, `verification.py` | 4 | Medium | Findings are recorded as SARIF/JSON; high severity blocks |
| F-08 | Generate SBOM, JUnit, coverage and provenance from real tools | `toolchain.py`, `release` step | 3 | Medium | Release contains CycloneDX SBOM, test report and attestation linked to the commit |
| F-09 | Add a real browser verification step | `verification.py`, `stacks.py`, `toolchain.py` | 3 | Medium | Primary journey runs against the app; trace, console and accessibility snapshot recorded |
| F-10 | Add a Kilo step card and approval API with diff, evidence and scope | `cli.py`, `ui.py`, `autonomy.py` | 3 | Low | `forge run next` shows the decision card; approve/reject works from CLI and web |
| F-11 | Add run and attempt objects with observability and cost | `src/forge/telemetry.py` (new), `state.py`, `agent.py` | 4 | Medium | Every model/tool call has duration, tokens, cost, outcome and trace ID |
| F-12 | Add evaluation harness and golden projects | `tests/golden/`, `src/forge/eval.py` (new) | 5 | Medium | Five representative projects run on every prompt/model change |

### 8.2 P1 — required for a professional product factory

| ID | Change | Files | Effort | Risk | Acceptance |
|---|---|---|---|---|---|
| F-13 | Add explicit UX and service-design stage | `lifecycle.py`, `artifacts.py`, `questions.py` | 2 | Low | UX artifact includes journey, states, accessibility and usability evidence |
| F-14 | Add architecture invariant checks against the code graph | `src/forge/context.py` (new), `verification.py` | 4 | Medium | Violations of boundaries or dependency rules fail the gate |
| F-15 | Add context plane: AST graph, docs index, decisions, handoff | `context.py`, `agent.py`, `autonomy.py` | 5 | Medium | Agent can query symbols, impact and docs without reading the whole repo |
| F-16 | Add task-level test-impact selection | `context.py`, `toolchain.py` | 3 | Low | Only affected tests run by default; full suite on integration |
| F-17 | Add mutation testing for risky logic | `toolchain.py`, `verification.py` | 3 | Medium | Mutation score threshold is enforced on critical modules |
| F-18 | Add contract testing and API schema validation | `verification.py` | 2 | Low | OpenAPI/AsyncAPI validated against the running service |
| F-19 | Add accessibility gate | `verification.py`, `stacks.py` | 2 | Low | axe or equivalent reports no critical issues on primary journeys |
| F-20 | Add performance budget and smoke load test | `verification.py`, `stacks.py` | 3 | Medium | p95 and error rate thresholds are recorded |
| F-21 | Add migration and rollback rehearsal | `autonomy.py`, `github.py` | 3 | Medium | Deploy step proves rollback to the previous release |
| F-22 | Add remote deployment adapters with explicit approval | `src/forge/deploy.py` (new) | 5 | High | Only approved environment and artifact can deploy; health check required |
| F-23 | Add extension, preset, overlay and catalog system | `src/forge/extensions.py` (new) | 5 | Medium | New capability can be added without core edits; weakening a gate is blocked |
| F-24 | Add brownfield baseline and compatibility mode | `lifecycle.py`, `context.py`, `verification.py` | 4 | Medium | Baseline tests, risk map and backward-compatibility evidence exist |
| F-25 | Add portfolio dashboard and cross-project metrics | `ui.py`, `telemetry.py` | 4 | Low | Compare stage duration, cost and escaped defects across projects |

### 8.3 P2 — differentiators

| ID | Change | Effort | Why |
|---|---|---|---|
| F-26 | Skill packaging and evaluation for every stage | 4 | Portable process knowledge across agent hosts |
| F-27 | Model router with budgets, fallback and task-based selection | 3 | Cost and quality control |
| F-28 | Context compression with fatal-line preservation | 2 | Large logs without token waste |
| F-29 | Multi-repo and monorepo project graphs | 6 | Real products span repositories |
| F-30 | Signed event log and approval records | 2 | Tamper evidence beyond a hash chain |
| F-31 | Incident and postmortem workflow | 3 | Operate stage becomes a loop, not a report |
| F-32 | Human-only wizard for credentials and infrastructure | 2 | Safe handling of steps agents should not do |
| F-33 | Provider-neutral gateway integration (LiteLLM or equivalent) | 2 | Avoid provider lock-in and track spend |
| F-34 | Local and remote artifact cache | 2 | Reuse verification and reduce cost |
| F-35 | Plugin trust and signature verification | 3 | Safe extension ecosystem |

### 8.4 Current defects to fix while implementing

| Defect | Fix |
|---|---|
| `update_settings` error says “every_step, milestones or none” while only `every_step` is accepted | Make the message match the allowed modes |
| `workers` is stored but implementation is serial | Either implement the worker pool or label it as reserved |
| Repository ruleset requires `verify` but uses an admin bypass | Use PRs; keep bypass only for bootstrap |
| Publish happens before the release gate | Move final publication after gate pass, or gate the publish step explicitly |
| Deploy builds but does not run or health-check | Build, start, smoke, record health and stop |
| Artifacts can be agent-written SBOM/JUnit/SARIF placeholders | Generate them from tools; reject hand-written evidence |
| Step approvals show a title but not the actual action | Add diff, command, artifact and environment preview |
| `sync` saves during UI status reads | Separate read-only projection from state mutation |

---

## 9. Kilo CLI user experience

### 9.1 What a novice sees today

```powershell
forge run "Acme Books" --action next
```

The result is a JSON-like structure with a step ID, status, a list of steps and commands. The user must understand:

- what `stp_...` means;
- which command to run;
- why the step matters;
- what will change;
- what evidence is required;
- what “approve” actually authorises.

That is a developer tool, not yet a product experience.

### 9.2 Target interaction

The primary loop should be:

```text
/forge
  -> project card
  -> "Next step" card
  -> inspect diff / evidence / policy
  -> approve, reject or ask
  -> live execution
  -> result and next step
```

### 9.3 Command surface

| Command | Purpose |
|---|---|
| `/forge` | Open the project and current runbook |
| `/forge next` | Show the next decision card |
| `/forge approve` | Approve the current step with the displayed scope |
| `/forge reject` | Reject with a reason |
| `/forge diff` | Show the code or artifact diff |
| `/forge evidence` | Show the evidence packet |
| `/forge why` | Show the spec, research and decision rationale |
| `/forge logs` | Show the current attempt log |
| `/forge pause` / `/forge resume` | Control the run |
| `/forge projects` | Switch project |
| `/forge settings` | Executor, budget, model and approval policy |

Keep `forge run --json` for automation. The human surface should not be JSON-first.

### 9.4 Optional TUI panel

The earlier TUI panel was removed because it was not reliable. Reintroduce it only as an **opt-in** panel after the command surface is solid:

- stage rail with phase grouping;
- current step card;
- approval queue;
- evidence and artifact counts;
- last failure and repair action;
- keyboard actions;
- no derived state inside a Solid `<For>` item callback; make the section memo the `each` source.

The panel must read from the same `autonomy.view()` projection as the web inspector. It must not maintain a second todo list.

### 9.5 Approval card requirements

The card must show:

- the exact action, command and target;
- the files and artifacts that will change;
- the model, budget and timeout;
- the policy decision and risk tier;
- the evidence that will be produced;
- the commit and artifact hashes;
- the approval scope and expiry;
- the rollback or recovery path;
- the consequence of rejection.

### 9.6 Approval fatigue

Every-step approval is a good default for a new engine, but it will decay if every step looks the same. Use:

- risk labels: LOW, MEDIUM, HIGH, CRITICAL;
- plain-language consequences;
- a visible diff or artifact preview;
- rejection that preserves state and does not restart the project;
- persistent trust grants only for narrowly scoped, low-risk action patterns;
- no self-approval by an agent.

Anthropic reported that roughly 93% of permission prompts were approved; AWS warns that reviewing every action produces rubber stamps. Forge should keep the human decision but spend attention where it changes the outcome.

### 9.7 Web and desktop

The web inspector should become the **approval workstation**:

- project switcher;
- stage and gate timeline;
- runbook queue;
- diff viewer;
- artifact viewer with rendered Markdown and schema validation;
- evidence packet viewer;
- cost and duration charts;
- failure and repair history;
- policy and approval audit.

The desktop app should reuse the same HTML and API. No second state model.

### 9.8 Accessibility and responsiveness

- keyboard-first: `j/k` navigate, `a` approve, `r` reject, `d` diff, `e` evidence;
- screen-reader labels on every control;
- no color-only status;
- responsive layout for narrow terminals and desktop windows;
- clear focus states;
- copyable commands and paths.

---

## 10. Security, trust and governance

### 10.1 Assets and trust boundaries

| Asset | Trust boundary |
|---|---|
| User intent and approvals | Must not be modifiable by the agent |
| Source code and artifacts | Agent write scope limited to the worktree |
| Secrets and tokens | Broker only; never in prompts or state |
| GitHub repository | Scoped token; PR-only after bootstrap |
| Deployment environment | Separate approval and credential |
| Evidence and event log | Append-only; signed or hash-chained |
| Research content | Untrusted input; may contain prompt injection |

### 10.2 Threat model

| Threat | Example | Control |
|---|---|---|
| Prompt injection | A web page tells the agent to ignore the spec | Treat retrieved content as untrusted; delimit; policy gate; no instruction following from content |
| Excessive agency | Agent changes CI, permissions or deployment files | Path allowlist; high-risk path block; separate approval |
| Approval spoofing | Agent says “user approved” | Approval stored outside the model; exact action and actor binding |
| Loopjacking | User approves one action, another executes | Freeze pending request; bind parameters; expire approvals |
| Secret leakage | Token in a log or artifact | Secret scan before write/commit; redaction; no secrets in prompts |
| Supply chain | Typosquatted package or unpinned action | Dependency allowlist; lockfiles; signature/provenance check; verified Actions |
| Scope creep | Agent edits unrelated modules | File scope per task; diff review; architecture invariants |
| Self-review | Implementer approves its own work | Independent verifier and reviewer |
| Stale evidence | Tests passed before the last commit | Evidence packet bound to candidate hash |
| Destructive command | `rm -rf`, force push, database drop | Command policy and destructive-command guard |
| Data exfiltration | Agent sends code to an unapproved host | Network deny-by-default; host allowlist; audit |
| Model drift | Provider changes behaviour | Pin model, record version, run eval suite |

### 10.3 Controls to implement

1. **Policy engine.** Declarative rules for paths, commands, hosts, tools, secrets, budgets and approvals.
2. **Sandbox.** OS-level filesystem and network isolation where available.
3. **Secret broker.** Short-lived, scoped credentials; no secrets in prompts or state.
4. **Approval service.** Outside the agent; verifies actor, tool, parameters, expiry and consumption.
5. **Evidence service.** Immutable, hash-bound receipts.
6. **Verification service.** Independent reviewer with read-only access.
7. **Supply-chain gate.** Lockfiles, SBOM, provenance, signed releases.
8. **Audit log.** Append-only, hash-chained, exportable.
9. **Evaluation gate.** Model and prompt changes require a regression run.
10. **Human owner.** Every high-risk gate has a named accountable person.

### 10.4 GitHub and CI hardening

- Private repository by default.
- Secret scanning and push protection.
- Dependabot alerts and security updates.
- CodeQL or Semgrep for SAST.
- Dependency review and licence checks.
- Verified Actions pinned by SHA.
- Workflow token read-only by default.
- No `pull_request_target` without a reviewed threat model.
- Branch ruleset with required review, required checks and merge queue.
- Signed commits and artifact attestations.
- No admin bypass in steady state.

### 10.5 Prompt injection and research

Research content is untrusted. Forge should:

- store retrieved text with source metadata;
- delimit it as data, not instructions;
- never let a source change policy or approval requirements;
- run a separate extraction pass that ignores instructions in the content;
- flag suspicious content;
- keep the original URL and hash for review.

---

## 11. Quality, evaluation and evidence

### 11.1 The verification pyramid for Forge

| Layer | Checks | Required for |
|---|---|---|
| Static | compile, type check, lint, SAST, secret scan, licence | Every build |
| Unit | deterministic tests from spec | Every task |
| Contract | OpenAPI/AsyncAPI, Pact, schema | Every API change |
| Integration | database, queue, external adapter | Every integration change |
| End-to-end | primary user journeys | Every product build |
| Browser | accessibility, console, network, trace | Every UI change |
| Performance | latency, throughput, error rate | Every production candidate |
| Security | SCA, DAST, penetration checks | Every release |
| Semantic | spec compliance, architecture invariants | Every gate |
| Provenance | SBOM, attestation, signed artifact | Every release |

### 11.2 Metrics

| Metric | Target |
|---|---|
| First-pass verification rate | > 70% after 90 days |
| Escaped defect rate | < 1 per release by v1.0 |
| Approval reversal rate | < 5% |
| Mean time to repair a failed step | < 30 min |
| Cost per stage | Measured and within budget |
| Spec-to-test traceability | 100% of must requirements |
| Mutation score on critical modules | > 75% |
| Accessibility critical issues | 0 |
| Release provenance | 100% of releases |
| Rollback rehearsal | 100% of production releases |

### 11.3 Evaluation harness

Create five golden projects:

1. A small REST API with authentication and tenancy.
2. A full-stack web app with one primary journey.
3. A brownfield change in an existing repository.
4. A security fix with a known vulnerability class.
5. A UI feature with accessibility and responsive checks.

For each run, record:

- requirement coverage;
- test pass and mutation score;
- review findings;
- time and cost;
- human interventions;
- escaped defects;
- artifact quality.

Run the suite on every model, prompt or engine change.

### 11.4 Independent tests

The verifier should write or select tests from the specification, not only run the implementer’s tests. At minimum:

- acceptance tests derived from the spec;
- adversarial tests for the trust boundary;
- property tests for invariants;
- regression tests for the reported bug;
- a red-green check that the regression test fails without the fix.

### 11.5 Release evidence

A release is not “tag pushed.” It is:

- the exact artifact hash;
- the commit and tree;
- the SBOM;
- the test and scan reports;
- the approval packet;
- the provenance attestation;
- the deployment record;
- the health and rollback result.

---

## 12. Roadmap

### 12.1 Days 0–30: truth and control

**Goal:** make the current runbook trustworthy.

- F-01 evidence packet
- F-02 independent verifier
- F-04/F-05 policy and sandbox
- F-06 PR flow
- F-07 security gates
- F-10 approval card
- F-11 run/attempt telemetry
- Fix the current defects in Section 8.4

**Exit criteria:**

- no gate can pass on stale evidence;
- the implementer cannot approve its own work;
- the agent cannot write outside the worktree or reach unapproved hosts;
- GitHub main is PR-only;
- every step has a decision card.

### 12.2 Days 31–60: product-grade build

**Goal:** make implementation and verification real.

- F-03 task graph, TDD and worktrees
- F-08 SBOM/JUnit/coverage/provenance
- F-09 browser verification
- F-13 UX stage
- F-14 architecture invariants
- F-15 context plane
- F-16 test selection
- F-17 mutation testing
- F-18 contract tests
- F-19 accessibility
- F-20 performance

**Exit criteria:**

- a pilot product reaches a reviewed, tested, accessible, performant release;
- each task has a failing-then-passing test;
- the release has a real SBOM and provenance;
- the verifier produces a findings report.

### 12.3 Days 61–90: scale and resilience

**Goal:** make Forge repeatable across projects.

- F-21 migration/rollback rehearsal
- F-22 remote deployment adapters
- F-23 extensions/presets/overlays
- F-24 brownfield mode
- F-25 portfolio dashboard
- F-12 evaluation harness
- F-26 skill packaging
- F-27 model router and budgets
- F-28 context compression

**Exit criteria:**

- three pilot products run end to end;
- a brownfield change passes;
- a failed deployment rolls back;
- a model/prompt change is evaluated against the golden set;
- cost and duration are visible per stage.

### 12.4 v1.0 exit criteria

- A new project can go from idea to a private, reviewed, evidenced release.
- The human approves decisions, not busywork.
- Every gate has a bound evidence packet.
- Every release has provenance and an SBOM.
- A failed step is diagnosable and repairable from the CLI.
- A second project can reuse the process without editing core.
- The engine passes its own evaluation suite.

---

## 13. Cost and model strategy

### 13.1 Where cost goes

- Research and recommendation calls.
- Implementation and repair calls.
- Review and verification calls.
- Context re-reading.
- Logs and tool output.
- Retries and failed merges.

### 13.2 Controls

- Route by task: cheap model for mechanical edits, strong model for architecture and final review.
- Cap tokens and wall time per step.
- Cache research and documentation.
- Compress tool output while preserving fatal lines.
- Use task-level context and test selection.
- Record cost per run and stage.
- Pause before a budget threshold.
- Use a gateway for provider fallback and spend tracking.

### 13.3 Model policy

- Pin model versions for reproducibility.
- Record provider, model and prompt version on every attempt.
- Re-run the golden suite after any model change.
- Never let a cheaper model approve a critical gate.
- Use a different model for the verifier where practical.

---

## 14. Migration and compatibility

### 14.1 State schema

Move from schema 3 to schema 4:

- add `runs`, `attempts`, `approvals`, `evidence_packets`, `releases`, `deployments`;
- keep existing project, stage, artifact and autonomy data;
- migrate old approvals into a legacy approval record;
- add `commit` and `artifact_hashes` where available;
- preserve the event log and checkpoints;
- provide a dry-run migration and a backup.

### 14.2 Existing projects

- Migrate on load.
- Mark old gates as “legacy pass” but require a re-audit before release.
- Do not fabricate commit or artifact hashes.
- Re-run verification for any project that will ship after the upgrade.

### 14.3 GitHub

- Do not retroactively rewrite repository history.
- Add a PR workflow for new work.
- Keep the existing ruleset during migration.
- Remove the admin bypass after the PR flow is proven.
- Add signed commits and release attestations on the next release.

### 14.4 Backward compatibility

- Keep `forge run`, `forge artifact`, `forge spec` and `forge docs` working.
- Keep `--json` output stable where possible; add fields, do not remove them.
- Version the event schema and evidence packet.
- Publish a migration guide with every breaking change.

---

## 15. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Agent-generated tests are weak | High | High | Independent tests, mutation score, spec-derived acceptance |
| Approval fatigue | High | High | Risk tiers, better cards, persistent low-risk grants |
| Prompt injection from research | Medium | High | Treat content as data, policy gate, source provenance |
| Scope creep | High | Medium | File scopes, path policy, diff review |
| GitHub permissions too broad | Medium | High | Scoped tokens, PR-only, separate environment credentials |
| Supply chain compromise | Medium | High | Lockfiles, allowlists, SBOM, provenance, verified Actions |
| Model drift | High | Medium | Pinned versions, golden evaluation, regression suite |
| Cost overrun | Medium | Medium | Budgets, routing, caching, compression |
| State corruption | Low | High | Hash chain, checkpoints, backups, migration dry-run |
| Desktop/web drift | Medium | Low | One API and one projection |
| Extension weakens gate | Medium | High | Declarative permissions, signed components, gate-change review |
| Local-only limits | High | Medium | Clear capability report; remote adapters later |

---

## 16. Pilot and acceptance plan

### 16.1 Pilot set

1. **Greenfield API** — authentication, tenancy, CRUD, OpenAPI, Postgres.
2. **Full-stack product** — one primary user journey, UI, accessibility, browser test.
3. **Brownfield change** — existing repository, baseline tests, compatibility and migration.
4. **Security fix** — known vulnerability, regression test, independent verification.
5. **Operations drill** — deploy, health check, rollback, incident note.

### 16.2 Acceptance tests

| Test | Pass condition |
|---|---|
| P-01 | A new project reaches a reviewed PR with a green verify check |
| P-02 | A gate rejects a changed artifact or stale commit |
| P-03 | The verifier finds and blocks a seeded defect |
| P-04 | Mutation testing catches a weakened test |
| P-05 | Browser verification catches a broken primary journey |
| P-06 | A failed deployment rolls back to the previous release |
| P-07 | The agent cannot write outside the worktree or reach an unapproved host |
| P-08 | A brownfield change preserves existing tests and behaviour |
| P-09 | The release has an SBOM and provenance attestation |
| P-10 | A second project reuses the process without core edits |

### 16.3 Human acceptance

A senior engineer should be able to read the approval card and answer:

- What exactly will change?
- Why is it needed?
- What proves it works?
- What happens if it fails?
- What am I authorising?

If any answer is missing, the UX is not ready.

---

## Appendix A — Forty-repository shortlist

The following repositories were screened from the 500-repository landscape and read for relevance to Forge. “Adopt” is a pattern recommendation, not a code-reuse decision.

| # | Repository | Category | Pattern | Adopt for Forge |
|---|---|---|---|---|
| 1 | obra/superpowers | Agent & Coding | Brainstorm, worktree, plan, TDD, subagent review | Yes |
| 2 | github/spec-kit | Agent & Coding | Spec → clarify → plan → tasks → implement → converge | Yes |
| 3 | Fission-AI/OpenSpec | Agent & Coding | Brownfield delta specs and change folders | Yes |
| 4 | Graphify-Labs/graphify | Agent & Coding | Deterministic AST graph and impact analysis | Yes |
| 5 | microsoft/markitdown | Knowledge & Docs | Document conversion with provenance | Yes |
| 6 | microsoft/playwright | Testing & Quality | Real browser, trace, accessibility | Yes |
| 7 | ChromeDevTools/chrome-devtools-mcp | Agent & Coding | Browser performance and network inspection | Yes |
| 8 | upstash/context7 | Agent & Coding | Version-specific docs for agents | Yes |
| 9 | DeusData/codebase-memory-mcp | Agent & Coding | Local code graph and test selection | Yes |
| 10 | tt-a1i/archify | Agent & Coding | Validated diagrams and architecture evidence | Yes |
| 11 | garrytan/gstack | Agent & Coding | Review, QA, destructive guard, PR evidence | Yes |
| 12 | alibaba/open-code-review | Agent & Coding | Deterministic plus LLM review, isolated bundles | Yes |
| 13 | cloudflare/security-audit-skill | Agent & Coding | Recon, hunt, validate, independent record verification | Yes |
| 14 | usestrix/strix | Security | Dynamic exploit validation | Conditional |
| 15 | headroomlabs-ai/headroom | Agent & Coding | Tool-output compression | Yes |
| 16 | herdrdev/herdr | Agent & Coding | Agent-native terminal runtime | Reference |
| 17 | langgenius/dify | Agent & Coding | Workflow, RAG, observability, marketplace | Reference |
| 18 | crewAIInc/crewAI | Agent & Coding | Agents, tasks, flows, structured outputs | Reference |
| 19 | n8n-io/n8n | Agent & Coding | Node catalog, credentials, queue, approvals | Reference only |
| 20 | DietrichGebert/ponytail | Agent & Coding | Minimalism ladder and shortcut debt | Yes |
| 21 | mattpocock/skills | Agent & Coding | Small skills, grilling, two-axis review, handoff | Yes |
| 22 | anthropics/skills | Agent & Coding | Agent Skills standard and progressive disclosure | Yes |
| 23 | anthropics/claude-code | Agent & Coding | Terminal agent and permission experience | Reference |
| 24 | openai/codex | Agent & Coding | Terminal agent and local execution | Reference |
| 25 | cline/cline | Agent & Coding | Plan/Act, checkpoints, provider flexibility | Reference |
| 26 | bytedance/deer-flow | Agent & Coding | Long-horizon harness, sandbox, memory | Reference |
| 27 | modelcontextprotocol/servers | Agent & Coding | Standard tool interfaces | Yes |
| 28 | prometheus/prometheus | Data & Databases | Metrics and alerting | Reference |
| 29 | grafana/grafana | Data & Databases | Observability visualization | Reference |
| 30 | getsentry/sentry | DevOps | Error tracking and release health | Reference |
| 31 | BerriAI/litellm | AI & ML | Gateway, routing, cost tracking, guardrails | Yes |
| 32 | makeplane/plane | Knowledge & Docs | Issue, cycle and triage UX | Reference |
| 33 | fastapi/full-stack-fastapi-template | Web & Frontend | Full-stack scaffold and Playwright | Yes |
| 34 | supabase/supabase | Data & Databases | Postgres platform and auth | Reference |
| 35 | prisma/orm | Data & Databases | Schema, migrations and generated client | Reference |
| 36 | jestjs/jest | Testing & Quality | Unit testing | Reference |
| 37 | cypress-io/cypress | Testing & Quality | Real-browser test runs | Reference |
| 38 | affaan-m/ECC | Agent & Coding | Skills, instincts, memory, security | Reference |
| 39 | ifixai-ai/iFixAi | Agent & Coding | Independent agent auditing | Yes |
| 40 | nexu-io/open-design | Agent & Coding | Design workspace and MCP integration | Reference |

---

## Appendix B — Standards and sources

### Standards and guidance

- NIST SP 800-218, Secure Software Development Framework.
- NIST SP 800-218A, SSDF Community Profile for Generative AI and Dual-Use Foundation Models.
- OWASP SAMM, AI-Assisted Development guidance.
- OWASP AI Agent Security Cheat Sheet.
- OWASP ASVS.
- SLSA specification 1.2.
- CycloneDX 1.7 / ECMA-424.
- CISA/NSA/FBI 2026 Minimum Elements for an SBOM.
- OpenTelemetry GenAI semantic conventions.
- Agent Skills specification, `agentskills.io`.
- GitHub artifact attestations documentation.
- AWS Well-Architected Agentic AI Lens, human-in-the-loop and least privilege.
- AWS Builder Center, secure AI-generated code and AI-DLC.
- Microsoft agentic software delivery primitives and agent operational standards.
- Home Office engineering guidance for AI coding assistants.
- Australian Cyber Security Centre guidance for software development and agentic AI.

### Project and research sources

- SDD Engine local repository: `C:\Users\Ted Simwa\.config\kilo\skills\sdd-engine`.
- obra/superpowers: https://github.com/obra/superpowers
- mattpocock/skills: https://github.com/mattpocock/skills
- anthropics/skills: https://github.com/anthropics/skills
- n8n: https://github.com/n8n-io/n8n
- ponytail: https://github.com/DietrichGebert/ponytail
- GitHub Spec Kit: https://github.com/github/spec-kit
- OpenSpec: https://github.com/Fission-AI/OpenSpec
- Graphify: https://github.com/Graphify-Labs/graphify
- gstack: https://github.com/garrytan/gstack
- Open Code Review: https://github.com/alibaba/open-code-review
- Cloudflare security-audit: https://github.com/cloudflare/security-audit-skill
- Strix: https://github.com/usestrix/strix
- Playwright: https://github.com/microsoft/playwright
- Chrome DevTools MCP: https://github.com/ChromeDevTools/chrome-devtools-mcp
- Context7: https://github.com/upstash/context7
- codebase-memory-mcp: https://github.com/DeusData/codebase-memory-mcp
- Headroom: https://github.com/headroomlabs-ai/headroom
- Dify: https://github.com/langgenius/dify
- CrewAI: https://github.com/crewAIInc/crewAI
- DeerFlow: https://github.com/bytedance/deer-flow
- herdr: https://github.com/herdrdev/herdr
- LiteLLM: https://github.com/BerriAI/litellm
- Plane: https://github.com/makeplane/plane
- FastAPI template: https://github.com/fastapi/full-stack-fastapi-template
- Repo landscape: `D:\Projects\trending-github-projects\repo-landscape-2026\repo-landscape-2026.html`

### Agent evaluation and observability

- Anthropic, “Demystifying evals for AI agents,” 2026.
- OpenAI, “Why we no longer evaluate SWE-bench Verified,” 2026.
- Google Cloud, “Observability for AI agent developers,” 2026.
- LangChain, “How we build evals for Deep Agents,” 2026.
- OpenTelemetry GenAI spans and events.

---

## Appendix C — Proposed schemas

### C.1 Approval record

```json
{
  "approval_id": "apr_...",
  "project_id": "prj_...",
  "run_id": "run_...",
  "step_id": "stp_...",
  "attempt_id": "att_...",
  "action": "execute",
  "candidate": {
    "commit": "sha",
    "artifacts": [{"key": "implementation", "version": 3, "sha256": "..."}]
  },
  "scope": {
    "tools": ["read_file", "write_file", "run_tests"],
    "paths": ["src/**", "tests/**"],
    "hosts": []
  },
  "requested_by": "agent",
  "approved_by": "user",
  "approved_at": "2026-12-09T12:00:00Z",
  "expires_at": "2026-12-09T12:30:00Z",
  "reason": "approve task 2 implementation"
}
```

### C.2 Evidence packet

```json
{
  "packet_id": "evp_...",
  "project_id": "prj_...",
  "stage": "build",
  "candidate": {"commit": "sha", "tree_hash": "sha256"},
  "checks": [
    {"id": "unit", "command": "pytest", "exit": 0},
    {"id": "sast", "tool": "semgrep", "exit": 0},
    {"id": "mutation", "score": 0.82, "threshold": 0.75}
  ],
  "review": {"verdict": "pass", "critical": 0, "important": 1},
  "approved_by": "user",
  "approved_at": "2026-12-09T12:00:00Z"
}
```

### C.3 Run event

```json
{
  "seq": 42,
  "run_id": "run_...",
  "step_id": "stp_...",
  "attempt_id": "att_...",
  "type": "tool.call",
  "tool": "run_tests",
  "args_hash": "sha256",
  "result": "pass",
  "duration_ms": 1234,
  "tokens": 1900,
  "cost_usd": 0.03,
  "timestamp": "2026-12-09T12:00:00Z",
  "prev_hash": "sha256",
  "hash": "sha256"
}
```

---

## Appendix D — Target command surface

```text
forge idea <name> [--text|--doc|--repo]
forge projects
forge resume <project>
forge run <project> --action next|approve|reject|status|settings
forge diff <project> [--step]
forge evidence <project> --packet <id>
forge verify <project> --independent
forge review <project> --base <sha> --head <sha>
forge security <project> --sast --sca --sbom
forge test <project> --impact --full
forge github <project> --action setup|pr|status|security
forge deploy <project> --environment staging|production
forge rollback <project> --deployment <id>
forge eval <suite>
forge telemetry <project> --cost --traces
forge extension list|install|validate|sign
forge desktop --project <project>
forge serve --project <project>
```

---

## Appendix E — Glossary

| Term | Meaning |
|---|---|
| Evidence packet | A hash-bound record of the exact candidate, checks, review and approval |
| Gate | A stage decision that requires artifacts and evidence |
| Run | One execution of a stage or workflow |
| Step | A typed action that requires approval |
| Attempt | One execution of a step, with model, prompt and result |
| Worktree | An isolated git checkout for one task or worker |
| TDD | Write a failing test, make it pass, refactor |
| Mutation score | The share of seeded faults caught by tests |
| SBOM | Software bill of materials |
| Provenance | A signed record of where and how an artifact was built |
| Approval fatigue | The decay in review quality when too many approvals are requested |
| Loopjacking | Approving one action while a different action executes |

---

**End of report.**
