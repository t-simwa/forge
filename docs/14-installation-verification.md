# 14. Installation verification

Verified: 2026-12-22
Host: Windows, Python 3.12.4

## Engine

| Item | Result |
|---|---|
| `forge --version` | `forge 0.3.1` |
| Package install | editable install from `D:\Projects\forge` |
| CLI entry point | `forge` |
| `/forge` command | `C:\Users\Ted Simwa\.config\kilo\command\forge.md` |
| Legacy command copy | `C:\Users\Ted Simwa\.kilo\command\forge.md` |
| Desktop extra | `pywebview>=5.0` installed; `forge desktop --check` available |

## Adapters and tools

| Capability | Version / path | Status |
|---|---|---|
| MarkItDown | 0.1.6 | Installed; CLI shim present |
| Graphify | 0.9.128 | Installed; Kilo skill and `/graphify` command installed |
| Archify | 3.3.5 | Installed; `kilo-archify` available |
| Playwright | installed | Python package available |
| Microsoft Edge | installed | PDF rendering available |
| GitHub CLI | 2.89.0 | Authenticated as `t-simwa` |
| Git | installed | Repository automation available |
| Docker | not installed | Local deployment records an explicit skip |
| Repository matrix | 517 rows | 500 top repos + 17 supplements |

## Commands verified

```text
forge --json doctor          ok: true
forge --json desktop --check available: true
forge --json github --action status  auth: true
forge --json repo --summary  count: 517
forge --json repo --refresh  snapshot written
forge --json docs             md, html and pdf generated
forge --json verify           hash chain valid
forge --json run --action next  research step presented
forge --json context --action graph  graph indexed
forge --json workspace --action check  workspace graph checked
forge --json verify  signed audit verified
forge --json incident --action audit --stage operate  incidents checked
forge --json wizard --action audit --stage operate  human-only steps checked
forge --json gateway --action status  gateway status checked
forge --json cache --action status  cache status checked
forge --json extension trust --path <project> --trust-action status  extension trust status checked
forge --json telemetry <project> --otel-out traces.json  OTLP JSON export checked
forge --json journal <project> --action verify  durable run journal checked
forge --json session --action features  interactive session engine checked
forge --json eval run  trajectory-aware golden suite checked
forge --json stack --action detect  stack detected
```

## Quality gates

| Gate | Result |
|---|---|
| `python -m ruff check src tests` | pass |
| `python -m mypy src` | pass |
| `python -m pytest` | 276 passed |
| Full 17-stage lifecycle | pass |
| Step-approved intake gate and advance | pass |
| Mutation, contract, accessibility and performance checks | skip cleanly without rules, a budget or a runnable app; fail on declared errors, blocking violations and budget breaches |
| Deployment rehearsal | exercises image build, migration, candidate health, smoke and previous-release rollback through the deploy step; records a skip when Docker is absent |
| Remote deployment | exercises command and webhook adapters, environment/artifact/config approval binding, revocation, health checks and both successful and failed deployment records |
| Extensions and presets | exercises catalog discovery, manifest validation, legacy HMAC signature verification, dependency checks, overlay composition, additive gate requirements, tamper detection and gate-weakening rejection |
| Plugin trust and signed registry | exercises RFC 8032 Ed25519 vectors and tamper/low-order rejection, keygen/key loading, trust store validation/expiry/revocation/rotation, fail-closed manifest policy, legacy HMAC compatibility gating, installed-extension gate blocking and forced removal, registry index validation/signing/listing, shared-directory and HTTP install/digest/identity/redirect/limit checks and CLI flows |
| Review 8.4 defect fixes | exercises allowed approval-mode error text, reserved serial workers, zero-bypass ruleset, publish blocked until gate pass/current evidence and ordered after gate, existing deploy start/health/smoke/stop rehearsal, rejection of authored JUnit/CycloneDX/SARIF with tool generation authoritative, approval card diff/command/artifact/environment previews in JSON/text/UI, and read-only status/review projections with deterministic step IDs and unchanged project bytes |
| G-09 trajectory, state and recovery evaluation | exercises safe golden fixtures, unsafe policy/approval/scope/test-tamper/retry/trace/order failures, state checks, verification/eval-gate blocking on unsafe paths, real-project verification integration, and safe trajectory fixtures for all five golden cases |
| G-15 OpenTelemetry export and observability | exercises OTLP JSON mapping (GenAI/model/tool/approval/cost attributes, trace/parent IDs, statuses), trace completeness and policy-denial metrics, file and HTTP exports, mocked collector auth/headers, redirect/URL/error refusals, CLI flags, and redaction/no-token leakage |
| G-38/G-42 durable journal and crash-safe resume | exercises SQLite activity/event journal, idempotency/replay/conflict/lease/heartbeat/corruption behavior, streamed model/tool journaling without duplicate spans, crash injection during tools and resume, dispatch-completion replay, resume-prompt completed/uncertain context, expired approval/changed-scope blocking, journal CLI status/inspect/verify/recover, and idempotency of GitHub publish/deploy activities |
| Interactive Kilo session skill and screen engine | exercises welcome, always-picker home when projects exist, approval/pause/questions/interrupted/failed/completed/manual screens, exact choice/question payloads and commands, pre-filled feature detail, category/feature hub, all 133 feature action commands parsed through the CLI parser, canonical skill/reference requirements and installer copies/ dry-run |
| Research execution hardening | exercises explicit Playwright/browser denies in approval rules, Parallel API key passed only to research Kilo environments, 300-second research timeout, Parallel-only research prompt rules, and no automatic repair loop for failed research steps |
| Brownfield mode | exercises baseline capture, risk classification, preserved test digests, full test rerun, contract compatibility, gate requirements and CLI persistence |
| Portfolio dashboard | exercises cross-project stage duration, cost, defect aggregation, CLI output and the `/api/portfolio` endpoint |
| Stage skills | exercises skill generation, metadata and gate/artifact validation, placeholder rejection, golden-case coverage and CLI output |
| Model router | exercises task and risk routing, tier filtering, project/stage/step budgets, fallback attempts and decision-card visibility |
| Context compression | exercises fatal-line preservation, deduplication, over-limit reporting, prompt limits, agent log compression and CLI file output |
| Workspace graphs | exercises manifest and npm/uv/go.work/Cargo discovery, dependency and import edges, rules, cycles, repository/package build order, declared-package and version drift, workspace impact/test-plan, invariant/gate blocking and evidence |
| Signed audit trail | exercises HMAC event signing, key-id fingerprints, tamper detection, legacy unsigned compatibility, strict mode, signed gate/step/deployment/artifact approvals, re-signing and gate/verify blocking |
| Incident workflow | exercises incident lifecycle, timeline and deployment links, postmortem draft/finalize/immutability, action done/waive/overdue, operate gate/verify_gate blocking, non-operate isolation, recurrence loop, evidence, status/verify summaries and audit exit 2 |
| Human-only wizard | exercises built-in catalog, manifest/custom steps, runbook mode, hidden .env.local capture, non-leakage, env/file/manual checks, skip/block rules, gate/verify_gate blocking, autonomy awaiting-human pause, agent policy denial and manifest validation |
| Provider-neutral gateway | exercises config/URL/key validation, mocked OpenAI-compatible chat and models calls, header/usage/configured-pricing costs, gateway_calls ledger merged into telemetry and budgets, gateway and model fallback, non-fallback and 4xx behavior, timeout fallback, redirect refusal, missing keys and redaction |
| Local and remote artifact cache | exercises opt-in config and strict validation, content-addressed local integrity, TTL/LRU/prune/clear, manual CLI roundtrip, shared-directory push/pull/auto sync, HTTP bearer auth/listing/redirect/corruption, verification hit evidence and build-output restore, uncaptured-output reruns, docs/artifact/research reuse, archive path safety and telemetry/portfolio metrics |
| Package build | wheel and sdist |
| Local pre-push | Fast Ruff, format and mypy; full verify adds pytest, package build and full-history secret scan |
| Private repository | confirmed |

## Documentation

| File | Status |
|---|---|
| `docs/forge-blueprint.pdf` | regenerated |
| `docs/forge-user-guide.pdf` | regenerated |
| `docs/forge-blueprint.html` | regenerated |
| `docs/forge-user-guide.html` | regenerated |
| `docs/16-autonomous-execution.md` | added |

## Notes

- GitHub Actions workflows were removed and Actions was disabled after the included minutes were exhausted.
- Verification now runs locally through `scripts/verify.py` for full release checks and `scripts/verify-fast.py` for the pre-push fast path.
- Dependabot alerts remain available; scheduled update runs were disabled.
- CodeQL requires GitHub Advanced Security on private repositories and is not enabled.
- Graphify, Archify and Playwright are external capabilities. `forge doctor` reports their availability but Forge does not vendor them.
- Docker is absent on this host; the deploy step records a skip instead of claiming deployment.
- Remote deployment adapters are verified with local command and webhook fixtures; live provider credentials and hosted rollback are not part of this verification.
- Plugin trust is pinned-key Ed25519, not an external CA, transparency log or Sigstore identity layer. Explicit trust files (`--trust-file`/`FORGE_EXTENSION_TRUST`) are not copied into the project store; persist them in `.forge/extensions/trust.json` for permanent gate enforcement.
- G-09 grading is deterministic and rule-based; projects with no recorded autonomy runs report `not_recorded` and stay non-blocking, while golden reference fixture trajectories are static safe fixtures. G-15 exports OTLP JSON only (file or HTTP POST), not protobuf OTLP, and makes no network call unless explicitly requested.
- G-38 uses a local single-host SQLite journal (no distributed workflow engine); resumed agent attempts receive completed/uncertain activity context rather than native Kilo conversation/session resumption, and uncertain non-idempotent side effects require reconciliation before retry.
- The cache is opt-in, stores blobs unencrypted under `.forge/cache`, and reads remote entries only explicitly or with `auto_pull`; remote verification checks blob digests and entry shape, not upstream trust.
