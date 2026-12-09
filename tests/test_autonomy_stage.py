from __future__ import annotations

from pathlib import Path

from conftest import Forge


def test_runbook_completes_intake_gate_and_advances(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    research = Path(forge.run("run", "--path", str(root), "--action", "next")["step"]["workspace"])
    (research / "research.json").write_text(
        '{"status":"complete","synthesis":"Research.","sources":[{"url":"https://example.com","title":"Source","excerpt":"Evidence.","confidence":"high"}],"claims":[{"claim":"Scope must be explicit.","sources":["https://example.com"],"confidence":"high"}]}',
        encoding="utf-8",
    )
    first = forge.run("run", "--path", str(root), "--action", "next")["step"]
    forge.run("run", "--path", str(root), "--action", "approve", "--step", first["id"])
    for _ in range(4):
        data = forge.run("next", "--path", str(root), "--stage", "intake")
        batches = [b for b in data["question_batches"] if b["question_count"]]
        if not batches:
            break
        for batch in batches:
            for q in batch["question_tool"]["questions"]:
                values = [o["value"] for o in q["options"] if not o["value"].startswith("__")][
                    : q["recommendation_min"]
                ]
                args = ["answer", "--path", str(root), "--stage", "intake", "--question", q["id"]]
                for value in values:
                    args += ["--value", value]
                forge.run(*args)
    question_step = forge.run("run", "--path", str(root), "--action", "next")["step"]
    if question_step["kind"] == "questions":
        forge.run("run", "--path", str(root), "--action", "approve", "--step", question_step["id"])
    forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "intake",
        "--complete",
        "--register",
        "--approve",
    )
    for _ in range(5):
        step = forge.run("run", "--path", str(root), "--action", "next")["step"]
        if step is None:
            break
        result = forge.run("run", "--path", str(root), "--action", "approve", "--step", step["id"])
        assert result["step"]["status"] == "complete"
        if step["kind"] == "advance":
            break
    status = forge.run("status", "--path", str(root))
    assert status["current_stage"] == "opportunity"
