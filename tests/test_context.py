from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import verification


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
