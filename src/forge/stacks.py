from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .core import ForgeError, now


@dataclass(frozen=True)
class Stack:
    id: str
    name: str
    language: str
    markers: tuple[str, ...]
    test: tuple[str, ...]
    lint: tuple[str, ...]
    build: tuple[str, ...]
    install: tuple[str, ...]


STACKS: tuple[Stack, ...] = (
    Stack(
        "python",
        "Python",
        "python",
        ("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg"),
        ("python", "-m", "pytest", "-q"),
        ("ruff", "check", "."),
        ("python", "-m", "build"),
        ("python", "-m", "pip", "install", "-e", ".[dev]", "-q"),
    ),
    Stack(
        "node",
        "TypeScript / JavaScript",
        "typescript",
        ("package.json",),
        ("npm", "test", "--", "--run"),
        ("npm", "run", "lint"),
        ("npm", "run", "build"),
        ("npm", "ci"),
    ),
    Stack(
        "go",
        "Go",
        "go",
        ("go.mod",),
        ("go", "test", "./..."),
        ("go", "vet", "./..."),
        ("go", "build", "./..."),
        ("go", "mod", "download"),
    ),
    Stack(
        "rust",
        "Rust",
        "rust",
        ("Cargo.toml",),
        ("cargo", "test"),
        ("cargo", "clippy", "--", "-D", "warnings"),
        ("cargo", "build"),
        ("cargo", "fetch"),
    ),
    Stack(
        "java",
        "Java",
        "java",
        ("pom.xml", "build.gradle", "build.gradle.kts"),
        ("mvn", "test"),
        ("mvn", "-q", "verify"),
        ("mvn", "-q", "package", "-DskipTests"),
        ("mvn", "-q", "dependency:resolve"),
    ),
    Stack(
        "dotnet",
        "C# / .NET",
        "csharp",
        ("*.csproj", "*.sln"),
        ("dotnet", "test"),
        ("dotnet", "format", "--verify-no-changes"),
        ("dotnet", "build", "--nologo"),
        ("dotnet", "restore"),
    ),
    Stack(
        "generic",
        "Generic",
        "unknown",
        (),
        ("python", "-m", "pytest", "-q"),
        ("python", "-m", "compileall", "-q", "."),
        (),
        (),
    ),
)


def _root(root: Path) -> Path:
    return root.resolve()


def detect(root: Path) -> Stack:
    root = _root(root)
    for stack in STACKS:
        for marker in stack.markers:
            if "*" in marker:
                if list(root.glob(marker)):
                    return stack
            elif (root / marker).exists():
                return stack
    package = root / "package.json"
    if package.exists():
        try:
            data = json.loads(package.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return next(s for s in STACKS if s.id == "node")
        scripts = data.get("scripts") or {}
        test = scripts.get("test")
        lint = scripts.get("lint")
        build = scripts.get("build")
        return Stack(
            "node",
            "TypeScript / JavaScript",
            "typescript",
            ("package.json",),
            ("npm", "test") if test else (),
            ("npm", "run", "lint") if lint else (),
            ("npm", "run", "build") if build else (),
            ("npm", "ci") if (root / "package-lock.json").exists() else ("npm", "install"),
        )
    return next(s for s in STACKS if s.id == "generic")


def commands(root: Path) -> list[dict[str, Any]]:
    stack = detect(root)
    root = _root(root)
    if stack.id == "python":
        install: tuple[str, ...] = ()
        if (root / "pyproject.toml").exists():
            install = ("python", "-m", "pip", "install", "-e", ".")
        elif (root / "requirements.txt").exists():
            install = ("python", "-m", "pip", "install", "-r", "requirements.txt")
        has_tests = (root / "tests").exists() or any(root.glob("test_*.py"))
        has_python = any(root.glob("*.py")) or (root / "src").exists()
        has_build = (root / "pyproject.toml").exists() or (root / "setup.py").exists()
        selected = [
            ("install", install),
            ("lint", ("ruff", "check", ".") if has_python else ()),
            ("test", ("python", "-m", "pytest", "-q") if has_tests else ()),
            ("build", ("python", "-m", "build") if has_build else ()),
        ]
    else:
        selected = [
            ("install", stack.install),
            ("lint", stack.lint),
            ("test", stack.test),
            ("build", stack.build),
        ]
    out: list[dict[str, Any]] = []
    for label, command in selected:
        if not command:
            continue
        executable = shutil.which(command[0])
        if not executable:
            out.append(
                {
                    "label": label,
                    "command": list(command),
                    "available": False,
                    "reason": f"{command[0]} is not installed",
                }
            )
            continue
        out.append({"label": label, "command": list(command), "available": True})
    return out


def browser_plan(root: Path) -> dict[str, Any]:
    root = _root(root)
    package = root / "package.json"
    if package.exists():
        try:
            data = json.loads(package.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        scripts = data.get("scripts") or {}
        dependencies = {
            **(data.get("dependencies") or {}),
            **(data.get("devDependencies") or {}),
        }
        if scripts.get("dev"):
            if "vite" in dependencies:
                return {
                    "stack": "node",
                    "start": ["npm", "run", "dev", "--", "--port", "5173", "--strictPort"],
                    "url": "http://127.0.0.1:5173",
                }
            if "next" in dependencies:
                return {
                    "stack": "node",
                    "start": ["npm", "run", "dev", "--", "-p", "3000"],
                    "url": "http://127.0.0.1:3000",
                }
            return {"stack": "node", "start": ["npm", "run", "dev"], "url": "http://127.0.0.1:3000"}
        if scripts.get("start"):
            return {"stack": "node", "start": ["npm", "start"], "url": "http://127.0.0.1:3000"}
    manage = root / "manage.py"
    if manage.exists():
        return {
            "stack": "python",
            "start": ["python", "manage.py", "runserver", "127.0.0.1:8000"],
            "url": "http://127.0.0.1:8000",
        }
    if (root / "index.html").exists():
        return {
            "stack": "static",
            "start": ["python", "-m", "http.server", "4173", "--bind", "127.0.0.1"],
            "url": "http://127.0.0.1:4173",
        }
    return {}


def accessibility_plan(root: Path) -> dict[str, Any]:
    plan = browser_plan(root)
    return {
        "applicable": bool(plan),
        "stack": plan.get("stack"),
        "start": list(plan.get("start") or []),
        "url": str(plan.get("url") or ""),
        "standard": "WCAG 2.2 AA",
    }


def performance_plan(root: Path) -> dict[str, Any]:
    plan = browser_plan(root)
    return {
        "applicable": bool(plan),
        "stack": plan.get("stack"),
        "start": list(plan.get("start") or []),
        "url": str(plan.get("url") or ""),
        "standard": "p95 latency and error rate",
    }


def _has_script(root: Path, name: str) -> bool:
    package = root / "package.json"
    if not package.exists():
        return False
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return bool((data.get("scripts") or {}).get(name))


def ci_workflow(root: Path) -> str:
    stack = detect(root)
    if stack.id == "node":
        install = "npm ci" if (root / "package-lock.json").exists() else "npm install"
        steps = [
            "      - uses: actions/setup-node@v4",
            "        with:",
            '          node-version: "22"',
            f"      - run: {install}",
        ]
        if _has_script(root, "lint"):
            steps.append("      - run: npm run lint")
        if _has_script(root, "test"):
            steps.append("      - run: npm test -- --run")
        if _has_script(root, "build"):
            steps.append("      - run: npm run build")
        return _workflow("Node", steps, "verify")
    if stack.id == "go":
        steps = [
            "      - uses: actions/setup-go@v5",
            "        with:",
            '          go-version: "1.23"',
            "      - run: go mod download",
            "      - run: go vet ./...",
            "      - run: go test ./...",
            "      - run: go build ./...",
        ]
        return _workflow("Go", steps, "verify")
    if stack.id == "rust":
        steps = [
            "      - uses: dtolnay/rust-toolchain@stable",
            "      - run: cargo fetch",
            "      - run: cargo clippy -- -D warnings",
            "      - run: cargo test",
            "      - run: cargo build",
        ]
        return _workflow("Rust", steps, "verify")
    if stack.id == "java":
        steps = [
            "      - uses: actions/setup-java@v4",
            "        with:",
            "          distribution: temurin",
            '          java-version: "21"',
            "          cache: maven",
            "      - run: mvn -B test",
        ]
        return _workflow("Java", steps, "verify")
    if stack.id == "dotnet":
        steps = [
            "      - uses: actions/setup-dotnet@v4",
            "        with:",
            '          dotnet-version: "8.0.x"',
            "      - run: dotnet restore",
            "      - run: dotnet build --nologo",
            "      - run: dotnet test --no-build",
        ]
        return _workflow(".NET", steps, "verify")
    steps = [
        "      - uses: actions/setup-python@v5",
        "        with:",
        '          python-version: "3.12"',
        "      - run: |",
        "          python -m pip install --upgrade pip",
        '          if [ -f pyproject.toml ]; then pip install -e ".[dev]" || pip install -e .; fi',
        "          if [ -f requirements.txt ]; then pip install -r requirements.txt; fi",
        "          pip install pytest ruff",
        "      - run: python -m pytest -q || [ $? -eq 5 ]",
        "      - run: ruff check .",
    ]
    return _workflow("Python", steps, "verify")


def _workflow(name: str, steps: list[str], job: str) -> str:
    return "\n".join(
        [
            f"name: {name} CI",
            "",
            "on:",
            "  push:",
            "    branches: [main]",
            "  pull_request:",
            "",
            "permissions:",
            "  contents: read",
            "",
            "jobs:",
            f"  {job}:",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - uses: actions/checkout@v4",
            *steps,
            "",
        ]
    )


def dockerfile(root: Path) -> str:
    stack = detect(root)
    if stack.id == "node":
        return "\n".join(
            [
                "FROM node:22-slim",
                "WORKDIR /app",
                "COPY package*.json ./",
                "RUN npm ci || npm install",
                "COPY . .",
                "RUN npm run build --if-present",
                "EXPOSE 3000",
                'CMD ["npm", "start"]',
                "",
            ]
        )
    if stack.id == "go":
        return "\n".join(
            [
                "FROM golang:1.23 AS build",
                "WORKDIR /src",
                "COPY . .",
                "RUN CGO_ENABLED=0 go build -o /out/app ./...",
                "FROM gcr.io/distroless/static-debian12",
                "COPY --from=build /out/app /app",
                'ENTRYPOINT ["/app"]',
                "",
            ]
        )
    if stack.id == "rust":
        return "\n".join(
            [
                "FROM rust:1 AS build",
                "WORKDIR /src",
                "COPY . .",
                "RUN cargo build --release",
                "FROM debian:bookworm-slim",
                "COPY --from=build /src/target/release/app /app",
                'ENTRYPOINT ["/app"]',
                "",
            ]
        )
    return "\n".join(
        [
            "FROM python:3.12-slim",
            "WORKDIR /app",
            "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1",
            "COPY . .",
            "RUN pip install --no-cache-dir -e . || pip install --no-cache-dir -r requirements.txt || true",
            'CMD ["python", "-m", "app"]',
            "",
        ]
    )


def ensure_baseline(project: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    root.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    stack = detect(root)
    workflow = root / ".github" / "workflows" / "forge-ci.yml"
    if not workflow.exists():
        workflow.parent.mkdir(parents=True, exist_ok=True)
        workflow.write_text(ci_workflow(root), encoding="utf-8")
        created.append(str(workflow))
    else:
        skipped.append(str(workflow))
    docker = root / "Dockerfile"
    if not docker.exists():
        docker.write_text(dockerfile(root), encoding="utf-8")
        created.append(str(docker))
    else:
        skipped.append(str(docker))
    dockerignore = root / ".dockerignore"
    if not dockerignore.exists():
        dockerignore.write_text(
            ".git\n.venv\nnode_modules\n.artifacts\n.forge/autonomy/*/logs\n.forge/autonomy/*/prompt.md\n",
            encoding="utf-8",
        )
        created.append(str(dockerignore))
    gitignore = root / ".gitignore"
    required = [
        ".venv/",
        "node_modules/",
        "__pycache__/",
        "*.pyc",
        ".pytest_cache/",
        ".mypy_cache/",
        ".ruff_cache/",
        ".env",
        ".env.*",
        "!.env.example",
        ".forge/autonomy/*/logs/",
        ".forge/autonomy/*/prompt.md",
        ".playwright-artifacts/",
    ]
    existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    additions = [line for line in required if line not in existing.splitlines()]
    if additions:
        with gitignore.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("\n".join(additions) + "\n")
        created.append(str(gitignore))
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(
            f"# {project['name']}\n\n"
            f"{project.get('brief', {}).get('idea', 'Created with Forge.')}\n\n"
            "## Development\n\n"
            "This repository is managed by Forge. See `.forge/` for the specification, "
            "artifacts, decisions and evidence.\n",
            encoding="utf-8",
        )
        created.append(str(readme))
    return {
        "stack": {"id": stack.id, "name": stack.name, "language": stack.language},
        "created": created,
        "skipped": skipped,
        "generated_at": now(),
    }


def security_commands(root: Path) -> list[dict[str, Any]]:
    stack = detect(root)
    root = _root(root)
    rows: list[dict[str, Any]] = [
        {
            "label": control,
            "command": ["forge", "security", "--control", control],
            "available": True,
            "tool": "forge-builtin",
            "stack": stack.id,
            "source": str(root),
        }
        for control in ("secret", "sast", "sca", "licence", "iac")
    ]
    for label, tool in (
        ("gitleaks", "gitleaks"),
        ("trufflehog", "trufflehog"),
        ("semgrep", "semgrep"),
        ("trivy", "trivy"),
        ("grype", "grype"),
        ("licensee", "licensee"),
        ("conftest", "conftest"),
    ):
        executable = shutil.which(tool)
        rows.append(
            {
                "label": label,
                "command": [tool],
                "available": bool(executable),
                "tool": tool,
                "stack": stack.id,
                "source": executable or "",
            }
        )
    return rows


security_controls = security_commands


def doctor() -> dict[str, Any]:
    checks = {}
    for name in (
        "git",
        "gh",
        "node",
        "npm",
        "python",
        "docker",
        "ruff",
        "pytest",
        "gitleaks",
        "trufflehog",
        "semgrep",
        "trivy",
        "grype",
        "licensee",
        "conftest",
        "cyclonedx-py",
        "coverage",
        "syft",
        "cosign",
        "cargo",
        "go",
        "mvn",
        "dotnet",
    ):
        checks[name] = shutil.which(name) or shutil.which(name + ".exe")
    checks["platform"] = os.name
    try:
        import importlib.util

        checks["playwright"] = "python-package" if importlib.util.find_spec("playwright") else ""
    except (ImportError, ValueError):
        checks["playwright"] = ""
    return checks


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ForgeError(f"{name} is required but was not found on PATH", "missing_tool")
    return path
