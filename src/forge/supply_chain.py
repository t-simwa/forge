from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from . import stacks, toolchain
from .core import ForgeError, file_digest, new_id, now, write_json
from .delivery import record_evidence
from .lifecycle import ensure_stage_state

STAGE = "release"
ARTIFACT_NAMES = {
    "sbom": "sbom.cdx.json",
    "junit": "junit.xml",
    "coverage": "coverage.json",
    "attestation": "attestation.json",
}
PRIMARY_ARTIFACTS = ("sbom", "junit", "coverage", "attestation")
TEST_FILE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".cs"}


def _git(root: Path, *args: str) -> str | None:
    if not shutil.which("git") or not (root / ".git").exists():
        return None
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _run(
    command: list[str],
    root: Path,
    project: dict[str, Any],
    timeout: int,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    return toolchain.run(
        command,
        root,
        timeout=timeout,
        env=env,
        project=project,
    )


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _sha(path: Path) -> str:
    return file_digest(path)


def _artifact(path: Path, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "path": str(path),
        "sha256": _sha(path) if path.exists() else None,
        "size": path.stat().st_size if path.exists() else 0,
    }
    if extra:
        row.update(extra)
    return row


def _tests(path: Path) -> int:
    if path.is_dir():
        return len([p for p in path.rglob("*") if p.is_file() and p.suffix in TEST_FILE_SUFFIXES])
    return 0


def _has_tests(root: Path) -> bool:
    for name in ("tests", "test"):
        path = root / name
        if path.is_dir() and _tests(path):
            return True
    for pattern in ("test_*.py", "*_test.py", "*.test.*", "*.spec.*", "*_test.go", "*Test.java"):
        if any(root.rglob(pattern)):
            return True
    return False


def _source_arg(root: Path) -> str:
    for name in ("src", "lib", "app"):
        if (root / name).is_dir():
            return name
    return "."


def _junit_write(path: Path, suites: list[dict[str, Any]]) -> dict[str, int]:
    root = ET.Element("testsuites", name="forge")
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for row in suites:
        suite = ET.SubElement(
            root,
            "testsuite",
            name=str(row.get("name") or "suite"),
            tests=str(len(row.get("cases") or [])),
        )
        failures = errors = skipped = 0
        for case in row.get("cases") or []:
            element = ET.SubElement(
                suite,
                "testcase",
                name=str(case.get("name") or "test"),
                classname=str(case.get("classname") or row.get("name") or "tests"),
            )
            duration = case.get("time")
            if duration is not None:
                element.set("time", f"{float(duration):.6f}")
            status = str(case.get("status") or "passed").lower()
            message = str(case.get("message") or "")
            if status in ("failed", "failure"):
                failures += 1
                ET.SubElement(element, "failure", message=message[:1000])
            elif status in ("error", "errored"):
                errors += 1
                ET.SubElement(element, "error", message=message[:1000])
            elif status in ("skipped", "pending", "ignored"):
                skipped += 1
                ET.SubElement(element, "skipped", message=message[:1000])
        suite.set("failures", str(failures))
        suite.set("errors", str(errors))
        suite.set("skipped", str(skipped))
        totals["tests"] += len(row.get("cases") or [])
        totals["failures"] += failures
        totals["errors"] += errors
        totals["skipped"] += skipped
    ET.indent(root, space="  ")
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return totals


def _junit_parse(path: Path) -> dict[str, int]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    suites = [root] if root.tag.endswith("testsuite") else root.findall(".//testsuite")
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for suite in suites:
        totals["tests"] += int(suite.attrib.get("tests") or 0)
        totals["failures"] += int(suite.attrib.get("failures") or 0)
        totals["errors"] += int(suite.attrib.get("errors") or 0)
        totals["skipped"] += int(suite.attrib.get("skipped") or 0)
    return totals


def _junit_from_file(path: Path) -> dict[str, int]:
    return _junit_parse(path)


def _coverage_doc(
    status: str,
    percent: float | None = None,
    tool: str = "",
    reason: str = "",
    files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "status": status,
        "percent": percent,
        "tool": tool,
        "reason": reason,
        "files": files or [],
        "generated_at": now(),
    }


def _coverage_write(path: Path, doc: dict[str, Any]) -> None:
    write_json(path, doc)


def _component(name: str, version: str | None = None, purl: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"type": "library", "name": name}
    if version:
        row["version"] = version
    if purl:
        row["purl"] = purl
    return row


def _python_components(root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    requirements = root / "requirements.txt"
    if requirements.exists():
        for line in requirements.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(
                r"^\s*([A-Za-z0-9_.-]+)\s*(?:\[[^\]]+\])?\s*(?:==|>=|~=|<=|>|<)\s*([^;\s]+)",
                line,
            )
            if match:
                name, version = match.group(1), match.group(2)
                rows.append(_component(name, version, f"pkg:pypi/{name.lower()}@{version}"))
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        deps = ((data.get("project") or {}).get("dependencies") or []) + (
            ((data.get("project") or {}).get("optional-dependencies") or {}).get("dev") or []
        )
        for dep in deps:
            match = re.match(
                r"^\s*([A-Za-z0-9_.-]+)\s*(?:\[[^\]]+\])?\s*(?:==|>=|~=|<=|>|<)?\s*([^;\s]+)?",
                str(dep),
            )
            if match:
                name = match.group(1)
                version = match.group(2) or None
                purl = (
                    f"pkg:pypi/{name.lower()}@{version}" if version else f"pkg:pypi/{name.lower()}"
                )
                rows.append(_component(name, version, purl))
    poetry = root / "poetry.lock"
    if poetry.exists():
        try:
            data = tomllib.loads(poetry.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        for dep in data.get("package") or []:
            name = str(dep.get("name") or "")
            version = str(dep.get("version") or "")
            if name:
                rows.append(
                    _component(
                        name,
                        version or None,
                        f"pkg:pypi/{name.lower()}@{version}" if version else None,
                    )
                )
    return rows


def _node_components(root: Path) -> list[dict[str, Any]]:
    path = root / "package-lock.json"
    if not path.exists():
        return []
    data = _read_json(path) or {}
    rows = []
    for key, value in (data.get("packages") or {}).items():
        if not key or not isinstance(value, dict):
            continue
        name = value.get("name") or key.split("node_modules/")[-1]
        version = value.get("version")
        if not name:
            continue
        encoded = name.replace("@", "%40", 1) if name.startswith("@") else name
        purl = f"pkg:npm/{encoded}@{version}" if version else f"pkg:npm/{encoded}"
        rows.append(_component(name, version, purl))
    return rows


def _cargo_components(root: Path) -> list[dict[str, Any]]:
    path = root / "Cargo.lock"
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [
        _component(
            str(row.get("name")),
            str(row.get("version") or "") or None,
            f"pkg:cargo/{row.get('name')}@{row.get('version')}" if row.get("version") else None,
        )
        for row in data.get("package") or []
        if row.get("name")
    ]


def _go_components(root: Path) -> list[dict[str, Any]]:
    path = root / "go.mod"
    if not path.exists():
        return []
    rows = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("require "):
            line = line[len("require ") :].strip()
        if not line or line in ("(", ")") or line.startswith("//"):
            continue
        if line.startswith(
            ("module ", "go ", "toolchain ", "replace ", "exclude ", "retract ", "require (")
        ):
            continue
        parts = line.split()
        if len(parts) != 2 or not parts[1].startswith("v"):
            continue
        name, version = parts
        rows.append(_component(name, version, f"pkg:golang/{name}@{version}"))
    return rows


def _maven_components(root: Path) -> list[dict[str, Any]]:
    path = root / "pom.xml"
    if not path.exists():
        return []
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError):
        return []
    root_node = tree.getroot()
    namespace = {"m": "http://maven.apache.org/POM/4.0.0"}
    properties = {}
    props = root_node.find("m:properties", namespace)
    if props is not None:
        for child in list(props):
            properties[child.tag.split("}")[-1]] = (child.text or "").strip()
    rows = []
    for dep in root_node.findall(".//m:dependency", namespace):
        group = (dep.findtext("m:groupId", default="", namespaces=namespace) or "").strip()
        artifact = (dep.findtext("m:artifactId", default="", namespaces=namespace) or "").strip()
        version = (dep.findtext("m:version", default="", namespaces=namespace) or "").strip()
        for key, value in properties.items():
            version = version.replace("${" + key + "}", value)
        if not artifact:
            continue
        name = f"{group}:{artifact}" if group else artifact
        rows.append(
            _component(
                name,
                version or None,
                f"pkg:maven/{group}/{artifact}@{version}" if group and version else None,
            )
        )
    return rows


def _dotnet_components(root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in list(root.glob("*.csproj")) + list(root.rglob("packages.lock.json")):
        if path.suffix == ".csproj":
            try:
                tree = ET.parse(path)
            except (OSError, ET.ParseError):
                continue
            for node in tree.getroot().iter():
                if node.tag.endswith("PackageReference"):
                    name = node.attrib.get("Include")
                    version = node.attrib.get("Version")
                    if name:
                        rows.append(
                            _component(
                                name,
                                version,
                                f"pkg:nuget/{name}@{version}" if version else None,
                            )
                        )
        else:
            data = _read_json(path) or {}
            for framework in (data.get("dependencies") or {}).values():
                for name, value in (framework or {}).items():
                    version = (value or {}).get("resolved")
                    rows.append(
                        _component(
                            name,
                            version,
                            f"pkg:nuget/{name}@{version}" if version else None,
                        )
                    )
    return rows


def _manifest_components(root: Path, stack_id: str) -> list[dict[str, Any]]:
    mapping = {
        "python": _python_components,
        "node": _node_components,
        "go": _go_components,
        "rust": _cargo_components,
        "java": _maven_components,
        "dotnet": _dotnet_components,
    }
    rows = mapping.get(stack_id, lambda _root: [])(root)
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for row in rows:
        key = (str(row.get("name")), str(row.get("version") or ""), str(row.get("purl") or ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return sorted(
        unique, key=lambda row: (str(row.get("name")).lower(), str(row.get("version") or ""))
    )


def _sbom_manifest(
    project: dict[str, Any], root: Path, path: Path, stack_id: str
) -> dict[str, Any]:
    components = _manifest_components(root, stack_id)
    data = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, str(project['id']) + ':' + str(_git(root, 'rev-parse', 'HEAD')))}",
        "version": 1,
        "metadata": {
            "timestamp": now(),
            "tools": {
                "components": [
                    {"type": "application", "name": "forge-supply-chain", "version": "0.3.1"}
                ]
            },
            "component": {
                "type": "application",
                "name": project.get("slug") or project["id"],
                "version": str(project.get("release", {}).get("version") or "0.1.0"),
            },
        },
        "components": components,
    }
    write_json(path, data)
    return {"generator": "manifest-parser", "components": len(components)}


def _sbom(
    project: dict[str, Any], root: Path, out: Path, stack_id: str, timeout: int
) -> dict[str, Any]:
    path = out / ARTIFACT_NAMES["sbom"]
    tool = shutil.which("cyclonedx-py")
    if stack_id == "python" and tool:
        commands: list[list[str]] = []
        if (root / "poetry.lock").exists():
            commands.append(
                ["cyclonedx-py", "poetry", "-o", str(path), "--of", "JSON", "--output-reproducible"]
            )
        elif (root / "requirements.txt").exists():
            commands.append(
                [
                    "cyclonedx-py",
                    "requirements",
                    "requirements.txt",
                    "-o",
                    str(path),
                    "--of",
                    "JSON",
                    "--output-reproducible",
                ]
            )
        elif (root / "pyproject.toml").exists():
            commands.append(
                [
                    "cyclonedx-py",
                    "environment",
                    "--pyproject",
                    "pyproject.toml",
                    "-o",
                    str(path),
                    "--of",
                    "JSON",
                    "--output-reproducible",
                    "--mc-type",
                    "application",
                ]
            )
        for command in commands:
            result = _run(command, root, project, timeout)
            if (
                result["ok"]
                and path.exists()
                and (_read_json(path) or {}).get("bomFormat") == "CycloneDX"
            ):
                data = _read_json(path) or {}
                return {
                    "ok": True,
                    "path": path,
                    "generator": "cyclonedx-py",
                    "components": len(data.get("components") or []),
                    "command": result["command"],
                }
    syft = shutil.which("syft")
    if syft:
        result = _run(
            ["syft", f"dir:{root}", "-o", f"cyclonedx-json={path}", "--quiet"],
            root,
            project,
            timeout,
        )
        if (
            result["ok"]
            and path.exists()
            and (_read_json(path) or {}).get("bomFormat") == "CycloneDX"
        ):
            data = _read_json(path) or {}
            return {
                "ok": True,
                "path": path,
                "generator": "syft",
                "components": len(data.get("components") or []),
                "command": result["command"],
            }
    meta = _sbom_manifest(project, root, path, stack_id)
    data = _read_json(path) or {}
    return {
        "ok": bool(data.get("bomFormat") == "CycloneDX"),
        "path": path,
        "generator": meta["generator"],
        "components": meta["components"],
        "warning": "standard SBOM scanner was unavailable; generated from manifests",
    }


def _python_tests(project: dict[str, Any], root: Path, out: Path, timeout: int) -> dict[str, Any]:
    if not _has_tests(root):
        return {"status": "unavailable", "reason": "no Python tests found"}
    junit = out / ARTIFACT_NAMES["junit"]
    coverage = out / ARTIFACT_NAMES["coverage"]
    data_file = out / ".coverage"
    for path in (junit, coverage, data_file):
        if path.exists():
            path.unlink()
    env = {"COVERAGE_FILE": str(data_file)}
    source = _source_arg(root)
    test_command = [
        "python",
        "-m",
        "coverage",
        "run",
        "--branch",
        f"--source={source}",
        "-m",
        "pytest",
        "-q",
        f"--junitxml={junit}",
    ]
    result = _run(test_command, root, project, timeout, env=env)
    coverage_ok = False
    if junit.exists():
        coverage_cmd = _run(
            ["python", "-m", "coverage", "json", "-o", str(coverage), "--pretty-print"],
            root,
            project,
            timeout,
            env=env,
        )
        coverage_ok = coverage_cmd["ok"] and coverage.exists()
    if not junit.exists():
        fallback = _run(
            ["python", "-m", "pytest", "-q", f"--junitxml={junit}"],
            root,
            project,
            timeout,
        )
        if not result["ok"]:
            result = fallback
    totals = _junit_from_file(junit) if junit.exists() else {}
    if coverage_ok:
        doc = _read_json(coverage) or {}
        percent = (doc.get("totals") or {}).get("percent_covered")
        _coverage_write(
            coverage,
            _coverage_doc(
                "complete",
                float(percent) if percent is not None else None,
                "coverage.py",
                files=list((doc.get("files") or {}).keys())[:500],
            ),
        )
    else:
        _coverage_write(
            coverage,
            _coverage_doc("unsupported", reason="coverage.py did not produce a report"),
        )
    return {
        "status": "complete" if junit.exists() and totals.get("tests", 0) > 0 else "unavailable",
        "junit": junit,
        "coverage": coverage,
        "totals": totals,
        "result": result,
    }


def _node_vitest(root: Path, out: Path) -> list[str] | None:
    if (root / "node_modules" / ".bin" / "vitest").exists() or (
        root / "node_modules" / ".bin" / "vitest.cmd"
    ).exists():
        return [
            "npx",
            "--no-install",
            "vitest",
            "run",
            "--reporter=junit",
            "--outputFile",
            str(out / ARTIFACT_NAMES["junit"]),
        ]
    return None


def _node_jest(root: Path, out: Path, tmp: Path) -> list[str] | None:
    if (root / "node_modules" / ".bin" / "jest").exists() or (
        root / "node_modules" / ".bin" / "jest.cmd"
    ).exists():
        return ["npx", "--no-install", "jest", "--json", "--outputFile", str(tmp), "--ci"]
    return None


def _jest_to_junit(tmp: Path, junit: Path) -> dict[str, int]:
    data = _read_json(tmp) or {}
    suites = []
    for result in data.get("testResults") or []:
        cases = []
        for case in result.get("assertionResults") or []:
            status = case.get("status")
            cases.append(
                {
                    "name": case.get("title") or case.get("fullName") or "test",
                    "classname": result.get("name") or "jest",
                    "status": "passed"
                    if status == "passed"
                    else "failed"
                    if status == "failed"
                    else "skipped",
                    "message": " ".join(case.get("failureMessages") or []),
                }
            )
        suites.append({"name": result.get("name") or "jest", "cases": cases})
    return _junit_write(junit, suites)


def _v8_coverage(root: Path, directory: Path) -> dict[str, Any]:
    total = 0
    covered = 0
    files: list[dict[str, Any]] = []
    if directory.exists():
        for path in directory.glob("coverage-*.json"):
            data = _read_json(path) or {}
            for item in data.get("result") or []:
                url = str(item.get("url") or "")
                if not url.startswith("file://"):
                    continue
                raw = urllib.parse.unquote(url[7:])
                if (
                    "node_modules" in raw
                    or ".forge" in raw
                    or not raw.lower().endswith((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"))
                ):
                    continue
                functions = item.get("functions") or []
                if not functions:
                    continue
                hit = 0
                for function in functions:
                    ranges = function.get("ranges") or []
                    if any(int(range_.get("count") or 0) > 0 for range_ in ranges):
                        hit += 1
                total += len(functions)
                covered += hit
                files.append({"path": raw, "functions": len(functions), "covered": hit})
    percent = round(100 * covered / total, 2) if total else None
    return _coverage_doc(
        "complete" if total else "unsupported",
        percent,
        "node-v8",
        "" if total else "no V8 coverage was produced",
        files[:500],
    )


def _node_tests(project: dict[str, Any], root: Path, out: Path, timeout: int) -> dict[str, Any]:
    package = _read_json(root / "package.json") or {}
    scripts = package.get("scripts") or {}
    junit = out / ARTIFACT_NAMES["junit"]
    coverage = out / ARTIFACT_NAMES["coverage"]
    v8 = out / "v8"
    for path in (junit, coverage):
        if path.exists():
            path.unlink()
    if v8.exists():
        shutil.rmtree(v8, ignore_errors=True)
    v8.mkdir(parents=True, exist_ok=True)
    env = {"NODE_V8_COVERAGE": str(v8)}
    command = _node_vitest(root, out)
    tmp = out / "jest.json"
    jest = _node_jest(root, out, tmp)
    if command is None and jest is not None:
        command = jest
    if command is None:
        test_files = list(root.glob("**/*.test.*")) + list(root.glob("**/*.spec.*"))
        if test_files:
            command = [
                "node",
                "--test",
                "--test-reporter=junit",
                "--test-reporter-destination",
                str(junit),
            ]
    if command is None:
        if scripts.get("test"):
            command = ["npm", "test"]
        else:
            return {"status": "unavailable", "reason": "no Node test runner found"}
    result = _run(command, root, project, timeout, env=env)
    if jest is not None and tmp.exists():
        totals = _jest_to_junit(tmp, junit)
    else:
        totals = _junit_from_file(junit) if junit.exists() else {}
    doc = _v8_coverage(root, v8)
    _coverage_write(coverage, doc)
    return {
        "status": "complete" if junit.exists() and totals.get("tests", 0) > 0 else "unavailable",
        "junit": junit,
        "coverage": coverage,
        "totals": totals,
        "result": result,
    }


def _go_tests(project: dict[str, Any], root: Path, out: Path, timeout: int) -> dict[str, Any]:
    junit = out / ARTIFACT_NAMES["junit"]
    coverage = out / ARTIFACT_NAMES["coverage"]
    profile = out / "coverage.out"
    result = _run(
        ["go", "test", "-json", "-coverprofile", str(profile), "./..."],
        root,
        project,
        timeout,
    )
    packages: dict[str, dict[str, dict[str, Any]]] = {}
    for line in (result.get("stdout") or "").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        test = event.get("Test")
        package = event.get("Package") or "go"
        if not test:
            continue
        row = packages.setdefault(package, {}).setdefault(
            test, {"name": test, "classname": package, "status": "passed", "message": ""}
        )
        action = event.get("Action")
        if action in ("pass", "fail", "skip"):
            row["status"] = {"pass": "passed", "fail": "failed", "skip": "skipped"}[action]
        elif action == "output":
            output = str(event.get("Output") or "")
            if "FAIL" in output or "panic:" in output:
                row["message"] = output.strip()[:1000]
        if event.get("Elapsed"):
            row["time"] = event["Elapsed"]
    suites = [{"name": name, "cases": list(cases.values())} for name, cases in packages.items()]
    totals = _junit_write(junit, suites)
    total = covered = 0
    files: list[dict[str, Any]] = []
    if profile.exists():
        for line in profile.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            parts = line.split()
            if len(parts) < 3:
                continue
            try:
                statements = int(parts[1])
                count = int(parts[2])
            except ValueError:
                continue
            total += statements
            if count:
                covered += statements
            files.append({"path": parts[0], "statements": statements, "covered": count > 0})
    doc = _coverage_doc(
        "complete" if total else "unsupported",
        round(100 * covered / total, 2) if total else None,
        "go cover",
        "" if total else "go cover did not produce a profile",
        files[:500],
    )
    _coverage_write(coverage, doc)
    return {
        "status": "complete" if junit.exists() and totals.get("tests", 0) > 0 else "unavailable",
        "junit": junit,
        "coverage": coverage,
        "totals": totals,
        "result": result,
    }


def _rust_tests(project: dict[str, Any], root: Path, out: Path, timeout: int) -> dict[str, Any]:
    junit = out / ARTIFACT_NAMES["junit"]
    coverage = out / ARTIFACT_NAMES["coverage"]
    result = _run(["cargo", "test", "--no-fail-fast"], root, project, timeout)
    cases = []
    for line in (result.get("stdout") or "").splitlines():
        match = re.match(r"^test\s+(.+?)\s+\.\.\.\s+(ok|FAILED|ignored)\s*$", line)
        if match:
            cases.append(
                {
                    "name": match.group(1),
                    "classname": "cargo",
                    "status": {
                        "ok": "passed",
                        "FAILED": "failed",
                        "ignored": "skipped",
                    }[match.group(2)],
                    "message": "",
                }
            )
    totals = _junit_write(junit, [{"name": "cargo test", "cases": cases}])
    coverage_doc = _coverage_doc(
        "unsupported", reason="cargo-llvm-cov or another Rust coverage tool is not installed"
    )
    if shutil.which("cargo"):
        probe = _run(["cargo", "llvm-cov", "--version"], root, project, 60)
        if probe["ok"]:
            cov_path = out / "cargo-llvm-cov.json"
            run = _run(
                ["cargo", "llvm-cov", "--json", "--output-path", str(cov_path)],
                root,
                project,
                timeout,
            )
            data = _read_json(cov_path) or {}
            totals_cov = ((data.get("data") or [{}])[0].get("totals") or {}).get("lines") or {}
            percent = totals_cov.get("percent")
            if run["ok"] and percent is not None:
                coverage_doc = _coverage_doc("complete", float(percent), "cargo-llvm-cov")
    _coverage_write(coverage, coverage_doc)
    return {
        "status": "complete" if cases else "unavailable",
        "junit": junit,
        "coverage": coverage,
        "totals": totals,
        "result": result,
    }


def _java_tests(project: dict[str, Any], root: Path, out: Path, timeout: int) -> dict[str, Any]:
    junit = out / ARTIFACT_NAMES["junit"]
    coverage = out / ARTIFACT_NAMES["coverage"]
    if not (root / "pom.xml").exists() or not shutil.which("mvn"):
        return {"status": "unavailable", "reason": "Maven is required for the Java adapter"}
    result = _run(["mvn", "-q", "test"], root, project, timeout)
    suites = []
    for path in (root / "target" / "surefire-reports").glob("TEST-*.xml"):
        try:
            tree = ET.parse(path)
            node = tree.getroot()
        except (OSError, ET.ParseError):
            continue
        cases = []
        for case in node.findall(".//testcase"):
            failure = case.find("failure")
            error = case.find("error")
            skipped = case.find("skipped")
            problem = failure if failure is not None else error if error is not None else skipped
            if failure is not None:
                status = "failed"
            elif error is not None:
                status = "error"
            elif skipped is not None:
                status = "skipped"
            else:
                status = "passed"
            cases.append(
                {
                    "name": case.attrib.get("name") or "test",
                    "classname": case.attrib.get("classname") or "java",
                    "time": case.attrib.get("time"),
                    "status": status,
                    "message": problem.attrib.get("message", "") if problem is not None else "",
                }
            )
        if cases:
            suites.append({"name": node.attrib.get("name") or path.stem, "cases": cases})
    totals = _junit_write(junit, suites)
    percent = None
    files: list[dict[str, Any]] = []
    jacoco = root / "target" / "site" / "jacoco" / "jacoco.xml"
    if jacoco.exists():
        try:
            tree = ET.parse(jacoco)
            for counter in tree.getroot().findall("counter"):
                if counter.attrib.get("type") == "LINE":
                    covered = int(counter.attrib.get("covered") or 0)
                    missed = int(counter.attrib.get("missed") or 0)
                    percent = (
                        round(100 * covered / (covered + missed), 2) if covered + missed else None
                    )
        except (OSError, ET.ParseError):
            pass
    _coverage_write(
        coverage,
        _coverage_doc(
            "complete" if percent is not None else "unsupported",
            percent,
            "jacoco",
            "" if percent is not None else "jacoco.xml was not produced",
            files,
        ),
    )
    return {
        "status": "complete" if totals.get("tests", 0) > 0 else "unavailable",
        "junit": junit,
        "coverage": coverage,
        "totals": totals,
        "result": result,
    }


def _dotnet_tests(project: dict[str, Any], root: Path, out: Path, timeout: int) -> dict[str, Any]:
    junit = out / ARTIFACT_NAMES["junit"]
    coverage = out / ARTIFACT_NAMES["coverage"]
    results_dir = out / "dotnet"
    results_dir.mkdir(parents=True, exist_ok=True)
    result = _run(
        [
            "dotnet",
            "test",
            "--logger",
            "trx;LogFileName=results.trx",
            "--results-directory",
            str(results_dir),
            "--collect:XPlat Code Coverage",
        ],
        root,
        project,
        timeout,
    )
    trx = next(iter(results_dir.rglob("*.trx")), None)
    cases = []
    if trx:
        try:
            tree = ET.parse(trx)
            ns = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
            for row in tree.getroot().findall(".//t:UnitTestResult", ns):
                outcome = row.attrib.get("outcome") or "Passed"
                cases.append(
                    {
                        "name": row.attrib.get("testName") or "test",
                        "classname": "dotnet",
                        "time": row.attrib.get("duration"),
                        "status": {
                            "Passed": "passed",
                            "Failed": "failed",
                            "Error": "error",
                            "NotExecuted": "skipped",
                        }.get(outcome, "failed"),
                        "message": "",
                    }
                )
        except (OSError, ET.ParseError):
            pass
    totals = _junit_write(junit, [{"name": "dotnet test", "cases": cases}])
    percent = None
    cobertura = next(iter(results_dir.rglob("coverage.cobertura.xml")), None)
    if cobertura:
        try:
            root_node = ET.parse(cobertura).getroot()
            rate = root_node.attrib.get("line-rate")
            if rate is not None:
                percent = round(100 * float(rate), 2)
        except (OSError, ET.ParseError, ValueError):
            pass
    _coverage_write(
        coverage,
        _coverage_doc(
            "complete" if percent is not None else "unsupported",
            percent,
            "coverlet",
            "" if percent is not None else "coverlet did not produce a Cobertura report",
        ),
    )
    return {
        "status": "complete" if cases else "unavailable",
        "junit": junit,
        "coverage": coverage,
        "totals": totals,
        "result": result,
    }


def _tests_for(
    project: dict[str, Any], root: Path, out: Path, stack_id: str, timeout: int
) -> dict[str, Any]:
    if stack_id == "python" or (stack_id == "generic" and _has_tests(root)):
        return _python_tests(project, root, out, timeout)
    if stack_id == "node":
        return _node_tests(project, root, out, timeout)
    if stack_id == "go":
        return _go_tests(project, root, out, timeout)
    if stack_id == "rust":
        return _rust_tests(project, root, out, timeout)
    if stack_id == "java":
        return _java_tests(project, root, out, timeout)
    if stack_id == "dotnet":
        return _dotnet_tests(project, root, out, timeout)
    return {"status": "unavailable", "reason": f"no test adapter for stack {stack_id}"}


def _attestation(
    project: dict[str, Any],
    root: Path,
    out: Path,
    artifacts: dict[str, Path],
    stack_id: str,
) -> dict[str, Any]:
    path = out / ARTIFACT_NAMES["attestation"]
    commit = _git(root, "rev-parse", "HEAD")
    tree = _git(root, "rev-parse", "HEAD^{tree}")
    subjects = []
    for key, artifact_path in artifacts.items():
        if key == "attestation" or not artifact_path.exists():
            continue
        subjects.append(
            {
                "name": artifact_path.name,
                "digest": {"sha256": _sha(artifact_path)},
            }
        )
    invocation = new_id("run")
    payload: dict[str, Any] = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": subjects,
        "predicateType": "https://slsa.dev/provenance/v1",
        "predicate": {
            "buildDefinition": {
                "buildType": "https://forge.dev/build/v1",
                "externalParameters": {
                    "project": project.get("id"),
                    "version": str(project.get("release", {}).get("version") or "0.1.0"),
                    "stack": stack_id,
                },
                "internalParameters": {"stage": STAGE},
                "resolvedDependencies": [
                    {
                        "uri": (project.get("repository") or {}).get("url") or str(root),
                        "digest": {"gitCommit": commit} if commit else {},
                    }
                ],
            },
            "runDetails": {
                "builder": {"id": "https://forge.dev/supply-chain"},
                "metadata": {
                    "invocationId": invocation,
                    "startedOn": now(),
                    "finishedOn": now(),
                },
                "byproducts": [
                    {"name": item["name"], "digest": item["digest"]} for item in subjects
                ],
            },
        },
        "signature": None,
    }
    write_json(path, payload)
    signed = False
    signature = out / "attestation.sig"
    cosign_key = os.environ.get("FORGE_COSIGN_KEY")
    if shutil.which("cosign") and cosign_key:
        result = _run(
            [
                "cosign",
                "sign-blob",
                "--yes",
                "--key",
                cosign_key,
                "--output-signature",
                str(signature),
                str(path),
            ],
            root,
            project,
            120,
        )
        signed = result["ok"] and signature.exists()
        if signed:
            payload["signature"] = {
                "tool": "cosign",
                "path": signature.name,
                "sha256": _sha(signature),
            }
            write_json(path, payload)
    return {
        "ok": bool(commit and subjects),
        "path": path,
        "commit": commit,
        "tree": tree,
        "signed": signed,
        "subjects": subjects,
        "signature": str(signature) if signed else None,
        "error": "" if commit else "a git commit is required for attestation",
    }


def generate(
    project: dict[str, Any],
    stage: str = STAGE,
    timeout: int = 1800,
    include_tests: bool = True,
) -> dict[str, Any]:
    root = Path(project["root"]).resolve()
    stack = stacks.detect(root)
    out = root / ".forge" / "release" / "evidence"
    out.mkdir(parents=True, exist_ok=True)
    blockers: list[str] = []
    warnings: list[str] = []
    artifacts: dict[str, Path] = {}

    sbom = _sbom(project, root, out, stack.id, timeout)
    artifacts["sbom"] = sbom["path"]
    if not sbom.get("ok"):
        blockers.append("CycloneDX SBOM was not generated")
    if sbom.get("warning"):
        warnings.append(str(sbom["warning"]))

    tests: dict[str, Any] = (
        _tests_for(project, root, out, stack.id, timeout)
        if include_tests
        else {"status": "skipped", "reason": "tests disabled"}
    )
    totals = tests.get("totals") or {}
    if tests.get("junit"):
        artifacts["junit"] = tests["junit"]
    if tests.get("status") != "complete" or int(totals.get("tests") or 0) <= 0:
        blockers.append("JUnit test report has no executed tests")
    if tests.get("coverage"):
        artifacts["coverage"] = tests["coverage"]
    else:
        blockers.append("coverage report was not generated")
    if tests.get("status") == "unavailable" and tests.get("reason"):
        warnings.append(str(tests["reason"]))

    attestation = _attestation(project, root, out, artifacts, stack.id)
    artifacts["attestation"] = attestation["path"]
    if not attestation.get("ok"):
        blockers.append(attestation.get("error") or "provenance attestation was not generated")

    report_artifacts: dict[str, Any] = {}
    report_artifacts["sbom"] = _artifact(
        artifacts["sbom"],
        {
            "format": "CycloneDX",
            "generator": sbom.get("generator"),
            "components": sbom.get("components", 0),
        },
    )
    if "junit" in artifacts:
        report_artifacts["junit"] = _artifact(
            artifacts["junit"],
            {
                "tests": totals.get("tests", 0),
                "failures": totals.get("failures", 0),
                "errors": totals.get("errors", 0),
                "skipped": totals.get("skipped", 0),
                "tool": stack.name,
            },
        )
    if "coverage" in artifacts:
        coverage_doc: dict[str, Any] = _read_json(artifacts["coverage"]) or {}
        report_artifacts["coverage"] = _artifact(
            artifacts["coverage"],
            {
                "status": coverage_doc.get("status"),
                "percent": coverage_doc.get("percent"),
                "tool": coverage_doc.get("tool"),
            },
        )
    report_artifacts["attestation"] = _artifact(
        artifacts["attestation"],
        {
            "commit": attestation.get("commit"),
            "tree": attestation.get("tree"),
            "signed": attestation.get("signed", False),
        },
    )
    if int(totals.get("failures") or 0) or int(totals.get("errors") or 0):
        blockers.append("one or more tests failed")
    coverage_row: dict[str, Any] = report_artifacts.get("coverage") or {}
    if coverage_row.get("status") == "unsupported" and stack.id not in {
        "rust",
        "java",
        "dotnet",
        "generic",
    }:
        blockers.append("coverage tooling did not produce a report")

    report = {
        "schema_version": 1,
        "project": project.get("id"),
        "stage": stage,
        "stack": {"id": stack.id, "name": stack.name},
        "generated_at": now(),
        "ok": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "commit": attestation.get("commit"),
        "tree": attestation.get("tree"),
        "artifacts": report_artifacts,
        "tests": totals,
        "attestation": {
            "signed": attestation.get("signed", False),
            "signature": attestation.get("signature"),
            "subjects": attestation.get("subjects", []),
        },
    }
    manifest = out / "release-manifest.json"
    write_json(
        manifest,
        {
            "schema_version": 1,
            "project": project.get("id"),
            "stage": stage,
            "commit": report["commit"],
            "tree": report["tree"],
            "ok": report["ok"],
            "blockers": report["blockers"],
            "warnings": report["warnings"],
            "artifacts": report["artifacts"],
            "generated_at": report["generated_at"],
        },
    )
    report["manifest"] = _artifact(manifest)
    return report


def record(project: dict[str, Any], stage: str, report: dict[str, Any]) -> dict[str, Any]:
    state = ensure_stage_state(project, stage)
    state["evidence"] = [
        row for row in state.get("evidence", []) if row.get("kind") != "supply-chain"
    ]
    summary = {
        "ok": report.get("ok"),
        "stack": report.get("stack"),
        "commit": report.get("commit"),
        "blockers": report.get("blockers"),
        "warnings": report.get("warnings"),
        "tests": report.get("tests"),
        "artifacts": report.get("artifacts"),
        "attestation": report.get("attestation"),
    }
    hashes = [
        {"key": key, "path": row.get("path"), "sha256": row.get("sha256")}
        for key, row in (report.get("artifacts") or {}).items()
        if row.get("path") and row.get("sha256")
    ]
    if report.get("manifest"):
        hashes.append(
            {
                "key": "manifest",
                "path": report["manifest"].get("path"),
                "sha256": report["manifest"].get("sha256"),
            }
        )
    entry = record_evidence(
        project,
        stage,
        {
            "command": f"forge supply-chain --stage {stage} --record",
            "cwd": project["root"],
            "exit_code": 0 if report.get("ok") else 1,
            "stdout": json.dumps(summary, indent=2)[:16000],
            "stderr": "",
            "artifact_hashes": hashes,
            "kind": "supply-chain",
        },
    )
    state["supply_chain"] = report
    state["last_supply_chain"] = {
        "ok": report.get("ok"),
        "commit": report.get("commit"),
        "blockers": report.get("blockers"),
        "at": now(),
    }
    return entry


def latest(project: dict[str, Any], stage: str = STAGE) -> dict[str, Any] | None:
    state = ensure_stage_state(project, stage)
    report = state.get("supply_chain")
    if isinstance(report, dict) and report.get("stage") == stage:
        return report
    manifest = Path(project["root"]) / ".forge" / "release" / "evidence" / "release-manifest.json"
    data = _read_json(manifest)
    if not isinstance(data, dict) or data.get("stage") != stage:
        return None
    data["manifest"] = _artifact(manifest)
    return data


def verify(project: dict[str, Any], stage: str = STAGE) -> dict[str, Any]:
    report = latest(project, stage)
    errors: list[str] = []
    if not report:
        return {"ok": False, "errors": ["supply-chain evidence is missing"], "artifacts": {}}
    if not report.get("ok"):
        errors.append("supply-chain generation did not pass")
    root = Path(project["root"])
    current = _git(root, "rev-parse", "HEAD")
    if not current:
        errors.append("a git commit is required for release provenance")
    elif report.get("commit") != current:
        errors.append("supply-chain evidence is stale for the current commit")
    for key in ("sbom", "junit", "coverage", "attestation"):
        row = (report.get("artifacts") or {}).get(key)
        if not row:
            errors.append(f"{key} artifact is missing")
            continue
        path = Path(row.get("path") or "")
        if not path.exists():
            errors.append(f"{key} artifact file is missing")
            continue
        if row.get("sha256") != _sha(path):
            errors.append(f"{key} artifact hash changed")
        if key == "sbom":
            data = _read_json(path) or {}
            if data.get("bomFormat") != "CycloneDX":
                errors.append("SBOM is not CycloneDX")
        elif key == "junit":
            totals = _junit_parse(path)
            if int(totals.get("tests") or 0) <= 0:
                errors.append("JUnit report contains no tests")
            if int(totals.get("failures") or 0) or int(totals.get("errors") or 0):
                errors.append("JUnit report contains failed tests")
        elif key == "attestation":
            data = _read_json(path) or {}
            if data.get("_type") != "https://in-toto.io/Statement/v1":
                errors.append("attestation is not an in-toto statement")
            if not _attestation_commit(data):
                errors.append("attestation is not linked to a commit")
    assets = [
        row["path"]
        for key, row in (report.get("artifacts") or {}).items()
        if key in PRIMARY_ARTIFACTS and row.get("path")
    ]
    if report.get("manifest"):
        assets.append(report["manifest"]["path"])
    return {
        "ok": not errors,
        "errors": errors,
        "commit": current,
        "artifacts": report.get("artifacts") or {},
        "assets": assets,
        "signed": bool((report.get("attestation") or {}).get("signed")),
    }


def _attestation_commit(payload: dict[str, Any]) -> str | None:
    deps = (
        ((payload.get("predicate") or {}).get("buildDefinition") or {}).get("resolvedDependencies")
    ) or []
    for dep in deps:
        digest = dep.get("digest") or {}
        if digest.get("gitCommit"):
            return str(digest["gitCommit"])
    return None


def require(project: dict[str, Any], stage: str = STAGE) -> dict[str, Any]:
    result = verify(project, stage)
    if not result.get("ok"):
        raise ForgeError(
            "supply-chain gate failed: " + "; ".join(result.get("errors", [])),
            "supply_chain",
        )
    return result
