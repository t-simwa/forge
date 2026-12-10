from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / ".git" / "hooks"

COMMIT_MSG = """#!/bin/sh
exec python "$(git rev-parse --show-toplevel)/scripts/commit_msg.py" "$1"
"""

PRE_PUSH = """#!/bin/sh
exec python "$(git rev-parse --show-toplevel)/scripts/verify.py"
"""


def write(name: str, content: str) -> None:
    path = HOOKS / name
    path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    if os.name != "nt":
        path.chmod(0o755)
    print(f"installed {path}")


def main() -> int:
    HOOKS.mkdir(parents=True, exist_ok=True)
    write("commit-msg", COMMIT_MSG)
    write("pre-push", PRE_PUSH)
    print("Git hooks installed. Pushes now run the full local verification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
