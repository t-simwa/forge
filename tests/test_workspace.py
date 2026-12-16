from __future__ import annotations

import json
from pathlib import Path

from conftest import Forge
from forge import context, verification, workspace


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def manifest(root: Path, data: dict) -> None:
    write_json(root / "forge-workspace.json", data)


def npm_monorepo(root: Path) -> None:
    write_json(
        root / "package.json",
        {"name": "acme-monorepo", "private": True, "workspaces": ["packages/*"]},
    )
    write_json(
        root / "packages" / "shared" / "package.json",
        {"name": "@acme/shared", "version": "1.2.0"},
    )
    write_text(root / "packages" / "shared" / "index.ts", "export const shared = 1\n")
    write_text(
        root / "packages" / "shared" / "tests" / "test_shared.ts",
        "export const tested = true\n",
    )
    write_json(
        root / "packages" / "web" / "package.json",
        {
            "name": "@acme/web",
            "version": "1.0.0",
            "dependencies": {"@acme/shared": "^1.0.0"},
        },
    )
    write_text(
        root / "packages" / "web" / "index.ts",
        "import { shared } from '@acme/shared'\nconsole.log(shared)\n",
    )
    write_text(
        root / "packages" / "web" / "tests" / "test_web.ts",
        "export const tested = true\n",
    )


def test_workspace_discovers_npm_monorepo_graph_context_and_evidence(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    npm_monorepo(root)
    manifest(
        root,
        {
            "name": "acme",
            "forbid_cycles": True,
            "package_build_order": ["@acme/web", "@acme/shared"],
        },
    )
    wrong_order = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert wrong_order["_returncode"] == 2
    assert any(
        row["rule"] == "package-build-order" and row["kind"] == "build-order"
        for row in wrong_order["violations"]
    )
    manifest(root, {"name": "acme", "forbid_cycles": True})

    report = forge.run(
        "workspace", "--path", str(root), "--action", "check", "--record", "--stage", "build"
    )
    assert report["ok"] is True
    assert report["status"] == "pass"
    assert [row["name"] for row in report["packages"]] == ["@acme/shared", "@acme/web"]
    assert [row["id"] for row in report["repositories"]] == ["root"]
    assert report["repository_order"] == ["root"]
    assert report["package_order"] == ["@acme/shared", "@acme/web"]
    assert report["repository_order_complete"] is True
    assert report["package_order_complete"] is True
    edge_kinds = {(row["from"], row["to"], row["kind"]) for row in report["edges"]}
    assert ("@acme/web", "@acme/shared", "npm") in edge_kinds
    assert ("@acme/web", "@acme/shared", "import") in edge_kinds
    assert any(
        row["kind"] == "import" and row["source"] == "packages/web/index.ts"
        for row in report["edges"]
    )
    assert (root / ".forge" / "workspace" / "report.json").exists()
    assert (root / ".forge" / "workspace" / "graph.json").exists()
    assert report["evidence"]["kind"] == "workspace"

    order = forge.run("workspace", "--path", str(root), "--action", "order")
    assert order["repository_order"] == ["root"]
    assert order["package_order"] == ["@acme/shared", "@acme/web"]

    graph = forge.run("workspace", "--path", str(root), "--action", "graph")
    assert graph["action"] == "graph"
    assert graph["status"] == "pass"
    assert len(graph["packages"]) == 2

    brief = forge.run("context", "--path", str(root), "--action", "brief")
    assert brief["workspace"]["configured"] is True
    assert brief["workspace"]["status"] == "pass"
    assert anything_contains(brief["queries"], "forge workspace")

    handoff = forge.run("context", "--path", str(root), "--action", "handoff", "--write")
    handoff_text = Path(handoff["path"]).read_text(encoding="utf-8")
    assert "## Workspace graph" in handoff_text
    assert "@acme/shared" in handoff_text

    impact = forge.run(
        "context",
        "--path",
        str(root),
        "--action",
        "impact",
        "--changed",
        "packages/shared/index.ts",
    )
    assert impact["ok"] is True
    packages = {row["name"]: row["depth"] for row in impact["workspace"]["affected_packages"]}
    assert packages["@acme/shared"] == 0
    assert packages["@acme/web"] == 1
    assert [row["id"] for row in impact["workspace"]["affected_repositories"]] == ["root"]

    plan = forge.run(
        "context",
        "--path",
        str(root),
        "--action",
        "test-plan",
        "--changed",
        "packages/shared/index.ts",
    )
    assert plan["full"] is False
    assert plan["strategy"] == "affected-tests"
    assert set(plan["selected"]) == {
        "packages/shared/tests/test_shared.ts",
        "packages/web/tests/test_web.ts",
    }
    assert plan["workspace"]["configured"] is True
    assert plan["workspace"]["affected_packages"] == ["@acme/shared", "@acme/web"]

    text = forge.text("workspace", "--path", str(root), "--action", "order")
    assert text.returncode == 0
    assert "workspace graph (order): pass" in text.stdout
    assert "package build order: @acme/shared -> @acme/web" in text.stdout


def anything_contains(items: list[str], needle: str) -> bool:
    return any(needle in item for item in items)


def test_workspace_discovers_python_uv_go_work_and_cargo_workspaces(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    write_text(
        root / "pyproject.toml",
        '[tool.uv.workspace]\nmembers = ["libs/*"]\n',
    )
    write_text(
        root / "libs" / "core" / "pyproject.toml",
        '[project]\nname = "acme-core"\nversion = "1.0.0"\n',
    )
    write_text(root / "libs" / "core" / "acme_core" / "__init__.py", "VALUE = 1\n")
    write_text(
        root / "libs" / "api" / "pyproject.toml",
        '[project]\nname = "acme-api"\nversion = "1.0.0"\ndependencies = ["acme-core>=1.0,<2"]\n',
    )
    write_text(root / "libs" / "api" / "app.py", "import acme_core\n")

    ledger = root / "services" / "ledger"
    write_text(ledger / "go.work", "go 1.23\n\nuse (\n\t./core\n\t./api\n)\n")
    write_text(ledger / "core" / "go.mod", "module example.com/acme/core\n\ngo 1.23\n")
    write_text(ledger / "core" / "pkg" / "core.go", "package pkg\n")
    write_text(
        ledger / "api" / "go.mod",
        "module example.com/acme/api\n\ngo 1.23\n\nrequire example.com/acme/core v0.0.0\n",
    )
    write_text(
        ledger / "api" / "main.go",
        'package main\n\nimport "example.com/acme/core/pkg"\n\nfunc main() { _ = pkg.X }\n',
    )

    engine = root / "services" / "engine"
    write_text(
        engine / "Cargo.toml",
        '[workspace]\nmembers = ["crates/*"]\n\n[workspace.dependencies]\nengine-core = "1.2"\n',
    )
    write_text(
        engine / "crates" / "core" / "Cargo.toml",
        '[package]\nname = "engine-core"\nversion = "1.2.0"\n',
    )
    write_text(engine / "crates" / "core" / "src" / "lib.rs", "pub fn run() {}\n")
    write_text(
        engine / "crates" / "cli" / "Cargo.toml",
        '[package]\nname = "engine-cli"\nversion = "1.0.0"\n\n'
        "[dependencies]\nengine-core = { workspace = true }\n",
    )
    write_text(
        engine / "crates" / "cli" / "src" / "main.rs",
        "use engine_core::run;\nfn main() { run(); }\n",
    )

    manifest(
        root,
        {
            "name": "polyglot",
            "repositories": [
                {"id": "mono", "path": "."},
                {"id": "ledger", "path": "services/ledger"},
                {"id": "engine", "path": "services/engine"},
            ],
        },
    )

    report = forge.run("workspace", "--path", str(root), "--action", "check")
    assert report["ok"] is True, report["violations"] + report["errors"]
    by_name = {row["name"]: row for row in report["packages"]}
    assert by_name["acme-core"]["kind"] == "python"
    assert by_name["acme-api"]["repository"] == "mono"
    assert by_name["example.com/acme/core"]["kind"] == "go"
    assert by_name["example.com/acme/api"]["repository"] == "ledger"
    assert by_name["engine-core"]["kind"] == "cargo"
    assert by_name["engine-cli"]["version"] == "1.0.0"
    edges = {(row["from"], row["to"], row["kind"]) for row in report["edges"]}
    assert ("acme-api", "acme-core", "python") in edges
    assert ("acme-api", "acme-core", "import") in edges
    assert ("example.com/acme/api", "example.com/acme/core", "go") in edges
    assert ("example.com/acme/api", "example.com/acme/core", "import") in edges
    assert ("engine-cli", "engine-core", "cargo") in edges
    assert ("engine-cli", "engine-core", "import") in edges
    package_order = report["package_order"]
    assert package_order.index("acme-core") < package_order.index("acme-api")
    assert package_order.index("example.com/acme/core") < package_order.index(
        "example.com/acme/api"
    )
    assert package_order.index("engine-core") < package_order.index("engine-cli")
    assert report["repository_order"] == ["engine", "ledger", "mono"]
    assert report["repository_edges"] == []


def test_workspace_multi_repo_rules_cycles_build_order_and_missing_members(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    billing = root.parent / "billing"
    write_json(root / "package.json", {"name": "portal", "version": "1.0.0"})
    write_text(root / "index.ts", "export const portal = 1\n")
    write_json(
        billing / "package.json",
        {
            "name": "billing",
            "version": "1.0.0",
            "dependencies": {"portal": "^1.0.0"},
        },
    )
    write_text(billing / "index.ts", "export const billing = 1\n")
    base = {
        "name": "product",
        "repositories": [
            {"id": "portal", "path": "."},
            {
                "id": "billing",
                "path": "../billing",
                "url": "https://example.com/acme/billing.git",
                "ref": "main",
            },
        ],
        "rules": [
            {
                "id": "portal-no-billing",
                "from": ["portal"],
                "deny": ["billing"],
                "reason": "portal must not depend on billing",
            }
        ],
        "forbid_cycles": True,
        "build_order": ["portal", "billing"],
    }
    manifest(root, base)
    clean = forge.run("workspace", "--path", str(root), "--action", "check")
    assert clean["ok"] is True, clean["violations"] + clean["errors"]
    billing_row = next(row for row in clean["repositories"] if row["id"] == "billing")
    assert billing_row["url"] == "https://example.com/acme/billing.git"
    assert billing_row["ref"] == "main"
    assert clean["repository_order"] == ["portal", "billing"]
    assert clean["repository_edges"] == [{"from": "billing", "to": "portal", "count": 1}]

    write_json(
        root / "package.json",
        {
            "name": "portal",
            "version": "1.0.0",
            "dependencies": {"billing": "^1.0.0"},
        },
    )
    failed = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert failed["_returncode"] == 2
    assert failed["ok"] is False
    kinds = {row["kind"] for row in failed["violations"]}
    assert {"cycle", "denied", "build-order"} <= kinds
    assert failed["cycles"]
    denied = next(row for row in failed["violations"] if row["kind"] == "denied")
    assert denied["rule"] == "portal-no-billing"
    assert denied["from"] == "portal"
    assert denied["to"] == "billing"
    invariant = forge.run("invariant", "--path", str(root), ok=False)
    assert invariant["_returncode"] == 2
    assert invariant["workspace"]["status"] == "fail"
    assert any(row.get("workspace") for row in invariant["violations"])

    write_json(root / "package.json", {"name": "portal", "version": "1.0.0"})
    missing_manifest = {
        **base,
        "repositories": [*base["repositories"], {"id": "ghost", "path": "../ghost"}],
        "dependencies": [*base.get("dependencies", []), {"from": "portal", "to": "nowhere"}],
    }
    manifest(root, missing_manifest)
    missing = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert missing["_returncode"] == 2
    assert any(
        row["kind"] == "missing-member" and row["from"] == "ghost" for row in missing["violations"]
    )
    assert any(
        row["kind"] == "missing-dependency" and row["to"] == "nowhere"
        for row in missing["violations"]
    )


def test_workspace_version_drift_across_npm_python_and_cargo(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    write_text(
        root / "pyproject.toml",
        '[tool.uv.workspace]\nmembers = ["py/*"]\n',
    )
    write_text(
        root / "py" / "core" / "pyproject.toml",
        '[project]\nname = "py-core"\nversion = "1.0.0"\n',
    )
    write_text(
        root / "py" / "api" / "pyproject.toml",
        '[project]\nname = "py-api"\nversion = "1.0.0"\ndependencies = ["py-core>=2.0"]\n',
    )
    write_text(
        root / "Cargo.toml",
        '[workspace]\nmembers = ["crates/*"]\n',
    )
    write_text(
        root / "crates" / "core" / "Cargo.toml",
        '[package]\nname = "crate-core"\nversion = "1.2.0"\n',
    )
    write_text(
        root / "crates" / "cli" / "Cargo.toml",
        '[package]\nname = "crate-cli"\nversion = "1.0.0"\n\n[dependencies]\ncrate-core = "2"\n',
    )
    write_json(
        root / "package.json",
        {"name": "@acme/root", "private": True, "workspaces": ["packages/*"]},
    )
    write_json(
        root / "packages" / "shared" / "package.json",
        {"name": "@acme/shared", "version": "1.2.0"},
    )
    write_json(
        root / "packages" / "web" / "package.json",
        {
            "name": "@acme/web",
            "version": "1.0.0",
            "dependencies": {"@acme/shared": "workspace:^2.0.0"},
        },
    )
    manifest(root, {"name": "drift"})
    report = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert report["_returncode"] == 2
    drift = {(row["from"], row["to"], row["kind"]) for row in report["drift"]}
    assert ("py-api", "py-core", "version-drift") in drift
    assert ("crate-cli", "crate-core", "version-drift") in drift
    assert ("@acme/web", "@acme/shared", "version-drift") in drift
    assert {row["target_version"] for row in report["drift"]} == {"1.0.0", "1.2.0"}

    write_json(
        root / "packages" / "web" / "package.json",
        {
            "name": "@acme/web",
            "version": "1.0.0",
            "dependencies": {"@acme/shared": "workspace:^"},
        },
    )
    write_text(
        root / "py" / "api" / "pyproject.toml",
        '[project]\nname = "py-api"\nversion = "1.0.0"\ndependencies = ["py-core>=1.0,<2"]\n',
    )
    write_text(
        root / "crates" / "cli" / "Cargo.toml",
        '[package]\nname = "crate-cli"\nversion = "1.0.0"\n\n[dependencies]\ncrate-core = "1.2"\n',
    )
    clean = forge.run("workspace", "--path", str(root), "--action", "check")
    assert clean["ok"] is True, clean["violations"] + clean["errors"]


def test_workspace_declared_package_inventory_and_discovery_toggle(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    npm_monorepo(root)
    manifest(
        root,
        {
            "name": "inventory",
            "packages": [
                {
                    "name": "@acme/shared",
                    "path": "packages/shared",
                    "version": "9.9.9",
                    "repository": "root",
                }
            ],
        },
    )
    failed = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert failed["_returncode"] == 2
    package_drift = [row for row in failed["violations"] if row["kind"] == "package-drift"]
    assert len(package_drift) == 2
    reasons = " ".join(str(row["reason"]) for row in package_drift)
    assert "declared version 9.9.9" in reasons
    assert "@acme/web" in reasons or "not declared" in reasons

    manifest(
        root,
        {
            "name": "declared-only",
            "discover": False,
            "packages": [
                {"name": "@acme/shared", "path": "packages/shared"},
                {"name": "@acme/web", "path": "packages/web"},
            ],
            "dependencies": [{"from": "@acme/web", "to": "@acme/shared"}],
        },
    )
    declared = forge.run("workspace", "--path", str(root), "--action", "check")
    assert declared["ok"] is True, declared["violations"] + declared["errors"]
    assert [row["kind"] for row in declared["packages"]] == ["declared", "declared"]
    assert declared["package_order"] == ["@acme/shared", "@acme/web"]


def test_workspace_duplicate_names_and_malformed_manifest(
    forge: Forge, project: tuple[dict, Path]
) -> None:
    _, root = project
    write_json(
        root / "package.json",
        {"name": "dup-root", "private": True, "workspaces": ["packages/*"]},
    )
    write_json(root / "packages" / "a" / "package.json", {"name": "dup", "version": "1.0.0"})
    write_json(root / "packages" / "b" / "package.json", {"name": "dup", "version": "2.0.0"})
    manifest(root, {"name": "dups"})
    failed = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert failed["_returncode"] == 2
    duplicate = next(row for row in failed["violations"] if row["kind"] == "duplicate-name")
    assert duplicate["from"] == "dup"
    assert duplicate["to"] == "packages/b"

    fabricate = root / ".forge" / "workspace" / "report.json"
    fabricate.unlink()
    manifest(root, {"name": "bad", "unknown_setting": True, "build_order": "root"})
    malformed = forge.run("workspace", "--path", str(root), "--action", "check", ok=False)
    assert malformed["_returncode"] == 2
    assert any("unknown setting: unknown_setting" in item for item in malformed["errors"])
    assert any("build_order must be a list" in item for item in malformed["errors"])


def test_workspace_cross_repo_context_test_plan_and_gate_blocking(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path
) -> None:
    _, root = project
    billing = root.parent / "billing"
    write_json(
        root / "package.json",
        {
            "name": "portal",
            "version": "1.0.0",
            "dependencies": {"billing": "^1.0.0"},
        },
    )
    write_text(root / "index.ts", "export const portal = 1\n")
    write_text(root / "tests" / "test_portal.py", "def test_portal():\n    assert True\n")
    write_json(billing / "package.json", {"name": "billing", "version": "1.0.0"})
    write_text(billing / "index.ts", "export const billing = 1\n")
    write_text(billing / "tests" / "test_billing.py", "def test_billing():\n    assert True\n")
    manifest(
        root,
        {
            "name": "cross",
            "repositories": [
                {"id": "portal", "path": "."},
                {"id": "billing", "path": "../billing"},
            ],
            "build_order": ["billing", "portal"],
            "rules": [{"id": "portal-domain", "from": ["portal"], "deny": ["aws"]}],
        },
    )

    impact = forge.run(
        "workspace",
        "--path",
        str(root),
        "--action",
        "impact",
        "--changed",
        "../billing/index.ts",
    )
    assert impact["ok"] is True
    changed = impact["workspace"]["changed"]
    assert changed[0]["package"] == "billing"
    assert changed[0]["repository"] == "billing"
    affected = {row["name"]: row["depth"] for row in impact["workspace"]["affected_packages"]}
    assert affected == {"billing": 0, "portal": 1}
    repos = {row["id"]: row["depth"] for row in impact["workspace"]["affected_repositories"]}
    assert repos == {"billing": 0, "portal": 1}
    groups = {row["package"]: row for row in impact["workspace"]["groups"]}
    assert groups["billing"]["external"] is True
    assert groups["portal"]["external"] is False

    plan = context.test_plan(
        json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8")),
        changed=["../billing/index.ts"],
    )
    assert plan["full"] is True
    assert plan["strategy"] == "workspace-full-suite"
    assert "outside the project root" in plan["reason"]
    assert plan["workspace"]["configured"] is True
    assert plan["workspace"]["external_tests"] == ["../billing/tests/test_billing.py"]
    assert plan["workspace"]["tests"] == ["tests/test_portal.py"]

    manifest(
        root,
        {
            "name": "cross",
            "repositories": [
                {"id": "portal", "path": "."},
                {"id": "billing", "path": "../billing"},
            ],
            "build_order": ["billing", "portal"],
            "rules": [{"id": "portal-no-billing", "from": ["portal"], "deny": ["billing"]}],
        },
    )
    data = json.loads((root / ".forge" / "project.json").read_text(encoding="utf-8"))
    data["root"] = str(root)
    report = workspace.check(data, write=False)
    assert report["ok"] is False
    data["current_stage"] = "operate"
    approved = forge.run(
        "artifact",
        "--path",
        str(root),
        "--action",
        "scaffold",
        "--stage",
        "operate",
        "--complete",
        "--register",
        "--approve",
    )
    assert approved["ok"] is True
    evidence = tmp_path / "workspace-evidence.json"
    write_json(
        evidence,
        {"command": "pytest", "exit_code": 0, "stdout": "ok", "artifact_hashes": []},
    )
    forge.run("evidence", "--path", str(root), "--stage", "operate", "--file", str(evidence))

    blocked = forge.run(
        "gate", "--path", str(root), "--stage", "operate", "--action", "pass", ok=False
    )
    assert blocked["_returncode"] == 2
    assert blocked["code"] == "architecture"
    assert "portal-no-billing" in blocked["error"]

    checked = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []},
        architecture=report,
    )
    assert checked["ok"] is False
    assert "architecture invariants failed" in checked["errors"][0]
