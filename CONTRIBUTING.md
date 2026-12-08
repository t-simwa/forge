# Contributing to Forge

## Development setup

```powershell
cd D:\Projects\forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,intake,pdf]"
```

## Required checks

```powershell
python -m ruff check src tests
python -m ruff format --check src tests
python -m pytest
```

A change is not complete until:

- tests cover the behaviour;
- docs and ADRs are updated when decisions change;
- no secret, credential or personal data enters the repository;
- the public CLI contract remains backward compatible or is documented as a breaking change.

## Commit style

Use Conventional Commits:

```text
feat(lifecycle): add gate waiver expiry
fix(state): recover from a partial final event
docs(architecture): record the event-log decision
test(spec): cover EARS validation
```

## Pull requests

- Link the requirement or issue.
- Keep the change focused; avoid opportunistic edits.
- Describe verification evidence.
- Call out migrations, breaking changes and rollback.
- Update `CHANGELOG.md` for user-visible changes.

## Architecture rules

- The event log is the source of truth.
- Projections must be rebuildable.
- External side effects need idempotency and receipts.
- No module may bypass the lifecycle gate for advancement.
- No network call is allowed by default.

## Security

Report vulnerabilities through [SECURITY.md](SECURITY.md), not a public issue.
