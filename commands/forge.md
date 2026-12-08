---
description: Forge — research-first, spec-driven engine that takes a software product from idea to production with resumable stages, evidence gates and full documentation
---

Use the installed `forge` CLI. The engine is:

```text
D:\Projects\forge
```

Projects live under:

```text
D:\Projects\forge-projects
```

`$ARGUMENTS` is the idea, project reference or requested action. If empty, open the menu.

## Step 0 — Diagnose

```powershell
forge --json doctor
```

If a required check fails, report it and stop.

## Step 1 — Open the menu

If `$ARGUMENTS` names a project or a clear action, skip the menu and resolve it. Otherwise ask exactly:

Header: `Forge`
Question: "What should Forge do?"

Options:

- **Start a product** — create a new project from an idea, document or repository.
- **Resume a product** — continue a paused or existing project.
- **Explore lifecycle** — show stages, gates and profiles.
- **Repository intelligence** — query the 500-repo capability matrix.

Use the `question` tool.

## Step 2 — Start or resume

Start:

```powershell
forge --json idea "<idea>" --name "<name>" --profile product
```

For a document use `--doc <path>`. For a repository use `--repo <path>`.

Resume:

```powershell
forge --json projects
forge --json resume <project>
```

Show the resume summary before continuing: stage, last decision, pending item, next action and warnings.

## Step 3 — Stage research

```powershell
forge --json next <project>
```

Read `stage_research_request`. Before asking any stage question:

1. Run 2–3 `parallel_web_search` calls with distinct objectives and 2–3 queries each.
2. Fetch the 3–5 highest-value URLs with `parallel_web_fetch`.
3. Cross-check critical claims against a second source.
4. Use billed deep research only with approval.
5. Write a JSON payload with `status`, `synthesis`, `sources` and `claims`.
6. Record it:

```powershell
forge --json research <project> --stage <stage> --file <research.json>
```

Every source needs `url` and `title`; every claim needs at least one source.

## Step 4 — Batch research and recommendations

`next` returns `question_batches`. Do not present a batch until `recommendations_recorded` is true.

For the first batch with `research_required: true`:

1. Research the exact questions against the project brief and prior answers.
2. Recommend only the options genuinely best for this project.
3. Respect `recommendation_min` and `recommendation_max`.
4. Cite at least one URL per recommendation.
5. Write the payload:

```json
{
  "research_status": "complete",
  "questions": {
    "question-id": {
      "recommended": ["option-value"],
      "reason": "Project-specific reason.",
      "sources": ["https://..."]
    }
  }
}
```

6. Record it:

```powershell
forge --json recommend <project> --stage <stage> --batch <n> --file <recommendations.json>
```

7. Re-run `forge --json next <project> --stage <stage>` and present the returned `question_tool`.

Never mark every valid option recommended. If evidence is insufficient, recommend `[]` and state the gap.

## Step 5 — Ask and answer

Use the `question` tool with the returned `question_tool.questions`. Every option has a description; recommended options are first and labelled.

After the user answers:

```powershell
forge --json answer <project> --stage <stage> --question <qid> --value <value>
```

For multi-select questions repeat `--value`. After each answer, re-run `next`; if the next batch needs research, repeat Step 4 before asking it.

Never invent an answer. Never advance without a checkpoint.

## Step 6 — Evidence and gates

Before a gate:

1. Run the actual validation command.
2. Record the receipt:

```powershell
forge --json evidence <project> --stage <stage> --file <evidence.json>
```

Evidence payload:

```json
{"command": "pytest", "exit_code": 0, "stdout": "…", "artifact_hashes": []}
```

Then:

```powershell
forge --json gate <project> --stage <stage> --action pass
forge --json stage <project> --stage <stage> --action next
```

A gate never passes without evidence. Conditional pass and waiver require a reason and approval. If the gate fails, repair the artifact; do not weaken the gate.

## Step 7 — Spec, plan and delivery

```powershell
forge --json spec <project> --action derive
forge --json spec <project> --action validate
forge --json spec <project> --action export --output <dir>
forge --json plan <project>
forge --json task <project> --task <task-id> --action start
forge --json task <project> --task <task-id> --action complete --evidence-file <json>
```

Every task links to requirement IDs. No task completes without evidence.

## Step 8 — Documentation

```powershell
forge --json docs <project> --format md,html,pdf
```

Return the absolute HTML and PDF paths. State any warning, including unavailable PDF rendering.

## Step 9 — Pause and resume

```powershell
forge --json pause <project> --reason "<reason>"
```

A new session resumes with:

```powershell
forge --json resume <project>
```

Show the checkpoint and next action before doing work.

## Rules

- Software products only.
- Greenfield and brownfield.
- Research before questions.
- Recommendations are project-specific, not every valid option.
- No gate pass without evidence.
- Full checkpointing after every answer, research result, recommendation, evidence and gate.
- Local-first; no network by default.
- Never claim a visual or browser check without evidence.
- Never edit state files manually when a CLI command exists.
