from __future__ import annotations

import argparse
import os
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


def full_enabled() -> bool:
    return os.environ.get("FORGE_VERIFY_FULL", "").strip().lower() in {"1", "true", "yes", "on"}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fast verification for per-change work; run verify.py before releases."
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Delegate to scripts/verify.py (full tests, package build and secret scan).",
    )
    parser.add_argument(
        "--tests",
        nargs="+",
        default=[],
        metavar="PATH",
        help="Optional pytest files or directories to run after lint and type checks.",
    )
    parser.add_argument(
        "--secret-scan",
        action="store_true",
        help="Run the full-history secret scan as part of the fast path.",
    )
    args = parser.parse_args()
    if args.full or full_enabled():
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "verify.py")],
            cwd=ROOT,
            check=False,
        ).returncode
    python = sys.executable
    run("Ruff lint", [python, "-m", "ruff", "check", "src", "tests"])
    run("Ruff format", [python, "-m", "ruff", "format", "--check", "src", "tests"])
    run("Type check", [python, "-m", "mypy", "src"])
    if args.tests:
        run("Targeted tests", [python, "-m", "pytest", "-q", *args.tests])
    if args.secret_scan:
        run("Secret scan", [python, str(ROOT / "scripts" / "secret_scan.py")])
    print("\nFast verification passed. Run `python scripts/verify.py` before releases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
