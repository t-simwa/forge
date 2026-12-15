from __future__ import annotations

from pathlib import Path

from conftest import Forge
from forge import skills


def _built(tmp_path: Path) -> Path:
    root = tmp_path / "skills"
    skills.build(root, force=True)
    return root


def test_build_writes_every_stage_skill(tmp_path: Path) -> None:
    root = _built(tmp_path)

    result = skills.validate(root)

    assert result["ok"] is True
    assert result["count"] == 17
    assert all(row["lines"] <= 500 for row in result["skills"])
    assert (root / "build" / "SKILL.md").exists()
    assert (root / "build" / "references" / "stage.json").exists()
    assert "allowed-tools:" in (root / "build" / "SKILL.md").read_text(encoding="utf-8")


def test_validate_rejects_placeholder_and_missing_stage(tmp_path: Path) -> None:
    root = _built(tmp_path)
    path = root / "build" / "SKILL.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nTODO: replace\n", encoding="utf-8")
    (root / "users" / "SKILL.md").unlink()

    result = skills.validate(root)

    assert result["ok"] is False
    assert any("placeholder" in error for error in result["errors"])
    assert any(
        "missing SKILL.md" in error or "missing stage skill" in error for error in result["errors"]
    )


def test_evaluate_uses_golden_cases(tmp_path: Path) -> None:
    root = _built(tmp_path)

    result = skills.evaluate(root, "tests/golden")

    assert result["ok"] is True
    assert result["totals"]["golden_cases"] == 5
    assert result["totals"]["covered_stages"] == 17
    assert all(row["ok"] for row in result["cases"])


def test_evaluate_fails_with_invalid_skills(tmp_path: Path) -> None:
    root = _built(tmp_path)
    (root / "build" / "SKILL.md").write_text("broken\n", encoding="utf-8")

    result = skills.evaluate(root, "tests/golden")

    assert result["ok"] is False
    assert result["errors"]


def test_cli_build_validate_and_eval(forge: Forge, tmp_path: Path) -> None:
    root = tmp_path / "skills"

    built = forge.run("skill", "build", "--output", str(root), "--force")
    assert built["count"] == 17
    validated = forge.run("skill", "validate", "--path", str(root))
    assert validated["ok"] is True
    evaluated = forge.run("skill", "eval", "--path", str(root), "--golden-root", "tests/golden")
    assert evaluated["ok"] is True
