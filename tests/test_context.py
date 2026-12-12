from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import agent, context, policy, toolchain, verification


def write_rules(root: Path, data: dict) -> None:
    (root / "architecture-invariants.json").write_text(json.dumps(data), encoding="utf-8")


def test_context_graph_flags_declared_dependency_violation(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    (root / "src" / "infra").mkdir(parents=True)
    (root / "src" / "service.py").write_text(
        "from .infra import db\n\n\ndef run():\n    return db\n", encoding="utf-8"
    )
    (root / "src" / "app.py").write_text(
        "from . import service\n\n\ndef main():\n    return service.run()\n", encoding="utf-8"
    )
    (root / "src" / "infra" / "db.py").write_text("VALUE = 'db'\n", encoding="utf-8")
    write_rules(
        root,
        {
            "modules": {
                "app": ["src/app.py"],
                "service": ["src/service.py"],
                "infra": ["src/infra/*"],
            },
            "rules": [
                {
                    "id": "app-must-not-import-infra",
                    "from": ["app"],
                    "deny": ["infra"],
                    "reason": "app depends on service interfaces only",
                }
            ],
        },
    )

    clean = forge.run("invariant", "--path", str(root))
    assert clean["status"] == "pass"
    assert clean["edges"] == 2

    (root / "src" / "app.py").write_text(
        "from .infra import db\n\n\ndef main():\n    return db.VALUE\n", encoding="utf-8"
    )
    failed = forge.run("invariant", "--path", str(root), ok=False)
    assert failed["_returncode"] == 2
    assert failed["violations"][0]["rule"] == "app-must-not-import-infra"
    assert failed["violations"][0]["to"] == "src/infra/db.py"


def test_context_detects_cycles(forge: Forge, project: tuple[dict, Path]) -> None:
    _, root = project
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("from . import b\n", encoding="utf-8")
    (root / "src" / "b.py").write_text("from . import a\n", encoding="utf-8")
    write_rules(root, {"forbid_cycles": True})

    failed = forge.run("invariant", "--path", str(root), ok=False)
    assert failed["_returncode"] == 2
    assert failed["cycles"]
    assert any(row["kind"] == "cycle" for row in failed["violations"])


def test_gate_blocks_architecture_violations(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    (root / "src" / "infra").mkdir(parents=True)
    (root / "src" / "app.py").write_text("from .infra import db\n", encoding="utf-8")
    (root / "src" / "infra" / "db.py").write_text("VALUE = 'db'\n", encoding="utf-8")
    write_rules(
        root,
        {
            "modules": {"app": ["src/app.py"], "infra": ["src/infra/*"]},
            "rules": [{"id": "app-no-infra", "from": ["app"], "deny": ["infra"]}],
        },
    )
    approved = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "operate",
        "--complete",
        "--register",
        "--approve",
    )
    assert approved["ok"] is True
    evidence = tmp_path / "architecture-evidence.json"
    evidence.write_text(
        json.dumps({"command": "pytest", "exit_code": 0, "stdout": "ok", "artifact_hashes": []}),
        encoding="utf-8",
    )
    forge.run("evidence", "--path", str(root), "--stage", "operate", "--file", str(evidence))

    blocked = forge.run(
        "gate", "--path", str(root), "--stage", "operate", "--action", "pass", ok=False
    )
    assert blocked["_returncode"] == 2
    assert blocked["code"] == "architecture"

    (root / "src" / "app.py").write_text("VALUE = 'clean'\n", encoding="utf-8")
    passed = forge.run("gate", "--path", str(root), "--stage", "operate", "--action", "pass")
    assert passed["status"] == "pass"


def test_verification_rejects_architecture_violations() -> None:
    result = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []},
        architecture={
            "ok": False,
            "status": "fail",
            "violations": [{"rule": "app-no-infra", "from": "src/app.py", "to": "src/infra/db.py"}],
        },
    )
    assert result["ok"] is False
    assert "architecture invariants failed" in result["errors"][0]
    assert result["architecture"]["violations"] == 1


def test_context_plane_indexes_docs_symbols_decisions_and_impact(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    (root / "src" / "payments").mkdir(parents=True)
    (root / "src" / "payments" / "service.py").write_text(
        '"""Payment ledger."""\n\n'
        "class Ledger:\n"
        '    """Posts entries."""\n\n'
        "    def post(self, amount: int) -> int:\n"
        "        return amount\n\n\n"
        "def settle(value: int) -> int:\n"
        "    return Ledger().post(value)\n",
        encoding="utf-8",
    )
    (root / "src" / "app.py").write_text(
        "from .payments.service import settle\n\n\ndef main():\n    return settle(3)\n",
        encoding="utf-8",
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text(
        "from src.app import main\n\n\ndef test_main():\n    assert main() == 3\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "# Demo API\n\n## Context plane\n\nThe context plane indexes docs and symbols.\n",
        encoding="utf-8",
    )
    (root / "docs" / "decisions").mkdir(parents=True)
    (root / "docs" / "decisions" / "ADR-001-runtime.md").write_text(
        "# Runtime choice\n\n## Decision\n\nUse Postgres for the ledger.\n", encoding="utf-8"
    )
    (root / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")

    found = forge.run("context", "--path", str(root), "--action", "find", "--query", "Ledger")
    assert found["count"] >= 1
    assert found["symbols"][0]["kind"] == "class"
    assert found["symbols"][0]["file"] == "src/payments/service.py"

    docs_result = forge.run(
        "context", "--path", str(root), "--action", "docs", "--query", "context plane"
    )
    assert docs_result["docs"][0]["path"] == "README.md"

    decisions_result = forge.run(
        "context", "--path", str(root), "--action", "decision", "--query", "postgres"
    )
    assert any(row["type"] == "adr" for row in decisions_result["decisions"])

    index_result = forge.run("context", "--path", str(root), "--action", "index", "--write")
    assert index_result["stats"]["symbols"] >= 2
    assert any(row["name"] == "fastapi" for row in index_result["dependencies"])
    assert Path(index_result["path"]).exists()

    impact_result = forge.run(
        "context",
        "--path",
        str(root),
        "--action",
        "impact",
        "--changed",
        "src/payments/service.py",
    )
    affected = {row["path"] for row in impact_result["affected"]}
    assert "src/app.py" in affected
    assert "tests/test_app.py" in set(impact_result["tests"])

    handoff_result = forge.run("context", "--path", str(root), "--action", "handoff", "--write")
    text = Path(handoff_result["path"]).read_text(encoding="utf-8")
    assert "Ledger" in text
    assert "Runtime choice" in text
    assert "README.md" in text


def test_agent_prompt_writes_context_handoff(project: tuple[dict, Path]) -> None:
    _, root = project
    data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    path = agent.write_prompt(data, "context-step", "# Test prompt\n")
    text = path.read_text(encoding="utf-8")
    assert "Context handoff" in text
    assert (path.parent / "context-handoff.md").exists()


def test_policy_allows_context_queries(project: tuple[dict, Path]) -> None:
    _, root = project
    data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    decision = policy.check_command(
        data, ["forge", "context", "--path", str(root), "--action", "find"], policy.READ_ONLY
    )
    assert decision["allowed"] is True


def _context_fixture(root: Path) -> None:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "tests").mkdir(exist_ok=True)
    (root / "src" / "service.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "src" / "app.py").write_text(
        "from . import service\n\n\ndef main():\n    return service.VALUE\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_app.py").write_text(
        "from app import main\n\n\ndef test_main():\n    assert main() == 1\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_other.py").write_text(
        "def test_other():\n    assert True\n",
        encoding="utf-8",
    )


def test_test_plan_selects_only_affected_tests(project: tuple[dict, Path]) -> None:
    data, root = project
    _context_fixture(root)

    plan = context.test_plan(data, changed=["src/service.py"])

    assert plan["full"] is False
    assert plan["strategy"] == "affected-tests"
    assert plan["selected"] == ["tests/test_app.py"]
    assert "tests/test_other.py" not in plan["selected"]


def test_test_plan_falls_back_to_full_for_configuration(project: tuple[dict, Path]) -> None:
    data, root = project
    _context_fixture(root)

    plan = context.test_plan(data, changed=["pyproject.toml"])

    assert plan["full"] is True
    assert plan["selected"] == []
    assert "configuration" in plan["reason"]


def test_test_plan_rejects_missing_explicit_test(project: tuple[dict, Path]) -> None:
    data, root = project
    _context_fixture(root)

    plan = context.test_plan(data, changed=["src/service.py"], tests=["tests/missing.py"])

    assert plan["ok"] is False
    assert "missing.py" in plan["reason"]


def test_toolchain_test_command_scopes_python_tests(project: tuple[dict, Path]) -> None:
    _, root = project
    _context_fixture(root)
    (root / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")

    spec = toolchain.test_command(root, tests=["tests/test_app.py"])

    assert spec["full"] is False
    assert spec["command"][-1] == "tests/test_app.py"


def test_toolchain_validate_uses_affected_tests(project: tuple[dict, Path], monkeypatch) -> None:
    data, root = project
    _context_fixture(root)
    (root / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(command, cwd, timeout=900, project=None, profile=None):
        calls.append(list(command))
        return {
            "command": " ".join(command),
            "exit_code": 0,
            "stdout": "ok",
            "stderr": "",
            "duration_ms": 1,
            "cwd": str(cwd),
            "timestamp": "now",
            "ok": True,
        }

    monkeypatch.setattr(toolchain, "run", fake_run)
    report = toolchain.validate(data, "build", labels=("test",), changed=["src/service.py"])

    assert report["selection"]["full"] is False
    assert calls == [["python", "-m", "pytest", "-q", "tests/test_app.py"]]
