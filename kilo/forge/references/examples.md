# Forge interactive examples

These are example conversations the skill should be able to handle using only
`forge --json session` and the chosen Forge commands.

## 1. Starting from an idea

User: “Use Forge to build me a simple booking app for my salon.”

Skill flow:

1. `forge --version` → works.
2. `forge --json session --action home` → `screen: welcome`.
3. Ask `question` with the welcome choices → user picks **Start with an idea**.
4. Ask the `start_idea` fields using `question`: idea, name, profile.
5. Run `forge --json idea "<idea>" --name "Salon Booking" --profile product`.
6. Update the todo list, then `forge --json session "salon-booking" --action project`.
7. Show the first approval card in plain language and ask the approval question.

## 2. Continuing a project

User: “What is next on Biashara?”

1. `forge --json session "biashara" --action project` → `screen: approval` (or questions/manual/
   human/interrupted etc.).
2. Update `todowrite` from `progress.todos`.
3. Summarise the card and ask the approval choices. Never approve without the user's selection.

## 3. Answering stage questions

User: “Ask me the questions Forge needs.”

1. `forge --json session "<project>" --action project` → `screen: questions`.
2. If the pending batch has `research_required: true`, research with the available Parallel tools,
   write the recommendation JSON, run the displayed `recommend` command, then refresh session.
3. For each pending question, call `question` with its options. Map the selected label to the
   option `value`, run the `record_command_template` with `--value`, and continue.
4. Refresh session; the questions step completes and the next approval card appears.

## 4. Reviewing before approving

User: “Show me what this step changes.”

1. On `approval`, user chooses **Review diff**.
2. Run `forge --json review diff "<project>" --step "<step-id>"`.
3. Summarise the key changed files and behaviour in a few bullets, not the whole patch.
4. Refresh session and offer approval choices again. If the user now chooses **Approve and run**,
   execute the exact approve command with the displayed card hash.

## 5. Rejecting a step

User: “No, I want the plan to be simpler.”

1. User chooses **Reject step**.
2. Ask a short question for the reason (offer examples + custom answer).
3. Run `forge --json run "<project>" --action reject --step "<step-id>" --reason "<reason>"`.
4. Refresh session; it shows the failed/rejected screen with a fresh-approval option.

## 6. Human setup and secrets

User: “It says it needs GitHub login.”

1. Session returns `screen: human_wait`.
2. Explain that the user must perform this step, and secrets stay local and hidden.
3. Run `forge --json wizard "<project>" --action status` or the runbook command to show steps.
4. Never ask for a password/API key in `question`; after the user finishes, refresh session.

## 7. Crash recovery

User: “My computer died while Forge was working. Can we continue?”

1. `forge --json session "<project>" --action project` → `screen: interrupted`.
2. Explain the journal and recommend **Resume interrupted step**.
3. Run `forge --json run "<project>" --action resume --step "<step-id>"`.
4. If it reports `approval_expired` or `approval_resume`, explain that a fresh approval is needed
   and run `forge --json run next "<project>"` to show a new card. If it reports `journal_reconcile`,
   inspect the journal and ask the user to verify the uncertain external action before retrying.

## 8. Finding an advanced feature

User: “Can Forge check accessibility?”

1. `forge --json session --action features --category quality` (or start from the feature hub).
2. Find the **Accessibility audit** choice and run
   `forge --json session --action feature --feature accessibility --path "<project-root>"`.
3. Show the explanation, ask the action question, confirm the command, run it, show the result, and
   refresh the session.

## 9. Pausing and resuming

User: “Let's stop for today.”

1. On any project screen, user chooses **Pause project** (or it is offered in the menu).
2. Run `forge --json pause "<project>" --reason "<reason>"`; confirm and clear/update todos.
3. Later, `forge --json session "<project>" --action project` shows `paused`; the user chooses
   **Resume project**.

## 10. Finishing

When `completed` appears, congratulate the user, summarise the final stage, offer `docs`, `verify`,
`eval`, `features`, switching projects or exit. If the user exits, clear `todowrite` and end with a
short handoff summary.
