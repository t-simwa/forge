<p align="center">
  <img src="assets/forge-banner.svg" alt="Forge — research-first product engineering" width="100%">
</p>

<p align="center">

[![CI](https://github.com/t-simwa/forge/actions/workflows/ci.yml/badge.svg)](https://github.com/t-simwa/forge/actions/workflows/ci.yml)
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
| **Adaptive lifecycle** | Sixteen stages, from intake to operations, with prototype, product, regulated and brownfield profiles. |
| **Research protocol** | Parallel search, source ledger, contradictions, confidence and budget approval before questions. |
| **Batch recommendations** | Research each question batch and recommend only the options that fit this product. |
| **Spec-driven development** | EARS requirements, correctness properties, traceability and Spec Kit/OpenSpec interop. |
| **Evidence gates** | Pass, conditional pass, fail or waive — never without a reason and receipt. |
| **Exact resume** | Checkpoint after every answer, research result, recommendation, task, evidence record and gate. |
| **Delivery waves** | Reviewable task contracts with validation commands and stop conditions. |
| **Project dossier** | Markdown, HTML and PDF generated from state, sources, decisions and evidence. |
| **Repository intelligence** | 500 buildable repositories plus relevant outside-top-500 supplements. |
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
python -m pip install -e ".[dev,intake,pdf]"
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

Use `--json` for machine-readable output. The full agent workflow is in
[`commands/forge.md`](commands/forge.md).

## Lifecycle

<details>
<summary><b>Sixteen stages and gates</b></summary>

| # | Stage | Gate |
|---|---|---|
| 0 | Intake and framing | G0 |
| 1 | Opportunity and market research | G1 |
| 2 | Users, jobs and domain evidence | G2 |
| 3 | Feasibility and constraints | G3 |
| 4 | Business case and success metrics | G4 |
| 5 | Product constitution | G5 |
| 6 | Requirements and acceptance properties | G6 |
| 7 | Domain model and architecture | G7 |
| 8 | Security, privacy and compliance | G8 |
| 9 | Data and integration design | G9 |
| 10 | Delivery plan and backlog | G10 |
| 11 | Implementation waves | G11 |
| 12 | Verification and evaluation | G12 |
| 13 | Production readiness | G13 |
| 14 | Release and migration | G14 |
| 15 | Operate, learn and evolve | G15 |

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
| `forge verify` | Verify events and artifacts |
| `forge artifact` | Audit, scaffold, add or approve stage artifacts |
| `forge upgrade` | Migrate and re-audit an existing project |
| `forge serve` | Run the live web inspector and event stream |
| `forge active` | Select the active project |
| `forge doctor` | Check local capabilities |

</details>

## Live Run Inspector

![Forge Run Inspector](docs/forge-inspector-preview.png)

![Forge Artifact Library](docs/forge-artifacts-preview.png)

```powershell
forge serve --project "Acme Books"
```

Open `http://127.0.0.1:8766/` or use the **Forge** panel in the Kilo sidebar. Both are derived from
the Forge event log and always show the current stage, gate, research progress, questions and next
action. The Kilo todo list is not used for Forge stages.

## State layout

```text
<project>/.forge/
  project.json
  events.jsonl          hash-chained append-only history
  state/checkpoints/
  stages/<stage>/
  spec/
  delivery/
  docs/
  artifacts/
  manifests/
```

```powershell
forge pause "Acme Books" --reason "end of day"
forge resume "Acme Books"
forge verify "Acme Books"
```

Resume works in a fresh process with no chat history.

## Quality

| Check | Result |
|---|---|
| Unit and integration tests | 14 passing, including the full 16-stage lifecycle |
| Lint and format | Ruff clean |
| Types | mypy clean |
| Packaging | Wheel and sdist build |
| CI | Ubuntu and Windows, Python 3.11–3.13 |
| Security | Secret scanning, Dependabot, private vulnerability reporting |

## Documentation

| Document | Description |
|---|---|
| [User guide](docs/forge-user-guide.html) · [PDF](docs/forge-user-guide.pdf) | Install, commands, workflows and troubleshooting |
| [Blueprint](docs/forge-blueprint.html) · [PDF](docs/forge-blueprint.pdf) | Requirements and architecture |
| [Artifact system](docs/15-artifact-system.md) | Required artifacts, validation and UI |
| [Implementation status](docs/13-implementation-status.md) | Requirement-to-module trace |
| [Installation verification](docs/14-installation-verification.md) | Tool versions and verified checks |
| [Research protocol](docs/06-research-and-question-protocol.md) | Parallel research and question contract |
| [Repository integration](docs/07-repository-integration.md) | Capability matrix and integration decisions |
| [Repository matrix](docs/repo-integration/forge-repo-capability-matrix.csv) | All 500 repository decisions |

## Repository standards

- Apache-2.0 licence, NOTICE and security policy
- Conventional Commits and focused pull requests
- Issue forms, PR template and Dependabot
- CodeQL unavailable on private repositories without Advanced Security; secret scanning is enabled
- No secrets, credentials or project exports committed
- Architecture decisions recorded as ADRs
- Release history in [CHANGELOG.md](CHANGELOG.md)

## Status

Private alpha, version `0.2.0`. Forge is single-user, local-first software. It does not host projects,
run a server or replace the coding agent. The active Kilo model authors research, specs, code and
documentation; Forge owns state, evidence, gates and repeatable delivery.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
