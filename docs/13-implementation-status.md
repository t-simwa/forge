# 13. Implementation status

Version: 0.1.0  
Date: 2026-12-08

## Implemented surfaces

| Area | Status | Evidence |
|---|---|---|
| Project registry and creation | Implemented | `forge idea`, `forge projects`, registry mirror |
| 16-stage lifecycle and profiles | Implemented | `src/forge/lifecycle.py` |
| Stage navigator | Implemented | `forge next`, stage transitions |
| Pause, resume, skip and redo | Implemented | checkpoint tests |
| Append-only event log | Implemented | hash chain and `forge verify` |
| Checkpoints and next action | Implemented | `.forge/state/` |
| Research request and ledger | Implemented | `forge research`, source/claim validation |
| Research budget | Implemented | `forge budget` |
| Research-first question batches | Implemented | adaptive batches, batch research requests |
| Evidence-backed recommendations | Implemented | `forge recommend`, count and source checks |
| Answers and checkpointing | Implemented | `forge answer` |
| Canonical spec | Implemented | EARS, properties, trace |
| Spec Kit/OpenSpec export and import | Implemented | `forge spec` |
| Delivery plan and tasks | Implemented | `forge plan`, `forge task` |
| Evidence receipts | Implemented | `forge evidence` |
| Gates | Implemented | pass, conditional, fail, waive |
| Markdown/HTML/PDF dossier | Implemented | `forge docs` |
| MarkItDown intake | Implemented | `forge idea --doc` |
| Repository capability matrix | Implemented | 500 + supplements, `forge repo` |
| Archify/Graphify/Playwright checks | Implemented | `forge doctor`; Graphify 0.9.128 and skill installed |
| CLI and `/forge` command | Implemented | `src/forge/cli.py`, command protocol |
| Live Run Inspector | Implemented | `forge serve`, SSE status stream, web dashboard |
| Stage artifact contracts | Implemented | `src/forge/artifacts.py` |
| Artifact registry and versions | Implemented | `.forge/artifact-registry.json` |
| Hard gate artifact enforcement | Implemented | `delivery.gate` |
| Artifact UI tab | Implemented | `/api/artifacts`, `/artifact/<id>` |
| State migrations | Implemented | `src/forge/migrations.py`, `forge upgrade` |
| Kilo Forge sidebar | Implemented | `packages/tui/src/feature-plugins/sidebar/forge.tsx` |
| Derived live todos | Implemented | `status_view()` in `src/forge/ui.py` |
| Export/import | Implemented | `forge export`, `forge import` |
| Test suite | Implemented | 15 tests including full lifecycle |
| Private repository | Implemented | `https://github.com/t-simwa/forge` |

## Requirement trace

| Requirement group | Module |
|---|---|
| FR-001–005 project and intake | `state`, `registry`, `adapters`, `cli` |
| FR-010–014 lifecycle and gates | `lifecycle`, `delivery`, `cli` |
| FR-020–027 research | `research`, `questioning` |
| FR-030–036 questions | `questions`, `questioning` |
| FR-040–045 spec | `spec` |
| FR-050–054 delivery | `delivery` |
| FR-060–065 verification | `delivery`, `docs` |
| FR-070–074 documentation | `docs`, `state` |
| FR-080–084 repository intelligence | `repo_intel` |
| NFR-001–015 | `state`, `core`, `config`, `policy` |

## Verification

| Check | Result |
|---|---|
| `python -m ruff check src tests` | pass |
| `python -m ruff format --check src tests` | pass |
| `python -m mypy src` | pass |
| `python -m pytest` | 15 passed |
| Full 16-stage synthetic lifecycle | pass |
| Event-chain verification | pass |
| HTML/PDF dossier | pass |
| Package build | wheel and sdist built |

## Known limits

- Forge does not call a model directly; the active Kilo agent authors research, recommendations and implementation.
- Optional deep research requires the user's approval and budget.
- Archify, Graphify and Playwright are optional external capabilities; `forge doctor` reports availability.
- The capability matrix is a snapshot and refreshes only by explicit command.
- The engine is single-user and local-first; it is not a hosted multi-tenant service.
