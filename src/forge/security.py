from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .core import SECRET_PATTERNS, ForgeError, digest, file_digest, now, redact, write_json

CONTROLS: tuple[str, ...] = ("secret", "sast", "sca", "licence", "iac")
CONTROL_ALIASES = {"license": "licence", "licenses": "licence", "dependencies": "sca"}
SEVERITIES = ("critical", "high", "medium", "low")
BLOCKING = {"critical", "high"}
IGNORE = {
    ".git",
    ".forge",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".playwright-artifacts",
    "dist",
    "build",
    ".tox",
    ".nox",
    "target",
    ".next",
    ".cache",
}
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
    ".tgz",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp4",
    ".webm",
    ".mp3",
    ".pyc",
    ".pyo",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".class",
    ".jar",
    ".lockb",
}
TEXT_SUFFIXES = {
    "",
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".scala",
    ".sh",
    ".ps1",
    ".bat",
    ".cmd",
    ".sql",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".env",
    ".tf",
    ".tfvars",
    ".dockerfile",
    ".xml",
    ".gradle",
    ".properties",
}
CODE_SUFFIXES = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".scala",
    ".sh",
    ".ps1",
    ".bat",
    ".cmd",
}
PLACEHOLDERS = (
    "redacted",
    "example",
    "placeholder",
    "changeme",
    "change-me",
    "your_",
    "your-",
    "yourkey",
    "your-key",
    "dummy",
    "sample",
    "***",
    "...",
    "<",
    ">",
    "$",
    "{{",
    "${",
    "os.getenv",
    "getenv(",
    "process.env",
    "env[",
    "environ[",
    "settings.",
    "config.",
    "secretmanager",
    "keyvault",
)
SECRET_RULES = (
    (
        "FORGE-SECRET-001",
        "critical",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"),
        "Private key material",
    ),
    (
        "FORGE-SECRET-002",
        "critical",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "AWS access key id",
    ),
    (
        "FORGE-SECRET-003",
        "critical",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
        "GitHub token",
    ),
    (
        "FORGE-SECRET-004",
        "critical",
        re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
        "API secret key",
    ),
    (
        "FORGE-SECRET-005",
        "high",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
        "Slack token",
    ),
    (
        "FORGE-SECRET-006",
        "high",
        re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
        "Google API key",
    ),
    (
        "FORGE-SECRET-007",
        "high",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|pwd)\b"
            r"\s*[:=]\s*([\"'])([^\"']{8,})\1"
        ),
        "Hard-coded credential",
    ),
)
SAST_RULES = (
    (
        "FORGE-SAST-001",
        "high",
        re.compile(r"\beval\s*\("),
        "Dynamic code evaluation",
    ),
    (
        "FORGE-SAST-002",
        "high",
        re.compile(r"\bexec\s*\("),
        "Dynamic code execution",
    ),
    (
        "FORGE-SAST-003",
        "high",
        re.compile(
            r"\b(?:os\.system|subprocess\.(?:run|call|Popen|check_output|check_call))"
            r"\s*\([^)\n]*shell\s*=\s*True",
            re.S,
        ),
        "Shell command with shell=True",
    ),
    (
        "FORGE-SAST-004",
        "high",
        re.compile(r"\bpickle\.loads?\s*\("),
        "Unsafe pickle deserialization",
    ),
    (
        "FORGE-SAST-005",
        "high",
        re.compile(r"\bverify\s*=\s*False\b"),
        "TLS certificate verification disabled",
    ),
    (
        "FORGE-SAST-006",
        "high",
        re.compile(r"\bnew\s+Function\s*\("),
        "Dynamic JavaScript function construction",
    ),
    (
        "FORGE-SAST-007",
        "high",
        re.compile(r"\bchild_process\.(?:exec|execSync)\s*\("),
        "Unsafe child process execution",
    ),
    (
        "FORGE-SAST-008",
        "medium",
        re.compile(r"\byaml\.load\s*\((?![^)\n]{0,200}SafeLoader)", re.S),
        "YAML load without SafeLoader",
    ),
    (
        "FORGE-SAST-009",
        "medium",
        re.compile(r"dangerouslySetInnerHTML\s*=\s*\{\{"),
        "Raw HTML injection sink",
    ),
    (
        "FORGE-SAST-010",
        "medium",
        re.compile(r"\b(?:execute|executemany)\s*\(\s*f[\"']", re.I),
        "SQL query built with an f-string",
    ),
)
IAC_RULES = (
    (
        "FORGE-IAC-001",
        "high",
        re.compile(r"(?im)^\s*privileged\s*:\s*true\s*$"),
        "Privileged container",
    ),
    (
        "FORGE-IAC-002",
        "high",
        re.compile(r"(?im)^\s*hostPath\s*:"),
        "Host path mount",
    ),
    (
        "FORGE-IAC-003",
        "high",
        re.compile(r"(?im)^\s*network_mode\s*:\s*[\"']?host[\"']?\s*$"),
        "Host network mode",
    ),
    (
        "FORGE-IAC-004",
        "high",
        re.compile(r"(?im)^\s*runAsUser\s*:\s*0\s*$"),
        "Container runs as root",
    ),
    (
        "FORGE-IAC-005",
        "high",
        re.compile(r"(?im)^\s*allowPrivilegeEscalation\s*:\s*true\s*$"),
        "Privilege escalation allowed",
    ),
    (
        "FORGE-IAC-006",
        "high",
        re.compile(r"(?im)^\s*USER\s+root\s*$"),
        "Container runs as root",
    ),
    (
        "FORGE-IAC-007",
        "high",
        re.compile(r"(?im)^\s*publicly_accessible\s*=\s*true\s*$"),
        "Publicly accessible data store",
    ),
    (
        "FORGE-IAC-008",
        "high",
        re.compile(r"(?im)^\s*acl\s*=\s*[\"']public-read[\"']\s*$"),
        "Public object ACL",
    ),
    (
        "FORGE-IAC-009",
        "medium",
        re.compile(r"(?im)^\s*FROM\s+\S+:latest\s*$"),
        "Unpinned container image",
    ),
    (
        "FORGE-IAC-010",
        "medium",
        re.compile(r"(?im)^\s*cap_add\s*:\s*.*SYS_ADMIN", re.S),
        "SYS_ADMIN capability",
    ),
    (
        "FORGE-IAC-011",
        "medium",
        re.compile(r"--privileged\b"),
        "Docker privileged flag",
    ),
    (
        "FORGE-IAC-012",
        "medium",
        re.compile(r"0\.0\.0\.0/0"),
        "Unrestricted network range",
    ),
)
ADVISORIES: dict[str, list[dict[str, str]]] = {
    "django": [
        {
            "affected": "<2.2",
            "severity": "high",
            "rule": "FORGE-SCA-001",
            "summary": "Django version below the supported security baseline",
        }
    ],
    "flask": [
        {
            "affected": "<1.0",
            "severity": "high",
            "rule": "FORGE-SCA-002",
            "summary": "Flask version below the supported security baseline",
        }
    ],
    "requests": [
        {
            "affected": "<2.20",
            "severity": "high",
            "rule": "FORGE-SCA-003",
            "summary": "Requests version below the supported security baseline",
        }
    ],
    "urllib3": [
        {
            "affected": "<1.25",
            "severity": "high",
            "rule": "FORGE-SCA-004",
            "summary": "urllib3 version below the supported security baseline",
        }
    ],
    "pyyaml": [
        {
            "affected": "<5.4",
            "severity": "high",
            "rule": "FORGE-SCA-005",
            "summary": "PyYAML version below the supported security baseline",
        }
    ],
    "jinja2": [
        {
            "affected": "<2.11",
            "severity": "high",
            "rule": "FORGE-SCA-006",
            "summary": "Jinja2 version below the supported security baseline",
        }
    ],
    "lodash": [
        {
            "affected": "<4.17.21",
            "severity": "high",
            "rule": "FORGE-SCA-007",
            "summary": "Lodash version below the supported security baseline",
        }
    ],
    "minimist": [
        {
            "affected": "<1.2.6",
            "severity": "high",
            "rule": "FORGE-SCA-008",
            "summary": "Minimist version below the supported security baseline",
        }
    ],
    "axios": [
        {
            "affected": "<0.21.1",
            "severity": "high",
            "rule": "FORGE-SCA-009",
            "summary": "Axios version below the supported security baseline",
        }
    ],
    "github.com/gin-gonic/gin": [
        {
            "affected": "<1.9.0",
            "severity": "high",
            "rule": "FORGE-SCA-010",
            "summary": "Gin version below the supported security baseline",
        }
    ],
    "log4j-core": [
        {
            "affected": "<2.17.1",
            "severity": "high",
            "rule": "FORGE-SCA-011",
            "summary": "Log4j core version below the supported security baseline",
        }
    ],
    "newtonsoft.json": [
        {
            "affected": "<13.0.1",
            "severity": "high",
            "rule": "FORGE-SCA-012",
            "summary": "Newtonsoft.Json version below the supported security baseline",
        }
    ],
}
ALLOWED_LICENCES = (
    "mit",
    "apache",
    "bsd",
    "isc",
    "mpl",
    "mozilla",
    "unlicense",
    "cc0",
    "0bsd",
    "wtfpl",
    "zlib",
)
DISALLOWED_LICENCES = (
    "agpl",
    "gpl",
    "sspl",
    "commons-clause",
    "unlicensed",
    "proprietary",
    "commercial",
    "unknown",
    "none",
    "noassertion",
)


def _finding(
    control: str,
    severity: str,
    rule: str,
    message: str,
    path: str | None = None,
    line: int | None = None,
    evidence: str = "",
    remediation: str = "",
    **extra: Any,
) -> dict[str, Any]:
    row = {
        "control": control,
        "severity": severity,
        "rule_id": rule,
        "message": message,
        "path": path,
        "line": line,
        "evidence": ("[REDACTED]" if control == "secret" else redact(evidence)[:240]),
        "remediation": remediation,
        **extra,
    }
    row["id"] = f"sec_{digest(row)[:16]}"
    return row


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _iter_files(root: Path, suffixes: set[str] | None = None) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        if any(part in IGNORE for part in rel.parts):
            continue
        name = path.name.lower()
        if name == ".env.local" or (name.startswith(".env.") and name.endswith(".local")):
            continue
        suffix = path.suffix.lower()
        if suffix in BINARY_SUFFIXES:
            continue
        if suffixes is not None and suffix not in suffixes:
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
        except OSError:
            continue
        yield path


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _rel(root: Path, path: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return len(value) < 8 or any(token in lowered for token in PLACEHOLDERS)


def _secret_scan(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _iter_files(root):
        text = _read(path)
        if not text:
            continue
        rel = _rel(root, path)
        for number, line in enumerate(text.splitlines(), 1):
            lowered = line.lower()
            if "forge:ignore" in lowered or "allowlist secret" in lowered:
                continue
            for rule_id, severity, pattern, message in SECRET_RULES:
                for match in pattern.finditer(line):
                    value = match.group(0)
                    if rule_id == "FORGE-SECRET-007":
                        value = match.group(2)
                    if _is_placeholder(value):
                        continue
                    findings.append(
                        _finding(
                            "secret",
                            severity,
                            rule_id,
                            message,
                            rel,
                            number,
                            value,
                            "Remove the credential, rotate it and load the value "
                            "from a secret manager.",
                        )
                    )
        for pattern in SECRET_PATTERNS[1:]:
            for match in pattern.finditer(text):
                value = match.group(0)
                if _is_placeholder(value):
                    continue
                line_number = _line_number(text, match.start())
                if any(row["path"] == rel and row["line"] == line_number for row in findings):
                    continue
                findings.append(
                    _finding(
                        "secret",
                        "high",
                        "FORGE-SECRET-008",
                        "Token pattern found in source",
                        rel,
                        line_number,
                        value,
                        "Remove the credential, rotate it and load the value "
                        "from a secret manager.",
                    )
                )
    return findings


def _sast_scan(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _iter_files(root, CODE_SUFFIXES):
        if path.name.lower().startswith(("license", "copying")):
            continue
        text = _read(path)
        if not text:
            continue
        rel = _rel(root, path)
        for rule_id, severity, pattern, message in SAST_RULES:
            for match in pattern.finditer(text):
                findings.append(
                    _finding(
                        "sast",
                        severity,
                        rule_id,
                        message,
                        rel,
                        _line_number(text, match.start()),
                        match.group(0),
                        "Replace the dynamic or unsafe sink with a bounded, validated API.",
                    )
                )
    return findings


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = [int(part) for part in re.findall(r"\d+", value)[:4]]
    return tuple(parts)


def _affected(version: str, spec: str) -> bool:
    current = _version_tuple(version)
    if not current:
        return False
    if spec.startswith("<="):
        return current <= _version_tuple(spec[2:])
    if spec.startswith("<"):
        return current < _version_tuple(spec[1:])
    if spec.startswith("=="):
        return current == _version_tuple(spec[2:])
    return False


def _sca_finding(
    name: str, version: str, path: str, line: int | None = None
) -> list[dict[str, Any]]:
    rows = []
    for advisory in ADVISORIES.get(name.lower(), []):
        if _affected(version, advisory["affected"]):
            rows.append(
                _finding(
                    "sca",
                    advisory["severity"],
                    advisory["rule"],
                    f"{name} {version}: {advisory['summary']}",
                    path,
                    line,
                    f"{name}=={version}",
                    "Upgrade the dependency to a supported version or document "
                    "an owner and expiry.",
                    package=name,
                    version=version,
                    reachable=True,
                )
            )
    return rows


def _requirements(path: Path, root: Path) -> list[dict[str, Any]]:
    findings = []
    for number, raw in enumerate(_read(path).splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*==\s*([^\s;]+)", line)
        if match:
            findings.extend(_sca_finding(match.group(1), match.group(2), _rel(root, path), number))
    return findings


def _pyproject(path: Path, root: Path) -> list[dict[str, Any]]:
    text = _read(path)
    findings = []
    for match in re.finditer(r"[\"']([A-Za-z0-9_.-]+)\s*==\s*([^\"']+)[\"']", text):
        findings.extend(
            _sca_finding(
                match.group(1),
                match.group(2).strip(),
                _rel(root, path),
                _line_number(text, match.start()),
            )
        )
    return findings


def _package(path: Path, root: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(_read(path))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    findings = []
    for group in ("dependencies", "devDependencies", "optionalDependencies"):
        values = data.get(group) or {}
        if not isinstance(values, dict):
            continue
        for name, raw in values.items():
            version = str(raw).lstrip("^~>=< ")
            findings.extend(_sca_finding(str(name), version, _rel(root, path)))
    return findings


def _package_lock(path: Path, root: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(_read(path))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    findings = []
    packages = data.get("packages") or {}
    if isinstance(packages, dict):
        for key, row in packages.items():
            if not isinstance(row, dict) or not row.get("version"):
                continue
            name = str(row.get("name") or key).split("node_modules/")[-1]
            if name:
                findings.extend(_sca_finding(name, str(row["version"]), _rel(root, path)))
    return findings


def _cargo_lock(path: Path, root: Path) -> list[dict[str, Any]]:
    findings = []
    text = _read(path)
    for block in text.split("[[package]]"):
        name = re.search(r"(?m)^name\s*=\s*\"([^\"]+)\"", block)
        version = re.search(r"(?m)^version\s*=\s*\"([^\"]+)\"", block)
        if name and version:
            findings.extend(_sca_finding(name.group(1), version.group(1), _rel(root, path)))
    return findings


def _go_mod(path: Path, root: Path) -> list[dict[str, Any]]:
    findings = []
    text = _read(path)
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"\s*([^\s]+)\s+v([0-9][^\s]*)", line)
        if match and "/" in match.group(1):
            findings.extend(_sca_finding(match.group(1), match.group(2), _rel(root, path), number))
    return findings


def _pom(path: Path, root: Path) -> list[dict[str, Any]]:
    findings = []
    text = _read(path)
    for match in re.finditer(
        r"<dependency>.*?<artifactId>([^<]+)</artifactId>.*?"
        r"<version>([^<]+)</version>.*?</dependency>",
        text,
        re.S,
    ):
        findings.extend(
            _sca_finding(
                match.group(1).strip(),
                match.group(2).strip(),
                _rel(root, path),
                _line_number(text, match.start()),
            )
        )
    return findings


def _sca_scan(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _iter_files(root):
        name = path.name.lower()
        if name == "requirements.txt" or re.fullmatch(r"requirements[-_.].*\.txt", name):
            findings.extend(_requirements(path, root))
        elif name == "pyproject.toml":
            findings.extend(_pyproject(path, root))
        elif name == "package.json":
            findings.extend(_package(path, root))
        elif name == "package-lock.json":
            findings.extend(_package_lock(path, root))
        elif name == "cargo.lock":
            findings.extend(_cargo_lock(path, root))
        elif name == "go.mod":
            findings.extend(_go_mod(path, root))
        elif name == "pom.xml":
            findings.extend(_pom(path, root))
    return findings


def _licence_value(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("type") or value.get("name") or "").strip() or None
    if isinstance(value, list):
        values = [_licence_value(item) for item in value]
        return ", ".join(item for item in values if item) or None
    return None


def _licence_state(value: str) -> str:
    lowered = value.lower()
    if not lowered:
        return "unknown"
    if any(token in lowered for token in DISALLOWED_LICENCES):
        return "disallowed"
    if any(token in lowered for token in ALLOWED_LICENCES):
        return "allowed"
    return "unknown"


def _licence_scan(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    licence_files = [
        path
        for path in sorted(root.iterdir())
        if path.is_file() and path.name.lower().startswith(("license", "licence", "copying"))
    ]
    if not licence_files:
        findings.append(
            _finding(
                "licence",
                "low",
                "FORGE-LIC-001",
                "No project licence file was found",
                remediation="Add a LICENSE file with an OSI-approved licence.",
            )
        )
    for path in licence_files:
        text = _read(path).lower()
        if "gnu affero general public license" in text or "agpl" in text:
            findings.append(
                _finding(
                    "licence",
                    "high",
                    "FORGE-LIC-002",
                    "Project is licensed under AGPL",
                    _rel(root, path),
                    remediation="Replace the licence or obtain explicit approval "
                    "for copyleft obligations.",
                    licence="AGPL",
                )
            )
        elif "gnu general public license" in text or "gpl" in text:
            findings.append(
                _finding(
                    "licence",
                    "high",
                    "FORGE-LIC-003",
                    "Project is licensed under GPL",
                    _rel(root, path),
                    remediation="Replace the licence or obtain explicit approval "
                    "for copyleft obligations.",
                    licence="GPL",
                )
            )
        elif "unlicensed" in text or "proprietary" in text:
            findings.append(
                _finding(
                    "licence",
                    "high",
                    "FORGE-LIC-004",
                    "Project licence is proprietary or unlicensed",
                    _rel(root, path),
                    remediation="Select an approved licence before release.",
                )
            )
    package = root / "package.json"
    if package.exists():
        try:
            data = json.loads(_read(package))
        except json.JSONDecodeError:
            data = {}
        if isinstance(data, dict) and "license" in data:
            value = _licence_value(data.get("license"))
            state = _licence_state(value or "")
            if state != "allowed":
                findings.append(
                    _finding(
                        "licence",
                        "high",
                        "FORGE-LIC-005",
                        f"package.json declares an unapproved licence: {value or 'unknown'}",
                        "package.json",
                        remediation="Use an approved licence and regenerate the lockfile.",
                        licence=value,
                    )
                )
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        text = _read(pyproject)
        match = re.search(
            r"(?m)^\s*license\s*=\s*(?:\{\s*text\s*=\s*)?[\"']([^\"']+)[\"']",
            text,
        )
        if match:
            value = match.group(1)
            state = _licence_state(value)
            if state != "allowed":
                findings.append(
                    _finding(
                        "licence",
                        "high",
                        "FORGE-LIC-006",
                        f"pyproject.toml declares an unapproved licence: {value}",
                        "pyproject.toml",
                        remediation="Use an approved licence.",
                        licence=value,
                    )
                )
    lock = root / "package-lock.json"
    if lock.exists():
        try:
            data = json.loads(_read(lock))
        except json.JSONDecodeError:
            data = {}
        packages = data.get("packages") if isinstance(data, dict) else None
        if isinstance(packages, dict):
            for key, row in packages.items():
                if not isinstance(row, dict) or not row.get("license"):
                    continue
                value = _licence_value(row.get("license")) or ""
                if _licence_state(value) == "disallowed":
                    findings.append(
                        _finding(
                            "licence",
                            "high",
                            "FORGE-LIC-007",
                            f"Dependency declares a disallowed licence: {key} ({value})",
                            "package-lock.json",
                            remediation="Replace the dependency or obtain legal approval.",
                            licence=value,
                        )
                    )
    return findings


def _iac_files(root: Path) -> Iterable[Path]:
    for path in _iter_files(root):
        name = path.name.lower()
        parent = "/".join(part.lower() for part in path.relative_to(root).parts[:-1])
        if (
            name.startswith(("dockerfile", "docker-compose", "compose."))
            or path.suffix.lower() == ".tf"
            or (
                path.suffix.lower() in (".yaml", ".yml")
                and any(
                    token in parent
                    for token in (
                        "k8s",
                        "kubernetes",
                        "deploy",
                        "chart",
                        "terraform",
                        "infra",
                    )
                )
            )
        ):
            yield path


def _iac_scan(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _iac_files(root):
        text = _read(path)
        if not text:
            continue
        rel = _rel(root, path)
        for rule_id, severity, pattern, message in IAC_RULES:
            for match in pattern.finditer(text):
                findings.append(
                    _finding(
                        "iac",
                        severity,
                        rule_id,
                        message,
                        rel,
                        _line_number(text, match.start()),
                        match.group(0).strip(),
                        "Remove the privileged setting or enforce least privilege.",
                    )
                )
    return findings


def _dedupe(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    rows = []
    for row in findings:
        key = (
            row["control"],
            row["rule_id"],
            row["path"],
            row["line"],
            row["evidence"],
        )
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return sorted(
        rows,
        key=lambda row: (
            CONTROLS.index(row["control"]),
            str(row.get("path") or ""),
            row.get("line") or 0,
            row["rule_id"],
        ),
    )


def _counts(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts = dict.fromkeys(SEVERITIES, 0)
    for row in findings:
        counts[row["severity"]] = counts.get(row["severity"], 0) + 1
    return counts


def _controls(
    root: Path, findings: list[dict[str, Any]], selected: tuple[str, ...]
) -> list[dict[str, Any]]:
    has_dependencies = any(
        path.name.lower()
        in {
            "requirements.txt",
            "pyproject.toml",
            "package.json",
            "package-lock.json",
            "cargo.lock",
            "go.mod",
            "pom.xml",
        }
        for path in _iter_files(root)
    )
    rows = []
    for control in selected:
        rows_for = [row for row in findings if row["control"] == control]
        high = sum(1 for row in rows_for if row["severity"] in BLOCKING)
        if control == "sca" and not has_dependencies and not rows_for:
            status = "skipped"
            note = "No dependency manifest was found."
        elif high:
            status = "blocked"
            note = f"{high} blocking finding(s)."
        elif rows_for:
            status = "findings"
            note = f"{len(rows_for)} non-blocking finding(s)."
        else:
            status = "passed"
            note = "No findings."
        rows.append(
            {
                "id": control,
                "status": status,
                "findings": len(rows_for),
                "blocking": high,
                "note": note,
            }
        )
    return rows


def _sarif(report: dict[str, Any]) -> dict[str, Any]:
    rules: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for row in report["findings"]:
        rules.setdefault(
            row["rule_id"],
            {
                "id": row["rule_id"],
                "name": row["message"],
                "shortDescription": {"text": row["message"]},
                "help": {"text": row.get("remediation") or row["message"]},
                "properties": {
                    "control": row["control"],
                    "severity": row["severity"],
                },
            },
        )
        level = (
            "error"
            if row["severity"] in BLOCKING
            else "warning"
            if row["severity"] == "medium"
            else "note"
        )
        result: dict[str, Any] = {
            "ruleId": row["rule_id"],
            "level": level,
            "message": {"text": row["message"]},
            "properties": {
                "control": row["control"],
                "severity": row["severity"],
                "evidence": row.get("evidence"),
                "remediation": row.get("remediation"),
            },
        }
        if row.get("path"):
            result["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": row["path"]},
                        "region": {"startLine": max(1, int(row.get("line") or 1))},
                    }
                }
            ]
        results.append(result)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "forge-security",
                        "informationUri": "https://github.com/t-simwa/forge",
                        "rules": list(rules.values()),
                    }
                },
                "results": results,
                "properties": {
                    "project": report["project"],
                    "stage": report["stage"],
                    "generated_at": report["generated_at"],
                    "threshold": report["threshold"],
                    "blocked": report["blocked"],
                },
            }
        ],
    }


def _write_reports(root: Path, stage: str, report: dict[str, Any]) -> dict[str, str]:
    safe_stage = re.sub(r"[^A-Za-z0-9_.-]+", "-", stage).strip("-") or "current"
    folder = root / ".forge" / "security" / safe_stage
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / "security.json"
    sarif_path = folder / "security.sarif"
    latest_json = root / ".forge" / "security" / "security.json"
    latest_sarif = root / ".forge" / "security" / "security.sarif"
    write_json(json_path, report)
    write_json(latest_json, report)
    sarif = _sarif(report)
    write_json(sarif_path, sarif)
    write_json(latest_sarif, sarif)
    return {
        "json": str(json_path),
        "sarif": str(sarif_path),
        "latest_json": str(latest_json),
        "latest_sarif": str(latest_sarif),
    }


def scan(
    project: dict[str, Any],
    stage: str = "build",
    controls: Iterable[str] | None = None,
    write: bool = True,
) -> dict[str, Any]:
    root = Path(project["root"])
    if not root.exists():
        raise ForgeError(f"project root does not exist: {root}", "security_root")
    selected = tuple(
        dict.fromkeys(
            CONTROL_ALIASES.get(str(control).lower(), str(control).lower())
            for control in (controls or CONTROLS)
        )
    )
    unknown = [control for control in selected if control not in CONTROLS]
    if unknown:
        raise ForgeError(
            f"unknown security control(s): {', '.join(unknown)}",
            "security_control",
        )
    findings: list[dict[str, Any]] = []
    if "secret" in selected:
        findings.extend(_secret_scan(root))
    if "sast" in selected:
        findings.extend(_sast_scan(root))
    if "sca" in selected:
        findings.extend(_sca_scan(root))
    if "licence" in selected:
        findings.extend(_licence_scan(root))
    if "iac" in selected:
        findings.extend(_iac_scan(root))
    findings = _dedupe(findings)
    counts = _counts(findings)
    blocked = sum(counts[severity] for severity in BLOCKING) > 0
    report: dict[str, Any] = {
        "schema_version": 1,
        "project": project.get("id"),
        "stage": stage,
        "generated_at": now(),
        "threshold": "high",
        "blocked": blocked,
        "ok": not blocked,
        "findings": findings,
        "counts": counts,
        "controls": _controls(root, findings, selected),
        "reports": {},
    }
    if write:
        report["reports"] = _write_reports(root, stage, report)
        report["report_hashes"] = {
            Path(path).name: file_digest(Path(path))
            for path in report["reports"].values()
            if Path(path).exists()
        }
    return report


def load(project: dict[str, Any], stage: str) -> dict[str, Any] | None:
    path = Path(project["root"]) / ".forge" / "security" / stage / "security.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def summary(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": bool(report.get("ok")),
        "blocked": bool(report.get("blocked")),
        "threshold": report.get("threshold"),
        "counts": report.get("counts"),
        "controls": report.get("controls"),
        "reports": report.get("reports"),
        "generated_at": report.get("generated_at"),
    }


def scan_controls(root: Path) -> list[dict[str, Any]]:
    checks = []
    for control in CONTROLS:
        checks.append(
            {
                "id": control,
                "label": control.title(),
                "tool": "forge-builtin",
                "available": True,
                "source": str(root),
            }
        )
    return checks
