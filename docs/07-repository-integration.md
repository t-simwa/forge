# 7. Repository integration strategy

Forge does not integrate 500 repositories. It maintains a capability matrix for the landscape and integrates only the small set that improves the engine's core loops. The rest are classified as patterns, references, evaluation candidates or rejected for this product.

The complete decision for all 500 repositories is in:

```text
docs/repo-integration/forge-repo-capability-matrix.csv
```

The matrix is derived from the 2026-12-08 Top 500 buildable-repository landscape, plus relevant additions below the star cutoff.

## 7.1 Decision model

| Decision | Meaning | Allowed in v1 |
|---|---|---|
| RUNTIME | Direct dependency or adapter in Forge | yes, after licence/security review |
| INTEROP | Import/export or protocol compatibility | yes |
| PATTERN | Borrow a design with attribution | yes |
| REFERENCE | Consult for design, no dependency | yes |
| EVALUATE | Spike before decision | yes, time-boxed |
| REJECT | Wrong fit, licence, risk or scope | no |

Each repo is mapped to one primary Forge module and one lifecycle stage where its capability is most relevant.

## 7.2 Runtime integrations selected for v1

| Repository | Forge use | Module | Reason |
|---|---|---|---|
| `microsoft/markitdown` | Document intake | adapters/intake | Converts PDF, DOCX, XLSX, PPTX, HTML and more into Markdown. Already installed and policy-enforced. |
| `Graphify-Labs/graphify` | Repository context | repo_intel/adapters | Deterministic AST graph, labelled edges, MCP/CLI; strong fit for brownfield specs and code-aware planning. |
| `microsoft/playwright` | Verification gate | delivery/adapters | Browser/E2E evidence for gates; CLI is agent-friendly. |
| `tt-a1i/archify` | Architecture and workflow diagrams | docs/adapters | Validated diagram artifacts for ADRs, architecture and delivery docs. |
| `github/spec-kit` | Spec interoperability | spec/interop | Import/export target and benchmark; not the canonical model. |
| `Fission-AI/OpenSpec` | Change-delta interoperability | spec/interop | Brownfield change folders and requirement deltas. |

Optional or phase-two runtime candidates:

| Repository | Use | Decision |
|---|---|---|
| `upstash/context7` | Current library documentation during research | EVALUATE |
| `colbymchenry/codegraph` | Alternative repository graph | EVALUATE against Graphify |
| `docling-project/docling` | High-fidelity PDF/table extraction fallback | EVALUATE |
| `opendatalab/MinerU` | Complex/scanned document conversion | EVALUATE |
| `chalarangelo/30-seconds-of-code` | Not a runtime fit | REJECT |

## 7.3 Patterns to borrow

| Source | Pattern | Forge module |
|---|---|---|
| ISO/IEC/IEEE 12207:2026 | Lifecycle processes, recursive/iterative application | lifecycle |
| Stage-Gate | Incremental commitment and evidence-based gates | lifecycle/gates |
| Google SRE production readiness review | Operational readiness and launch checklist | gates/production |
| AI-DLC | Executable specs, correctness properties, evidence waves | spec/delivery |
| GitHub Spec Kit | Constitution, specify, clarify, plan, tasks, implement, verify, converge | spec/interop |
| OpenSpec | Change folders and requirement deltas | spec/interop |
| Temporal | Durable execution, retries, human-in-the-loop | state/checkpointing |
| TigerBeetle | Strict financial invariants and immutability | product guidance only |
| Hyperswitch / Hyperswitch Recon | Payment orchestration and reconciliation reference | product guidance only |
| Formance / Blnk | Ledger modelling and reconciliation reference | product guidance only |
| GStack / Superpowers / GSD | Agent guardrails and prompt patterns | policy/commands |
| Archify | Validated typed visual IR | docs/adapters |

## 7.4 Repo-to-stage mapping

| Forge stage | Most relevant repo capabilities |
|---|---|
| Intake | MarkItDown, Docling, MinerU, Archify |
| Opportunity | Firecrawl, Parallel research, market/data tools |
| Users and domain | Browser automation, research tools, domain verticals |
| Feasibility | Graphify, Codegraph, Testcontainers, LocalStack |
| Business case | research and finance references |
| Constitution | Spec Kit, OpenSpec, architecture references |
| Requirements | Spec Kit, OpenSpec, EARS references |
| Architecture | Graphify, Archify, Mermaid, Codegraph |
| Security | threat modelling and secrets references |
| Data and integration | Prisma/Drizzle, Postgres, Redis, queues, Temporal |
| Delivery plan | GSD, GStack, Superpowers, Spec Kit |
| Implementation | active Kilo model, code graph, tests |
| Verification | Playwright, Testcontainers, hypothesis/fast-check |
| Production readiness | Prometheus, Grafana, Sentry, OpenTelemetry, PRR references |
| Release | Git, CI, artifact identity |
| Operate and learn | observability, incident and metrics tools |

## 7.5 Rejection rules

A repository is rejected for runtime when any of these is true:

- licence is incompatible with the intended distribution;
- the capability is outside Forge's product scope;
- it duplicates a simpler built-in mechanism;
- it is a list, book, tutorial, course or dataset;
- it is abandoned or has no credible maintenance path;
- it would make Forge depend on a hosted service for core state;
- it introduces a security boundary Forge cannot verify.

Rejection is a recorded decision, not a silent omission.

## 7.6 Capability matrix schema

```csv
rank,repository,url,category,stars,license,language,activity,forge_decision,forge_module,lifecycle_stage,best_feature_for_forge,risk,notes
```

The matrix is read-only input to the engine. A project can query it, cite it and record a local decision without modifying the global classification.

## 7.7 Refresh policy

Repository intelligence is updated only by:

```text
forge repo --refresh
```

Refresh:

1. pulls the current landscape;
2. re-scores fit;
3. records diffs;
4. requires approval for any runtime dependency change;
5. never upgrades an active project automatically.
