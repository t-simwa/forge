from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import agent, context, toolchain, verification
from .core import ForgeError, now, read_json
from .delivery import plan, record_evidence
from .lifecycle import ensure_stage_state

SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".cs"}
PHASES = ("red", "green", "review", "commit", "merge")


def _git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if check and result.returncode != 0:
        raise ForgeError(
            f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}",
            "git",
        )
    return result


def _ensure_git(project: dict[str, Any]) -> None:
    root = Path(project["root"])
    if (root / ".git").exists():
        return
    ignore = root / ".gitignore"
    required = [
        ".forge/",
        ".forge-worktrees/",
        ".venv/",
        "node_modules/",
        "__pycache__/",
        "*.pyc",
        ".pytest_cache/",
        ".mypy_cache/",
        ".ruff_cache/",
    ]
    existing = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    missing = [line for line in required if line not in existing.splitlines()]
    if missing:
        with ignore.open("a", encoding="utf-8") as handle:
            if existing and not existing.endswith("\n"):
                handle.write("\n")
            handle.write("\n".join(missing) + "\n")
    _git(root, "init", "-b", "main", check=True)
    _git(root, "config", "user.name", "Forge", check=True)
    _git(root, "config", "user.email", "forge@localhost", check=True)
    _git(root, "add", "-A", check=True)
    message = "\n".join(
        [
            "chore(core): establish the task-graph baseline",
            "",
            "What:",
            "- Initialise a local git baseline for isolated task worktrees.",
            "",
            "Why:",
            "- Task-level TDD, review and merging require a stable commit to branch from.",
            "",
            "How:",
            "- Create the main branch, stage the project and create the baseline commit.",
            "",
            "Tests:",
            "- Repository setup only; task tests run after baseline creation.",
            "",
            "Refs: src/forge/tasks.py",
        ]
    )
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", suffix=".txt") as fh:
        fh.write(message)
        path = fh.name
    try:
        _git(root, "commit", "-F", path, check=True)
    finally:
        Path(path).unlink(missing_ok=True)


def ensure_graph(project: dict[str, Any]) -> dict[str, Any]:
    data = project.get("delivery") or plan(project)
    tasks = data.get("tasks") or []
    by_wave: dict[int, list[str]] = {}
    for task in tasks:
        wave = int(task.get("wave", 1))
        by_wave.setdefault(wave, []).append(task["id"])
        task.setdefault("depends_on", [])
        task.setdefault("status", "planned")
        task.setdefault("tdd", {})
        task.setdefault("review", {})
        task.setdefault("commits", [])
        task.setdefault("worktree", None)
        task.setdefault("branch", None)
        if not task["depends_on"] and wave > 1:
            task["depends_on"] = list(by_wave.get(wave - 1, []))
        task["validation"] = task.get("validation") or "pytest"
    data.setdefault("execution", {"status": "idle", "task_id": None, "phase": None})
    project["delivery"] = data
    return data


def layers(tasks: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    done = {task["id"] for task in tasks if task.get("status") == "complete"}
    remaining = {task["id"]: task for task in tasks if task["id"] not in done}
    ordered: list[list[dict[str, Any]]] = []
    while remaining:
        layer = [
            task
            for task in remaining.values()
            if all(dep in done or dep not in remaining for dep in task.get("depends_on", []))
        ]
        if not layer:
            raise ForgeError("task graph contains a dependency cycle", "task_graph")
        layer.sort(key=lambda task: (int(task.get("wave", 1)), task["id"]))
        ordered.append(layer)
        done.update(task["id"] for task in layer)
        for task in layer:
            remaining.pop(task["id"], None)
    return ordered


def _worktree_path(project: dict[str, Any], task: dict[str, Any]) -> Path:
    return Path(project["root"]).parent / ".forge-worktrees" / project["slug"] / task["id"]


def _branch(task: dict[str, Any]) -> str:
    return f"forge/{task['id']}"


def _prepare_worktree(project: dict[str, Any], task: dict[str, Any]) -> Path:
    root = Path(project["root"])
    path = _worktree_path(project, task)
    branch = _branch(task)
    if path.exists():
        _git(root, "worktree", "remove", "--force", str(path))
    _git(root, "worktree", "prune")
    existing = _git(root, "branch", "--list", branch)
    if existing.stdout.strip():
        _git(root, "branch", "-D", branch)
    path.parent.mkdir(parents=True, exist_ok=True)
    _git(root, "worktree", "add", "-b", branch, str(path), "HEAD", check=True)
    task["worktree"] = str(path)
    task["branch"] = branch
    return path


def _output(step: dict[str, Any], task: dict[str, Any], name: str) -> Path:
    path = Path(step["workspace"]) / "tasks" / task["id"] / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _run_phase_agent(
    project: dict[str, Any],
    step: dict[str, Any],
    task: dict[str, Any],
    phase: str,
    prompt: str,
    cwd: Path,
    *,
    resume: bool = False,
) -> dict[str, Any] | None:
    output = _output(step, task, f"{phase}.json")
    if output.exists():
        return None
    result = agent.run_prompt(
        project,
        f"{step['id']}-{task['id']}-{phase}",
        prompt,
        f"{task['title']} / {phase}",
        cwd=cwd,
        kind=f"task-{phase}",
        run_id=step.get("run_id"),
        trace_step_id=step["id"],
        resume=resume,
    )
    if result.get("status") == "manual":
        return {
            **result,
            "task_id": task["id"],
            "phase": phase,
            "worktree": str(cwd),
            "output": str(output),
        }
    return None


def _red_prompt(project: dict[str, Any], task: dict[str, Any], worktree: Path, output: Path) -> str:
    return "\n".join(
        [
            f"# Forge task {task['id']}: write the failing test",
            "",
            f"Project: {project['name']}",
            f"Worktree: {worktree}",
            f"Task: {task['title']}",
            f"Requirements: {', '.join(task.get('requirements', [])) or 'see the specification'}",
            "",
            "Do not implement production behavior in this phase.",
            "Write the smallest test that captures the task's acceptance criterion.",
            "The test must fail because the behavior is absent, not because of a syntax error.",
            "Run the test command and confirm it fails.",
            "",
            "Write only the test files in the worktree and this output file:",
            str(output),
            "",
            'JSON: {"test_path": "tests/...", "command": "python -m pytest tests/... -q", '
            '"expected_failure": "why it fails", "stdout": "..."}',
        ]
    )


def _green_prompt(
    project: dict[str, Any], task: dict[str, Any], worktree: Path, output: Path
) -> str:
    return "\n".join(
        [
            f"# Forge task {task['id']}: make the test pass",
            "",
            f"Project: {project['name']}",
            f"Worktree: {worktree}",
            f"Task: {task['title']}",
            "",
            "Implement the minimum production code that makes the failing test pass.",
            "Do not modify, weaken or delete the test.",
            "Run the task test command and the relevant lint/type checks.",
            "",
            "Write the production code in the worktree and this output file:",
            str(output),
            "",
            'JSON: {"command": "...", "files": ["..."], "stdout": "..."}',
        ]
    )


def _review_prompt(
    project: dict[str, Any],
    task: dict[str, Any],
    worktree: Path,
    diff: str,
    output: Path,
) -> str:
    return "\n".join(
        [
            f"# Forge independent task review: {task['id']}",
            "",
            f"Task: {task['title']}",
            "You are a different reviewer from the implementer. Work from the task, the",
            "specification, the code and the test results. Do not modify the worktree.",
            "",
            "## Task",
            json.dumps(task, indent=2)[:12000],
            "",
            "## Diff",
            diff[:30000],
            "",
            "Write this output file only:",
            str(output),
            "",
            'JSON: {"verdict": "pass|fail", "critical": 0, "findings": [...], '
            '"spec_coverage": [...]}',
        ]
    )


def _run_red(
    project: dict[str, Any],
    step: dict[str, Any],
    task: dict[str, Any],
    worktree: Path,
    *,
    resume: bool = False,
) -> dict[str, Any] | None:
    if task["tdd"].get("red"):
        return None
    output = _output(step, task, "red.json")
    if not output.exists():
        manual = _run_phase_agent(
            project,
            step,
            task,
            "red",
            _red_prompt(project, task, worktree, output),
            worktree,
            resume=resume,
        )
        if manual:
            return manual
    data = read_json(output)
    test_path = str(data.get("test_path") or "")
    command = str(data.get("command") or "")
    if not test_path or not command:
        raise ForgeError("red.json requires test_path and command", "task_tdd")
    if not (worktree / test_path).exists():
        raise ForgeError(f"red test does not exist: {test_path}", "task_tdd")
    run = toolchain.run(command, worktree, timeout=1800, project=project)
    if run["exit_code"] == 0:
        raise ForgeError("the red test passed before implementation", "task_tdd_red")
    entry = record_evidence(
        project,
        step["stage"],
        {
            "command": run["command"],
            "cwd": str(worktree),
            "exit_code": 1,
            "stdout": run["stdout"],
            "stderr": run["stderr"],
            "kind": "tdd-red",
            "task": task["id"],
            "duration_ms": run["duration_ms"],
        },
    )
    task["tdd"]["red"] = {
        "test_path": test_path,
        "command": command,
        "exit_code": run["exit_code"],
        "evidence": entry["id"],
        "at": now(),
    }
    task["tdd"]["command"] = command
    task["tdd"]["test_path"] = test_path
    return None


def _run_selected_tests(
    project: dict[str, Any], step: dict[str, Any], task: dict[str, Any], worktree: Path
) -> dict[str, Any]:
    scoped = {**project, "root": str(worktree)}
    changed = context.changed_files(scoped)
    test_path = str(task["tdd"].get("test_path") or "")
    tests = [test_path] if test_path else []
    report = toolchain.run_tests(
        project,
        step["stage"],
        changed=changed,
        tests=tests,
        root=worktree,
    )
    if report.get("skipped"):
        return {"skipped": True, "reason": report.get("reason", "")}
    if not report["ok"]:
        raise ForgeError(
            f"the affected tests failed: {report.get('stderr', '')[:1000]}",
            "task_tdd_selected",
        )
    entry = record_evidence(
        project,
        step["stage"],
        {
            "command": report["command"],
            "cwd": str(worktree),
            "exit_code": report["exit_code"],
            "stdout": report["stdout"],
            "stderr": report["stderr"],
            "kind": "tdd-selected",
            "task": task["id"],
            "duration_ms": report["duration_ms"],
        },
    )
    selection = report.get("selection", {})
    return {
        "command": report["command"],
        "strategy": selection.get("strategy"),
        "full": selection.get("full"),
        "selected": selection.get("selected", []),
        "evidence": entry["id"],
        "at": now(),
    }


def _run_green(
    project: dict[str, Any],
    step: dict[str, Any],
    task: dict[str, Any],
    worktree: Path,
    *,
    resume: bool = False,
) -> dict[str, Any] | None:
    if task["tdd"].get("green"):
        return None
    output = _output(step, task, "green.json")
    if not output.exists():
        manual = _run_phase_agent(
            project,
            step,
            task,
            "green",
            _green_prompt(project, task, worktree, output),
            worktree,
            resume=resume,
        )
        if manual:
            return manual
    data = read_json(output)
    command = str(data.get("command") or task["tdd"].get("command") or "")
    if not command:
        raise ForgeError("green.json requires a command", "task_tdd")
    run = toolchain.run(command, worktree, timeout=1800, project=project)
    if run["exit_code"] != 0:
        raise ForgeError(f"the green test failed: {run['stderr'][:1000]}", "task_tdd_green")
    selected = _run_selected_tests(project, step, task, worktree)
    entry = record_evidence(
        project,
        step["stage"],
        {
            "command": run["command"],
            "cwd": str(worktree),
            "exit_code": 0,
            "stdout": run["stdout"],
            "stderr": run["stderr"],
            "kind": "tdd-green",
            "task": task["id"],
            "duration_ms": run["duration_ms"],
        },
    )
    task["tdd"]["green"] = {
        "command": command,
        "files": data.get("files", []),
        "selected": selected,
        "evidence": entry["id"],
        "at": now(),
    }
    return None


def _diff(worktree: Path) -> str:
    stat = _git(worktree, "status", "--porcelain").stdout
    diff = _git(worktree, "diff", "--", ".").stdout
    untracked = [line[3:].strip() for line in stat.splitlines() if line.startswith("??")]
    return (diff + "\n" + "Untracked:\n" + "\n".join(untracked))[:50000]


def _run_review(
    project: dict[str, Any],
    step: dict[str, Any],
    task: dict[str, Any],
    worktree: Path,
    *,
    resume: bool = False,
) -> dict[str, Any] | None:
    if task["review"].get("ok"):
        return None
    output = _output(step, task, "review.json")
    before = verification.hash_tree(worktree)
    if not output.exists():
        manual = _run_phase_agent(
            project,
            step,
            task,
            "review",
            _review_prompt(project, task, worktree, _diff(worktree), output),
            worktree,
            resume=resume,
        )
        if manual:
            return manual
    after = verification.hash_tree(worktree)
    if after != before:
        raise ForgeError("task reviewer modified the worktree", "task_review_readonly")
    result = read_json(output)
    checked = verification.validate_result(result)
    task["review"] = {
        "verdict": checked["verdict"],
        "critical": checked["critical"],
        "findings": checked["findings"],
        "ok": checked["ok"],
        "at": now(),
    }
    if not checked["ok"]:
        raise ForgeError("task review failed: " + "; ".join(checked["errors"]), "task_review")
    return None


def _commit_message(task: dict[str, Any], command: str) -> str:
    title = task["title"][:48]
    title = title[:1].lower() + title[1:] if title else title
    return "\n".join(
        [
            f"feat(core): implement {title}",
            "",
            "What:",
            f"- Deliver task {task['id']}: {task['title']}.",
            f"- Add tests and production behavior for: {', '.join(task.get('requirements', [])) or 'the task scope'}.",
            "",
            "Why:",
            "- Advance the approved delivery plan with a tested, reviewed increment.",
            "",
            "How:",
            "- Write the failing test, implement the minimum behavior, run the task command and record independent review.",
            "",
            "Tests:",
            f"- `{command}` failed before implementation and passed after it.",
            "",
            f"Refs: {task['id']}",
        ]
    )


def _commit_task(task: dict[str, Any], worktree: Path) -> str:
    _git(worktree, "add", "-A", check=True)
    status = _git(worktree, "status", "--porcelain").stdout
    if not status.strip():
        raise ForgeError(f"task {task['id']} produced no changes", "task_commit")
    command = task["tdd"].get("command", "pytest")
    message = _commit_message(task, command)
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", suffix=".txt") as fh:
        fh.write(message)
        path = fh.name
    try:
        _git(worktree, "commit", "-F", path, check=True)
    finally:
        Path(path).unlink(missing_ok=True)
    commit = _git(worktree, "rev-parse", "HEAD", check=True).stdout.strip()
    task["commits"].append(commit)
    return commit


def _merge_task(project: dict[str, Any], task: dict[str, Any]) -> None:
    root = Path(project["root"])
    status = _git(root, "status", "--porcelain").stdout
    if status.strip():
        raise ForgeError("the base worktree must be clean before merging a task", "task_merge")
    branch = task["branch"]
    result = _git(
        root,
        "merge",
        "--no-ff",
        "--no-edit",
        branch,
        "-m",
        f"Merge branch '{branch}'",
        "-m",
        f"Task: {task['id']}\n\nWhat:\n- Integrate the reviewed task branch.\n\nWhy:\n- Deliver the task increment.\n\nHow:\n- Merge the isolated worktree branch.\n\nTests:\n- The task test passed before merge.\n\nRefs: {task['id']}",
    )
    if result.returncode != 0:
        _git(root, "merge", "--abort")
        raise ForgeError(f"task branch did not merge cleanly: {result.stderr[:1000]}", "task_merge")
    task["merge_commit"] = _git(root, "rev-parse", "HEAD", check=True).stdout.strip()
    task["merged_at"] = now()
    path = Path(task["worktree"])
    if path.exists():
        _git(root, "worktree", "remove", "--force", str(path))


def run_task(
    project: dict[str, Any],
    step: dict[str, Any],
    task: dict[str, Any],
    *,
    resume: bool = False,
) -> dict[str, Any] | None:
    worktree = Path(task["worktree"]) if task.get("worktree") else _prepare_worktree(project, task)
    if not worktree.exists():
        worktree = _prepare_worktree(project, task)
    manual = (
        _run_red(project, step, task, worktree, resume=True)
        if resume
        else _run_red(project, step, task, worktree)
    )
    if manual:
        return manual
    manual = (
        _run_green(project, step, task, worktree, resume=True)
        if resume
        else _run_green(project, step, task, worktree)
    )
    if manual:
        return manual
    manual = (
        _run_review(project, step, task, worktree, resume=True)
        if resume
        else _run_review(project, step, task, worktree)
    )
    if manual:
        return manual
    if not task["commits"]:
        _commit_task(task, worktree)
    _merge_task(project, task)
    task["status"] = "complete"
    task["completed_at"] = now()
    return None


def _run_integration(project: dict[str, Any], step: dict[str, Any], stage: str) -> dict[str, Any]:
    if not context.test_files(project):
        return {
            "ok": True,
            "skipped": True,
            "reason": "no test files detected",
            "at": now(),
        }
    report = toolchain.run_tests(project, stage, full=True, timeout=3600)
    if report.get("skipped"):
        return {
            "ok": True,
            "skipped": True,
            "reason": report.get("reason", ""),
            "at": now(),
        }
    if not report["ok"]:
        return {
            "ok": False,
            "command": report["command"],
            "exit_code": report["exit_code"],
            "stdout": report["stdout"][-4000:],
            "stderr": report["stderr"][-4000:],
            "at": now(),
        }
    entry = record_evidence(
        project,
        step["stage"],
        {
            "command": report["command"],
            "cwd": project["root"],
            "exit_code": report["exit_code"],
            "stdout": report["stdout"],
            "stderr": report["stderr"],
            "kind": "integration-tests",
            "task": "integration",
            "duration_ms": report["duration_ms"],
        },
    )
    return {
        "ok": True,
        "skipped": False,
        "command": report["command"],
        "evidence": entry["id"],
        "at": now(),
    }


def execute(
    project: dict[str, Any],
    step: dict[str, Any],
    stage: str,
    *,
    resume: bool = False,
) -> dict[str, Any]:
    _ensure_git(project)
    data = ensure_graph(project)
    tasks = data["tasks"]
    if not tasks:
        raise ForgeError("the delivery plan has no tasks", "task_graph")
    data["execution"] = {"status": "running", "task_id": None, "phase": None}
    for layer in layers(tasks):
        for task in layer:
            if task.get("status") == "complete":
                continue
            data["execution"]["task_id"] = task["id"]
            task["status"] = "in_progress"
            manual = (
                run_task(project, step, task, resume=True)
                if resume
                else run_task(project, step, task)
            )
            if manual:
                data["execution"]["phase"] = manual["phase"]
                data["execution"]["status"] = "awaiting_execution"
                return manual
            data["execution"]["phase"] = None
    integration = _run_integration(project, step, stage)
    data["execution"]["integration"] = integration
    if not integration["ok"]:
        data["execution"]["status"] = "failed"
        data["execution"]["phase"] = "integration"
        raise ForgeError(
            f"the integration test suite failed: {integration.get('stderr', '')[:1000]}",
            "task_integration",
        )
    data["execution"]["status"] = "complete"
    state = ensure_stage_state(project, stage)
    state["task_graph"] = {
        "status": "complete",
        "tasks": len(tasks),
        "commits": [commit for task in tasks for commit in task.get("commits", [])],
        "integration": {
            "skipped": bool(integration.get("skipped")),
            "command": integration.get("command"),
            "evidence": integration.get("evidence"),
        },
        "completed_at": now(),
    }
    return {
        "ok": True,
        "integration": integration,
        "tasks": [
            {
                "id": task["id"],
                "title": task["title"],
                "status": task["status"],
                "commits": task.get("commits", []),
                "review": task.get("review", {}),
            }
            for task in tasks
        ],
    }


def repair_prompt(project: dict[str, Any], step: dict[str, Any], error: str) -> str:
    data = ensure_graph(project)
    task = next((row for row in data["tasks"] if row.get("status") != "complete"), None)
    if not task:
        raise ForgeError("no incomplete task to repair", "task_repair")
    worktree = Path(task.get("worktree") or project["root"])
    return "\n".join(
        [
            f"# Forge task repair: {task['id']}",
            "",
            f"Task: {task['title']}",
            f"Worktree: {worktree}",
            "",
            "The previous task attempt failed. Diagnose and repair the current phase.",
            "Do not weaken the test, bypass review or modify the task graph.",
            "",
            "## Failure",
            error[:12000],
            "",
            "## Current task state",
            json.dumps(task, indent=2)[:16000],
        ]
    )


def repair(project: dict[str, Any], step: dict[str, Any], error: str) -> None:
    data = ensure_graph(project)
    task = next((row for row in data["tasks"] if row.get("status") != "complete"), None)
    if not task:
        return
    worktree = Path(task.get("worktree") or project["root"])
    result = agent.run_prompt(
        project,
        f"{step['id']}-{task['id']}-repair",
        repair_prompt(project, step, error),
        f"Repair {task['title']}",
        cwd=worktree,
        kind="task-repair",
        run_id=step.get("run_id"),
        trace_step_id=step["id"],
    )
    if result.get("status") != "manual" and not result.get("ok"):
        raise ForgeError("task repair agent failed", "task_repair")
