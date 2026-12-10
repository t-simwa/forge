from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from forge.core import SECRET_PATTERNS  # noqa: E402

BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".tar",
    ".woff",
    ".woff2",
    ".ttf",
    ".mp4",
    ".webm",
    ".pyc",
    ".exe",
    ".dll",
}
PLACEHOLDERS = (
    "redacted",
    "example",
    "placeholder",
    "changeme",
    "change-me",
    "your_",
    "your-",
    "***",
    "...",
    "<",
    ">",
    "$",
)


def git(*args: str, binary: bool = False) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL)


def main() -> int:
    objects = git("rev-list", "--objects", "--all").decode("utf-8", errors="replace")
    findings: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int]] = set()
    for line in objects.splitlines():
        object_id, _, path = line.partition(" ")
        if not path:
            continue
        suffix = Path(path).suffix.lower()
        if suffix in BINARY_SUFFIXES:
            continue
        kind = git("cat-file", "-t", object_id).decode().strip()
        if kind != "blob":
            continue
        data = git("cat-file", "-p", object_id)
        if b"\0" in data[:2048]:
            continue
        text = data.decode("utf-8", errors="ignore")
        for index, pattern in enumerate(SECRET_PATTERNS):
            match = pattern.search(text)
            if not match:
                continue
            raw = match.group(0)
            value = raw.split(":", 1)[-1].split("=", 1)[-1].strip().strip("\"'")
            lowered = value.lower()
            if len(value) < 8 or lowered in {
                "block",
                "deny",
                "allow",
                "none",
                "required",
                "enabled",
                "disabled",
                "true",
                "false",
            }:
                continue
            if any(token in lowered for token in PLACEHOLDERS):
                continue
            key = (path, index)
            if key in seen:
                continue
            seen.add(key)
            findings.append((path, index, object_id[:12]))
    if findings:
        print("Potential secrets found in history:")
        for path, index, object_id in findings[:50]:
            print(f"- {path} (pattern {index + 1}, object {object_id})")
        return 1
    print("Secret scan passed: no potential secrets in repository history.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
