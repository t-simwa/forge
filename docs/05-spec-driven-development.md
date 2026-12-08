# 5. Spec-driven development

## 5.1 Principle

The specification is the durable contract between intent and implementation. Code is one output of the contract, not the contract itself.

## 5.2 Canonical model

```json
{
  "spec_version": 1,
  "project_id": "prj_...",
  "intent": {
    "problem": "",
    "users": [],
    "outcomes": [],
    "non_goals": []
  },
  "constraints": [],
  "requirements": [
    {
      "id": "REQ-001",
      "type": "functional",
      "ears": "When <trigger>, the <system> shall <response>.",
      "rationale": "",
      "acceptance": ["AC-001"],
      "priority": "must",
      "source": "src_..."
    }
  ],
  "properties": [
    {
      "id": "PROP-001",
      "statement": "No cross-tenant read is possible.",
      "verification": "property test + adversarial query suite"
    }
  ],
  "decisions": ["ADR-001"],
  "tasks": ["TSK-001"],
  "trace": {
    "REQ-001": {"tasks": ["TSK-001"], "evidence": []}
  }
}
```

## 5.3 EARS forms

Use EARS-style requirements because they expose triggers and outcomes:

- **Ubiquitous:** The system shall …
- **Event-driven:** When <trigger>, the system shall …
- **State-driven:** While <state>, the system shall …
- **Unwanted behaviour:** If <condition>, the system shall …
- **Optional feature:** Where <feature is enabled>, the system shall …

Reject vague requirements such as “handle errors gracefully” unless they are converted into observable behaviour.

## 5.4 Correctness properties

Every money path, state machine, tenancy boundary and idempotent operation gets at least one property. Properties are verified by property-based tests, adversarial suites or formal invariants where practical.

Examples:

- replaying an accepted request produces one logical outcome;
- a failed external call never reports success;
- all ledger transactions balance;
- a tenant can never read another tenant’s row;
- any terminal state is reachable only through legal transitions.

## 5.5 Traceability

Every task references:

- requirement IDs;
- files or components it may change;
- non-goals;
- validation command;
- expected evidence;
- stop condition.

A task is not complete until its evidence is recorded and linked.

## 5.6 Spec lifecycle

```text
constitution → specify → clarify → plan → tasks → implement → verify → converge
```

- **Constitution:** principles and quality attributes.
- **Specify:** behaviour and acceptance.
- **Clarify:** resolve ambiguity with research and questions.
- **Plan:** architecture and delivery.
- **Tasks:** reviewable waves.
- **Implement:** code and tests.
- **Verify:** independent checks.
- **Converge:** reconcile implementation, spec and docs.

## 5.7 Spec-code drift

Forge detects drift when:

- a requirement changes after implementation;
- a task touches code outside its declared scope;
- acceptance evidence is stale relative to the artifact hash;
- a decision is superseded but code still assumes the old one;
- a test is deleted or weakened without a matching spec change.

Drift creates a blocking item or an explicit waiver.

## 5.8 Ecosystem interoperability

Forge uses its own schema but supports:

- **Spec Kit:** export `constitution.md`, spec, plan and tasks in a compatible folder shape; import existing `.specify` artefacts.
- **OpenSpec:** export/import change folders and requirement deltas.

Interop is loss-aware: unsupported fields are preserved in `spec/extensions/` and reported, never silently dropped.

## 5.9 Anti-patterns

- requirements written as implementation instructions;
- a spec that is never checked against code;
- tests that restate the implementation rather than the required behaviour;
- accepting a task because the agent says it is done;
- editing the gate to obtain a pass.
