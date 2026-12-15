---
name: forge-security
description: "Use when Forge is working in the Security, privacy and compliance stage (security): Make trust boundaries and obligations explicit. Gate G8 requires the declared artifacts."
allowed-tools: Read, Write, Edit, Bash
---

# Forge Security, privacy and compliance

## When to use

Make trust boundaries and obligations explicit.
Use this skill for the matching Forge stage only. Read the project spec, decisions,
open questions and prior evidence before creating or changing artifacts.

## Inputs

- Gate: `G8`
- Research queries: threat modelling, privacy compliance
- Current project state and approved evidence packets
- Repository state, open review findings and working-tree diff

## Required artifacts

- `threat-model` (markdown, brownfield, product, regulated): Threat Model

## Process

1. Confirm the current stage and gate with `forge status <project>` and `forge next <project>`.
2. Read the canonical spec, prior artifacts, decisions and the relevant repository context.
3. Ask every blocking question before implementation; do not invent approvals.
4. Produce only the artifacts this stage declares. Use the scaffold when one exists.
5. Record evidence, sources and review findings with the artifact.
6. Run the stage checks, then request the gate through the normal approval flow.
7. Stop on a failed gate, missing artifact, unresolved question or policy denial.

## Gate rules

- Gate `G8` is the only advance path for this stage.
- Required artifacts must be complete, reviewed and approved; drafts do not pass.
- Evidence must bind to the current commit, tree and artifact hashes.
- Never weaken a test, gate, policy or approval to make the stage pass.
- If required evidence cannot be produced, record the blocker and stop.

## Commands

```powershell
forge status <project>
forge next <project>
forge artifact list <project> --stage security
forge review evidence <project>
forge gate <project>
```

## Handoff

Hand off to the next stage only after gate `G8` passes. Include the approved
artifact IDs, evidence packet, decisions, open risks and the next-stage questions.

## References

- `references/stage.json`: machine-readable gate, artifacts, queries and profile data.
