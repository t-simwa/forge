# Forge Autonomous Delivery Review

**From a step-approved control plane to a professional software factory**

Version 1.0 · 9 December 2026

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
