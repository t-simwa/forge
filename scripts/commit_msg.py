from __future__ import annotations

import re
import sys
from pathlib import Path

TYPES = {
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "perf",
    "test",
    "build",
    "ci",
    "chore",
    "revert",
}
SCOPES = {
    "core",
    "cli",
    "ui",
    "autonomy",
    "evidence",
    "verification",
    "artifacts",
    "lifecycle",
    "research",
    "delivery",
    "github",
    "desktop",
    "docs",
    "ci",
    "tests",
    "release",
    "deps",
}
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[a-z0-9-]+)\))?(?P<breaking>!)?: (?P<summary>.+)$")
SECTIONS = ("What:", "Why:", "How:", "Tests:")
PLACEHOLDERS = {"", "-", "- ...", "...", "..."}


def fail(message: str) -> None:
    print(f"COMMIT REJECTED: {message}", file=sys.stderr)
    print("Use the Conventional Commits template in .git/COMMIT_TEMPLATE.", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    path = Path(sys.argv[1])
    lines = [
        line.rstrip() for line in path.read_text(encoding="utf-8-sig").splitlines()
    ]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        fail("empty commit message")
    if lines[0].startswith(("Merge ", 'Revert "', "fixup!", "squash!", "amend!")):
        return
    header = lines[0]
    match = HEADER.match(header)
    if not match:
        fail("header must be `type(scope): imperative summary`")
    commit_type = match.group("type")
    scope = match.group("scope")
    summary = match.group("summary").strip()
    if commit_type not in TYPES:
        fail(f"unsupported type `{commit_type}`")
    if scope and scope not in SCOPES:
        fail(f"unsupported scope `{scope}`")
    if len(header) > 72:
        fail("header must be 72 characters or fewer")
    if summary.endswith("."):
        fail("summary must not end with a period")
    if not summary[:1].islower():
        fail("summary must be imperative and start lower-case")
    if any(ord(char) > 127 for char in header):
        fail("header must be ASCII without emoji")
    if len(lines) < 2 or lines[1].strip():
        fail("a blank line must follow the header")
    body = "\n".join(lines[2:])
    for section in SECTIONS:
        index = body.find(section)
        if index < 0:
            fail(f"missing `{section}` section")
        remainder = body[index + len(section) :]
        next_index = len(remainder)
        for other in SECTIONS:
            found = remainder.find(other)
            if found >= 0:
                next_index = min(next_index, found)
        refs = remainder.find("Refs:")
        if refs >= 0:
            next_index = min(next_index, refs)
        content = remainder[:next_index].strip()
        if content in PLACEHOLDERS:
            fail(f"`{section}` section is empty")


if __name__ == "__main__":
    main()
