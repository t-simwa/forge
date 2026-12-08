# 8. State, resume and checkpointing

## 8.1 Requirement

A user must be able to stop at any point, close the machine, open a new Kilo session, and resume with full recall: current stage, last question, pending research, decisions, artifacts, gates and next action.

## 8.2 Source of truth

The append-only event log is authoritative:

```text
<project>/.forge/events.jsonl
```

Every record is hash-chained:

```json
{
  "seq": 42,
  "id": "evt_...",
  "type": "question.answered",
  "project_id": "prj_...",
  "stage_id": "requirements",
  "timestamp": "...",
  "actor": "user",
  "payload": {},
  "prev_hash": "...",
  "hash": "..."
}
```

The current state is a projection. If the projection is missing or corrupt, Forge rebuilds it from the log.

## 8.3 Checkpoint triggers

A checkpoint is written:

- after every answer;
- after every research source/synthesis batch;
- after every recommendation batch;
- after every spec change;
- after every task/wave completion;
- after every gate result;
- before and after every external side effect;
- on pause and on process exit.

## 8.4 Checkpoint content

```json
{
  "id": "cp_...",
  "project_id": "prj_...",
  "event_seq": 42,
  "event_hash": "...",
  "stage": "architecture",
  "gate": {"id": "G7", "status": "open"},
  "pending": {
    "question": "q_...",
    "research_request": "rr_...",
    "approval": null
  },
  "next_action": "research batch 2",
  "artifacts": ["sha256:..."],
  "created_at": "..."
}
```

## 8.5 Resume algorithm

1. Acquire the project lock.
2. Read `project.json`.
3. Rebuild or verify the projection from the event log to the last checkpoint.
4. Detect incomplete writes and incomplete commands.
5. Reconstruct the stage, pending question/research and next action.
6. Verify artifact hashes.
7. Show a resume summary: project, stage, last decision, pending item, next action, warnings.
8. Continue only after the user confirms or explicitly says resume.

## 8.6 Crash recovery

- Writes use temp file + fsync + atomic rename.
- Partial events are ignored and reported.
- If an artifact is missing, the gate is blocked and regeneration is required.
- If the event hash chain is broken, Forge stops and refuses to advance.
- A lock file older than the configured timeout is reported; it is never deleted silently.

## 8.7 Project registry

Registry path:

```text
C:\Users\Ted Simwa\.config\kilo\forge\projects.json
```

Mirror:

```text
<project>/.forge/project.json
```

Registry fields:

```json
{
  "id": "prj_...",
  "slug": "biashara",
  "name": "Biashara",
  "root": "D:\\Projects\\forge-projects\\biashara",
  "profile": "product",
  "status": "paused",
  "current_stage": "requirements",
  "last_checkpoint": "cp_...",
  "last_opened": "...",
  "pinned": false,
  "archived": false
}
```

If the registry is lost, `forge projects --rebuild` scans project roots for `.forge/project.json`.

## 8.8 Pause and resume contract

`forge stage <project> --action pause` records:

- reason;
- checkpoint;
- pending work;
- next action;
- open questions;
- blockers.

Resume shows that exact record before doing anything else.

## 8.9 Invalidation

When an upstream artifact or decision changes:

- downstream gates become `stale`;
- dependent tasks are flagged;
- spec trace links are rechecked;
- a new checkpoint is written.

No stale gate may pass without re-verification.
