from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    hooks = ROOT / ".githooks"
    for name in ("commit-msg", "pre-push"):
        path = hooks / name
        if not path.exists():
            raise SystemExit(f"missing tracked hook: {path}")
    subprocess.run(
        ["git", "config", "core.hooksPath", ".githooks"],
        cwd=ROOT,
        check=True,
    )
    print("configured core.hooksPath=.githooks")
    print(
        "commit-msg validates the standard; pre-push runs fast verification "
        "(set FORGE_VERIFY_FULL=1 for the full suite)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
