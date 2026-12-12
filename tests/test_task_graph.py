from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import tasks
from forge.core import read_json


def _data(root: Path) -> dict:
    return read_json(root / ".forge" / "project.json")


def test_task_graph_runs_red_green_review_and_merges(
    forge: Forge, project: tuple[dict, Path], monkeypatch
) -> None:
    monkeypatch.setenv("FORGE_EXECUTOR", "manual")
    _, root = project
    data = _data(root)
    data["delivery"] = {
        "tasks": [
            {
                "id": "tsk_calc",
                "wave": 1,
                "title": "Add calculator",
                "requirements": ["R-1"],
                "status": "planned",
                "validation": "pytest",
            }
        ]
    }
    workspace = root / ".forge" / "autonomy" / "stp_impl"
    workspace.mkdir(parents=True, exist_ok=True)
    step = {
        "id": "stp_impl",
        "stage": "build",
        "key": "implementation",
        "kind": "implementation",
        "title": "Implement the delivery plan",
        "workspace": str(workspace),
    }
    first = tasks.execute(data, step, "build")
    assert first["status"] == "manual"
    assert first["phase"] == "red"
    worktree = Path(first["worktree"])
    (worktree / "tests").mkdir()
    (worktree / "tests" / "test_calc.py").write_text(
        "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    Path(first["output"]).write_text(
        json.dumps(
            {
                "test_path": "tests/test_calc.py",
                "command": "python -m pytest tests/test_calc.py -q",
                "expected_failure": "calc.add is missing",
            }
        ),
        encoding="utf-8",
    )
    second = tasks.execute(data, step, "build")
    assert second["status"] == "manual"
    assert second["phase"] == "green"
    (worktree / "calc.py").write_text(
        "def add(left: int, right: int) -> int:\n    return left + right\n",
        encoding="utf-8",
    )
    Path(second["output"]).write_text(
        json.dumps(
            {
                "command": "python -m pytest tests/test_calc.py -q",
                "files": ["calc.py"],
            }
        ),
        encoding="utf-8",
    )
    third = tasks.execute(data, step, "build")
    assert third["status"] == "manual"
    assert third["phase"] == "review"
    Path(third["output"]).write_text(
        json.dumps({"verdict": "pass", "critical": 0, "findings": []}),
        encoding="utf-8",
    )
    fourth = tasks.execute(data, step, "build")
    assert fourth["ok"] is True
    task = data["delivery"]["tasks"][0]
    assert task["status"] == "complete"
    assert task["commits"]
    assert task["merge_commit"]
    assert task["tdd"]["green"]["selected"]["strategy"] == "affected-tests"
    assert fourth["integration"]["skipped"] is False
    assert (root / "calc.py").exists()
    assert (root / "tests" / "test_calc.py").exists()


def test_task_graph_executes_dependencies_before_dependents(
    forge: Forge, project: tuple[dict, Path], monkeypatch
) -> None:
    _, root = project
    data = _data(root)
    data["delivery"] = {
        "tasks": [
            {
                "id": "tsk_child",
                "wave": 2,
                "title": "Use the dependency",
                "status": "planned",
                "depends_on": ["tsk_parent"],
            },
            {
                "id": "tsk_parent",
                "wave": 1,
                "title": "Create the dependency",
                "status": "planned",
            },
        ]
    }
    workspace = root / ".forge" / "autonomy" / "stp_impl"
    workspace.mkdir(parents=True, exist_ok=True)
    step = {
        "id": "stp_impl",
        "stage": "build",
        "key": "implementation",
        "kind": "implementation",
        "title": "Implement the delivery plan",
        "workspace": str(workspace),
    }
    order: list[str] = []

    def fake(project_arg: dict, step_arg: dict, task: dict) -> None:
        order.append(task["id"])
        task["status"] = "complete"
        task["commits"] = [f"commit-{task['id']}"]
        task["review"] = {"verdict": "pass", "critical": 0}

    monkeypatch.setattr(tasks, "run_task", fake)
    result = tasks.execute(data, step, "build")
    assert result["ok"] is True
    assert order == ["tsk_parent", "tsk_child"]
