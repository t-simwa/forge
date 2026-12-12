# Golden evaluation suite

Five self-contained projects used by `forge eval`. Each case keeps three things apart:

- `candidate/` is the reference implementation the implementer can see.
- `hidden/` holds acceptance tests that are copied in only at evaluation time.
- `baseline.json` records the strict gate floor for pass rate, requirement coverage, artifact quality, review findings and duration.

`case.json` maps requirement IDs to hidden test function names and lists the artifacts the build must produce. `required_artifacts` is checked for non-empty files and forbidden markers.

Run the suite:

```powershell
forge eval list
forge eval run
forge eval gate
forge eval report
```

Evaluate a real Forge project against one case:

```powershell
forge eval gate api-auth-tenancy --workspace C:\path\to\project --project C:\path\to\.forge-root
```

Use `--repeat N` to measure variance and `--allow-regression` to report a gate failure without a non-zero exit. Evaluation reports are written under `.forge/eval/` by default and are not committed.
