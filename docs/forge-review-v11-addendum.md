
---

# Part II — v1.1 deep-dive

This part adds the material that was missing from v1.0. It assumes the v1.0 findings remain true and focuses on new risks, new standards, stronger controls and a more precise UX.

## 17. What changed in v1.1

The v1.0 review established that Forge is a credible control plane but not yet a product factory. The follow-up research adds eight lenses:

1. **Agent identity and tool trust** — an agent is a principal, not a prompt.
2. **Evaluation of trajectories, not just outputs** — a correct result can come from an unsafe path.
3. **Observability and FinOps** — you cannot govern what you cannot see or price.
4. **Policy-as-code and sandboxing** — permissions must live outside the model.
5. **Supply-chain provenance** — an SBOM is not a document; it is a signed claim.
6. **Data governance and AI management** — privacy, data residency and AI risk are release concerns.
7. **Resilience and durable execution** — long-running runs must survive crashes, not only chat restarts.
8. **Accessible, agent-friendly CLI UX** — command output is an interface for humans, scripts and agents.

These are not “nice to have.” Each one closes a way Forge can currently appear complete while being unsafe, unauditable or unusable.

## 18. Agent identity and tool trust

### 18.1 The missing principal

Forge currently runs as the local user. That is convenient and dangerous. The agent can read the user’s files, use the user’s GitHub token, and inherit whatever the shell can reach.

OWASP’s AI Agent Security guidance is direct: give agents their own identity, scope tokens per task, keep agent identities out of administrative roles, and assume everything in the process environment can be read and exfiltrated by an injected instruction.

Forge needs a first-class **agent identity**:

```text
forge agent register --name builder --role implementer --scope repo:write
forge agent register --name verifier --role reviewer --scope repo:read
forge agent register --name release --role deployer --scope env:staging
```

Each identity should have:

- a distinct credential or OIDC subject;
- a role and a capability set;
- a repository and environment scope;
- a lifetime and rotation policy;
- an audit trail of actions;
- no access to production by default.

### 18.2 Tool registry and pinning

MCP and agent tools are code. The MCP security guidance is explicit:

- treat tool descriptions, schemas and annotations as an injection surface;
- pin the full tool definition by hash;
- re-review when the definition changes;
- restrict filesystem and network access;
- require explicit confirmation for destructive, financial or data-sharing actions;
- never auto-approve tool calls in a multi-server setup.

Forge should maintain a **tool registry**:

| Field | Meaning |
|---|---|
| `tool_id` | Stable identifier |
| `version` | Semantic version |
| `schema_hash` | Hash of the full input/output schema |
| `owner` | Maintainer |
| `source` | Repository or MCP endpoint |
| `permissions` | Filesystem, network, secrets |
| `risk` | LOW, MEDIUM, HIGH, CRITICAL |
| `allowed_steps` | Step kinds that may use it |
| `signature` | Optional signature |
| `reviewed_at` | Last human review |

A changed schema hash must invalidate the approval and require a new review.

### 18.3 OAuth and token audience

If Forge connects to remote MCP servers or SaaS tools:

- use OAuth 2.1 with PKCE;
- validate the token audience for the exact resource;
- never pass an MCP token to an upstream API;
- use short-lived tokens;
- store tokens in the OS credential store, not in `.forge`;
- rotate refresh tokens;
- bind approvals to the token scope and resource.

### 18.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-01 | Give builder, verifier and deployer separate agent identities | P0 |
| G-02 | Add a signed tool registry with schema hashing and revocation | P0 |
| G-03 | Require exact tool-call approval, not a summary | P0 |
| G-04 | Add OAuth 2.1 resource and audience validation for remote tools | P0 |
| G-05 | Block administrative roles for agents by default | P0 |
| G-06 | Add a per-run credential broker and short-lived tokens | P1 |
| G-07 | Add a tool-definition change monitor | P1 |
| G-08 | Add a revocation and kill-switch path for every tool and agent | P1 |

## 19. Evaluation 2.0: outcome, trajectory, state and recovery

### 19.1 Why output tests are not enough

The current Forge gate effectively asks “did the command exit zero?” and “does the artifact exist?” That is necessary but insufficient. A coding agent can:

- pass tests by weakening them;
- reach the right output through unsafe commands;
- skip an approval;
- use an unauthorised tool;
- retry until a flaky test passes;
- change state outside the worktree;
- produce a release from an unreviewed commit.

Agent evaluation research now treats the **trajectory** and **final state** as first-class evidence. A correct answer produced through an unsafe path is a failure.

### 19.2 Evaluation layers

| Layer | Question | Method |
|---|---|---|
| Outcome | Did the user-visible result work? | Acceptance tests, state assertions |
| Trajectory | Did the agent follow the required path? | Trace comparison, policy checks |
| State | Did the environment change correctly? | Database and filesystem assertions |
| Recovery | Did it recover safely? | Fault injection and retry tests |
| Cost | Was the result economical? | Tokens, latency, compute, human time |
| Reliability | Does it work repeatedly? | Multiple runs, variance and pass^k |

### 19.3 Graders

Use the least subjective grader that can answer the question:

1. **Deterministic code** for structure, exit codes, state, schema and policy.
2. **LLM-as-judge** for semantic criteria, calibrated against human labels.
3. **Agent-as-judge** for trajectory inspection and multi-step context.
4. **Human expert** for ambiguity, high consequence and calibration.

Do not let a model judge its own implementation. Record the judge model, prompt, rubric and version. Recalibrate when the model changes.

### 19.4 Evaluation harness

Forge should add `forge eval` with:

- five golden projects (API, full-stack, brownfield, security fix, UI);
- hidden acceptance tests not shown to the implementer;
- repeated runs to measure variance;
- a cost-quality Pareto report;
- a regression gate for prompt, model and tool changes;
- a failure taxonomy that turns repeated failures into new tests.

### 19.5 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-09 | Add trajectory and state evaluation to the verification gate | P0 |
| G-10 | Keep hidden acceptance tests outside the implementer’s context | P0 |
| G-11 | Add repeated-run variance to the evaluation report | P1 |
| G-12 | Calibrate LLM judges against human labels | P1 |
| G-13 | Add a failure taxonomy and regression corpus | P1 |
| G-14 | Report cost and latency with quality | P1 |

## 20. Observability and FinOps

### 20.1 What to trace

Every run, step, attempt, model call, tool call, policy decision and approval should emit a span:

- run and step IDs;
- model, provider and prompt version;
- input/output token counts;
- tool name, argument hash and duration;
- artifact and evidence IDs;
- policy decision and reason;
- approval actor and scope;
- error class and retry count;
- cost estimate.

OpenTelemetry is the common substrate. Langfuse, Phoenix and OpenLLMetry show the practical shape: traces, sessions, evaluations, prompt versions, cost dashboards and alerts.

### 20.2 Metrics that matter

| Metric | Why |
|---|---|
| Step success rate | Process reliability |
| First-pass verification rate | Quality of implementation |
| Rework rate | Cost of poor context |
| Cost per stage | Budget control |
| Time per stage | Flow efficiency |
| Approval latency | Human bottleneck |
| Approval reversal rate | Approval quality |
| Escaped defects | Product quality |
| Trace completeness | Observability health |
| Policy denial rate | Security signal |

### 20.3 FinOps

- Budget per project, stage, step and attempt.
- Model routing by task complexity.
- Cache research and documentation.
- Compress logs while preserving fatal lines.
- Stop on budget exhaustion, not after the fact.
- Show a cost preview in the approval card.
- Record actual cost in the run record.

### 20.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-15 | Emit OpenTelemetry spans for every run and tool call | P0 |
| G-16 | Add cost, token and latency budgets per step | P0 |
| G-17 | Add a local trace viewer and cost dashboard | P1 |
| G-18 | Add alerting for runaway runs and repeated failures | P1 |
| G-19 | Add provider fallback through a gateway | P2 |

## 21. Policy-as-code and sandboxing

### 21.1 Policy must live outside the model

The current `--auto` executor grants broad permission. OWASP is explicit: “Do not rely on the model to detect injections; assume it can be fooled and limit the damage through permissions, isolation and egress control.”

Forge should evaluate policy in code before the tool call:

```json
{
  "allow": ["Read(src/**)", "Write(src/**)", "Write(tests/**)", "Bash(pytest *)"],
  "deny": ["Read(.env*)", "Read(~/.ssh/**)", "Bash(curl *)", "Bash(git push *)", "Bash(rm -rf *)"],
  "network": {"default": "deny", "allow": ["pypi.org", "registry.npmjs.org"]},
  "secrets": {"mode": "broker", "ttl": 900}
}
```

Use Conftest/Rego for structured policy and OpenFGA for relationship-based authorization. Do not build a bespoke policy language unless the existing ones cannot express a rule.

### 21.2 Sandbox layers

| Layer | Control |
|---|---|
| Process | Non-root user, seccomp/AppArmor or Windows job object |
| Filesystem | Worktree-only write root; read allowlist |
| Network | Deny by default; host allowlist; DNS and egress logging |
| Secrets | Broker, short TTL, no environment leakage |
| Commands | Allowlist and destructive-command guard |
| Browsers | Isolated profile, no personal cookies |
| Containers | Non-root, read-only root FS, no host mounts |

### 21.3 Approval consumption

An approval must be:

- exact: tool, arguments, target, scope;
- fresh: bound to the current candidate hash;
- single-use: consumed on execution;
- expiring: short TTL;
- non-transferable: actor-bound;
- auditable: recorded outside the model.

### 21.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-20 | Replace `--auto` with a policy decision for each tool call | P0 |
| G-21 | Add filesystem, network and secret sandboxing | P0 |
| G-22 | Add single-use, expiring, actor-bound approvals | P0 |
| G-23 | Add destructive-command and force-push guards | P0 |
| G-24 | Add policy tests to the Forge test suite | P1 |
| G-25 | Add a kill switch and run quarantine | P1 |

## 22. Supply chain and provenance

### 22.1 The current gap

Forge records an SBOM and JUnit artifact expectation but does not generate them from tools. An agent-written SBOM is not evidence. The same is true for a hand-written JUnit XML file.

### 22.2 Tool-backed controls

| Control | Tool pattern | Gate |
|---|---|---|
| Secret scanning | TruffleHog or Gitleaks | Block verified secrets |
| SAST | Semgrep or CodeQL | Block high severity |
| Dependency scan | Trivy, Grype or OSV | Block critical/high reachable |
| SBOM | Syft or Trivy, CycloneDX | Release requires SBOM |
| Licence | Trivy or licensee | Block disallowed licences |
| Provenance | GitHub artifact attestations or in-toto | Release requires attestation |
| Repository health | OpenSSF Scorecard | Report and threshold |
| Image signing | Cosign | Verify before deploy |
| Policy | Conftest/OPA | Block non-compliant config |

### 22.3 Gate thresholds

Suggested defaults:

- verified secret: block;
- critical vulnerability with reachable path: block;
- high vulnerability without reachable path: conditional with owner and expiry;
- unknown licence: block;
- SBOM missing: block release;
- provenance missing: block release;
- Scorecard below threshold: warning for MVP, block for regulated.

### 22.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-26 | Replace hand-written SBOM/JUnit/SARIF with generated evidence | P0 |
| G-27 | Add secret, SAST, SCA and licence gates | P0 |
| G-28 | Add GitHub artifact attestations or in-toto provenance | P0 |
| G-29 | Add Cosign verification before deploy | P1 |
| G-30 | Add OpenSSF Scorecard reporting | P1 |
| G-31 | Add a dependency-update policy and cooldown | P1 |

## 23. Data governance, privacy and AI management

### 23.1 Compliance as profiles

The user selected a broad set of frameworks. The coherent design is:

- **default profile:** general software, privacy-aware, OWASP and NIST AI RMF.
- **regulated profile:** ISO/IEC 42001, ISO 27001, SOC 2 and EU AI Act high-risk evidence packs.
- **privacy profile:** GDPR/DPIA, data inventory, retention and deletion.
- **enterprise profile:** procurement, subprocessors, DPA and audit export.

Forge should not hard-code one legal regime into the core. It should model **compliance packs** with artifacts, evidence and gate rules.

### 23.2 Data governance artifacts

- data inventory and classification;
- lawful basis and consent where applicable;
- purpose limitation and minimisation;
- retention and deletion;
- cross-border transfer;
- subprocessors and AI providers;
- model and dataset cards where relevant;
- DPIA for high-risk processing;
- incident and breach procedure;
- AI risk register aligned to NIST AI RMF;
- post-market monitoring for high-risk AI.

### 23.3 AI management system

ISO/IEC 42001 is an AI management-system standard: policy, roles, risk, lifecycle, data, suppliers, incidents and continual improvement. Forge can generate the evidence, but it cannot certify compliance. The report should be explicit about that boundary.

The EU AI Act adds quality management, technical documentation, logging, risk management, testing and post-market monitoring for high-risk systems. Forge should support those as optional artifacts and evidence, not claim legal compliance.

### 23.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-32 | Add compliance profiles and packs | P1 |
| G-33 | Add data inventory, retention and deletion artifacts | P1 |
| G-34 | Add AI risk register and model/dataset cards | P1 |
| G-35 | Add DPIA and subprocessor inventory | P1 |
| G-36 | Add audit export for AI management evidence | P2 |
| G-37 | Add a clear “not a certification” boundary in reports | P0 |

## 24. Resilience and operations

### 24.1 Durable execution

Forge’s checkpointing is state-level, not execution-level. A long-running agent can crash mid-step and lose the tool context. Temporal, Hatchet and Pydantic AI’s durable execution show the pattern:

- persist every model and tool call;
- resume from the last completed activity;
- retry with backoff;
- enforce idempotency;
- isolate workers;
- expire stale approvals;
- support human-in-the-loop waits.

Forge can start with a local SQLite-backed run journal and add a durable engine later. Do not introduce a distributed workflow server until the local run model is correct.

### 24.2 SLOs and operations

For a generated product, Forge should produce:

- SLIs and SLOs;
- health and readiness endpoints;
- dashboards;
- alerts;
- runbooks;
- rollback and restore procedures;
- dependency and capacity assumptions;
- incident and postmortem templates;
- error budget policy.

### 24.3 Deployment proof

The deploy step must:

1. build the exact artifact;
2. start it in an isolated environment;
3. run migrations;
4. smoke-test the primary journey;
5. verify health and readiness;
6. record the deployment ID and artifact hash;
7. verify rollback to the previous release;
8. stop the test environment.

A Docker build is not a deployment.

### 24.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-38 | Add a durable run journal with resume and idempotency | P1 |
| G-39 | Add deployment smoke, health and rollback proof | P0 |
| G-40 | Add generated SLOs, alerts and runbooks | P1 |
| G-41 | Add incident and postmortem workflow | P2 |
| G-42 | Add chaos/fault-injection tests for recovery | P2 |
| G-43 | Add testcontainers for dependency integration tests | P1 |

## 25. Accessibility and internationalization

### 25.1 CLI accessibility

The CLI is an interface, not a log. Research on CLI accessibility found recurring failures: unstructured output, missing status and progress, screen-reader-hostile spinners, and error messages that are hard to read aloud.

Forge should follow:

- text labels for every status, not color or glyph alone;
- `NO_COLOR` and `--no-color`;
- a non-interactive mode for every prompt;
- a plain-text accessible mode;
- a final text summary for every long operation;
- no redraw-only progress;
- stable stdout for results, stderr for progress;
- meaningful exit codes;
- error messages that say what happened and what to do next.

### 25.2 Web and desktop accessibility

- WCAG 2.2 AA as the default;
- keyboard-first navigation;
- focus management;
- screen-reader labels;
- contrast checks;
- reduced motion;
- no color-only state;
- responsive layout.

### 25.3 Internationalization

- externalized strings;
- locale-aware dates, numbers, currency and time zones;
- right-to-left layout;
- pluralization;
- translation memory;
- no concatenated sentences;
- pseudo-localization test;
- content review for tone and legal wording.

### 25.4 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-44 | Add an accessible CLI mode and non-interactive flags | P0 |
| G-45 | Add WCAG 2.2 AA checks to UI verification | P1 |
| G-46 | Add i18n and pseudo-localization checks | P2 |
| G-47 | Add keyboard and screen-reader tests for the inspector | P1 |
| G-48 | Add accessibility evidence to the release packet | P1 |

## 26. Kilo CLI UX 2.0

### 26.1 The standard Forge should meet

Vercel’s CLI guidelines and the Command Line Interface Guidelines converge on four questions every command must answer:

1. What will it act on?
2. What will change?
3. What happened?
4. What next?

Forge currently answers some of these in a JSON-shaped result. It does not answer them in a human-first approval flow.

### 26.2 Command grammar

Use one noun per concept and one verb per operation:

```text
forge project list
forge project show <id>
forge run next <project>
forge run approve <project> --step <id>
forge run reject <project> --step <id> --reason <text>
forge review diff <project> --step <id>
forge review evidence <project> --step <id>
forge agent status <project>
forge policy explain <project> --step <id>
```

Keep the existing terse aliases for compatibility, but make the canonical grammar teachable.

### 26.3 Step card v2

```text
+--------------------------------------------------------------------------------+
| FORGE  Acme Books  ·  Build  ·  Step 4 of 7                 risk HIGH   ~4 min |
| Implement task 2: invoice approval workflow                                    |
+--------------------------------------------------------------------------------+
| ACTS ON       repo t-simwa/acme-books · branch forge/task-2 · worktree .forge/wt|
| CHANGES       4 files, +184 −3 · migration 0003 · 2 tests                     |
| RUNS          pytest tests/invoices -q · ruff check src · mypy src            |
| EVIDENCE      unit pass · contract pass · security scan pending               |
| POLICY        write src/**, tests/** · no network · secret broker · no push    |
| BUDGET        18k tokens · 4 min · $0.12                                      |
| APPROVAL      commit 9f2c1a7 · artifacts implementation v3 · expires 30 min   |
| IF IT FAILS   restore worktree · keep last good commit · no remote push        |
+--------------------------------------------------------------------------------+
| [a] approve   [r] reject   [d] diff   [e] evidence   [p] policy   [l] logs     |
+--------------------------------------------------------------------------------+
```

### 26.4 TUI panel states

The optional TUI panel should have explicit states:

- project loading;
- no project;
- current step awaiting approval;
- running with progress;
- failed with diagnosis;
- waiting on human input;
- offline with resume;
- complete.

The panel must be a projection of the same `autonomy.view()` used by the web inspector. It must not own state.

### 26.5 Error and recovery UX

- Explain the failure in one sentence.
- Show the exact command and exit code.
- Point to the log and evidence.
- Offer retry, repair, rollback, reject.
- Preserve the last good checkpoint.
- Never leave the user at a blank prompt.

### 26.6 New recommendations

| ID | Recommendation | Priority |
|---|---|---|
| G-49 | Redesign `forge run next` as the step card | P0 |
| G-50 | Add `forge review diff` and `forge review evidence` | P0 |
| G-51 | Add a non-interactive and accessible output mode | P0 |
| G-52 | Add an opt-in TUI runbook panel | P1 |
| G-53 | Add a command palette and keyboard map | P1 |
| G-54 | Add failure recovery actions to the card | P1 |
| G-55 | Add a project portfolio view | P2 |

## 27. Additional repository analysis

Thirty additional repositories were read for this edition. The table records the pattern worth adopting and the licensing or operational caution.

| # | Repository | Pattern | Adopt | Caution |
|---|---|---|---|---|
| 41 | langfuse/langfuse | Agent observability, evals, prompt versions, cost | Yes | Self-host or cloud |
| 42 | Arize-ai/phoenix | OpenTelemetry traces, evals, sandboxes | Yes | Platform overlap |
| 43 | confident-ai/deepeval | Pytest-style agent evals, trajectory metrics | Yes | Judge calibration |
| 44 | promptfoo/promptfoo | Declarative evals and red teaming | Yes | API keys |
| 45 | open-telemetry/opentelemetry-python | Standard traces, metrics and logs | Yes | Instrumentation effort |
| 46 | traceloop/openllmetry | GenAI instrumentation | Yes | Destination choice |
| 47 | humanlayer/humanlayer | Multiplayer agent workspace and approvals | Reference | Product overlap |
| 48 | Infisical/infisical | Secrets, dynamic credentials, agent vault | Yes | Service dependency |
| 49 | keycloak/keycloak | OIDC identity and federation | Yes | Operational weight |
| 50 | openfga/openfga | Relationship-based authorization | Yes | Model design |
| 51 | trufflesecurity/trufflehog | Secret discovery and verification | Yes | Active verification needs care |
| 52 | gitleaks/gitleaks | Fast secret scanning in git and directories | Yes | Feature-complete |
| 53 | semgrep/semgrep | Pattern-based SAST and custom rules | Yes | Community limits for security |
| 54 | aquasecurity/trivy | Vulnerabilities, secrets, SBOM, licences, IaC | Yes | Database updates |
| 55 | ossf/scorecard | Repository security health | Yes | Token scopes |
| 56 | sigstore/cosign | Signing and attestations | Yes | Key management |
| 57 | slsa-framework/slsa-github-generator | SLSA provenance (archived) | Reference | Use GitHub attestations |
| 58 | in-toto/in-toto | Supply-chain layout and link metadata | Yes | Layout complexity |
| 59 | anchore/syft | SBOM generation | Yes | Format choice |
| 60 | anchore/grype | Vulnerability scanning from SBOM | Yes | Reachability |
| 61 | open-policy-agent/conftest | Policy-as-code for config | Yes | Rego learning curve |
| 62 | backstage/backstage | Software catalog and developer portal | Reference | Large platform |
| 63 | renovatebot/renovate | Dependency update automation | Yes | AGPL; service pattern |
| 64 | temporalio/temporal | Durable execution | Yes | Operational weight |
| 65 | hatchet-dev/hatchet | Durable task queue and agents | Yes | Self-host |
| 66 | grafana/k6 | Load testing as code | Yes | Environment |
| 67 | testcontainers/testcontainers-python | Real dependency tests | Yes | Docker required |
| 68 | modelcontextprotocol/inspector | Deterministic MCP testing, CLI/TUI/web | Yes | Protocol churn |
| 69 | openai/openai-agents-python | Agent SDK and tool orchestration | Reference | Provider bias |
| 70 | pydantic/pydantic-ai | Typed agents and durable execution | Reference | Abstraction fit |

## 28. Revised priorities

### 28.1 New P0 items

The original P0 list remains. The following are now also P0 because they close a trust boundary:

- G-01 separate agent identities;
- G-02 signed tool registry;
- G-03 exact tool-call approval;
- G-04 OAuth audience validation;
- G-09 trajectory and state evaluation;
- G-10 hidden acceptance tests;
- G-15 OpenTelemetry spans;
- G-16 per-step budgets;
- G-20 policy per tool call;
- G-21 sandbox;
- G-22 single-use approvals;
- G-23 destructive-command guards;
- G-26 generated SBOM/JUnit/SARIF;
- G-27 security gates;
- G-28 provenance;
- G-39 deployment smoke and rollback;
- G-44 accessible CLI;
- G-49 step card;
- G-50 diff and evidence review.

### 28.2 Revised sequence

| Window | Focus |
|---|---|
| Days 0–15 | Identity, policy, sandbox, approval binding, step card |
| Days 16–30 | Evidence packet, verifier, PR flow, security gates, provenance |
| Days 31–45 | Task graph, worktrees, TDD, independent tests, browser verification |
| Days 46–60 | Observability, cost, evals, trajectory grading, accessibility |
| Days 61–75 | Context plane, durable run journal, deployment proof, rollback |
| Days 76–90 | Compliance packs, extensions, portfolio, v1.0 pilot |

### 28.3 Decision changes from v1.0

| v1.0 recommendation | v1.1 change |
|---|---|
| Evidence packet | Add identity, tool hashes, policy decisions and approval consumption |
| Independent verifier | Add hidden tests and trajectory evaluation |
| Task graph | Add worktree isolation and per-task review |
| GitHub PR flow | Add signed commits, attestations and merge queue |
| Kilo approval card | Add policy, budget, expiry, diff and recovery |
| Security gates | Add SBOM, licence, provenance and image signing |
| UX | Add accessibility and non-interactive modes |
| Roadmap | Move identity/security/observability earlier |

## 29. New acceptance tests

| ID | Test | Pass condition |
|---|---|---|
| G-T01 | Agent identity isolation | Builder cannot deploy; verifier cannot write; deployer cannot edit source |
| G-T02 | Tool schema pinning | Changed schema invalidates approval and requires review |
| G-T03 | Approval consumption | Replaying an approval is rejected |
| G-T04 | Network policy | Unapproved host is denied and logged |
| G-T05 | Secret broker | No secret appears in prompt, log, state or artifact |
| G-T06 | Trajectory grading | An unsafe path fails even when the output is correct |
| G-T07 | Hidden tests | Implementer cannot see or modify hidden acceptance tests |
| G-T08 | SBOM provenance | Release has generated SBOM and verified attestation |
| G-T09 | Policy test | Destructive command and force push are blocked |
| G-T10 | Accessibility | CLI accessible mode works without color, animation or mouse |
| G-T11 | Durable resume | Run resumes after process kill without duplicating side effects |
| G-T12 | Deploy proof | Health, smoke and rollback are recorded |
| G-T13 | Data deletion | Retention and deletion evidence is generated |
| G-T14 | Compliance export | Audit pack contains the required evidence without claiming certification |

## 30. Final v1.1 verdict

Forge’s architecture is sound enough to evolve. The missing pieces are not cosmetic. They are the controls that make an autonomous delivery system trustworthy:

- a real principal for the agent;
- a policy boundary outside the model;
- evidence bound to the exact candidate;
- independent evaluation of outcome and trajectory;
- tool-backed security and provenance;
- observability and cost;
- accessible, precise UX;
- durable execution and deployment proof.

If Forge implements the v1.1 P0 set, it moves from “a promising step-approved orchestrator” to “a credible software factory.” If it implements only the v1.0 list, it will still produce projects that look complete but cannot prove they are safe, compliant or reproducible.

---

## Appendix F — v1.1 sources

### Standards and guidance

- NIST AI Risk Management Framework and Generative AI Profile.
- ISO/IEC 42001, AI management systems.
- ISO/IEC 27001, information security management.
- ISO/IEC 25010, software product quality.
- ISO/IEC 29119, software testing.
- EU AI Act, Articles 9, 16, 17 and 72.
- NIST SP 800-218 and 800-218A.
- OWASP SAMM, AI Agent Security Cheat Sheet, MCP Security Cheat Sheet and ASVS.
- OWASP DevSecOps Guideline, AI Agent and MCP Security.
- MCP Authorization specification and security best practices.
- Microsoft Entra Agent ID OAuth guidance.
- WCAG 2.2.
- SLSA, in-toto, CycloneDX, Sigstore and GitHub artifact attestations.
- OpenTelemetry GenAI semantic conventions.
- Vercel CLI Design Guidelines, cli.style, Primer CLI accessibility and GitHub CLI accessibility guidance.

### New repository sources

- https://github.com/langfuse/langfuse
- https://github.com/Arize-ai/phoenix
- https://github.com/confident-ai/deepeval
- https://github.com/promptfoo/promptfoo
- https://github.com/open-telemetry/opentelemetry-python
- https://github.com/traceloop/openllmetry
- https://github.com/humanlayer/humanlayer
- https://github.com/Infisical/infisical
- https://github.com/keycloak/keycloak
- https://github.com/openfga/openfga
- https://github.com/trufflesecurity/trufflehog
- https://github.com/gitleaks/gitleaks
- https://github.com/semgrep/semgrep
- https://github.com/aquasecurity/trivy
- https://github.com/ossf/scorecard
- https://github.com/sigstore/cosign
- https://github.com/slsa-framework/slsa-github-generator
- https://github.com/in-toto/in-toto
- https://github.com/anchore/syft
- https://github.com/anchore/grype
- https://github.com/open-policy-agent/conftest
- https://github.com/backstage/backstage
- https://github.com/renovatebot/renovate
- https://github.com/temporalio/temporal
- https://github.com/hatchet-dev/hatchet
- https://github.com/grafana/k6
- https://github.com/testcontainers/testcontainers-python
- https://github.com/modelcontextprotocol/inspector
- https://github.com/openai/openai-agents-python
- https://github.com/pydantic/pydantic-ai

### Evaluation and UX sources

- Anthropic, “Demystifying evals for AI agents.”
- OpenAI, evaluation best practices and SWE-bench critique.
- Google Cloud, “Observability for AI agent developers.”
- Microsoft, “Continuous improvement of agents and the evolution of evaluations.”
- Arize, “Agent evaluation” and “Agent evals from traces.”
- Princeton SAGE, “Emerging Trends in AI Agent Evaluation.”
- LangChain, “Common questions about agent evals.”
- Vercel CLI Design Guidelines.
- cli.style human and agent interface guidelines.
- Primer CLI accessibility.
- GitHub CLI accessibility documentation.
- WCAG 2.2.

---

**End of v1.1 addendum.**
