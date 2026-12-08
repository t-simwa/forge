# Forge

[![CI](https://github.com/t-simwa/forge/actions/workflows/ci.yml/badge.svg)](https://github.com/t-simwa/forge/actions/workflows/ci.yml)
[![CodeQL](https://github.com/t-simwa/forge/actions/workflows/codeql.yml/badge.svg)](https://github.com/t-simwa/forge/actions/workflows/codeql.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)](pyproject.toml)

Forge is a local-first, single-user engineering engine for taking a software product from an idea to a production-grade release. It combines an adaptive enterprise lifecycle, research-first questioning, spec-driven development, evidence-gated delivery and full checkpointed resume.

Forge is not a chat wrapper. It is a stateful system: every answer, research result, recommendation, decision, artifact and gate is recorded, hash-chained and resumable from a new session.

## Why Forge

- **Research before judgement.** Every stage and question batch starts with a Parallel research request.
- **Evidence-backed recommendations.** Only the options judged best for the project are recommended.
- **Spec is the contract.** EARS requirements, correctness properties and traceability to tasks and evidence.
- **Gates cannot be theatre.** No gate passes without named evidence.
- **Stop anywhere, resume exactly.** Append-only event log plus checkpoints and a rebuildable projection.
- **Full dossier.** Markdown, HTML and PDF documentation generated from project state.
- **Selective integration.** A 500-repository capability matrix, not dependency sprawl.

## Install

```powershell
git clone https://github.com/t-simwa/forge.git
cd forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,intake,pdf]"
forge doctor
```

Requirements: Python 3.11+, MarkItDown for document intake, Playwright/Edge for PDF output.

## Quick start

```powershell
forge idea "A multi-tenant invoicing and reconciliation product" --name "Acme Books" --profile product
forge next "Acme Books"
forge research "Acme Books" --stage intake --file research.json
forge recommend "Acme Books" --stage intake --batch 1 --file recommendations.json
forge answer "Acme Books" --stage intake --question profile --value product
forge evidence "Acme Books" --stage intake --file evidence.json
forge gate "Acme Books" --stage intake --action pass
forge stage "Acme Books" --stage intake --action next
forge docs "Acme Books" --format md,html,pdf
```

Use `--json` for machine-readable output. The Kilo slash command `/forge` implements the agent protocol.

## Lifecycle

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

Profiles: `prototype`, `product`, `regulated`, `brownfield`.

## State and resume

```text
<project>/.forge/
  project.json
  events.jsonl          hash-chained append-only log
  state/checkpoints/
  stages/<stage>/
  spec/
  delivery/
  docs/
  artifacts/
  manifests/
```

The event log is authoritative. `current.json` and all projections are rebuildable. `forge verify` checks the hash chain and manifests.

```powershell
forge pause "Acme Books" --reason "end of day"
forge resume "Acme Books"
forge verify "Acme Books"
```

## Commands

| Command | Purpose |
|---|---|
| `forge init` | Initialise local config |
| `forge idea` | Create a project from text, document or repository |
| `forge projects` | List or rebuild the registry |
| `forge next` | Show research request, question batches and navigator |
| `forge research` | Record stage research |
| `forge recommend` | Record evidence-backed batch recommendations |
| `forge answer` | Record an answer |
| `forge evidence` | Record a command receipt |
| `forge gate` | Open, pass, conditionally pass, fail or waive a gate |
| `forge stage` | Advance, skip, redo, pause or resume a stage |
| `forge spec` | Derive, validate, export or import the spec |
| `forge plan` | Create the delivery plan |
| `forge task` | Start, complete or block a task |
| `forge docs` | Generate the project dossier |
| `forge repo` | Query the repository capability matrix |
| `forge export` / `forge import` | Move a project |
| `forge verify` | Verify the event chain and manifest |
| `forge budget` | Check or approve research budget |
| `forge doctor` | Health check |
| `forge menu` | Machine-readable command menu |

## Documents

- [Requirements](docs/02-requirements.md)
- [Architecture](docs/04-architecture.md)
- [Lifecycle and gates](docs/03-lifecycle-and-gates.md)
- [Spec-driven development](docs/05-spec-driven-development.md)
- [Research protocol](docs/06-research-and-question-protocol.md)
- [Repository integration](docs/07-repository-integration.md)
- [State and resume](docs/08-state-resume-and-checkpointing.md)
- [MarkItDown intake](docs/10-markitdown-intake.md)
- [User guide](docs/forge-user-guide.html) · [PDF](docs/forge-user-guide.pdf)
- [Combined blueprint](docs/forge-blueprint.html)
- [Repository matrix](docs/repo-integration/forge-repo-capability-matrix.csv)

## Project standards

- Apache-2.0 licence.
- Conventional Commits and focused pull requests.
- Ruff, mypy, pytest and coverage in CI.
- CodeQL, secret scanning and Dependabot.
- Issue templates, PR template and private vulnerability reporting.
- No secrets, credentials or project exports committed.
- Architecture decisions recorded as ADRs.

## Security

Forge is local-first and network-denied by default. See [SECURITY.md](SECURITY.md). Do not report vulnerabilities in public issues.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE).
