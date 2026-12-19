# 15. Artifact system

## 15.1 Rule

A stage is complete only when its required artifacts exist, validate and are approved. Evidence alone is not enough.

```text
stage state â†’ required artifacts â†’ validation â†’ approval â†’ evidence â†’ gate
```

## 15.2 Storage

```text
<project>/.forge/
  artifact-registry.json
  artifacts/
    <stage>/<artifact-key>/
      draft/
      v1/
      v2/
```

Every version is immutable. The registry stores:

- artifact ID, stage, key, title and kind;
- version and SHA-256;
- source path and generator version;
- validation result and warnings;
- approval reviewer and timestamp;
- rendered HTML/PDF path.

## 15.3 Required artifact matrix

| Stage | Artifact | Kind | Standard |
|---|---|---|---|
| Intake | Project Brief | Markdown | Problem, scope, non-goals, sources |
| Opportunity | Market Research | Markdown | Market, competitors, evidence, recommendation |
| Opportunity | Competitor Matrix | CSV | Named competitors and evidence |
| Users | User Research | Markdown | Personas, jobs, journey, assumptions |
| Experience | Experience and Service Design | UX markdown | Numbered journey, information architecture, empty/loading/error/recovery states, WCAG and keyboard accessibility, usability method/participants/findings, service blueprint, human handoffs, sources |
| Feasibility | Feasibility Report | Markdown | Technical, legal, economic, risks |
| Business case | Business Case | Markdown | Value, costs, metrics, kill criteria |
| Constitution | Product Constitution | Markdown | Principles, quality, security, definition of done |
| Requirements | Requirements Specification | Markdown | EARS, properties, acceptance, traceability |
| Requirements | Machine Spec | JSON | Requirements and trace links |
| Architecture | Architecture Document | Markdown | Context, containers, components, decisions |
| Architecture | ADR | Markdown | Context, decision, alternatives, consequences |
| Security | Threat Model | Markdown | Trust boundaries, STRIDE, controls, ASVS |
| Data | Data Design | Markdown | Entities, ERD, migrations, idempotency |
| Data | OpenAPI Contract | OpenAPI 3.2 | API paths and schemas |
| Plan | Delivery Plan | Markdown | Waves, tasks, test strategy, evidence |
| Plan | Backlog | CSV | Requirement-linked backlog |
| Build | Implementation Record | Markdown | Tasks, files, tests, deviations |
| Build | Source Code | Project files | Real implementation only |
| Verification | Verification Report | Markdown | Scope, tests, results, defects |
| Production | Production Readiness | Markdown | SLOs, observability, backup, rollback |
| Release | Release Notes | Markdown | Version, changes, migration, rollback |
| Operate | Operations Review | Markdown | Metrics, incidents, feedback, backlog |

Machine evidence is generated, not authored: JUnit (from `forge supply-chain --stage release --record`), CycloneDX SBOM (same supply-chain tool) and SARIF (from `forge security --stage <stage> --record`) are produced under `.forge/release/evidence/` and `.forge/security/<stage>/`. `artifact scaffold` and `artifact add` reject these kinds (including legacy `verification/junit` and `release/sbom`) with `artifact_generated`, and content validation rejects hand-written JUnit/CycloneDX/SARIF reports. The supply-chain and security gates remain authoritative for those reports.

## 15.4 Validation

Markdown artifacts must contain every required section and substantive content. Research artifacts must cite sources. Authored machine artifacts are shape-checked:

- JSON must parse.
- OpenAPI must declare `openapi`.
- AsyncAPI must declare `asyncapi`.
- CSV must have a header and rows.

JUnit, CycloneDX and SARIF reports are validated by their tool generators and gates, not accepted as hand-written artifacts. Draft placeholders are rejected for approval.

## 15.5 Gate enforcement

```powershell
forge artifact <project> --action audit --stage <stage>
forge gate <project> --stage <stage> --action pass
```

A gate fails with `gate_artifacts` when any required artifact is missing, draft or unapproved.

For the build stage, Forge also requires:

- all delivery tasks complete;
- task evidence;
- at least one real implementation source file outside `.forge`.

## 15.6 Approval

```powershell
forge artifact <project> --action scaffold --stage requirements --key requirements-spec --complete
forge artifact <project> --action add --stage requirements --key requirements-spec --file artifact.md
forge artifact <project> --action approve --artifact <artifact-id>
```

Only validated artifacts can be approved. Approval is always a human decision.

## 15.7 UI

```powershell
forge serve --project "<project>"
```

The web Run Inspector has a **Run** tab and an **Artifacts** tab. Artifacts show their stage, key, version and approval state, and open in the browser. HTML, PDF, SVG, PNG, JSON, CSV and Markdown are served directly.

The Run Inspector shows artifact totals and missing counts.

## 15.8 Resume and migration

State migrations are automatic on load:

- project schema version is upgraded;
- a backup is written before migration;
- artifact registry and stage artifact fields are added;
- existing answers, research and evidence are preserved.

```powershell
forge upgrade <project>
```

`upgrade` re-audits artifacts and reopens stages with missing or stale artifacts. It never invents content.

## 15.9 Design system

Generated artifact HTML uses the Forge document system: navy and gold palette, serif headings, accessible tables, print styles, status badges and source sections. The combined dossier and user guide are rendered to PDF with local Chromium.

## 15.10 Relationship to tools

- **MarkItDown** converts source documents.
- **Archify** produces architecture and workflow diagrams.
- **Graphify** supplies repository context.
- **Playwright** produces browser evidence and PDFs.
- **Spec Kit/OpenSpec** are import/export targets.
- **JUnit/SARIF/CycloneDX/OpenAPI/AsyncAPI** are machine-readable standards; JUnit, CycloneDX and SARIF are tool-produced evidence (supply-chain/security) and hand-written copies are rejected.

Forge owns the human-authored artifact registry, validation and gate decision; supply-chain and security tool gates own generated evidence.

