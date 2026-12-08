# 9. Documentation and evidence

## 9.1 Rule

A stage is not complete because the agent says it is complete. It is complete when the artifact, evidence and documentation exist and are linked.

## 9.2 Per-stage documentation

Each stage folder contains:

```text
stages/<stage>/
  README.md           what happened, decisions, open questions
  stage.json          status, gate, timestamps
  answers.json        user decisions
  research/
    sources.json
    synthesis.md
    contradictions.json
  gate.json
```

## 9.3 Decision records

Architecture and product decisions use ADRs:

```text
docs/decisions/ADR-001-modular-monolith.md
```

Required sections:

- Context
- Decision
- Alternatives
- Consequences
- Evidence
- Status (proposed/accepted/superseded)

## 9.4 Evidence records

Every verification command produces:

```json
{
  "id": "ev_...",
  "command": "...",
  "cwd": "...",
  "exit_code": 0,
  "stdout_hash": "...",
  "stderr": "",
  "artifact_hashes": [],
  "timestamp": "...",
  "stage": "verification",
  "task": "TSK-..."
}
```

Raw output is stored if small; large output is stored as a file and referenced by hash.

## 9.5 Combined dossier

`forge docs` produces:

- `dossier.md`
- `dossier.html`
- `dossier.pdf`

Sections:

1. Cover and project identity
2. Executive summary
3. Problem and evidence
4. Users and jobs
5. Scope and non-goals
6. Constitution
7. Requirements and properties
8. Architecture and decisions
9. Security and compliance
10. Data and integrations
11. Delivery plan
12. Implementation evidence
13. Verification results
14. Production readiness
15. Release and operations
16. Open risks and deferred work
17. Source ledger
18. Artifact manifest

The HTML and PDF are generated from the same source and must have identical section order.

## 9.6 Artifact manifest

```json
{
  "project": "prj_...",
  "generated_at": "...",
  "files": [
    {"path": "spec/spec.json", "sha256": "...", "bytes": 1200}
  ]
}
```

A gate may reference only artifacts present in the manifest with matching hashes.

## 9.7 Documentation standard

- Table-first where comparison matters.
- No claim without a source or an evidence link.
- Label assumptions and illustrative values.
- Separate facts, decisions, hypotheses and open questions.
- Keep absolute paths in local guides and relative links inside exported bundles.
- No secrets, tokens, raw credentials or private customer data.

## 9.8 Completion receipts

Every stage and gate returns a compact receipt:

```json
{
  "stage": "architecture",
  "gate": "G7",
  "status": "pass",
  "artifacts": ["docs/decisions/ADR-001.md", "docs/diagrams/architecture.html"],
  "evidence": ["ev_..."],
  "warnings": [],
  "next": "requirements"
}
```

Receipts are written to the event log and the dossier appendix.
