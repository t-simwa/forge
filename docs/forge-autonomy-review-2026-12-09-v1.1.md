# Forge Autonomous Delivery Review

**From a step-approved control plane to a professional software factory**

Version 1.1 · 9 December 2026

Prepared for Ted Simwa

---

## Document control

| Item | Value |
|---|---|
| Subject | Forge 0.3.0 and its Kilo CLI integration |
| Scope | Architecture, autonomy, verification, security, delivery, operations and UX |
| Evidence | Local code audit, 22 passing tests, 40-repository deep dive, 500-repository screen, current industry guidance |
| Audience | Founder, senior engineer and implementation partner |
| Decision requested | Approve a 30/60/90 plan and a v1.0 target architecture |

---

## 1. Executive summary

Forge has crossed an important line. It is no longer a prompt collection or a document generator. It is a working control plane that can:

- hold a project state across sessions;
- present a stage-gated lifecycle;
- ask for cited research before decisions;
- record decisions and artifacts;
- run a step-approved autonomous runbook;
- invoke a coding agent or a manual executor;
- create a private GitHub repository;
- generate CI and Docker baselines;
- run validation and record evidence;
- release, and inspect the project in a web or desktop UI.

That is a real foundation. It is not yet the product described in the goal: a system that can produce a complete software product to a professional standard, end to end, with the same rigour a senior team applies.

The central gap is not “more autonomy.” It is **independence and specificity**:

1. The agent that writes the code also writes the tests and often judges the result.
2. Evidence is recorded, but it is not tightly bound to a commit, an artifact hash and an approval.
3. The implementation step is one large prompt, not a task graph executed in isolated worktrees with TDD and review.
4. The GitHub path pushes directly and relies on an admin bypass, rather than shipping through reviewed pull requests.
5. Security, accessibility, performance, mutation testing, SBOM and provenance are mostly artifact expectations, not tool-backed gates.
6. The agent has no structural context plane: no code graph, no live documentation, no impact analysis and no durable handoff.
7. The Kilo CLI UX is still “run a command and read a JSON-shaped result,” not an approval workstation.

The recommended direction is a **five-plane Forge**:

| Plane | Responsibility |
|---|---|
| Control | Project, stage, runbook, policy, approvals and checkpointing |
| Context | Code graph, docs, decisions, memory and handoff |
| Execution | Task graph, worktrees, agents, tools and sandboxes |
| Verification | Independent tests, review, security, contract, browser and performance evidence |
| Delivery | PRs, CI, provenance, release, deploy and operations |

The 30/60/90 plan in Section 11 turns this into a sequence. The v1.0 exit condition is simple: **Forge can take three different pilot products from idea to a reviewed, evidenced, deployable release without the human having to rescue the process.**

---


### 1.1 What v1.1 adds

The v1.0 review focused on the control plane, the runbook, evidence gates and the first delivery path. The v1.1 research adds the controls that determine whether an autonomous software factory is trustworthy:

- a distinct identity and least-privilege policy for every agent;
- a signed tool registry and exact tool-call approval;
- trajectory, state and recovery evaluation, not only output tests;
- OpenTelemetry observability, cost and FinOps;
- policy-as-code, sandboxing and single-use approvals;
- generated SBOM, provenance, SAST, SCA and image signing;
- data governance, AI management and configurable compliance packs;
- durable execution, deployment proof and rollback;
- accessible CLI and i18n requirements;
- a step-card UX that shows the action, diff, evidence, policy, budget and recovery path.

The original P0 list remains valid. The new P0 items are the identity, policy, evaluation, observability, supply-chain, deployment and accessible-UX controls in Part II.

### 1.2 v1.1 changelog

- Added Part II with sections 17–30 and Appendix F.
- Added 30 new repository analyses, for a total of 70.
- Added agent identity, MCP security, tool registry, OAuth audience and revocation.
- Added trajectory, state and recovery evaluation, hidden tests and judge calibration.
- Added OpenTelemetry, cost, FinOps, policy-as-code, sandbox and durable execution.
- Added SBOM, provenance, SAST, SCA, licence and image-signing gates.
- Added data governance, AI management, privacy and compliance packs.
- Added accessibility, internationalization and CLI UX 2.0.
- Revised the 30/60/90 sequence and added 14 new acceptance tests.

## 2. Method and evidence

### 2.1 Local audit

The review inspected the Forge repository at `D:\Projects\forge`:

| Measure | Value |
|---|---|
| Python source | 26 modules, approximately 6,328 lines |
| Tests | 22 passing |
| Lifecycle | 16 stages, 16 gates, four profiles |
| State | JSON project state, hash-chained event log, checkpoints |
| Runbook | 11 step kinds, step approval, three repair attempts |
| Delivery | private GitHub repository creation, stack-aware CI, Docker baseline |
| Interfaces | CLI, web inspector, pywebview desktop |

The audit focused on the actual behaviour of `autonomy.py`, `agent.py`, `github.py`, `artifacts.py`, `delivery.py`, `toolchain.py`, `stacks.py`, `ui.py` and `cli.py`, not only the documentation.

### 2.2 External benchmark

The review then examined:

- the local SDD Engine (27 playbooks, 214 gated stages, extension/preset/overlay model);
- Superpowers (MIT), Matt Pocock’s skills (MIT), Anthropic’s Agent Skills, GitHub Spec Kit, OpenSpec;
- n8n (Sustainable Use License), Ponytail (MIT), gstack, Open Code Review, Cloudflare’s security-audit skill, Strix;
- Graphify, Context7, codebase-memory-mcp, Headroom, Playwright, Chrome DevTools MCP and Cypress;
- Dify, CrewAI, DeerFlow, herdr and LiteLLM;
- Sentry, Prometheus, Plane and the FastAPI full-stack template;
- the 500-repository landscape in `D:\Projects\trending-github-projects\repo-landscape-2026`.

Forty repositories received a structured read; all 500 were screened by category, description, relevance score and adoption risk. The full shortlist is in Appendix A.

### 2.3 Industry guidance

The recommendations are aligned with:

- NIST SSDF and its generative-AI community profile;
- OWASP SAMM guidance for AI-assisted development;
- OWASP’s AI Agent Security Cheat Sheet;
- AWS guidance on secure AI-generated code and agent autonomy;
- Microsoft’s agentic software delivery primitives and agent operational standards;
- Home Office and Australian government guidance on AI-assisted engineering and agentic AI;
- SLSA, CycloneDX, CISA’s 2026 SBOM minimum elements and GitHub artifact attestations;
- OpenTelemetry GenAI semantic conventions for agent traces;
- current agent-evaluation practice from Anthropic, OpenAI, Google and LangChain.

The key conclusion from that body of work is consistent: **generation and acceptance must be separated, approvals must be bound to the exact artifact and action, and deterministic checks must sit underneath any model-based judgement.**

---

## 3. What Forge does today

### 3.1 Current architecture

```text
+------------------------------ Kilo CLI / Web / Desktop ------------------------------+
|  /forge command          forge CLI              web inspector        desktop window  |
+------------------------------------+-------------------------------------------------+
                                     |
                         +-----------v-----------+
                         |       Forge state     |
                         | project.json          |
                         | events.jsonl          |
                         | checkpoints           |
                         | artifact registry     |
                         | autonomy runbook      |
                         +-----------+-----------+
                                     |
       +-----------------------------+-----------------------------+
       |                             |                             |
+------v------+              +-------v-------+             +-------v-------+
| Lifecycle   |              | Research and  |             | Delivery      |
| 16 stages   |              | questions     |             | plan/tasks    |
| gates       |              | recommendations|            | evidence      |
+------+------+              +-------+-------+             +-------+-------+
       |                             |                             |
       +-----------------------------+-----------------------------+
                                     |
                         +-----------v-----------+
                         |  Autonomy runbook     |
                         |  research             |
                         |  questions            |
                         |  implementation       |
                         |  artifacts            |
                         |  repository / CI      |
                         |  publish / deploy     |
                         |  evidence / gate      |
                         |  advance              |
                         +-----+-----------+-----+
                               |           |
                    +----------v--+     +--v-----------+
                    | Kilo agent  |     | Toolchain    |
                    | or manual   |     | git, gh,     |
                    | executor    |     | pytest, npm, |
                    |             |     | Docker       |
                    +-------------+     +--------------+
```

### 3.2 The lifecycle

Forge defines 16 stages:

| # | Stage | Main question | Gate |
|---|---|---|---|
| 1 | Intake | What is being built and why? | G0 |
| 2 | Opportunity | Is the problem real and valuable? | G1 |
| 3 | Users | Who has the job and what constraints exist? | G2 |
| 4 | Feasibility | Can we build and operate it lawfully? | G3 |
| 5 | Business case | Is the value worth the cost? | G4 |
| 6 | Constitution | What standards govern the work? | G5 |
| 7 | Requirements | What must be true, testably? | G6 |
| 8 | Architecture | What boundaries and decisions shape the system? | G7 |
| 9 | Security | What can go wrong and how is it controlled? | G8 |
| 10 | Data | What data, contracts and migrations exist? | G9 |
| 11 | Plan | How will the work be delivered? | G10 |
| 12 | Build | Does the real implementation exist? | G11 |
| 13 | Verification | Does it meet the specification? | G12 |
| 14 | Production | Can it be operated safely? | G13 |
| 15 | Release | Can the exact verified artifact ship? | G14 |
| 16 | Operate | Is it measured, supported and improved? | G15 |

The four profiles are prototype, product, regulated and brownfield. Every profile uses the same artifacts and gates; the prototype profile skips some stages.

### 3.3 The step-approved runbook

The runbook is the most important recent addition. Each stage is decomposed into:

1. Research
2. Questions
3. Implementation (build only)
4. Artifacts
5. Repository (plan only)
6. CI (build only)
7. Publish (release only)
8. Deploy (operate only)
9. Evidence
10. Gate
11. Advance

Each step has a status, an approval record, attempts, a workspace and a result. The current runbook uses an approval-per-step model. A rejected step pauses the project; a failed agent step gets up to three repair attempts.

The executor is the installed Kilo CLI by default. It writes a prompt into `.forge/autonomy/<step-id>/prompt.md`, runs the agent in the project root, captures the log and validates expected outputs. Manual mode writes the prompt without launching an agent.

### 3.4 State, artifacts and evidence

Forge stores:

- `project.json` — current state;
- `events.jsonl` — a hash-chained event history;
- `state/checkpoints/` — resume points;
- `artifact-registry.json` — immutable artifact versions with SHA-256 hashes;
- `.forge/artifacts/` — source and rendered artifacts;
- `.forge/evidence/` — validation receipts;
- `.forge/autonomy/` — step prompts, logs and agent outputs;
- `.forge/docs/` — the generated dossier.

An artifact must validate and be approved. A gate requires approved stage artifacts and at least one evidence record. The build gate additionally requires completed delivery tasks, task evidence and real source files.

### 3.5 GitHub, CI and deployment

The repository step can:

- initialise git;
- scan for secrets;
- create a private GitHub repository;
- push the baseline;
- apply a default-branch ruleset;
- require a `verify` status check;
- enable secret scanning, push protection and Dependabot.

The CI step writes a stack-aware workflow, a Dockerfile, ignore files and a minimal README, then pushes. The release step creates a tag and a GitHub release. The deploy step builds a local Docker image when Docker is available; otherwise it records an explicit skip.

### 3.6 Interfaces

- CLI: `forge run`, `forge validate`, `forge github`, `forge stack`, `forge artifact`, `forge serve`, `forge desktop`.
- Web inspector: project switcher, stage rail, research/questions/evidence, artifact tab, approve/reject controls.
- Desktop: pywebview window over the same local inspector.

The Kilo TUI panel was removed. The current Kilo experience is the `/forge` command protocol plus the CLI; the web and desktop inspectors are the visual surfaces.

### 3.7 What is genuinely strong

| Strength | Why it matters |
|---|---|
| Real state, not chat memory | Projects resume in a fresh session |
| Research-first questions | Decisions have sources, not vibes |
| Artifact contracts | Documents are typed, validated and versioned |
| Hard gates | A stage cannot pass just because an agent says so |
| Step approval | The human can stop before consequential actions |
| Stack detection | Validation and CI are not one-size-fits-all |
| Private repository automation | Delivery reaches real source control |
| Web and desktop inspectors | State is visible without reading JSON |
| Explicit failure handling | Skipped deployment is recorded, not faked |
| Tests and CI | The control plane itself is engineered |

---

## 4. Current-state audit

### 4.1 The main finding

Forge is a strong **process control plane** with a credible **runbook**, but it is not yet a strong **product factory**. The difference is not the number of stages. It is the independence and specificity of the work inside a stage.

The current implementation can:

- ask for research;
- record answers;
- ask an agent to implement;
- run the stack’s tests;
- write and validate artifacts;
- gate and advance.

It cannot yet guarantee that:

- the implementation was driven by failing tests written from the specification;
- a second, independent reviewer checked the code against the spec;
- the evidence was produced from the exact commit and artifact being approved;
- the security tests attacked the running application rather than only scanning source;
- the release came from a protected pull request with provenance;
- the user saw a meaningful approval receipt rather than a step title.

### 4.2 Audit findings by severity

| ID | Finding | Severity | Why it matters |
|---|---|---|---|
| A-01 | Agent writes code, tests and often the verification narrative | Critical | Self-assessment can pass a flawed implementation |
| A-02 | Approval is not bound to commit, artifact hashes, environment and command set | Critical | Approval can become stale or cover a different artifact |
| A-03 | Implementation is one large prompt, not a task graph with TDD and per-task review | Critical | Large prompts drift, omit tasks and hide defects |
| A-04 | No independent verifier or separate model for review | Critical | The same assumptions shape generation and acceptance |
| A-05 | GitHub flow uses direct pushes and an admin bypass | High | Branch protection does not actually govern Forge’s own changes |
| A-06 | Evidence is command output hashes, not a full evidence packet | High | A gate cannot prove what commit, artifact or environment passed |
| A-07 | No SAST, SCA, license, SBOM, mutation, accessibility or performance gate | High | “Verification” is mostly unit tests and lint |
| A-08 | No code graph, impact analysis or live documentation context | High | Agents re-read files and miss cross-repo effects |
| A-09 | No sandbox or fine-grained capability policy for the agent | High | `--auto` plus broad tools is excessive agency |
| A-10 | No run observability, token/cost accounting or evaluation harness | High | Failures are hard to diagnose and regressions are invisible |
| A-11 | No explicit UX/service-design stage | High | Usability, accessibility and empty/error states are not first-class |
| A-12 | Artifacts include SBOM/JUnit/SARIF expectations but tools do not generate them | High | Agents can write plausible files that are not real evidence |
| A-13 | Deployment builds an image but does not run, health-check, smoke-test or roll back | High | “Deploy” is not a deployment |
| A-14 | No PR-based delivery, merge queue, signed commits or release attestations | High | The release path is weaker than the build path |
| A-15 | The workers setting is persisted but implementation is serial | Medium | The chosen 2–3 worker model is not realized |
| A-16 | Kilo UX offers no step card, diff preview, evidence receipt or approval explanation | Medium | Approval fatigue and rubber-stamping are likely |
| A-17 | Artifact authoring is prompt-led, not tool-led | Medium | OpenAPI, JUnit, SBOM and SARIF should be generated from real systems |
| A-18 | No brownfield baseline, migration, compatibility or rollback plan | Medium | The engine is strongest on greenfield |
| A-19 | No extension/preset/overlay/catalog system | Medium | Every process change requires core code |
| A-20 | State is rich but not queryable across projects | Medium | Portfolio-level delivery intelligence is absent |

### 4.3 What this means in practice

A typical current run can produce a project that looks complete:

- the research file exists;
- the questions are answered;
- the artifacts are approved;
- the tests pass;
- the repository exists;
- the release is tagged.

The same run can still fail the professional test because:

- the tests may only assert what the implementation happens to do;
- the architecture may not match the actual code;
- the OpenAPI contract may be invented rather than generated;
- the SBOM may be a hand-written placeholder;
- the approval may have been granted before the last code change;
- the branch may have bypassed the required review;
- the deployment may never have served a request.

Forge must move from **artifact existence** to **artifact and behaviour truth**.

---

## 5. What industry professionals actually do

The following is not a generic SDLC list. It is the set of practices that materially change product outcomes and that Forge should encode.

### 5.1 Discovery and validation

Professionals do not start with a feature list. They establish:

- the target customer and the job to be done;
- the evidence that the problem is real;
- the alternatives, including doing nothing;
- the riskiest desirability, viability, feasibility and usability assumptions;
- a go, continue or kill decision with an owner.

Forge has intake, opportunity, users and business-case stages. The missing piece is an explicit **evidence quality gate**: interviews, sample, method, market sizing assumptions and a decision record. The artifact contracts exist, but the engine does not test whether the evidence is sufficient.

### 5.2 Requirements and specification

Professionals convert intent into:

- testable acceptance criteria;
- non-goals and edge cases;
- error and recovery behaviour;
- measurable quality attributes;
- traceability from requirement to design, test and release.

Forge derives EARS-style requirements and properties. The gap is that the derived requirements are mostly generated from answers and can be shallow. The specification must be reviewed against the research and the user journeys, and the acceptance criteria must be executable.

### 5.3 Experience and service design

Professionals design:

- the critical journey and information architecture;
- empty, loading, error and recovery states;
- accessibility requirements and keyboard behaviour;
- the service blueprint, including human handoffs and support;
- usability tests with representative users.

Forge has no explicit UX stage. This is a major omission for any product with a human interface. The sdd-engine product playbook includes a dedicated experience and service design gate; Forge should adopt that model.

### 5.4 Architecture

Professionals document:

- context, containers, components and data flow;
- decisions and alternatives;
- failure modes, capacity and cost;
- security, privacy and operability requirements;
- build/buy and dependency choices.

Forge has an architecture artifact and ADR expectations. The gap is that the architecture is not checked against the code. A code graph and an architecture-invariant check would turn the document into a live constraint.

### 5.5 Security and privacy

Professionals use:

- data classification and lawful basis;
- threat modelling with assets, actors and abuse cases;
- ASVS or equivalent requirements;
- secret scanning, SAST, SCA and IaC scanning;
- dependency provenance and SBOM;
- independent validation of security findings.

Forge has a threat-model artifact. It does not yet run the deterministic controls, and its gate can pass on a model-written document alone. The security-audit and Open Code Review patterns show the right shape: isolated agents, coverage ledgers, candidate validation and independent record verification.

### 5.6 Build

Professionals work in small, independently testable increments:

- a failing test first;
- minimal implementation;
- refactor while green;
- review after each task;
- isolated worktrees or branches;
- frequent commits;
- a ledger that survives context loss.

Superpowers is the clearest public expression of this discipline. Forge currently asks for one implementation and then checks the whole stack. That is faster to build but weaker as a quality system.

### 5.7 Verification

Professionals separate:

- deterministic checks: compile, unit, integration, contract, static analysis, dependency, policy;
- behavioural checks: end-to-end, browser, accessibility, performance, load;
- semantic review: does the implementation match the specification?
- provenance: was the artifact built from the reviewed source?

The agent that generated the change should not be the only authority declaring it correct. This is the single most important change for Forge.

### 5.8 Release and operations

Professionals require:

- a release candidate from a protected branch;
- immutable artifact identity and provenance;
- SBOM and attestations;
- deployment, migration and rollback rehearsal;
- health checks and smoke tests;
- SLOs, alerts, runbooks, on-call and incident review.

Forge has release notes and a manifest artifact, but the release step tags the working tree and the deploy step builds an image. It does not yet prove the exact artifact served traffic.

### 5.9 Human oversight

The evidence is clear that approving every action creates fatigue. Anthropic reported that users approved roughly 93% of permission prompts; AWS warns that routing every action through review produces rubber stamps. The right design is risk-tiered approval, with enough context to make the decision meaningful.

Forge’s current every-step model is a good default for a new autonomy product, but it must show the actual action, the diff, the artifact hashes, the environment, the expected effect and the rollback path. A button labelled “Approve & execute” is not oversight.

---

## 6. External project analysis

### 6.1 Summary table

| Project | Licence | Pattern worth adopting | What not to copy |
|---|---|---|---|
| SDD Engine | MIT | Playbooks, stage library, gates, extension/preset/overlay/catalog, explicit exit codes | Its enormous surface area and mode sprawl |
| Superpowers | MIT | Brainstorm → worktree → plan → TDD → subagent execution → two-stage review → verification | Its assumption that subagents are always available |
| Matt Pocock skills | MIT | Small composable skills, user vs model invocation, grilling, two-axis code review, handoff | Skill sprawl without a registry |
| Anthropic skills | Open standard / mixed | `SKILL.md`, progressive disclosure, scripts/references/assets, allowed-tools | Treating a skill as a substitute for a gate |
| GitHub Spec Kit | MIT | Spec → clarify → plan → tasks → implement → converge; extensions/workflows/overlays | Ceremony without independent verification |
| OpenSpec | MIT | Brownfield delta specs, change folders, proposal/specs/design/tasks | Loosening gates too far for regulated work |
| n8n | Sustainable Use | Node catalog, credentials vault, retries, queue, human approval, observability | Visual-canvas scope; source is not OSI |
| Ponytail | MIT | Minimal sufficient code, test risky logic, shortcut debt ledger, review/audit | A single prompt as the whole quality system |
| gstack | MIT | Partner review, diff review, browser QA, destructive-command guard, PR evidence | Assuming one agent host |
| Open Code Review | Apache-2.0 | Deterministic pipeline + LLM review, isolated sub-agents, line-level findings | Vendor-specific provider assumptions |
| Cloudflare security-audit | Check repository | Recon → hunt → validate → independent record verification → coverage ledger | Running without an OS sandbox |
| Strix | Check repository | Dynamic exploitation and proof-of-concept validation | Uncontrolled pentesting against production |
| Graphify | Check repository | Deterministic AST graph, explained edges, impact analysis, PR triage | Treating inferred edges as facts |
| Context7 | Check repository | Version-specific documentation retrieval | Untrusted docs entering context without provenance |
| codebase-memory-mcp | Check repository | Local code graph, change-aware test selection, coverage tiers | Large graph without freshness checks |
| Headroom | Check repository | Tool-output and log compression, local processing | Compression that loses fatal lines |
| Playwright | Apache-2.0 | Real browser, accessibility tree, trace viewer, CLI for agents | Browser tests without a running app |
| Chrome DevTools MCP | Apache-2.0 | Performance traces, network, console, screenshots | Broad browser control without isolation |
| Cypress | MIT | Real-browser test runs, failure replay, AI agent tap | Test suite that only asserts implementation details |
| Dify | Apache-2.0 with additional terms | Workflow/RAG/agent platform, observability integrations, marketplace | Full platform scope |
| CrewAI | MIT | Agents, tasks, crews, flows, structured outputs, checkpointing | Role-play agents without deterministic gates |
| DeerFlow | MIT | Long-horizon harness, sandbox, memory, subagents, message gateway | Heavy runtime for a local CLI tool |
| herdr | Apache-2.0 | Agent-native runtime, panes, socket API, blocking coordination | Terminal-runtime scope |
| LiteLLM | MIT | Provider gateway, cost tracking, routing, guardrails | A hard dependency on one gateway |
| Sentry | Functional Source / BSL | Error tracking, traces, release health | Vendor lock-in |
| Prometheus | Apache-2.0 | Metrics, alerting, SLOs | Running a full monitoring stack locally |
| Plane | AGPL-3.0 | Issue/task UX, views, cycles, triage | Copyleft code reuse in Forge |
| FastAPI template | MIT | Full-stack scaffold, Playwright, Docker Compose, generated client | Treating a template as a product |

### 6.2 SDD Engine

The local SDD Engine is the closest architectural sibling. Its strongest ideas are:

- a **playbook catalog** of 27 workflows and 214 gated stages;
- a **stage library** that composes workflows rather than hard-coding them;
- **extension, preset, overlay, bundle and catalog** layers with precedence rules;
- explicit **exit codes** for paused gates, pending agent steps and shell approval;
- a rule that hooks are prompts and shell steps require per-run approval;
- portable workflow and mode documents;
- a plan-execution loop with daily, weekly and monthly reviews, evidence and metrics.

Forge should adopt the composition model, not the entire surface. A useful target is:

- `playbooks/` for lifecycle variants;
- `stages/` for reusable stage definitions;
- `extensions/` for optional capabilities;
- `presets/` for regulated, lean and prototype variants;
- `overlays/` for project-specific changes;
- a catalog with validation and signatures.

The SDD Engine also demonstrates the value of **explicit contract documents** for modes: what a mode may read, write and execute. Forge needs the same for step kinds.

### 6.3 Superpowers

Superpowers is the strongest public description of the **implementation discipline** Forge lacks:

1. Brainstorm and agree the design before code.
2. Create an isolated worktree and verify a clean baseline.
3. Write a plan with exact files, interfaces, test code and commands.
4. Execute one fresh subagent per task with two-stage review: spec compliance, then code quality.
5. Enforce RED-GREEN-REFACTOR.
6. Review after each task; critical findings block.
7. Verify before any completion claim.
8. Finish the branch through an explicit merge/PR/keep/discard decision.

Forge should not copy the subagent requirement; the local environment forbids subagents unless requested. It should copy the **task loop, worktree isolation, TDD evidence and review gates**. The task prompt can be executed by one Kilo agent per task, sequentially or in a bounded worker pool.

### 6.4 Matt Pocock skills

The important distinction is **user-invoked orchestration skills** versus **model-invoked discipline skills**. Forge currently has commands and stages but no clean separation between “the user asked for a process” and “the agent needs a reusable discipline.”

Useful skills to adapt:

- `grill-me` / `grilling`: relentless clarification of a plan or design.
- `code-review`: two-axis review of standards and spec, preferably by independent reviewers.
- `triage`: issue state machine with roles.
- `improve-codebase-architecture`: survey deepening opportunities and produce a report.
- `wizard`: generate an interactive runbook for human-only steps such as credentials and infrastructure.
- `handoff`: compact context into a document another agent can resume from.

These map naturally to Forge commands:

- `forge grill`
- `forge review`
- `forge triage`
- `forge architecture-review`
- `forge wizard`
- `forge handoff`

### 6.5 Anthropic Agent Skills

The Agent Skills standard is a lightweight, portable format: a directory with `SKILL.md`, optional metadata, scripts, references and assets. The critical design idea is **progressive disclosure**: metadata is loaded at startup, instructions only when activated, resources only when needed.

Forge should:

- ship its step playbooks as standard skills;
- keep each `SKILL.md` under 500 lines and move detail into references;
- declare `allowed-tools` per skill;
- add a skill validation command;
- add skill evaluations using the same golden projects as the engine.

This would let Forge’s process knowledge travel across Kilo, Claude Code, Codex and other skill-aware hosts.

### 6.6 GitHub Spec Kit and OpenSpec

Spec Kit contributes the clearest **spec → clarify → plan → tasks → implement → converge** loop, plus extensions, presets, workflows, overlays, bundles and catalogs. OpenSpec contributes **brownfield delta specs**: proposal, specs, design and tasks per change, with added/modified/removed markers.

Forge already has a canonical spec and Spec Kit/OpenSpec export. The next step is to make the spec a **live input to verification**:

- each requirement maps to at least one test;
- each test maps to evidence;
- each change maps to a delta spec;
- convergence checks that the code and spec agree.

### 6.7 n8n

n8n’s lessons are architectural, not visual:

- a node/connector catalog with typed inputs and credentials;
- retries, queues, error workflows and execution history;
- human approval nodes;
- audit trails and observability;
- self-hosting and provider flexibility.

Forge does not need a canvas. It needs the **node catalog discipline**: every tool invocation should be a typed node with a schema, permissions, timeout, retry policy and evidence output. That is the difference between a prompt and an execution engine.

Do not copy n8n source: the Sustainable Use License is not an OSI licence and would contaminate a permissive Forge distribution.

### 6.8 Ponytail

Ponytail’s contribution is a **minimalism ladder**:

1. Does this need to exist?
2. Is it already in the codebase?
3. Does the standard library do it?
4. Is there a native platform feature?
5. Is there an installed dependency?
6. Can it be one line?
7. Only then write the minimum that works.

It also requires one small test for logic with a branch, loop, parser, money or security, and records deliberate shortcuts in a debt ledger.

Forge should add this as a **design and review rubric**, not a global instruction. The implementation prompt should ask the agent to justify any new dependency, abstraction or file. The review gate should flag unnecessary code and untested risky logic. Ponytail’s benchmark claims are vendor-published and should be treated as a lead, not independent proof.

### 6.9 gstack, Open Code Review, security-audit and Strix

These projects converge on a strong pattern:

- a partner/design review before code;
- a diff review against production risks;
- a real-browser QA pass;
- a destructive-command guard;
- a PR that carries its own evidence;
- a deterministic review pipeline plus isolated LLM reviewers;
- a security audit that separates finding, validation and independent verification;
- dynamic exploitation only in an authorised environment.

Forge’s implementation and verification steps should be rebuilt around this pattern:

1. Implement one task.
2. Run its test.
3. Ask a **different** reviewer to check spec compliance and code quality.
4. Run the relevant deterministic checks.
5. Record the evidence.
6. Only then mark the task complete.

### 6.10 Context and knowledge tools

Graphify, Context7, codebase-memory-mcp and Headroom address the same failure: the agent does not know enough, so it re-reads everything and still misses relationships.

Forge should add a context plane with:

- a deterministic AST code graph refreshed on commit;
- a documentation index pinned to dependency versions;
- architecture invariants and impact analysis;
- test selection from changed files;
- a compact handoff and decision log;
- optional tool-output compression that preserves fatal lines.

This is not optional at scale. A product factory without structural context will spend most of its tokens rediscovering the repository.

### 6.11 Browser and UI verification

Playwright, Chrome DevTools MCP and Cypress all show that real-browser evidence is now accessible to agents:

- accessibility trees instead of screenshots where possible;
- traces, console and network inspection;
- performance traces;
- real user flows;
- failure replay.

Forge currently has Playwright installed but does not use it in the runbook. The verification stage should run the app, execute the primary journey, capture a trace, check accessibility and record the evidence.

### 6.12 Workflow and agent runtimes

Dify, CrewAI, DeerFlow and herdr show the value of:

- typed nodes and flows;
- sandboxed execution;
- memory and context management;
- human approval;
- resumable checkpoints;
- multi-agent coordination;
- provider-neutral model access.

Forge already has the lifecycle and checkpointing. It should borrow the **runtime discipline**: typed steps, sandbox, queue, idempotency, retries, observability and human approval at the action level.

LiteLLM adds the missing cost and routing layer: one gateway, provider fallback, spend tracking, budgets, guardrails and virtual keys.

---

## 7. Target design: Forge Autonomous Delivery System 1.0

### 7.1 Design principles

1. **The spec is the source of truth.** Code, tests, contracts and release evidence must trace to it.
2. **Generation and acceptance are separate.** The author never has the final word.
3. **Approval is bound.** It names the exact artifact, commit, environment, command set, reviewer and expiry.
4. **Deterministic before probabilistic.** Compilers, tests, scanners and policy run before model review.
5. **Every step is typed.** Inputs, outputs, permissions, timeout, retry and evidence schema are explicit.
6. **Context is structural.** Code graph, docs and decisions are first-class, not re-read ad hoc.
7. **Execution is isolated.** Worktrees, sandboxes, least-privilege tools and no ambient secrets.
8. **Everything is resumable.** A ledger, not chat history, is the recovery map.
9. **The user sees the real action.** Approval screens show parameters, diffs and consequences.
10. **Process is extensible.** Playbooks, stages and skills can evolve without editing core.

### 7.2 The five planes

```text
+----------------------------------------------------------------------------------+
| CONTROL PLANE                                                                    |
| project · stage · run · step · policy · approval · checkpoint · schedule         |
+-----------------------------+----------------------------------------------------+
                              |
+-----------------------------v----------------------------------------------------+
| CONTEXT PLANE                                                                    |
| code graph · docs index · decisions · memory · handoff · impact analysis         |
+-----------------------------+----------------------------------------------------+
                              |
+-----------------------------v----------------------------------------------------+
| EXECUTION PLANE                                                                  |
| task graph · worktrees · agent runtime · typed tools · sandbox · retries         |
+-----------------------------+----------------------------------------------------+
                              |
+-----------------------------v----------------------------------------------------+
| VERIFICATION PLANE                                                               |
| unit · integration · e2e · contract · security · a11y · performance · review     |
+-----------------------------+----------------------------------------------------+
                              |
+-----------------------------v----------------------------------------------------+
| DELIVERY PLANE                                                                   |
| branch · PR · CI · provenance · SBOM · release · deploy · observe · rollback     |
+----------------------------------------------------------------------------------+
```

### 7.3 Core object model

| Object | Identity | Purpose |
|---|---|---|
| Project | `prj_*` | Durable product intent and settings |
| Stage | fixed lifecycle ID | A phase with purpose, artifacts and gate |
| Work item | `wrk_*` | A requirement, task or change with acceptance criteria |
| Run | `run_*` | One execution of a stage or plan |
| Step | `stp_*` | One typed action requiring approval |
| Attempt | `att_*` | One execution, model, prompt and result |
| Artifact | `art_*` | Immutable content with hash and provenance |
| Evidence | `ev_*` | Command result or test receipt bound to a candidate |
| Approval | `apr_*` | Scoped decision bound to hashes and expiry |
| Release | `rel_*` | Immutable artifact set with provenance and SBOM |
| Deployment | `dep_*` | Environment, release, health and rollback state |

The current project and step IDs are a good start. The missing objects are **Run**, **Attempt**, **Approval** as a first-class record, and **Release/Deployment** with their own evidence.

### 7.4 Runbook state machine

```text
pending -> awaiting_approval -> approved -> running -> complete
                                      |         |
                                      |         +-> failed -> repairing -> running
                                      |         +-> blocked
                                      +-> rejected -> paused
```

Every transition writes an event with actor, timestamp, hash and reason. A failed step can be retried only with a new attempt record. An approval expires if the candidate hash changes.

### 7.5 The evidence packet

Every gate should evaluate a packet, not a collection of loose files:

```json
{
  "packet_id": "evp_...",
  "project": "prj_...",
  "stage": "build",
  "candidate": {
    "commit": "git-sha",
    "tree_hash": "sha256",
    "artifacts": [{"key": "implementation", "version": 3, "sha256": "..."}]
  },
  "environment": {
    "os": "windows",
    "python": "3.12.4",
    "node": "22",
    "container": "node:22-slim"
  },
  "checks": [
    {"id": "unit", "command": "pytest", "exit": 0, "started": "...", "duration_ms": 1234},
    {"id": "sast", "tool": "semgrep", "exit": 0},
    {"id": "mutation", "score": 0.82, "threshold": 0.75}
  ],
  "review": {"reviewer": "verifier", "verdict": "pass", "findings": []},
  "approval": {"by": "user", "at": "...", "expires": "..."},
  "signature": "..."
}
```

The gate passes only if:

- the candidate hash matches the approved hash;
- every required check is fresh and passed;
- the independent review verdict is pass;
- no critical finding is open;
- the approval is unexpired and scoped to this packet.

### 7.6 Task graph execution

Replace one implementation prompt with a task graph:

1. Parse the delivery plan into tasks with file scopes, interfaces, acceptance criteria and test commands.
2. Topologically sort tasks and group independent tasks.
3. Create one git worktree per task or batch.
4. For each task:
   - write the failing test from the spec;
   - verify it fails for the expected reason;
   - implement the minimum;
   - verify green;
   - run lint and type checks;
   - commit;
   - request an independent review.
5. Merge only after review and checks.
6. Run a whole-branch review and integration suite.

This is the Superpowers loop, made deterministic by Forge. The worker cap should be real: two or three isolated worktrees, with merge conflict detection and a single integration branch.

### 7.7 Independent verification

Use at least three layers:

| Layer | Who | Cannot be |
|---|---|---|
| Deterministic | Compiler, tests, scanners, policy | Written by the same agent as the code |
| Semantic | A separate verifier agent with read-only tools | The implementer |
| Human | The accountable owner at the gate | A rubber stamp |

The verifier receives the spec, the diff, the test results and the evidence packet, not the implementer’s narrative. It returns findings by severity and a verdict. Critical findings block.

### 7.8 Policy and sandbox

Replace `--auto` plus broad tools with a policy engine:

- filesystem allowlist and write roots;
- network deny-by-default, with per-host approvals;
- command allowlist and destructive-command guard;
- secret access only through a broker;
- GitHub permissions scoped to repo, branch and action;
- deployment permissions scoped to environment;
- per-step time, token and cost budgets;
- approval bound to the exact tool call and parameters.

Use OS-level sandboxing where available. The OWASP guidance is explicit: approval logic must live outside the model and must verify the actor, exact action, parameters, expiry and consumption.

### 7.9 GitHub and release flow

Target:

1. Create or use a repository.
2. Create a feature branch per task.
3. Push and open a pull request.
4. Require a separate reviewer and the `verify` check.
5. Merge through the queue; never push directly to main.
6. Build the release from the merge commit.
7. Generate SBOM and provenance attestation.
8. Create an immutable release with the evidence packet.
9. Deploy the exact artifact and record health.
10. Roll back automatically on failed postconditions.

The current admin bypass is acceptable only as a bootstrap; it should be removed once the PR flow exists.

### 7.10 Context plane

Minimum viable context:

- `graphify` AST graph for code relationships;
- `context7` or a pinned docs index for dependency documentation;
- a project decision and handoff log;
- architecture invariants;
- test-impact selection from changed files;
- optional token compression that preserves fatal lines.

The context plane should expose tools to the agent through a narrow interface: `find_symbol`, `impact`, `docs`, `decision`, `test_plan`, `invariant`. It should not dump the whole repository into the prompt.

### 7.11 UX: the approval workstation

The Kilo CLI should present a step as a **decision card**, not a JSON blob:

```text
+--------------------------------------------------------------------------------+
| FORGE · Acme Books · Build · Step 4 of 7                                       |
| Implement task 2: invoice approval workflow                                    |
| Risk: HIGH   Model: kilo/standard   Budget: 18k tokens / 4 min                 |
+--------------------------------------------------------------------------------+
| WHAT WILL HAPPEN                                                               |
|  - create src/invoices/approval.py and 3 tests                                 |
|  - run pytest tests/invoices -q                                                |
|  - write evidence ev_01H... and update task tsk_...                            |
|                                                                                |
| WHAT CHANGED (preview)                                                         |
|  + 184 lines  - 3 lines   4 files   2 tests added                              |
|                                                                                |
| EVIDENCE REQUIRED                                                              |
|  [x] unit tests    [ ] integration    [ ] security scan                        |
|                                                                                |
| APPROVAL SCOPE                                                                 |
|  commit: 9f2c1a7   artifacts: implementation v3   expires: 30 min              |
+--------------------------------------------------------------------------------+
| [a] approve   [r] reject   [d] diff   [e] evidence   [l] logs   [q] quit       |
+--------------------------------------------------------------------------------+
```

The web and desktop inspectors can be the deep surfaces; Kilo should be the fast approval surface.

### 7.12 Observability and evaluation

Every run should emit OpenTelemetry-style spans:

- run, step, attempt;
- model, provider, prompt version, token counts, cost;
- tool name, arguments hash, duration, result;
- artifact and evidence IDs;
- approval and policy decisions;
- errors and retries.

Store locally in SQLite/JSONL and expose metrics:

- step success rate;
- first-pass verification rate;
- rework rate;
- cost per stage;
- time per stage;
- escaped defects;
- approval latency and reversal rate;
- spec coverage;
- mutation score.

Evaluate Forge itself with a golden set of projects: a small API, a full-stack app, a brownfield change, a security fix and a UI feature. Run them on every prompt, model or engine change.

### 7.13 Extension model

Adopt the SDD Engine composition model:

| Layer | Example |
|---|---|
| Core | Stage, gate, artifact, evidence |
| Preset | Lean, regulated, prototype |
| Extension | Security audit, performance, accessibility |
| Workflow | Product zero-to-one, production feature, bug fix |
| Overlay | Project-specific change without forking |
| Bundle | A curated set for a team or domain |
| Catalog | Discovery, validation and signatures |

Every extension should declare its tools, permissions, artifacts, evidence and gate changes. No extension may silently weaken a gate.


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
