from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from conftest import Forge
from forge import agent, compression
from forge.core import ForgeError


def _project(tmp_path: Path, config: dict | None = None) -> dict:
    root = tmp_path / "project"
    (root / ".forge").mkdir(parents=True)
    (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
    if config:
        (root / ".forge" / "compression.json").write_text(json.dumps(config), encoding="utf-8")
    return {
        "id": "prj_comp",
        "slug": "comp",
        "name": "Compression",
        "root": str(root),
        "status": "active",
        "profile": "product",
        "current_stage": "build",
        "stages": {"build": {"artifacts": [], "evidence": []}},
        "policy": {},
        "runs": [],
        "attempts": [],
        "autonomy": {"steps": []},
    }


def test_compress_preserves_fatal_lines_and_bounds_output() -> None:
    lines = [f"info line {index:04d}" for index in range(600)]
    lines[300] = "ERROR database connection failed"
    lines[301] = "FATAL migration aborted"

    result = compression.compress("\n".join(lines), max_chars=1200, head_lines=5, tail_lines=5)

    assert "ERROR database connection failed" in result["text"]
    assert "FATAL migration aborted" in result["text"]
    assert len(result["text"]) <= 1200
    assert result["stats"]["truncated"] is True
    assert result["stats"]["fatal_preserved"] == 2
    assert "lines omitted" in result["text"]

    small = compression.compress("ERROR small\nok", max_chars=1000)
    assert small["stats"]["fatal_lines"] == 1
    assert small["stats"]["fatal_preserved"] == 1


def test_compress_deduplicates_and_flags_over_limit_fatal() -> None:
    repeated = "\n".join(["same line"] * 100)
    deduped = compression.compress(repeated, max_chars=300, head_lines=2, tail_lines=2)
    assert "(repeated 100x)" in deduped["text"]

    fatal = "\n".join([f"ERROR failure {index}" for index in range(100)])
    over = compression.compress(fatal, max_chars=250, head_lines=1, tail_lines=1)
    assert over["stats"]["over_limit"] is True
    assert over["stats"]["fatal_preserved"] == 100
    assert "limit exceeded" in over["text"]


def test_compression_config_validation(tmp_path: Path) -> None:
    project = _project(tmp_path, {"max_log_chars": 500, "head_lines": 3, "tail_lines": 3})
    assert compression.limits(project)["max_log_chars"] == 500

    bad = _project(tmp_path / "bad", {"unknown": 1})
    with pytest.raises(ForgeError) as failure:
        compression.limits(bad)
    assert failure.value.code == "compression_config"


def test_write_prompt_applies_limit_and_keeps_fatal_lines(tmp_path: Path) -> None:
    project = _project(tmp_path, {"max_prompt_chars": 500, "head_lines": 3, "tail_lines": 3})
    prompt = "\n".join([f"filler {index}" for index in range(300)]) + "\nERROR fatal requirement"

    path = agent.write_prompt(project, "step", prompt)

    text = path.read_text(encoding="utf-8")
    assert len(text) <= 500
    assert "ERROR fatal requirement" in text
    assert path.parent.joinpath("prompt.compression.json").exists()


def test_agent_log_output_is_compressed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"max_log_chars": 700, "head_lines": 3, "tail_lines": 3})
    noisy = "\n".join([f"info {index}" for index in range(400)] + ["FATAL crash here"])

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, noisy, noisy)

    monkeypatch.setenv("FORGE_EXECUTOR", "kilo")
    monkeypatch.setattr(agent, "kilo_command", lambda: "kilo")
    monkeypatch.setattr(agent.subprocess, "run", fake_run)

    result = agent.run_prompt(project, "step", "prompt", "Build", kind="implementation")

    log = json.loads(Path(result["log"]).read_text(encoding="utf-8"))
    assert len(log["stdout"]) <= 700
    assert "FATAL crash here" in log["stdout"]
    assert any(row["label"] == "agent.stdout" for row in log["compression"])


def test_cli_compress_file(forge: Forge, tmp_path: Path) -> None:
    source = tmp_path / "big.log"
    source.write_text(
        "\n".join([f"line {index}" for index in range(300)] + ["ERROR boom"]), encoding="utf-8"
    )
    target = tmp_path / "small.log"

    result = forge.run("compress", "--path", str(source), "--limit", "600", "--output", str(target))

    assert result["ok"] is True
    assert len(target.read_text(encoding="utf-8")) <= 600
    assert "ERROR boom" in target.read_text(encoding="utf-8")
