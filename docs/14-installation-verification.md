# 14. Installation verification

Verified: 2026-12-08  
Host: Windows, Python 3.12.4

## Engine

| Item | Result |
|---|---|
| `forge --version` | `forge 0.1.0` |
| Package install | editable install from `D:\Projects\forge` |
| CLI entry point | `forge` |
| `/forge` command | `C:\Users\Ted Simwa\.config\kilo\command\forge.md` |
| Legacy command copy | `C:\Users\Ted Simwa\.kilo\command\forge.md` |

## Adapters and tools

| Capability | Version / path | Status |
|---|---|---|
| MarkItDown | 0.1.6 | Installed; CLI shim present |
| Graphify | 0.9.128 | Installed; Kilo skill and `/graphify` command installed |
| Archify | 3.3.5 | Installed; `kilo-archify` available |
| Playwright | installed | Python package available |
| Microsoft Edge | installed | PDF rendering available |
| Repository matrix | 517 rows | 500 top repos + 17 supplements |

## Commands verified

```text
forge --json doctor          ok: true
forge --json repo --summary  count: 517
forge --json repo --refresh  snapshot written
forge --json docs             md, html and pdf generated
forge --json verify           hash chain valid
```

## Quality gates

| Gate | Result |
|---|---|
| `python -m ruff check src tests` | pass |
| `python -m ruff format --check src tests` | pass |
| `python -m mypy src` | pass |
| `python -m pytest` | 15 passed |
| Full 16-stage lifecycle | pass |
| Package build | wheel and sdist |
| CI main | Ubuntu and Windows, Python 3.11â€“3.13, success |
| Private repository | confirmed |

## Documentation

| File | Pages |
|---|---|
| `docs/forge-blueprint.pdf` | 41 |
| `docs/forge-user-guide.pdf` | 6 |
| `docs/forge-blueprint.html` | complete |
| `docs/forge-user-guide.html` | complete |

## Notes

- macOS CI is scheduled weekly because hosted macOS runners were queue-starved on push.
- CodeQL requires GitHub Advanced Security on private repositories and is not enabled; secret scanning, Dependabot and private vulnerability reporting are enabled.
- Graphify, Archify and Playwright are external capabilities. `forge doctor` reports their availability but Forge does not vendor them.

