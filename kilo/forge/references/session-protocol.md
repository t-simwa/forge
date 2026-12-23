# Forge session protocol reference

The Forge CLI exposes a deterministic `forge-session-v1` JSON screen for interactive sessions.
The Kilo skill renders the screen with the `question` tool and `todowrite`; it never invents state.

## Invocation

```powershell
forge --json session --action home
forge --json session "<project-or-path>" --action project
forge --json session --action projects
forge --json session --action welcome
forge --json session --action features
forge --json session --action features --category quality
forge --json session --path "<project-folder>" --action feature --feature validate
```

- `home` chooses `welcome` when no projects exist, otherwise always returns `project_picker`
  (existing projects, with the last active project marked recommended) so a blank `/forge` never
  jumps straight into a project without the user's choice.
- `project` requires a project reference or `--path`; choosing a project from the picker switches
  to its project screen.
- `features` lists categories; with `--category` it lists capabilities.
- `feature` needs `--feature <id>`; including a project pre-fills `<project>` and `<stage>` in
  command templates. `project_missing` is `true` when the capability needs a project.

## Envelope

Every successful response contains:

| Field | Meaning |
|---|---|
| `session`, `session_version` | Protocol identity (`forge-session-v1`, `1`) |
| `screen` | Welcome, picker, project state, feature hub/category/detail |
| `headline`, `message` | Short title and plain explanation |
| `narration` | 2–5 sentence fragments safe to speak directly |
| `project` | Project summary (when applicable): name, slug, root, profile, stage, gate, progress |
| `progress` | Lifecycle percent, gate, runbook counts and `todos` for `todowrite` |
| `recommended` | Choice id the engine suggests (never auto-select it) |
| `choices` | Full choice objects: `id`, `label`, `description`, `kind`, `command`, `mutating`, `needs_input`, `project` |
| `question` | Ready-to-pass `question` tool payload: `header`, `question`, `options`, `multiple` |
| `card` | Approval card (approval/interrupted/failed/manual screens) |
| `question_batches`, `questions` | Pending stage questions with option labels/values and record templates |
| `feature_hub`, `feature` | Category catalogue and capability detail with pre-filled actions |

Screen-specific fields are described below. All choices include a `kind` that tells the skill how
to act:

- `command` — run `command` with Bash. If `mutating` is true, confirm the user chose it (the
  `question` selection is usually enough; for featured actions ask an explicit confirm).
- `start_form` — collect `needs_input.fields` with `question`, then build the start command.
- `project` — switch conversation to that project with `session --action project`.
- `feature_hub`, `feature` — navigate to the feature engine screens.
- `input_command` — ask for `needs_input`, substitute the value safely, then run `command`.
- `ask_questions` — use the stage question flow.
- `projects`, `home`, `exit` — navigate to the picker/home or end the session.

## Screens

### `welcome`

No projects exist yet. Choices start with an idea, a document, a repository, an archive import,
features or exit. `start_idea` carries `needs_input.fields` for `idea`, `name` and `profile`;
`start_document` and `start_repository` ask for paths and names; `start_import` asks for archive and
destination. Ask the fields with `question`, verify paths with `Glob`/`Read`, run the matching
`forge --json idea/import` command once, then refresh `session` for the new project.

### `project_picker`

Several projects exist without an active choice. Each project choice has `project` (slug/id) and
`description` (stage, profile, status). When chosen, run `session "<slug>" --action project`.
Also offers starting a new project, feature hub, portfolio summary and exit. `extra.projects`
contains the full registry rows when there are more than ten.

### `approval`

The next runbook step is ready. Use `narration` and `card` to explain:

- what will happen (`step.title`, `step.detail`)
- where it works (`card.acts_on.root`, branch/commit)
- risk (`card.risk`)
- commands and artifacts (`card.runs`, `card.preview`)
- evidence/policy (`card.evidence`, `card.policy`)
- what happens if it fails (`card.failure`)
- approval facts: single use, 30 minutes, bound to the card hash and project state.

Choices: `approve`, `review_diff`, `review_evidence`, `reject`, `pause`, `features`, `switch`,
`exit`. The engine recommends `review_diff` when the working tree has changes or risk is high; it
recommends `approve` only when there are no visible changes and risk is not high.

- **Approve**: run the exact `approve` command with the shown `step_id`/`card_hash`. Never change the
  hash. If `stale_card` occurs, refresh and present the new card.
- **Reject**: ask for a reason with `question`; substitute it into the reject template and run.
- **Review**: run the read-only command, summarise highlights, then refresh and show approval again.
- **Pause**: run the displayed pause command.
- **Exit**: summarise and clear todos.

### `questions`

The current step is the questions batch. The response contains:

- `question_batches`: full batch structures, including `research_required`, `batch`,
  `batch_research_request`, and `question_tool.questions`.
- `questions`: flattened pending questions with `id`, `question`, `options` (label, value,
  description, recommended), `multiple`, `research_required`, and `record_command_template`.

Flow:

1. If the first batch has `research_required: true`, research first. Use Parallel search/fetch when
   available and permitted, follow `research_required` rules in the batch, write the recommendation
   JSON in the expected shape, and run the displayed `recommend` command. Then refresh `session`.
2. For each pending question, call `question` with its header/question/options. Map the selected
   label back to the option `value` (strip a leading `(Recommended) ` if needed). Run the exact
   record template with `--value "<value>"` once per selected value; add `--note` only when the
   user gives one.
3. After recording all pending answers, refresh session. The questions step completes and the
   next runbook step appears.
4. High-level choices include answering now, researching first (when needed), pausing, feature hub,
   switching projects and exit.

### `manual_wait`

The executor is set to `manual`, so Forge wrote a prompt at `prompt_path` and the step is
`awaiting_execution`. Explain the path, let the user run it with their own agent/tools, and when
they report it finished run the displayed `run next` command to get a fresh approval card. A manual
step still needs explicit approval before Forge validates and records it.

### `human_wait`

A human-only setup step is blocking. Never request passwords/tokens in chat. Offer wizard status,
the human step runbook, refresh after setup, pause, features or exit. `extra.human_steps` lists the
blocking steps when available.

### `interrupted`

The step or run was interrupted. The response includes `step_id`, `run_id`, optional `journal`
summary and the approval card. Choices include:

- `resume` (recommended): `forge --json run "<project>" --action resume --step "<step-id>"`. This
  continues with the original unexpired approval and replayed journal context; it is blocked if the
  approval expired, changed scope, or a side effect needs reconciliation.
- `journal_status` / `inspect_journal`: read-only journal views.
- `review_diff`: inspect changes before resuming.
- features/switch/exit.

On `approval_expired` or `approval_resume`, explain the approval is no longer valid and offer a
fresh approval card through `run next`. On `journal_reconcile`, stop and ask the user to verify the
uncertain external side effect before retrying; never blindly retry.

### `paused`

Project is paused (`project.status == "paused"`). Show the pause reason; recommend Resume
(`forge --json resume "<project>"`); also offer status, features, switch, exit.

### `failed` / `rejected`

Show `error` and recommend “Prepare fresh approval” (`forge --json run next "<project>"`), plus
review diff/evidence, features, pause, switch, exit. Explain missing prerequisites in plain words
and never hide failure.

### `stage_complete` / `completed`

- `stage_complete`: no active runbook step; recommend checking next steps (`run next`), plus docs,
  features, switch, exit.
- `completed`: project lifecycle complete; offer final docs, verify, eval, features, switch, exit.
  Congratulate briefly and clear the todo list.

## Feature engine screens

- `feature_hub`: categories with short descriptions. Ask the category question, then call
  `session --action features --category <id>`.
- `feature_category`: capabilities in that category. Ask which capability, then call
  `session --action feature --feature <id> [project]`.
- `feature_detail`: `feature` has `summary`, `good_for`, `notes`, `actions` (`label`, `command`,
  `mutating`), `requires_project`, `project_missing`. Commands are pre-filled with the project slug
  and current stage when a project was provided. Ask the action question; if `project_missing`, ask
  the user to choose/create a project first. Before running mutating commands, confirm with the
  user. If a command contains `<...>` placeholders, collect those values first.

## Installation and sync

Repo source: `kilo/forge/SKILL.md` and this `references/` folder. Install into any Kilo session:

```powershell
python D:\Projects\forge\scripts\install_kilo_integration.py
```

The installer copies the skill to `%USERPROFILE%\.config\kilo\skills\forge\` and the `/forge`
launcher to `%USERPROFILE%\.config\kilo\command\forge.md` (plus `.kilo/command/forge.md` when that
folder exists). Use `--kilo-home <path>` for another installation root or `--dry-run` to preview.
