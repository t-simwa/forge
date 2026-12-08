# 6. Research and question protocol

## 6.1 Research principle

Forge never asks a project-defining question from the model's memory alone. Research precedes judgement. The engine emits a research request, the Kilo agent completes it with Parallel, and the result is recorded before options are shown.

## 6.2 Stage research

Every stage starts with `stage_research_request`:

```json
{
  "stage": "architecture",
  "objective": "Establish viable architecture patterns and constraints for the product",
  "project_brief": {},
  "prior_answers": {},
  "search_plan": ["market and domain", "technical patterns", "risks and compliance"],
  "source_types": ["standards", "documentation", "case studies", "vendor docs"],
  "deliverable": {
    "synthesis": "markdown",
    "claims": [{"claim": "", "sources": [], "confidence": ""}],
    "contradictions": []
  },
  "record_with": "forge research <project> --stage <stage> --file <json>"
}
```

## 6.3 Batch research

Each question batch gets its own request containing:

- project brief and constitution;
- prior answers and decisions;
- stage research synthesis;
- the exact questions and options;
- recommendation minimum and maximum;
- source requirements;
- output schema.

No batch is presented until its recommendations are recorded.

## 6.4 Parallel tool usage

| Step | Minimum |
|---|---|
| Search | 2–3 `parallel_web_search` calls with distinct objectives and 2–3 queries each |
| Fetch | 3–5 highest-value URLs with `parallel_web_fetch` and a focused objective |
| Cross-check | every critical or surprising claim against a second source |
| Deep research | only for residual gaps, with explicit budget approval |
| Domain verticals | use `parallel_find_verticals` and `parallel_search_vertical` for biomedical, clinical, legal, provider or place data |

A single search is not “research complete”.

## 6.5 Evidence ledger

Every source record contains:

```json
{
  "id": "src_...",
  "url": "",
  "title": "",
  "publish_date": null,
  "retrieved_at": "",
  "excerpt": "",
  "content_hash": "",
  "confidence": "high|medium|low",
  "used_for": ["REQ-001", "ADR-002"]
}
```

Every recommendation links to sources. If evidence is insufficient, Forge records `recommended: []` and an explicit gap.

## 6.6 Contradictions

When sources disagree:

- record both claims;
- state the scope of each;
- set confidence;
- decide whether to research further, ask the user, or defer;
- never average contradictory claims into a false certainty.

## 6.7 Budget

Each project has:

- a research budget in calls or currency;
- a warning threshold;
- an approval threshold;
- a hard stop.

Before exceeding the approval threshold, Forge asks the user with a `question` call showing projected cost, benefit and alternatives and recommends a choice.

## 6.8 Question contract

Every question:

- uses the `question` tool;
- has a header under 30 characters;
- has options with labels and descriptions;
- marks multi-select where appropriate;
- marks exclusive or action options;
- states the recommendation count;
- includes a project-specific reason and source for each recommendation;
- offers `Research and recommend options`, `Brainstorm with me` and `Defer to discovery` where relevant.

## 6.9 Recommendation rules

- Recommend only the options that are genuinely best for this project.
- Do not mark every valid option recommended.
- Match `recommendation_min` to `recommendation_max`.
- Prefer one primary recommendation for single-choice questions.
- Recommended options appear first.
- The user can select any valid option; a non-recommended override is recorded with the reason if provided.
- After each answer, refresh recommendations for the remaining batch using the new context.

## 6.10 Brainstorm

Brainstorm mode:

1. Returns a `brainstorm_request`.
2. Requires research before questions.
3. Produces 3–5 focused questions.
4. Offers three recommended directions first.
5. Records the shortlist and its evidence.

## 6.11 Stop conditions

Forge stops research and asks the user when:

- the budget threshold is reached;
- sources are irreconcilable;
- a legal or safety question requires a professional;
- a decision changes scope or risk tier;
- a private credential or data source would be required.
