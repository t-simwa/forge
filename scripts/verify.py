from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(label: str, command: list[str]) -> None:
    print(f"\n== {label} ==")
    print("$ " + " ".join(command))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(f"{label} failed with exit code {result.returncode}")


def main() -> int:
    python = sys.executable
    run("Ruff lint", [python, "-m", "ruff", "check", "src", "tests"])
    run("Ruff format", [python, "-m", "ruff", "format", "--check", "src", "tests"])
    run("Type check", [python, "-m", "mypy", "src"])
    run("Tests", [python, "-m", "pytest", "-q"])
    run("Package", [python, "-m", "build", "--wheel", "--sdist"])
    run("Secret scan", [python, str(ROOT / "scripts" / "secret_scan.py")])
    print("\nLocal verification passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
