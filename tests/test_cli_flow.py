from __future__ import annotations

import json
import subprocess
from pathlib import Path

from conftest import Forge


def research_payload(stage: str) -> dict:
    return {
        "status": "complete",
        "synthesis": f"Evidence synthesis for {stage}.",
        "sources": [
            {
                "url": f"https://example.com/{stage}",
                "title": f"{stage} source",
                "excerpt": f"Evidence for {stage}.",
                "confidence": "high",
            }
        ],
        "claims": [
            {
                "claim": f"{stage} is required for this product.",
                "sources": [f"https://example.com/{stage}"],
                "confidence": "high",
            }
        ],
    }


def recommend_payload(batch: dict, values: dict[str, list[str]]) -> dict:
    questions = batch["question_tool"]["questions"]
    return {
        "research_status": "complete",
        "questions": {
            q["id"]: {
                "recommended": values[q["id"]],
                "reason": f"{q['id']} is the best fit for this product.",
                "sources": ["https://example.com/research"],
            }
            for q in questions
        },
    }


def write_json(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def approve_artifacts(forge: Forge, root: Path, stage: str) -> None:
    result = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        stage,
        "--complete",
        "--register",
        "--approve",
    )
    assert result["ok"] is True


def test_idea_creates_registered_project(forge: Forge, project: tuple[dict, Path]) -> None:
    data, root = project
    assert data["ok"] is True
    assert Path(data["root"]) == root
    assert (root / ".forge" / "project.json").exists()
    projects = forge.run("projects")
    assert len(projects["projects"]) == 1
    status = forge.run("status", "--path", str(root))
    assert status["current_stage"] == "intake"
    assert status["pending"]["unanswered"]


def test_research_recommend_answer_and_resume(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    next_data = forge.run("next", "--path", str(root))
    assert next_data["batch_research_required"] is True
    research = write_json(tmp_path / "research.json", research_payload("intake"))
    forge.run("research", "--path", str(root), "--stage", "intake", "--file", str(research))
    batch = next_data["question_batches"][0]
    payload = recommend_payload(batch, {"profile": ["product"], "scope": ["no-mobile"]})
    pay = write_json(tmp_path / "rec.json", payload)
    result = forge.run(
        "recommend",
        "--path",
        str(root),
        "--stage",
        "intake",
        "--batch",
        str(batch["batch"]),
        "--file",
        str(pay),
    )
    assert result["ok"] is True
    first = forge.run(
        "answer",
        "--path",
        str(root),
        "--stage",
        "intake",
        "--question",
        "profile",
        "--value",
        "product",
    )
    assert first["answer"]["values"] == ["product"]
    paused = forge.run("pause", "--path", str(root), "--reason", "test")
    assert paused["checkpoint"]["stage"] == "intake"
    resumed = forge.run("resume", "--path", str(root))
    assert resumed["current_stage"] == "intake"


def test_gate_requires_evidence_then_advances(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    fail = forge.run("gate", "--path", str(root), "--stage", "intake", "--action", "pass", ok=False)
    assert fail["_returncode"] == 2
    evidence = write_json(
        tmp_path / "evidence.json",
        {"command": "pytest", "exit_code": 0, "stdout": "ok", "artifact_hashes": []},
    )
    forge.run("evidence", "--path", str(root), "--stage", "intake", "--file", str(evidence))
    blocked = forge.run(
        "gate", "--path", str(root), "--stage", "intake", "--action", "pass", ok=False
    )
    assert blocked["code"] == "gate_artifacts"
    approve_artifacts(forge, root, "intake")
    passed = forge.run("gate", "--path", str(root), "--stage", "intake", "--action", "pass")
    assert passed["status"] == "pass"
    advanced = forge.run("stage", "--path", str(root), "--stage", "intake", "--action", "next")
    assert advanced["current"] == "opportunity"


def test_spec_plan_task_and_docs(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    forge.run(
        "answer",
        "--path",
        str(root),
        "--stage",
        "intake",
        "--question",
        "profile",
        "--value",
        "product",
    )
    spec = forge.run("spec", "--path", str(root), "--action", "derive")
    assert spec["validation"]["ok"] is True
    assert spec["spec"]["requirements"]
    plan = forge.run("plan", "--path", str(root))
    assert len(plan["plan"]["waves"]) == 3
    task_id = plan["plan"]["tasks"][0]["id"]
    started = forge.run("task", "--path", str(root), "--task", task_id, "--action", "start")
    assert started["task"]["status"] == "in_progress"
    docs = forge.run("docs", "--path", str(root), "--format", "md,html")
    assert Path(docs["files"]["md"]).exists()
    assert Path(docs["files"]["html"]).exists()


def test_repository_intelligence(forge: Forge) -> None:
    summary = forge.run("repo", "--summary")
    assert summary["count"] >= 500
    found = forge.run("repo", "--query", "markitdown")
    assert found["count"] >= 1
    assert any("markitdown" in row["repository"].lower() for row in found["rows"])


def test_export_import_and_chain(forge: Forge, project: tuple[dict, Path], tmp_path: Path) -> None:
    _, root = project
    archive = tmp_path / "project.zip"
    exported = forge.run("export", "--path", str(root), "--output", str(archive))
    assert Path(exported["path"]).exists()
    destination = tmp_path / "restored"
    imported = forge.run("import", str(archive), "--root", str(destination))
    assert ignored_ok(imported)
    restored = forge.run("verify", "--path", str(destination))
    assert restored["chain"]["ok"] is True


def ignored_ok(data: dict) -> bool:
    # Import may return a fresh project id but must have succeeded.
    assert data.get("ok") is True or data.get("project")
    return True


def test_skip_redo_and_pause(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    forge.run(
        "stage",
        "--path",
        str(root),
        "--stage",
        "opportunity",
        "--action",
        "skip",
        "--reason",
        "not needed for prototype",
    )
    status = forge.run("status", "--path", str(root))
    assert status["current_stage"] == "intake"
    forge.run("stage", "--path", str(root), "--stage", "opportunity", "--action", "redo")
    status = forge.run("status", "--path", str(root))
    assert status["current_stage"] == "opportunity"
    forge.run("pause", "--path", str(root), "--reason", "end of day")
    resumed = forge.run("resume", "--path", str(root))
    assert resumed["status"] == "active"


def test_spec_export_creates_interop_bundle(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    forge.run(
        "answer",
        "--path",
        str(root),
        "--stage",
        "intake",
        "--question",
        "profile",
        "--value",
        "product",
    )
    out = tmp_path / "spec-kit"
    result = forge.run("spec", "--path", str(root), "--action", "export", "--output", str(out))
    assert result["ok"] is True
    for name in ("spec.json", "requirements.md", "properties.md", "constitution.md"):
        assert (out / name).exists()
    assert (out / "openspec" / "changes").exists()


def test_budget_blocks_overspend(forge: Forge, project: tuple[dict, Path], tmp_path: Path) -> None:
    _, root = project
    payload = {
        "status": "complete",
        "synthesis": "test",
        "sources": [{"url": "https://example.com", "title": "example"}],
        "claims": [{"claim": "test", "sources": ["https://example.com"]}],
        "budget_units": 30,
    }
    file = tmp_path / "research.json"
    file.write_text(json.dumps(payload), encoding="utf-8")
    result = forge.run(
        "research", "--path", str(root), "--stage", "intake", "--file", str(file), ok=False
    )
    assert result["code"] == "research_budget"
    approved = forge.run(
        "budget", "--path", str(root), "--approve", "50", "--reason", "deep market work"
    )
    assert approved["budget"]["limit"] == 50


def test_task_completion_requires_evidence(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    plan = forge.run("plan", "--path", str(root))
    task = plan["plan"]["tasks"][0]["id"]
    result = forge.run(
        "task", "--path", str(root), "--task", task, "--action", "complete", ok=False
    )
    assert result["code"] == "task_evidence"


def test_markitdown_intake(forge: Forge, tmp_path: Path) -> None:
    source = tmp_path / "brief.md"
    source.write_text("# Brief\n\nThe product reconciles invoices.", encoding="utf-8")
    root = tmp_path / "doc-project"
    result = forge.run("idea", "--name", "Doc Project", "--doc", str(source), "--root", str(root))
    assert result["ok"] is True
    project = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    assert project["brief"]["sources"]


def test_full_lifecycle_resume_and_dossier(forge: Forge, tmp_path: Path) -> None:
    root = tmp_path / "projects" / "synthetic"
    forge.run(
        "idea",
        "Synthetic multi-tenant service with payments and reconciliation",
        "--name",
        "Synthetic",
        "--profile",
        "product",
        "--root",
        str(root),
    )
    stages = [
        "intake",
        "opportunity",
        "users",
        "experience",
        "feasibility",
        "business-case",
        "constitution",
        "requirements",
        "architecture",
        "security",
        "data",
        "plan",
        "build",
        "verification",
        "production",
        "release",
        "operate",
    ]
    research = tmp_path / "research.json"
    research.write_text(json.dumps(research_payload("all")), encoding="utf-8")
    for stage in stages:
        forge.run("research", "--path", str(root), "--stage", stage, "--file", str(research))
        for _ in range(6):
            next_data = forge.run("next", "--path", str(root), "--stage", stage)
            open_batches = [b for b in next_data["question_batches"] if b["research_required"]]
            if not open_batches:
                break
            batch = open_batches[0]
            values = {}
            for q in batch["question_tool"]["questions"]:
                normal = [o["value"] for o in q["options"] if o.get("value")]
                count = q["recommendation_min"]
                values[q["id"]] = normal[:count]
            rec = recommend_payload(batch, values)
            rec_file = tmp_path / f"rec-{stage}-{batch['batch']}.json"
            rec_file.write_text(json.dumps(rec), encoding="utf-8")
            forge.run(
                "recommend",
                "--path",
                str(root),
                "--stage",
                stage,
                "--batch",
                str(batch["batch"]),
                "--file",
                str(rec_file),
            )
            for q in batch["question_tool"]["questions"]:
                args = ["answer", "--path", str(root), "--stage", stage, "--question", q["id"]]
                for value in values[q["id"]]:
                    args += ["--value", value]
                forge.run(*args)
        evidence = tmp_path / f"ev-{stage}.json"
        evidence.write_text(
            json.dumps({"command": "pytest", "exit_code": 0, "stdout": "ok"}), encoding="utf-8"
        )
        forge.run("evidence", "--path", str(root), "--stage", stage, "--file", str(evidence))
        if stage == "build":
            (root / "main.py").write_text("print('synthetic implementation')\n", encoding="utf-8")
            plan_data = forge.run("plan", "--path", str(root))
            task_evidence = tmp_path / "task-evidence.json"
            task_evidence.write_text(
                json.dumps({"command": "pytest", "exit_code": 0, "stdout": "ok"}), encoding="utf-8"
            )
            for task in plan_data["plan"]["tasks"]:
                forge.run("task", "--path", str(root), "--task", task["id"], "--action", "start")
                forge.run(
                    "task",
                    "--path",
                    str(root),
                    "--task",
                    task["id"],
                    "--action",
                    "complete",
                    "--evidence-file",
                    str(task_evidence),
                )
        approve_artifacts(forge, root, stage)
        if stage == "release":
            (root / "tests").mkdir(exist_ok=True)
            (root / "tests" / "test_synthetic.py").write_text(
                "def test_true():\n    assert True\n", encoding="utf-8"
            )
            for command in (
                ["git", "init"],
                ["git", "config", "user.email", "dev@example.com"],
                ["git", "config", "user.name", "Dev"],
                ["git", "add", "-A"],
                ["git", "commit", "-m", "synthetic release"],
            ):
                subprocess.run(
                    command,
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
            supply = forge.run("supply-chain", "--path", str(root), "--stage", stage, "--record")
            assert supply["ok"] is True, supply.get("blockers")
            assert Path(supply["artifacts"]["attestation"]["path"]).exists()
        gate = forge.run("gate", "--path", str(root), "--stage", stage, "--action", "pass")
        assert gate["status"] == "pass"
        forge.run("stage", "--path", str(root), "--stage", stage, "--action", "next")
    final = forge.run("status", "--path", str(root))
    assert final["status"] == "complete"
    spec = forge.run("spec", "--path", str(root), "--action", "derive")
    assert spec["validation"]["ok"] is True
    docs = forge.run("docs", "--path", str(root), "--format", "md,html")
    assert Path(docs["files"]["html"]).exists()
    verify = forge.run("verify", "--path", str(root))
    assert verify["chain"]["ok"] is True


def test_existing_project_migrates_and_reopens(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    state_file = root / ".forge" / "project.json"
    project_data = json.loads(state_file.read_text(encoding="utf-8"))
    project_data["schema_version"] = 1
    project_data.pop("artifact_contract_version", None)
    project_data.pop("artifact_registry", None)
    state_file.write_text(json.dumps(project_data), encoding="utf-8")
    upgraded = forge.run("upgrade", "--path", str(root))
    assert upgraded["schema_version"] == 4
    assert (root / ".forge" / "project.v1.backup.json").exists()
    assert upgraded["missing_stages"] == 17
