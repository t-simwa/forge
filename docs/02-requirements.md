# 2. Requirements

Requirement IDs are stable. Every implementation task must cite the IDs it satisfies.

## 2.1 Functional requirements

### Project and idea intake

| ID | Requirement |
|---|---|
| FR-001 | Forge shall create a project from an idea, plan, document, repository URL or local path. |
| FR-002 | Forge shall register every project in a local registry with a stable ID, slug, root path and lifecycle profile. |
| FR-003 | Forge shall support greenfield and brownfield projects. |
| FR-004 | Forge shall preserve the original input, converted text and provenance. |
| FR-005 | Forge shall allow a project to be paused at any checkpoint and resumed in another session without chat history. |

### Lifecycle and stage control

| ID | Requirement |
|---|---|
| FR-010 | Forge shall operate an adaptive lifecycle with stage selection based on project type, risk tier and existing assets. |
| FR-011 | Forge shall expose the current stage, stage status, next action and blockers at all times. |
| FR-012 | Forge shall support skip, redo, pause, resume and abort with recorded reasons and downstream invalidation. |
| FR-013 | Forge shall require explicit gate approval before advancing across a major gate. |
| FR-014 | Forge shall support conditional pass and waiver only with a written reason and expiry or follow-up task. |

### Research

| ID | Requirement |
|---|---|
| FR-020 | Forge shall emit a stage research request before stage questions. |
| FR-021 | Forge shall emit a batch research request before each question batch. |
| FR-022 | Research requests shall include objectives, queries, preferred sources, project context, prior answers and required output schema. |
| FR-023 | Forge shall record source URL, title, publication date when available, excerpt, retrieval date and content hash. |
| FR-024 | Forge shall detect and record contradictions between sources. |
| FR-025 | Forge shall enforce a per-project research budget and require approval before exceeding it. |
| FR-026 | Forge shall support Parallel search, fetch and billed deep research, with deep research gated by policy. |
| FR-027 | Forge shall reject recommendations that have no evidence or an explicit evidence-gap reason. |

### Questions and recommendations

| ID | Requirement |
|---|---|
| FR-030 | Forge shall ask questions through the `question` tool, never as unstructured prose alone. |
| FR-031 | Every option shall have a label, description and exclusivity/multiplicity contract. |
| FR-032 | Forge shall recommend only the options judged best for the project, not every valid option. |
| FR-033 | Recommendation count shall respect the question's minimum and maximum. |
| FR-034 | Every recommendation shall include a project-specific reason, confidence and at least one source unless evidence is explicitly insufficient. |
| FR-035 | Forge shall support defer-to-research and defer-to-discovery actions. |
| FR-036 | Forge shall support a brainstorm mode that researches before generating options. |

### Spec-driven development

| ID | Requirement |
|---|---|
| FR-040 | Forge shall maintain a canonical spec containing intent, scope, non-goals, constraints, requirements, properties, acceptance criteria and decisions. |
| FR-041 | Requirements shall be expressible as EARS-style statements and testable correctness properties. |
| FR-042 | Every implementation task shall link to requirement IDs and expected evidence. |
| FR-043 | Forge shall detect specification drift when implementation changes invalidate a requirement or acceptance criterion. |
| FR-044 | Forge shall import and export Spec Kit and OpenSpec-compatible artefacts. |
| FR-045 | Forge shall support constitution, specify, clarify, plan, task, implement, verify and converge operations. |

### Architecture and delivery

| ID | Requirement |
|---|---|
| FR-050 | Forge shall produce architecture decisions, boundaries, data model, interfaces, failure modes and non-functional targets. |
| FR-051 | Forge shall produce a delivery plan decomposed into reviewable waves with explicit evidence and stop conditions. |
| FR-052 | Forge shall support task execution in waves, with a checkpoint after each wave. |
| FR-053 | Forge shall require tests, static checks and review evidence before a wave is complete. |
| FR-054 | Forge shall record implementation decisions and deviations from plan. |

### Verification and production readiness

| ID | Requirement |
|---|---|
| FR-060 | Forge shall define gate-specific verification commands and acceptance evidence. |
| FR-061 | Forge shall separate generation from acceptance. |
| FR-062 | Forge shall run deterministic checks first and record their raw output. |
| FR-063 | Forge shall refuse to mark a gate passed when required evidence is missing. |
| FR-064 | Forge shall produce a production readiness review covering reliability, security, observability, backup/restore, rollback and operations. |
| FR-065 | Forge shall produce release notes, migration plan and rollback plan before a production release gate. |

### Documentation and artefacts

| ID | Requirement |
|---|---|
| FR-070 | Forge shall maintain per-stage documentation, decisions and evidence. |
| FR-071 | Forge shall generate a combined project dossier in HTML and PDF. |
| FR-072 | Forge shall generate architecture and flow diagrams through Archify. |
| FR-073 | Forge shall maintain a file manifest with hashes for every generated artifact. |
| FR-074 | Forge shall allow a project package to be exported and imported. |

### Repository intelligence

| ID | Requirement |
|---|---|
| FR-080 | Forge shall maintain a capability matrix for the 500-repo landscape plus outside additions. |
| FR-081 | The matrix shall record capability, licence, maturity signal, integration mode and Forge module. |
| FR-082 | Forge shall select runtime integrations only after fit, licence, security and maintenance review. |
| FR-083 | Forge shall attribute borrowed patterns and avoid copying code without licence review. |
| FR-084 | Forge shall update repository intelligence on an explicit refresh command, not on every project run. |

## 2.2 Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | Resume from any checkpoint in a fresh process with no chat history. |
| NFR-002 | No silent data loss: writes are atomic and the event log is append-only. |
| NFR-003 | A project registry can be rebuilt from project state and manifests. |
| NFR-004 | Local-first default; network actions are logged and policy-gated. |
| NFR-005 | No secret, token or credential is written into project state, logs or documentation. |
| NFR-006 | Project documents and evidence remain readable without Forge installed. |
| NFR-007 | The CLI supports Windows PowerShell 5.1 and Node/Python tooling already on this machine. |
| NFR-008 | A stage operation is idempotent: rerunning it does not duplicate state or artifacts. |
| NFR-009 | All external facts in generated docs carry a source and retrieval date. |
| NFR-010 | Forge can operate on projects with paths containing spaces. |
| NFR-011 | Default project root is `D:\Projects\forge-projects`; an explicit override is required if unavailable. |
| NFR-012 | Large documents are converted with MarkItDown, with a fallback path for structure-heavy PDFs. |
| NFR-013 | A project can be locked to prevent two concurrent writers. |
| NFR-014 | The engine must recover from an interrupted command on next start. |
| NFR-015 | The user can inspect the exact next action and why it is required. |

## 2.3 Acceptance criteria for the blueprint

- Every functional requirement is assigned to a module and a lifecycle stage.
- Every gate has a pass definition and evidence list.
- Every stage has entry criteria, exit criteria, questions, research, artifacts and documentation.
- Every state transition is resumable.
- Repo integration has an explicit decision for all 500 repositories.
- Biashara and Pesa-Settle can be mapped onto the lifecycle without changing the engine.
- MarkItDown is the default document intake and is required in global rules.
