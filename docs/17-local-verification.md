# Local verification

Forge no longer depends on GitHub Actions. The repository's GitHub Actions workflows and
Dependabot update automation were removed, and Actions was disabled at the repository level after
the account used 100% of its included minutes.

## Why

GitHub Actions was doing five things for Forge:

- running the six-cell Ubuntu and Windows test matrix;
- running Ruff, formatting and mypy;
- building the wheel and sdist;
- scanning the full git history for secrets with gitleaks;
- running Dependabot update jobs.

The monthly quota was exhausted. Verification must not depend on a hosted minute budget.

## Fast per-change checks

`python scripts/verify-fast.py` runs:

1. `ruff check src tests`
2. `ruff format --check src tests`
3. `mypy src`
4. optional targeted tests passed with `--tests <path> ...`
5. optional full-history secret scan with `--secret-scan`

The pre-push hook uses this fast path so each push does not rerun the full suite. Use the full
release gate when you are ready:

```powershell
python scripts/verify.py
# or
python scripts/verify-fast.py --full
# or temporarily force full checks on push
$env:FORGE_VERIFY_FULL = "1"; git push origin main
```

## Full release verification

`python scripts/verify.py` runs:

1. `ruff check src tests`
2. `ruff format --check src tests`
3. `mypy src`
4. `pytest -q`
5. `python -m build --wheel --sdist`
6. `python scripts/secret_scan.py`

The secret scanner walks every blob in `git rev-list --objects --all`, skips binary content and
known placeholders, and fails on Forge's secret patterns.

## Install the hooks

```powershell
python scripts/install_hooks.py
```

This configures `core.hooksPath=.githooks` and uses the tracked hooks:

- `.githooks/commit-msg` — validates Conventional Commits and required sections;
- `.githooks/pre-push` — runs fast local verification and blocks the push on failure.

## Manual use

```powershell
python scripts/verify-fast.py
python scripts/verify-fast.py --tests tests/test_autonomy.py tests/test_policy_sandbox.py
python scripts/verify.py
python scripts/secret_scan.py
```

## What remains in GitHub

- Git hosting, pull requests and issues.
- Dependabot alerts, but not scheduled version-update PR runs.
- No workflow runs and no hosted Actions minutes.
- Branch rulesets that require a hosted check are not usable on this private plan; the repository
  does not rely on one.

## Re-enabling Actions

Do not re-enable GitHub Actions unless explicitly requested. If it is ever re-enabled, set a
zero-dollar budget first, restore only a manual workflow, and keep the local pre-push check as the
authoritative gate.
