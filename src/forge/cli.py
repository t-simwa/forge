from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import (
    __version__,
    accessibility,
    autonomy,
    brownfield,
    browser,
    cache,
    card,
    compression,
    context,
    contract,
    desktop,
    extensions,
    gateway,
    github,
    incidents,
    journal,
    otel,
    performance,
    plugin_trust,
    policy,
    router,
    session,
    signing,
    skills,
    stacks,
    supply_chain,
    telemetry,
    toolchain,
    wizard,
    workspace,
)
from . import (
    deploy as deploy_engine,
)
from . import eval as eval_engine
from . import evidence as evidence_store
from .adapters import convert_document, health
from .artifacts import (
    add_artifact,
    list_artifacts,
    specs_for,
)
from .artifacts import (
    approve as artifact_approve,
)
from .artifacts import (
    audit as artifact_audit,
)
from .artifacts import (
    scaffold as artifact_scaffold,
)
from .config import Config, ensure_writable_root, load_config
from .core import ForgeError, copy_file, digest, now, read_json, write_json
from .delivery import gate as gate_action
from .delivery import plan as plan_delivery
from .delivery import record_evidence, task_action
from .docs import build as build_docs
from .lifecycle import STAGE_INDEX, advance, ensure_stage_state, navigator, stage_def
from .migrations import migration_plan
from .questioning import answer as record_answer
from .questioning import batches, record_recommendations
from .registry import get as registry_get
from .registry import list_projects, rebuild
from .repo_intel import export_matrix, record_decision
from .repo_intel import query as repo_query
from .repo_intel import summary as repo_summary
from .research import approve_budget, check_budget, record_research, stage_request
from .spec import derive_spec
from .spec import export as export_spec
from .spec import import_ as import_spec
from .spec import save as save_spec
from .spec import validate as validate_spec
from .state import (
    append_event,
    checkpoint,
    create_project,
    export_project,
    forge_dir,
    import_project,
    manifest,
    next_action,
    pause,
    project_file,
    resolve_project,
    resume,
    save_project,
    update_registry_row,
    verify_chain,
)
from .state import (
    status as project_status,
)
from .ui import active_project, serve, set_active, status_view


def emit(value: Any, as_json: bool = False, text: str | None = None) -> None:

    if as_json:
        print(json.dumps(value, indent=2, ensure_ascii=False))

    elif text is not None:
        print(text)

    else:
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, dict | list):
                    print(f"{key}: {json.dumps(item, ensure_ascii=False)[:600]}")

                else:
                    print(f"{key}: {item}")

        elif isinstance(value, list):
            for item in value:
                print(item)

        else:
            print(value)


def resolve(args: argparse.Namespace, config: Config) -> tuple[dict[str, Any], Path]:

    return resolve_project(
        config,
        getattr(args, "project", None),
        Path(args.path) if getattr(args, "path", None) else None,
    )


def payload_from(args: argparse.Namespace) -> dict[str, Any]:

    path = getattr(args, "file", None) or getattr(args, "evidence_file", None)
    if path:
        data = read_json(Path(path), None)

    elif getattr(args, "data", None):
        try:
            data = json.loads(args.data)

        except json.JSONDecodeError as exc:
            raise ForgeError(f"invalid JSON: {exc}", "json") from exc

    else:
        data = json.load(sys.stdin)

    if not isinstance(data, dict):
        raise ForgeError("payload must be a JSON object", "json_object")

    return data


def cmd_init(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    ensure_writable_root(config)

    config.save()

    return {
        "ok": True,
        "home": str(config.home),
        "projects_root": str(config.projects_root),
        "version": __version__,
    }


def cmd_idea(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    ensure_writable_root(config)
    idea_parts: list[str] = []
    sources: list[dict[str, Any]] = []
    name = args.name
    if args.text:
        idea_parts.append(args.text)
        name = name or args.text[:60]
    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
        idea_parts.append(text)
        name = name or Path(args.file).stem
    if args.doc:
        name = name or Path(args.doc).stem
    if args.repo:
        name = name or Path(args.repo).stem
    if not name:
        raise ForgeError("a project name or input is required", "idea")

    project = create_project(
        config, name, Path(args.root).expanduser() if args.root else None, args.profile
    )
    root = Path(project["root"])
    if args.doc:
        source = Path(args.doc).expanduser().resolve()
        converted = root / ".forge" / "inputs" / f"{source.stem}.md"
        meta = convert_document(source, converted)
        idea_parts.append(converted.read_text(encoding="utf-8"))
        sources.append(meta)
        copied = copy_file(source, root / ".forge" / "inputs")
        sources.append(
            {"kind": "document", "original": str(copied), "sha256": meta["source_sha256"]}
        )
    if args.repo:
        repo = Path(args.repo).expanduser().resolve()
        project["brief"]["repository"] = str(repo)
        sources.append({"kind": "repository", "path": str(repo), "captured_at": now()})
    if not idea_parts and not args.repo:
        raise ForgeError("idea text, file, document or repository is required", "idea")
    project["brief"].update({"idea": "\n".join(idea_parts), "sources": sources})
    save_project(project)
    append_event(root, project, "project.brief.recorded", {"sources": sources})
    checkpoint(project)
    update_registry_row(config, project)
    return {
        "ok": True,
        "project": project["id"],
        "root": project["root"],
        "next": next_action(project),
    }


def cmd_projects(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    if args.rebuild:
        return rebuild(config)

    return {"projects": list_projects(config, args.all)}


def cmd_status(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _ = resolve(args, config)

    return project_status(project)


def cmd_resume(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _ = resolve(args, config)

    state = resume(project)

    update_registry_row(config, project)

    return state


def cmd_pause(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _ = resolve(args, config)

    cp = pause(project, args.reason)

    update_registry_row(config, project)

    return {"ok": True, "checkpoint": cp, "next": next_action(project)}


def cmd_stage(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    target = stage_def(args.stage) if args.stage else stage_def(project["current_stage"])

    state = ensure_stage_state(project, target.id)

    if args.action == "next":
        current_state = ensure_stage_state(project, project["current_stage"])

        binding = evidence_store.verify_gate(project, project["current_stage"])

        if not binding.get("ok"):
            raise ForgeError(
                "current gate must pass with a current evidence packet before advancing: "
                + "; ".join(binding.get("errors", [])),
                "gate",
            )

        current_state["status"] = "complete"

        new_stage = advance(project)

        append_event(root, project, "stage.advanced", {"from": target.id, "to": new_stage})

        checkpoint(project)

        update_registry_row(config, project)

        return {
            "ok": True,
            "current": new_stage,
            "navigator": navigator(project),
            "next": next_action(project),
        }

    if args.action == "skip":
        if not args.reason:
            raise ForgeError("skip requires --reason", "reason")

        state["status"] = "skipped"

        state["skip_reason"] = args.reason

        for later in navigator(project):
            if later["number"] > STAGE_INDEX[target.id]:
                ensure_stage_state(project, later["id"])["gate_status"] = "stale"

        append_event(root, project, "stage.skipped", {"stage": target.id, "reason": args.reason})

        checkpoint(project)

        return {"ok": True, "stage": target.id, "status": "skipped"}

    if args.action == "redo":
        stamp = now().replace("-", "").replace(":", "").replace("T", "")[:15]

        archive = forge_dir(root) / "archive" / f"{target.id}-{stamp}"

        archive.mkdir(parents=True, exist_ok=True)

        write_json(archive / "answers.json", state.get("answers", {}))

        state["answers"] = {}

        state["research"] = {}

        state["recommendations"] = {}

        state["gate_status"] = "open"

        state["status"] = "current"

        project["current_stage"] = target.id

        append_event(root, project, "stage.redone", {"stage": target.id})

        checkpoint(project)

        return {"ok": True, "stage": target.id, "status": "current"}

    if args.action == "pause":
        cp = pause(project, args.reason or "user pause")

        update_registry_row(config, project)

        return {"ok": True, "checkpoint": cp}

    if args.action == "resume":
        return resume(project)

    raise ForgeError("stage action must be next, skip, redo, pause or resume", "stage_action")


def cmd_next(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _ = resolve(args, config)

    stage = stage_def(args.stage) if args.stage else stage_def(project["current_stage"])

    research = stage_request(project, stage)

    qbatches = batches(project, stage.id)

    return {
        "ok": True,
        "project": project["id"],
        "stage": stage.id,
        "status": project_status(project),
        "stage_research_request": research,
        "batch_research_required": any(b["research_required"] for b in qbatches),
        "batch_research_request": next(
            (b["batch_research_request"] for b in qbatches if b["research_required"]), None
        ),
        "question_batches": qbatches,
        "navigator": navigator(project),
        "next": next_action(project),
    }


def cmd_research(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    stage = stage_def(args.stage)

    data = record_research(project, stage.id, payload_from(args))

    append_event(
        root,
        project,
        "research.recorded",
        {"stage": stage.id, "sources": len(data.get("sources", []))},
    )

    checkpoint(project)

    return {"ok": True, "stage": stage.id, "research": data, "next": next_action(project)}


def cmd_recommend(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    stage = stage_def(args.stage)

    data = record_recommendations(project, stage.id, args.batch, payload_from(args))

    append_event(
        root, project, "recommendations.recorded", {"stage": stage.id, "batch": args.batch}
    )

    checkpoint(project)

    return {
        "ok": True,
        "stage": stage.id,
        "batch": args.batch,
        "recommendations": data,
        "next": "answer the batch",
    }


def cmd_answer(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    stage = stage_def(args.stage)

    data = record_answer(project, stage.id, args.question, list(args.value), args.note or "")

    append_event(
        root,
        project,
        "question.answered",
        {"stage": stage.id, "question": args.question, "values": list(args.value)},
    )

    checkpoint(project)

    update_registry_row(config, project)

    return {
        "ok": True,
        "stage": stage.id,
        "question": args.question,
        "answer": data,
        "next": next_action(project),
    }


def cmd_spec(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _root = resolve(args, config)

    if args.action in ("derive", "save"):
        spec = derive_spec(project)

        save_spec(project, spec)

        checkpoint(project)

        return {"ok": True, "spec": spec, "validation": validate_spec(spec)}

    if args.action == "show":
        return {"ok": True, "spec": project.get("spec") or derive_spec(project)}

    if args.action == "validate":
        spec = project.get("spec") or derive_spec(project)

        return validate_spec(spec)

    if args.action == "export":
        if not args.output:
            raise ForgeError("spec export requires --output", "output")

        result = export_spec(project, Path(args.output))

        save_project(project)

        checkpoint(project)

        return {"ok": True, **result}

    if args.action == "import":
        if not args.input:
            raise ForgeError("spec import requires --input", "input")

        data = import_spec(project, Path(args.input))

        checkpoint(project)

        return {"ok": True, "requirements": len(data.get("requirements", []))}

    raise ForgeError(
        "spec action must be show, derive, save, validate, export or import", "spec_action"
    )


def cmd_plan(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    data = plan_delivery(project)

    save_project(project)

    append_event(root, project, "plan.created", {"waves": len(data["waves"])})

    checkpoint(project)

    return {"ok": True, "plan": data}


def cmd_task(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    evidence = payload_from(args) if args.evidence_file or args.data else None

    task = task_action(project, args.task, args.action, evidence)

    append_event(root, project, f"task.{args.action}", {"task": args.task})

    save_project(project)

    checkpoint(project)

    return {"ok": True, "task": task}


def cmd_evidence(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    stage = stage_def(args.stage)

    entry = record_evidence(project, stage.id, payload_from(args))

    append_event(root, project, "evidence.recorded", {"stage": stage.id, "evidence": entry["id"]})

    checkpoint(project)

    return {"ok": True, "evidence": entry}


def cmd_brownfield(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    if project.get("profile") != "brownfield":
        raise ForgeError(
            "brownfield commands require a project created with --profile brownfield",
            "brownfield_profile",
        )
    if args.action == "status":
        return {"ok": True, **brownfield.status(project)}
    if args.action == "baseline":
        result = brownfield.baseline(project, args.command)
    elif args.action == "risk":
        result = brownfield.risk_map(project, args.changed)
    elif args.action == "check":
        result = brownfield.check(
            project,
            args.command,
            args.allow_test_change,
            not args.no_run,
        )
    else:
        raise ForgeError(
            "brownfield action must be status, baseline, risk or check", "brownfield_action"
        )
    if args.record and args.action == "check" and result.get("ok"):
        result["evidence"] = brownfield.record(project, args.stage)
    save_project(project)
    checkpoint(project)
    append_event(
        root,
        project,
        f"brownfield.{args.action}",
        {"ok": result.get("ok"), "errors": result.get("errors") or []},
    )
    update_registry_row(config, project)
    return {"ok": bool(result.get("ok")), **result}


def cmd_gate(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, root = resolve(args, config)

    stage = stage_def(args.stage)

    result = gate_action(
        project,
        stage.id,
        args.action,
        args.reason or "",
        reviewer=args.reviewer or "user",
        ttl_minutes=args.ttl_minutes or 10080,
    )

    append_event(
        root, project, f"gate.{args.action}", {"stage": stage.id, "reason": args.reason or ""}
    )

    save_project(project)

    checkpoint(project)

    update_registry_row(config, project)

    return {"ok": True, **result, "navigator": navigator(project), "next": next_action(project)}


def cmd_docs(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _root = resolve(args, config)

    formats = tuple(args.format.split(","))
    override = (
        True
        if getattr(args, "use_cache", False)
        else False
        if getattr(args, "no_cache", False)
        else None
    )
    result = build_docs(project, formats, use_cache=override)

    save_project(project)

    checkpoint(project)

    return {"ok": True, **result}


def cmd_repo(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    if args.summary:
        return {"ok": True, **repo_summary()}

    if args.refresh:
        from .repo_intel import load_matrix

        rows = load_matrix()

        target = config.home / "repo-matrix-snapshot.json"

        write_json(
            target, {"refreshed_at": now(), "count": len(rows), "hash": digest(rows), "rows": rows}
        )

        return {"ok": True, "path": str(target), "count": len(rows), "hash": digest(rows)}

    if args.export:
        path = export_matrix(Path(args.export))

        return {"ok": True, "path": str(path)}

    if args.record:
        project, _ = resolve(args, config)

        if not args.reason:
            raise ForgeError("repo decision requires --reason", "reason")

        return {
            "ok": True,
            "decision": record_decision(project, args.record, args.decision, args.reason),
        }

    return {"ok": True, **repo_query(args.query or "", args.module, args.decision, args.limit)}


def cmd_export(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _ = resolve(args, config)

    path = export_project(project, Path(args.output) if args.output else None)

    return {"ok": True, "path": str(path)}


def cmd_import(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project = import_project(config, Path(args.archive), Path(args.root))

    return {
        "ok": True,
        "project": project["id"],
        "root": project["root"],
        "next": next_action(project),
    }


def cmd_doctor(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    checks = health()

    checks.update(
        {
            "python": sys.version.split()[0],
            "home": str(config.home),
            "projects_root": str(config.projects_root),
            "registry": str(config.registry_path),
            "github": github.auth_status(),
            "desktop": desktop.status(),
            "toolchain": stacks.doctor(),
            "executor": autonomy.settings()["executor"],
        }
    )

    return {
        "ok": all(
            v is True or (isinstance(v, dict) and v.get("available", v.get("ok", True)))
            for k, v in checks.items()
            if k
            not in (
                "home",
                "projects_root",
                "registry",
                "python",
                "executor",
                "toolchain",
                "desktop",
            )
        ),
        "checks": checks,
    }


def cmd_verify(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    required = True if getattr(args, "require_signatures", False) else None
    chain = verify_chain(root, require=required)
    approvals = signing.verify_approvals(project, required=required)
    return {
        "ok": bool(chain.get("ok")) and bool(approvals.get("ok")),
        "chain": chain,
        "approvals": approvals,
        "signing": signing.status(required=required),
        "incidents": incidents.summary(project),
        "wizard": wizard.summary(project),
        "manifest": manifest(root),
    }


def cmd_manifest(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    _project, root = resolve(args, config)

    return {"ok": True, "manifest": manifest(root)}


def cmd_budget(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    project, _ = resolve(args, config)

    if args.approve:
        return {
            "ok": True,
            "budget": approve_budget(project, args.approve, args.reason or "approved"),
        }

    return {"ok": True, "budget": check_budget(project, args.units)}


def cmd_serve(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    serve(config, args.project or args.project_flag, args.port, args.open)
    return {"ok": True}


def cmd_active(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _ = active_project(config, args.project or args.project_flag)
    set_active(config, project)
    return {"ok": True, "project": project["id"], "status": status_view(project)}


def cmd_artifact(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    if args.action == "list":
        return {"ok": True, "artifacts": list_artifacts(project, args.stage)}
    if args.action == "audit":
        return {"ok": True, **artifact_audit(project, args.stage)}
    if args.action == "approve":
        if not args.artifact:
            raise ForgeError("artifact approve requires --artifact", "artifact")
        return {
            "ok": True,
            "artifact": artifact_approve(project, args.artifact, args.reviewer or "user"),
        }
    if args.action == "scaffold":
        stage = stage_def(args.stage)
        keys = (
            [args.key] if args.key else [s["key"] for s in specs_for(stage.id, project["profile"])]
        )
        created = []
        for key in keys:
            path = artifact_scaffold(project, stage.id, key, complete=args.complete)
            entry = None
            if args.register:
                override = (
                    True
                    if getattr(args, "use_cache", False)
                    else False
                    if getattr(args, "no_cache", False)
                    else None
                )
                entry = add_artifact(
                    project, stage.id, key, path, draft=not args.complete, use_cache=override
                )
                if args.approve:
                    entry = artifact_approve(project, entry["id"], args.reviewer or "user")
            created.append({"key": key, "path": str(path), "artifact": entry})
        save_project(project)
        checkpoint(project)
        return {"ok": True, "stage": stage.id, "created": created}
    if args.action == "add":
        if not args.key or not args.file:
            raise ForgeError("artifact add requires --key and --file", "artifact")
        stage = stage_def(args.stage)
        override = (
            True
            if getattr(args, "use_cache", False)
            else False
            if getattr(args, "no_cache", False)
            else None
        )
        entry = add_artifact(
            project,
            stage.id,
            args.key,
            Path(args.file),
            args.title,
            draft=args.draft,
            use_cache=override,
        )
        append_event(
            root, project, "artifact.added", {"stage": stage.id, "key": args.key, "id": entry["id"]}
        )
        save_project(project)
        checkpoint(project)
        return {"ok": True, "artifact": entry}
    raise ForgeError(
        "artifact action must be list, audit, scaffold, add or approve", "artifact_action"
    )


def cmd_upgrade(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    report = artifact_audit(project)
    missing = [s for s in report["stages"] if not s["ok"]]
    for row in missing:
        state = ensure_stage_state(project, row["stage"])
        if state.get("gate_status") in ("pass", "conditional", "waived"):
            state["gate_status"] = "stale"
        state["status"] = "needs_artifacts"
    if missing:
        first = sorted(
            (s["stage"] for s in missing),
            key=lambda sid: next(
                i
                for i, x in enumerate(__import__("forge.lifecycle", fromlist=["STAGES"]).STAGES)
                if x.id == sid
            ),
        )[0]
        project["current_stage"] = first
        project["status"] = "active"
    save_project(project)
    append_event(
        root,
        project,
        "project.upgraded",
        {"schema_version": project.get("schema_version"), "missing_stages": len(missing)},
    )
    checkpoint(project)
    update_registry_row(config, project)
    return {
        "ok": True,
        "schema_version": project.get("schema_version"),
        "missing_stages": len(missing),
        "current_stage": project["current_stage"],
        "audit": report,
    }


RUN_ACTIONS = ("status", "next", "sync", "resume", "approve", "reject", "settings")


def cmd_journal(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    action = args.action
    if action == "status":
        return {"action": action, **journal.status(project, run_id=args.run)}
    if action == "inspect":
        return {
            "action": action,
            "ok": True,
            "run_id": args.run,
            "activities": journal.list_activities(project, run_id=args.run),
            "events": journal.events(project, run_id=args.run, limit=args.limit),
        }
    if action == "verify":
        return {"action": action, **journal.verify_journal(project)}
    if action == "recover":
        return {
            "action": action,
            **journal.recover_stale(project, run_id=args.run, force=args.force),
        }
    raise ForgeError("journal action must be status, inspect, verify or recover", "journal_action")


def cmd_run(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    if args.project in RUN_ACTIONS:
        args.action = args.project
        args.project = getattr(args, "action_word", None)
    project, _root = resolve(args, config)
    if args.action == "next":
        return autonomy.present(project)
    if args.action == "status":
        return {"ok": True, **autonomy.view(project)}
    if args.action == "sync":
        data = autonomy.sync(project)
        save_project(project)
        checkpoint(project)
        return {"ok": True, **data}
    if args.action == "resume":
        result = autonomy.resume_interrupted(project, args.step)
        update_registry_row(config, project)
        return result
    if args.action == "approve":
        if not args.step:
            raise ForgeError("run approve requires --step", "step")
        result = autonomy.approve(
            project, args.step, args.reviewer or "user", card_hash=args.card_hash
        )
        update_registry_row(config, project)
        return result
    if args.action == "reject":
        if not args.step:
            raise ForgeError("run reject requires --step", "step")
        result = autonomy.reject(project, args.step, args.reason or "rejected")
        update_registry_row(config, project)
        return result
    if args.action == "settings":
        result = autonomy.update_settings(
            project,
            {
                "approval": args.approval,
                "executor": args.executor,
                "workers": args.workers,
                "repair_attempts": args.repair_attempts,
                "deploy": args.deploy,
                "github": args.github,
                "spend": args.spend,
            },
        )
        save_project(project)
        checkpoint(project)
        return {"ok": True, "settings": result}
    raise ForgeError(
        "run action must be status, next, sync, resume, approve, reject or settings",
        "run_action",
    )


def cmd_review(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    auto = autonomy.sync(project, persist=False)
    step_id = args.step or auto.get("current_step")
    step = next((row for row in auto["steps"] if row["id"] == step_id), None)
    if not step:
        raise ForgeError("no step to review", "step")
    if args.view == "diff":
        return card.review_diff(project, step)
    if args.view == "evidence":
        return card.review_evidence(project, step)
    raise ForgeError("review view must be diff or evidence", "review_view")


def cmd_telemetry(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    result = telemetry.view(
        project,
        show_cost=args.cost,
        show_traces=args.traces,
        limit=args.limit,
    )
    if args.export_otel or args.otel_out or args.otlp_endpoint:
        endpoint = args.otlp_endpoint
        if not endpoint and args.export_otel:
            endpoint = os.environ.get(otel.OTLP_ENDPOINT_ENV)
        output = Path(args.otel_out).expanduser() if args.otel_out else None
        if not output and not endpoint:
            raise ForgeError(
                f"--export-otel requires --otel-out, --otlp-endpoint or {otel.OTLP_ENDPOINT_ENV}",
                "otel_config",
            )
        result["otel"] = otel.export(project, output=output, endpoint=endpoint)
    return result


def cmd_compress(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    return compression.compress_file(
        Path(args.path),
        args.limit,
        Path(args.output) if args.output else None,
        None,
    )


def cmd_router(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    if args.action == "status":
        return router.status(project)
    if args.action == "budget":
        return {"ok": True, **router.budget(project, args.stage)}
    if args.action == "route":
        return router.route(project, args.kind or "implementation", args.stage, args.risk)
    raise ForgeError("router action must be status, route or budget", "router_action")


def cmd_skill(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    root = Path(args.path) if args.path else Path(args.output) if args.output else None
    if args.action == "build":
        return skills.build(root, args.force)
    if args.action == "eval":
        return skills.evaluate(root, args.golden_root)
    if args.action == "list":
        return {"ok": True, **skills.status(root)}
    if args.action == "validate":
        return skills.validate(root)
    raise ForgeError("skill action must be build, validate, eval or list", "skill_action")


def cmd_portfolio(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    projects = []
    for row in list_projects(config, args.all):
        try:
            project, _root = resolve_project(config, row["id"])
        except ForgeError:
            continue
        projects.append(project)
    return telemetry.portfolio(projects)


def cmd_eval(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    action = args.eval_action
    if action == "list":
        return eval_engine.list_cases(args.root)
    if action == "report":
        return eval_engine.latest(args.output)
    result = eval_engine.run(
        args.root,
        selected=args.cases,
        workspace=args.workspace,
        project=args.project,
        repeat=args.repeat,
        output=args.output,
        gate_mode=action == "gate",
    )
    return result


def cmd_migrate(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    if args.path:
        root = Path(args.path)
    elif args.project:
        root = Path(registry_get(config, args.project)["root"])
    else:
        raise ForgeError("migrate requires a project or --path", "project")
    raw = read_json(project_file(root), None)
    if not isinstance(raw, dict):
        raise ForgeError(f"no project state at {root}", "project")
    report = migration_plan(raw)
    if args.dry_run:
        return {"ok": True, "dry_run": True, **report}
    project, _root = resolve(args, config)
    return {
        "ok": True,
        "dry_run": False,
        "schema_version": project.get("schema_version"),
        "migrations": project.get("migrations", []),
        "backup": report["backup"] if report["would_change"] else None,
    }


def cmd_policy(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    kind = args.kind
    if args.step:
        auto = autonomy.sync(project, persist=False)
        step = next((row for row in auto["steps"] if row["id"] == args.step), None)
        if not step:
            raise ForgeError(f"unknown step: {args.step}", "step")
        kind = step["kind"]
    return {"ok": True, "project": project["id"], **policy.describe(project, kind)}


def _extension_install_event(
    root: Path,
    project: dict[str, Any],
    config: Config,
    result: dict[str, Any],
) -> None:
    record = result["record"]
    payload: dict[str, Any] = {
        "extension": record["id"],
        "version": record["version"],
        "digest": record["digest"],
        "signed": record.get("signed"),
        "trusted": record.get("trusted"),
        "signature_alg": record.get("signature_alg"),
        "key_id": record.get("key_id"),
        "publisher": record.get("publisher"),
    }
    if record.get("registry"):
        payload["registry"] = record["registry"]
    save_project(project)
    checkpoint(project)
    append_event(root, project, "extension.installed", payload)
    update_registry_row(config, project)


def cmd_extension(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    action = args.action
    trust_file = getattr(args, "trust_file", None)
    if action == "keygen":
        if not args.out:
            raise ForgeError("extension keygen requires --out", "extension_key")
        return plugin_trust.keygen(Path(args.out), force=args.force)
    if action == "catalog":
        project = None
        if args.project:
            project, _root = resolve_project(config, args.project, None)
        return extensions.catalog(
            project,
            Path(args.path) if args.path else None,
            args.require_signature,
            trust_file=trust_file,
        )
    if action == "validate":
        if not args.path:
            raise ForgeError("extension validate requires --path", "extension_source")
        path = Path(args.path)
        project_root = None
        if args.project:
            project, root = resolve_project(config, args.project, None)
            project_root = str(root)
        manifest, info = extensions.load_manifest(
            path,
            args.require_signature,
            trust_file=trust_file,
            project_root=project_root,
        )
        return {"ok": True, "path": str(path), "manifest": info, "name": manifest["name"]}
    if action == "sign":
        if not args.path:
            raise ForgeError("extension sign requires --path", "extension_source")
        project_root = None
        if args.project:
            project, root = resolve_project(config, args.project, None)
            project_root = str(root)
        return extensions.sign_file(
            Path(args.path),
            key_file=Path(args.key_file) if args.key_file else None,
            algorithm=args.algorithm,
            trust_file=trust_file,
            project_root=project_root,
        )
    if action == "trust":
        trust_project: dict[str, Any] | None = None
        trust_root: Path | None = None
        if args.project or args.path:
            trust_project, trust_root = resolve(args, config)
        trust_action = args.trust_action or "status"
        result = plugin_trust.manage_trust(
            trust_action,
            project_root=str(trust_root) if trust_root else None,
            trust_file=trust_file,
            public_key=args.public_key,
            publisher=args.publisher,
            key_id=args.key_id,
            expires_at=args.expires,
            reason=args.reason or "",
        )
        if (
            trust_project is not None
            and trust_root is not None
            and trust_action in ("add", "remove", "revoke")
        ):
            key_row = result.get("key") or {}
            key_id = key_row.get("key_id") or result.get("removed") or args.key_id
            event = {
                "add": "extension.trust.added",
                "remove": "extension.trust.removed",
                "revoke": "extension.trust.revoked",
            }[trust_action]
            payload: dict[str, Any] = {"key_id": key_id, "path": result.get("path")}
            if key_row.get("publisher"):
                payload["publisher"] = key_row["publisher"]
            if args.reason:
                payload["reason"] = args.reason
            append_event(trust_root, trust_project, event, payload)
            save_project(trust_project)
            checkpoint(trust_project)
        return result
    if action == "registry":
        registry_action = args.registry_action or "list"
        if registry_action == "sign":
            if not args.index_file:
                raise ForgeError(
                    "extension registry sign requires --index-file", "extension_registry"
                )
            return plugin_trust.sign_registry_index_file(
                Path(args.index_file),
                key_file=Path(args.key_file) if args.key_file else None,
                out=Path(args.out) if args.out else None,
            )
        if registry_action == "install":
            project, root = resolve(args, config)
            if not args.registry:
                raise ForgeError(
                    "extension registry install requires --registry", "extension_registry"
                )
            if not args.id:
                raise ForgeError("extension registry install requires --id", "extension_registry")
            result = extensions.install_from_registry(
                project,
                args.registry,
                args.id,
                args.version,
                trust_file=trust_file,
            )
            _extension_install_event(root, project, config, result)
            return result
        project_root = None
        if args.project or args.path:
            _project, root = resolve(args, config)
            project_root = str(root)
        if registry_action in ("list", "search"):
            return plugin_trust.registry_list(
                args.registry,
                query=args.query,
                project_root=project_root,
                trust_file=trust_file,
            )
        if registry_action == "show":
            if not args.id:
                raise ForgeError("extension registry show requires --id", "extension_registry")
            return plugin_trust.registry_show(
                args.id,
                args.version,
                registry=args.registry,
                project_root=project_root,
                trust_file=trust_file,
            )
        if registry_action == "verify":
            return plugin_trust.registry_verify(
                args.registry,
                project_root=project_root,
                trust_file=trust_file,
            )
        raise ForgeError(
            "registry action must be list, search, show, install, verify or sign",
            "extension_registry",
        )
    project, root = resolve(args, config)
    if action == "list":
        return {"ok": True, **extensions.status(project)}
    if action == "install":
        if not args.source:
            raise ForgeError("extension install requires --source", "extension_source")
        result = extensions.install(
            project,
            args.source,
            args.require_signature,
            trust_file=trust_file,
        )
        _extension_install_event(root, project, config, result)
        return result
    if action == "remove":
        if not args.id:
            raise ForgeError("extension remove requires --id", "extension_source")
        result = extensions.remove(project, args.id, args.force)
        save_project(project)
        checkpoint(project)
        append_event(root, project, "extension.removed", {"extension": args.id})
        update_registry_row(config, project)
        return result
    raise ForgeError(
        "extension action must be list, catalog, validate, install, remove, sign, keygen, trust or registry",
        "extension_action",
    )


def cmd_deploy(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    if args.action == "status":
        return {"ok": True, **deploy_engine.status(project)}
    if args.action == "approve":
        approval = deploy_engine.approve(project, args.environment, args.reviewer, args.ttl)
        save_project(project)
        checkpoint(project)
        append_event(
            root,
            project,
            "deployment.approved",
            {
                "approval": approval["id"],
                "environment": approval["environment"],
                "artifact": (approval.get("artifact") or {}).get("id"),
                "digest": (approval.get("artifact") or {}).get("digest"),
            },
        )
        update_registry_row(config, project)
        return {"ok": True, "approval": approval}
    if args.action == "revoke":
        if not args.environment:
            raise ForgeError("deploy revoke requires --environment", "deploy_environment")
        result = deploy_engine.revoke(project, args.environment, args.approval)
        save_project(project)
        checkpoint(project)
        append_event(root, project, "deployment.revoked", result)
        update_registry_row(config, project)
        return result
    if args.action == "run":
        try:
            result = deploy_engine.run(project, args.environment, args.approval)
        except ForgeError as exc:
            save_project(project)
            checkpoint(project)
            append_event(
                root,
                project,
                "deployment.failed",
                {
                    "environment": args.environment,
                    "code": exc.code,
                    "error": str(exc)[:1000],
                    "deployment": (project.get("deployments") or [{}])[-1].get("id"),
                },
            )
            update_registry_row(config, project)
            raise
        save_project(project)
        checkpoint(project)
        append_event(
            root,
            project,
            "deployment.completed",
            {
                "environment": result["environment"],
                "deployment": result["deployment"]["id"],
                "artifact": (result.get("artifact") or {}).get("id"),
                "digest": (result.get("artifact") or {}).get("digest"),
                "health": result["deployment"].get("health"),
            },
        )
        update_registry_row(config, project)
        return result
    raise ForgeError("deploy action must be status, approve, run or revoke", "deploy_action")


def cmd_github(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    if args.action == "status":
        return {
            "ok": True,
            "auth": github.auth_status(),
            "repository": project.get("repository"),
            "tool": github.available(),
        }
    if args.action == "setup":
        result = github.prepare_repository(
            project,
            dry_run=args.dry_run,
            private=not args.public,
            push=not args.no_push,
        )
        save_project(project)
        append_event(
            Path(project["root"]),
            project,
            "github.repository.ready",
            {"url": project.get("repository", {}).get("url"), "ok": result.get("ok")},
        )
        checkpoint(project)
        update_registry_row(config, project)
        return result
    if args.action == "sync":
        result = github.sync(project, args.message or "chore: forge checkpoint")
        save_project(project)
        checkpoint(project)
        return result
    if args.action == "publish":
        version = args.version or project.get("release", {}).get("version") or "0.1.0"
        notes = args.notes or f"# {project['name']} {version}\n"
        result = github.publish(project, version, notes)
        project["release"] = {
            **(project.get("release") or {}),
            "version": version,
            "published": bool(result.get("ok")),
            "tag": result.get("tag"),
            "published_at": now() if result.get("ok") else None,
        }
        save_project(project)
        checkpoint(project)
        update_registry_row(config, project)
        return result
    raise ForgeError("github action must be status, setup, sync or publish", "github_action")


def cmd_stack(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    if args.action == "detect":
        stack = stacks.detect(Path(project["root"]))
        return {
            "ok": True,
            "stack": {"id": stack.id, "name": stack.name, "language": stack.language},
            "commands": stacks.commands(Path(project["root"])),
        }
    if args.action == "baseline":
        result = stacks.ensure_baseline(project)
        save_project(project)
        checkpoint(project)
        return {"ok": True, **result}
    raise ForgeError("stack action must be detect or baseline", "stack_action")


def cmd_desktop(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    if args.check:
        return {"ok": True, **desktop.status()}
    return desktop.open_desktop(config, args.project or args.project_flag, args.port)


def cmd_validate(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    override = (
        True
        if getattr(args, "use_cache", False)
        else False
        if getattr(args, "no_cache", False)
        else None
    )
    report = toolchain.validate(
        project,
        args.stage or project["current_stage"],
        changed=list(args.changed or []) or None,
        tests=list(args.test or []) or None,
        full=args.full,
        use_cache=override,
    )
    if args.record:
        entries = toolchain.record_validation(
            project, args.stage or project["current_stage"], report
        )
        save_project(project)
        checkpoint(project)
        report["evidence"] = entries
    return {"ok": report["ok"], **report}


def cmd_invariant(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    report = context.check(project, rules_file=args.rules)
    if args.record and report.get("status") != "skipped":
        entry = context.record(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entry
    return {"ok": bool(report.get("ok")), **report}


def cmd_context(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    action = args.action
    if action == "graph":
        return {"ok": True, **context.build_graph(project)}
    if action == "find":
        return context.find_symbol(project, args.query or "", args.limit)
    if action == "docs":
        return context.docs(project, args.query or "", args.limit)
    if action == "decision":
        return context.decisions(project, args.query or "", args.limit)
    if action == "impact":
        return context.impact(
            project,
            targets=list(args.target or []),
            changed=list(args.changed or []),
            depth=args.depth,
        )
    if action == "test-plan":
        return context.test_plan(
            project,
            changed=list(args.changed or []) or None,
            tests=list(args.test or []) or None,
            depth=args.depth,
        )
    if action == "handoff":
        return context.handoff(
            project, step_id=args.step, changed=list(args.changed or []) or None, write=args.write
        )
    if action == "brief":
        return {"ok": True, **context.brief(project, step_id=args.step)}
    if action == "index":
        return context.index(project, write=args.write)
    raise ForgeError(f"unknown context action: {action}", "context_action")


def cmd_workspace(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    action = args.action
    stage = args.stage or project["current_stage"]
    if action == "impact":
        return context.impact(
            project,
            targets=list(args.target or []),
            changed=list(args.changed or []),
            depth=args.depth,
        )
    if action == "brief":
        return workspace.brief(project, limit=args.limit)
    if action == "order":
        report = workspace.check(project, write=False)
        return {
            "ok": bool(report.get("ok")),
            "status": report.get("status"),
            "repository_order": report.get("repository_order", []),
            "package_order": report.get("package_order", []),
            "repository_order_complete": report.get("repository_order_complete", True),
            "package_order_complete": report.get("package_order_complete", True),
            "declared_build_order": report.get("declared_build_order"),
            "declared_package_order": report.get("declared_package_order"),
            "violations": report.get("violations", []),
            "errors": report.get("errors", []),
            "repositories": report.get("repositories", []),
            "packages": report.get("packages", []),
            "edges": report.get("edges", []),
            "counts": report.get("counts", {}),
        }
    if action == "graph":
        report = workspace.graph(project)
        return {"action": "graph", **report}
    report = workspace.check(project, write=True)
    report["action"] = "check"
    if args.record and report.get("status") != "skipped":
        entry = workspace.record(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entry
    return report


def cmd_incident(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    action = args.action
    stage = args.stage
    if action == "list":
        return incidents.list_incidents(project, stage=stage, status=args.status)
    if action == "show":
        if not args.incident:
            raise ForgeError("show requires --incident", "incident")
        result = incidents.show(project, args.incident)
        save_project(project)
        return result
    if action == "audit":
        report = incidents.audit(project, stage=stage, write=True)
        return {"action": "audit", **report}
    incident_id = args.incident
    if action != "open" and not incident_id:
        raise ForgeError(f"{action} requires --incident", "incident")
    actor = args.actor or args.owner or args.author or "user"
    record: dict[str, Any]
    if action == "open":
        record = incidents.open_incident(
            project,
            title=args.title or "",
            severity=args.severity or "",
            owner=args.owner or "",
            impact=args.impact or "",
            summary=args.summary or "",
            environment=args.environment or "production",
            stage=stage,
            deployment_id=args.deployment,
            services=args.service,
            actor=args.actor,
        )
    elif action == "update":
        record = incidents.update_incident(
            project,
            str(incident_id),
            note=args.note,
            actor=actor,
            owner=args.owner,
            severity=args.severity,
            impact=args.impact,
            summary=args.summary,
            services=args.service,
        )
    elif action == "investigate":
        record = incidents.investigate(project, str(incident_id), note=args.note or "", actor=actor)
    elif action == "mitigate":
        record = incidents.mitigate(project, str(incident_id), note=args.note or "", actor=actor)
    elif action == "resolve":
        record = incidents.resolve(project, str(incident_id), note=args.note or "", actor=actor)
    elif action == "close":
        record = incidents.close_incident(
            project, str(incident_id), note=args.note or "", actor=actor
        )
    elif action == "reopen":
        record = incidents.reopen(project, str(incident_id), note=args.note or "", actor=actor)
    elif action == "postmortem":
        record = incidents.postmortem(
            project,
            str(incident_id),
            root_cause=args.root_cause,
            contributing_factors=args.factor,
            lessons=args.lesson,
            summary=args.summary,
            author=args.author,
            finalize=args.finalize,
            actor=actor,
        )
    elif action == "action-add":
        record = incidents.action_add(
            project,
            str(incident_id),
            title=args.title or "",
            owner=args.owner or "",
            due=args.due,
            actor=actor,
        )
    elif action == "action-update":
        if not args.item:
            raise ForgeError("action-update requires --item", "incident_action")
        record = incidents.action_update(
            project,
            str(incident_id),
            args.item,
            status=args.status,
            owner=args.owner,
            due=args.due,
            note=args.note,
            waiver_reason=args.waiver_reason,
            actor=actor,
        )
    else:
        raise ForgeError(f"unknown incident action: {action}", "incident_action")
    evidence = incidents.record_evidence(project, record, action)
    append_event(
        root,
        project,
        f"incident.{action.replace('-', '_')}",
        {
            "incident": record["id"],
            "stage": record["stage"],
            "status": record["status"],
            "severity": record["severity"],
        },
        actor=actor,
    )
    save_project(project)
    checkpoint(project)
    update_registry_row(config, project)
    return {
        "ok": True,
        "action": action,
        "incident": record,
        "evidence": evidence,
        "audit": incidents.audit(project, record["stage"]),
    }


def cmd_wizard(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    action = args.action
    if action == "catalog":
        project: dict[str, Any] | None = None
        if args.project or args.path:
            project, _root = resolve(args, config)
        return {**wizard.catalog(project), "action": action}
    project, root = resolve(args, config)
    if action == "status":
        return {"action": action, **wizard.status(project)}
    if action == "audit":
        if args.stage and len(args.stage) > 1:
            raise ForgeError("audit accepts at most one --stage", "wizard_stage")
        report = wizard.audit(project, args.stage[0] if args.stage else None, write=True)
        save_project(project)
        return {"action": action, **report}
    if action == "runbook":
        result = wizard.runbook(project, args.step)
        save_project(project)
        return {"action": action, **result}
    reviewer = args.reviewer or ""
    evidence: list[dict[str, Any]] = []
    extra: dict[str, Any] = {}
    if action == "add":
        step = wizard.add_step(
            project,
            template=args.template,
            step_id=args.id,
            title=args.title,
            category=args.category,
            description=args.description,
            why_human=args.why_human,
            runbook=args.runbook_line,
            env=args.env,
            files=args.file,
            stages=args.stage,
        )
    elif action == "start":
        if not args.step:
            raise ForgeError("start requires --step", "wizard_step")
        step = wizard.start(project, args.step, reviewer=args.reviewer)
    elif action == "configure":
        if not args.step:
            raise ForgeError("configure requires --step", "wizard_step")
        if not sys.stdin.isatty():
            raise ForgeError(
                "interactive wizard configuration requires a terminal; use --action runbook for instructions",
                "wizard_interactive",
            )
        configured = wizard.configure(project, args.step, reviewer=args.reviewer)
        step = configured["step"]
        extra = {
            "captured": configured["captured"],
            "env_file": configured["env_file"],
            "gitignore_updated": configured["gitignore_updated"],
        }
    elif action == "complete":
        if not args.step:
            raise ForgeError("complete requires --step", "wizard_step")
        completed = wizard.complete(project, args.step, reviewer)
        step = completed["step"]
        extra = {"gitignore_updated": completed["gitignore_updated"]}
    elif action == "skip":
        if not args.step:
            raise ForgeError("skip requires --step", "wizard_step")
        step = wizard.skip(project, args.step, reviewer, args.reason or "")
    elif action == "block":
        if not args.step:
            raise ForgeError("block requires --step", "wizard_step")
        step = wizard.block(project, args.step, reviewer, args.reason or "")
    else:
        raise ForgeError(f"unknown wizard action: {action}", "wizard_action")
    if action in ("start", "configure", "complete", "skip", "block"):
        evidence = wizard.record_evidence(project, step, action)
    append_event(
        root,
        project,
        f"wizard.{action}",
        {
            "step": step["id"],
            "status": step["status"],
            "stages": step["stages"],
            "reviewer": reviewer or None,
        },
        actor=reviewer or "human",
    )
    save_project(project)
    checkpoint(project)
    update_registry_row(config, project)
    return {
        "ok": True,
        "action": action,
        "step": wizard.step_summary(project, step["id"]),
        "evidence": evidence,
        **extra,
    }


def cmd_cache(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    action = args.action
    if action == "status":
        return {"action": action, **cache.status(project)}
    if action == "list":
        rows = cache.list_entries(project, args.namespace)
        return {"action": action, "ok": True, "count": len(rows), "entries": rows}
    if action == "inspect":
        if not args.key:
            raise ForgeError("cache inspect requires --key", "cache_key")
        return {
            "action": action,
            **cache.inspect_entry(project, args.key, args.namespace),
        }
    if action == "verify":
        return {"action": action, **cache.verify_store(project)}
    if action == "prune":
        result = {"action": action, **cache.prune_store(project)}
        append_event(
            root,
            project,
            "cache.prune",
            {
                "entries_removed": result.get("entries_removed", 0),
                "orphan_blobs_removed": result.get("orphan_blobs_removed", 0),
                "evicted": result.get("evicted", 0),
                "bytes": result.get("bytes", 0),
            },
            actor="cache",
        )
        checkpoint(project)
        return result
    if action == "clear":
        if not args.yes:
            raise ForgeError("cache clear requires --yes", "cache_clear")
        result = {"action": action, **cache.clear_store(project)}
        append_event(
            root,
            project,
            "cache.clear",
            {
                "entries_removed": result.get("entries_removed", 0),
                "blobs_removed": result.get("blobs_removed", 0),
                "bytes_removed": result.get("bytes_removed", 0),
            },
            actor="cache",
        )
        checkpoint(project)
        return result
    if action in ("put", "get"):
        if not args.namespace or not args.label:
            raise ForgeError(f"cache {action} requires --namespace and --label", "cache_key")
        key = cache.key_for(args.namespace, {"label": args.label})
        if action == "put":
            if not args.file:
                raise ForgeError("cache put requires --file", "cache_key")
            source = Path(args.file).expanduser()
            if not source.is_file():
                raise ForgeError(f"cache input file not found: {source}", "cache_file")
            data = source.read_bytes()
            result = {
                "action": action,
                **cache.put_entry(
                    project,
                    args.namespace,
                    key,
                    {"data": data},
                    {"kind": "manual", "label": args.label},
                ),
            }
            append_event(
                root,
                project,
                "cache.put",
                {
                    "key": key,
                    "namespace": args.namespace,
                    "label": args.label,
                    "bytes": result.get("bytes", 0),
                },
                actor="cache",
            )
            checkpoint(project)
            return result
        hit = cache.get_entry(project, args.namespace, key)
        if hit is None:
            raise ForgeError(f"cache entry not found: {key}", "cache_miss")
        raw = hit["files"].get("data")
        if raw is None:
            raise ForgeError(f"cache entry has no data file: {key}", "cache_corrupt")
        result = {
            "action": action,
            "ok": True,
            "key": key,
            "namespace": args.namespace,
            "bytes": len(raw),
            "source": hit["source"],
        }
        if args.output:
            target = Path(args.output).expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            result["output"] = str(target)
        else:
            try:
                result["content"] = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ForgeError(
                    "cache get requires --output for binary entries", "cache_output"
                ) from exc
        return result
    if action in ("push", "pull"):
        if args.all:
            result = (
                cache.push_all(project, args.namespace)
                if action == "push"
                else cache.pull_all(project, args.namespace)
            )
        else:
            if not args.key:
                raise ForgeError(f"cache {action} requires --key or --all", "cache_key")
            result = (
                cache.push_entry(project, args.key, args.namespace)
                if action == "push"
                else cache.pull_entry(project, args.key, args.namespace)
            )
        response = {"action": action, **result}
        if result.get("ok"):
            append_event(
                root,
                project,
                f"cache.{action}",
                {
                    "key": result.get("key"),
                    "keys": result.get("keys"),
                    "entries": result.get("pushed", result.get("pulled", 1)),
                },
                actor="cache",
            )
            checkpoint(project)
        return response
    raise ForgeError(f"unknown cache action: {action}", "cache_action")


def cmd_gateway(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, root = resolve(args, config)
    action = args.action
    if action == "status":
        return {"action": action, **gateway.status(project, args.stage)}
    if action == "models":
        return {"action": action, **gateway.models(project)}
    if action == "spend":
        return {"action": action, **gateway.spend(project)}
    messages: list[dict[str, str]] = []
    if args.messages_file:
        raw = read_json(Path(args.messages_file).resolve(), None)
        if not isinstance(raw, list):
            raise ForgeError("messages file must contain a JSON list", "gateway_input")
        messages = raw
    else:
        if args.prompt_file:
            prompt = Path(args.prompt_file).read_text(encoding="utf-8")
        elif args.prompt is not None:
            prompt = args.prompt
        else:
            raise ForgeError(
                "complete requires --prompt, --prompt-file or --messages-file",
                "gateway_input",
            )
        if args.system:
            messages.append({"role": "system", "content": args.system})
        messages.append({"role": "user", "content": prompt})
    try:
        result = gateway.complete(
            project,
            model=args.model,
            messages=messages,
            stage=args.stage,
            max_tokens=args.max_tokens,
            temperature=args.temperature,
        )
    except ForgeError as exc:
        append_event(
            root,
            project,
            "gateway.failed",
            {
                "code": exc.code,
                "error": str(exc)[:300],
                "stage": args.stage or project.get("current_stage"),
                "attempts": len(project.get("gateway_calls") or []),
            },
            actor="gateway",
        )
        save_project(project)
        raise
    append_event(
        root,
        project,
        "gateway.complete",
        {
            "call_id": result["call_id"],
            "gateway": result["gateway"],
            "model": result["model"],
            "alias": result["alias"],
            "stage": args.stage or project.get("current_stage"),
            "tokens": result["tokens"],
            "cost": result["cost"],
            "attempts": len(result["attempts"]),
        },
        actor="gateway",
    )
    save_project(project)
    checkpoint(project)
    return {"action": action, **result}


def cmd_security(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    selected = list(args.control or [])
    for control in ("secret", "sast", "sca", "licence", "iac"):
        if getattr(args, control, False):
            selected.append(control)
    report = toolchain.security_scan(project, stage, controls=tuple(selected) or None)
    if args.record:
        entries = toolchain.record_security(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entries
    return {"ok": report["ok"], **report}


def cmd_mutation(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    report = toolchain.mutation_scan(project, stage)
    if args.record:
        entries = toolchain.record_mutation(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entries
    return {"ok": report["ok"], **report}


def cmd_contract(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    report = contract.check(
        project,
        spec=args.spec,
        url=args.url,
        start_command=args.start_command,
        spec_url=args.spec_url,
        static_only=True if args.static_only else None,
        timeout=args.timeout,
    )
    if args.record:
        entries = contract.record(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entries
    return {"ok": report["ok"], **report}


def cmd_supply_chain(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or "release"
    if args.verify:
        report = supply_chain.verify(project, stage)
    else:
        report = supply_chain.generate(
            project,
            stage,
            timeout=args.timeout,
            include_tests=not args.skip_tests,
        )
        if args.record:
            entry = supply_chain.record(project, stage, report)
            save_project(project)
            checkpoint(project)
            report["evidence"] = entry
    return {"ok": bool(report.get("ok")), **report}


def cmd_browser(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    report = browser.generate(
        project,
        stage,
        url=args.url,
        start_command=args.start_command,
        journey=args.journey,
        timeout=args.timeout,
        start=not args.no_start,
    )
    if args.record and report.get("status") != "skipped":
        entry = browser.record(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entry
    return {"ok": bool(report.get("ok")), **report}


def cmd_accessibility(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    report = accessibility.check(
        project,
        stage,
        args.rules,
        url=args.url,
        start_command=args.start_command,
        journey=args.journey,
        timeout=args.timeout,
        start=not args.no_start,
        fail_on=args.fail_on,
        max_nodes=args.max_nodes,
        exclude=args.exclude,
        enabled=None if not args.disable else False,
    )
    if args.record and report.get("status") != "skipped":
        entries = accessibility.record(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entries
    return {"ok": bool(report.get("ok")), **report}


def cmd_performance(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    project, _root = resolve(args, config)
    stage = args.stage or project["current_stage"]
    report = performance.check(
        project,
        stage,
        args.rules,
        url=args.url,
        start_command=args.start_command,
        paths=args.request_path,
        requests=args.requests,
        concurrency=args.concurrency,
        timeout=args.timeout,
        startup_timeout=args.startup_timeout,
        p95_ms=args.p95_ms,
        error_rate=args.error_rate,
        start=not args.no_start,
        enabled=None if not args.disable else False,
    )
    if args.record and report.get("status") != "skipped":
        entries = performance.record(project, stage, report)
        save_project(project)
        checkpoint(project)
        report["evidence"] = entries
    return {"ok": bool(report.get("ok")), **report}


def cmd_session(args: argparse.Namespace, config: Config) -> dict[str, Any]:
    return session.build(
        config,
        project_ref=getattr(args, "project", None),
        project_path=getattr(args, "path", None),
        action=getattr(args, "action", "home") or "home",
        feature_id=getattr(args, "feature", None),
        category=getattr(args, "category", None),
    )


def cmd_menu(args: argparse.Namespace, config: Config) -> dict[str, Any]:

    return {
        "ok": True,
        "menu": [
            {"label": "Start a product", "command": "forge idea <name> --text <idea>"},
            {"label": "Resume a product", "command": "forge projects --json"},
            {"label": "Approve the next step", "command": "forge run <project> --action next"},
            {"label": "Check architecture invariants", "command": "forge invariant <project>"},
            {
                "label": "Query project context",
                "command": "forge context <project> --action find --query <symbol>",
            },
            {"label": "Run deterministic security gates", "command": "forge security <project>"},
            {"label": "Measure mutation score", "command": "forge mutation <project>"},
            {"label": "Validate API contracts", "command": "forge contract <project>"},
            {
                "label": "Audit WCAG 2.2 AA accessibility",
                "command": "forge accessibility <project>",
            },
            {
                "label": "Run performance smoke load test",
                "command": "forge performance <project>",
            },
            {"label": "Open the desktop inspector", "command": "forge desktop --project <project>"},
            {"label": "Explore lifecycle", "command": "forge doctor --json"},
            {"label": "Repository intelligence", "command": "forge repo --summary --json"},
        ],
    }


def parser() -> argparse.ArgumentParser:

    p = argparse.ArgumentParser(
        prog="forge", description="Research-first product engineering engine"
    )

    p.add_argument("--version", action="version", version=f"forge {__version__}")

    p.add_argument("--json", action="store_true", help="machine-readable output")

    sub = p.add_subparsers(dest="command", required=True)

    x = sub.add_parser("init")

    x.set_defaults(func=cmd_init)

    x = sub.add_parser("idea")

    x.add_argument("text", nargs="?")

    x.add_argument("--name")

    x.add_argument("--file")

    x.add_argument("--doc")

    x.add_argument("--repo")

    x.add_argument(
        "--profile", default="product", choices=["prototype", "product", "regulated", "brownfield"]
    )

    x.add_argument("--root")

    x.set_defaults(func=cmd_idea)

    x = sub.add_parser("projects")

    x.add_argument("--rebuild", action="store_true")

    x.add_argument("--all", action="store_true")

    x.set_defaults(func=cmd_projects)

    for name, func in (
        ("status", cmd_status),
        ("resume", cmd_resume),
        ("next", cmd_next),
        ("docs", cmd_docs),
        ("export", cmd_export),
        ("verify", cmd_verify),
        ("manifest", cmd_manifest),
    ):
        x = sub.add_parser(name)

        x.add_argument("project", nargs="?")

        x.add_argument("--path")

        x.add_argument("--stage")

        if name == "docs":
            x.add_argument("--format", default="md,html,pdf")
            cache_group = x.add_mutually_exclusive_group()
            cache_group.add_argument("--use-cache", action="store_true")
            cache_group.add_argument("--no-cache", action="store_true")

        if name == "export":
            x.add_argument("--output")

        if name == "verify":
            x.add_argument("--require-signatures", action="store_true")

        x.set_defaults(func=func)

    x = sub.add_parser("pause")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--reason", default="user pause")

    x.set_defaults(func=cmd_pause)

    x = sub.add_parser("stage")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--stage")

    x.add_argument("--action", required=True, choices=["next", "skip", "redo", "pause", "resume"])

    x.add_argument("--reason")

    x.set_defaults(func=cmd_stage)

    x = sub.add_parser("research")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--stage", required=True)

    x.add_argument("--file")

    x.add_argument("--data")

    x.set_defaults(func=cmd_research)

    x = sub.add_parser("recommend")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--stage", required=True)

    x.add_argument("--batch", type=int, required=True)

    x.add_argument("--file")

    x.add_argument("--data")

    x.set_defaults(func=cmd_recommend)

    x = sub.add_parser("answer")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--stage", required=True)

    x.add_argument("--question", required=True)

    x.add_argument("--value", action="append", required=True)

    x.add_argument("--note")

    x.set_defaults(func=cmd_answer)

    x = sub.add_parser("spec")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument(
        "--action",
        default="show",
        choices=["show", "derive", "save", "validate", "export", "import"],
    )

    x.add_argument("--output")

    x.add_argument("--input")

    x.set_defaults(func=cmd_spec)

    x = sub.add_parser("plan")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.set_defaults(func=cmd_plan)

    x = sub.add_parser("task")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--task", required=True)

    x.add_argument("--action", required=True, choices=["start", "complete", "block"])

    x.add_argument("--evidence-file")

    x.add_argument("--data")

    x.set_defaults(func=cmd_task)

    x = sub.add_parser("evidence")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--stage", required=True)

    x.add_argument("--file")

    x.add_argument("--data")

    x.set_defaults(func=cmd_evidence)

    x = sub.add_parser("brownfield")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--action", default="status", choices=["status", "baseline", "risk", "check"])
    x.add_argument("--command")
    x.add_argument("--changed", action="append")
    x.add_argument("--allow-test-change", action="store_true")
    x.add_argument("--no-run", action="store_true")
    x.add_argument("--record", action="store_true")
    x.add_argument("--stage", default="verification")
    x.set_defaults(func=cmd_brownfield)

    x = sub.add_parser("gate")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--stage", required=True)

    x.add_argument(
        "--action", required=True, choices=["open", "pass", "conditional", "fail", "waive"]
    )

    x.add_argument("--reason")

    x.add_argument("--reviewer")

    x.add_argument("--ttl-minutes", type=int, default=10080)

    x.set_defaults(func=cmd_gate)

    x = sub.add_parser("repo")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--query")

    x.add_argument("--module")

    x.add_argument("--decision")

    x.add_argument("--limit", type=int, default=25)

    x.add_argument("--summary", action="store_true")

    x.add_argument("--refresh", action="store_true")

    x.add_argument("--export")

    x.add_argument("--record")

    x.add_argument("--reason")

    x.set_defaults(func=cmd_repo, decision=None)

    x = sub.add_parser("import")

    x.add_argument("archive")

    x.add_argument("--root", required=True)

    x.set_defaults(func=cmd_import)

    x = sub.add_parser("doctor")

    x.set_defaults(func=cmd_doctor)

    x = sub.add_parser("budget")

    x.add_argument("project", nargs="?")

    x.add_argument("--path")

    x.add_argument("--units", type=int, default=1)

    x.add_argument("--approve", type=int)

    x.add_argument("--reason")

    x.set_defaults(func=cmd_budget)

    x = sub.add_parser("serve")
    x.add_argument("project", nargs="?")
    x.add_argument("--project", dest="project_flag")
    x.add_argument("--port", type=int, default=8766)
    x.add_argument("--open", action="store_true")
    x.set_defaults(func=cmd_serve)

    x = sub.add_parser("active")
    x.add_argument("project", nargs="?")
    x.add_argument("--project", dest="project_flag")
    x.add_argument("--path")
    x.set_defaults(func=cmd_active)

    x = sub.add_parser("run")
    x.add_argument("project", nargs="?")
    x.add_argument("action_word", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="status",
        choices=["status", "next", "sync", "resume", "approve", "reject", "settings"],
    )
    x.add_argument("--step")
    x.add_argument("--card-hash")
    x.add_argument("--reviewer")
    x.add_argument("--reason")
    x.add_argument("--approval", choices=["every_step"])
    x.add_argument("--executor", choices=["kilo", "manual", "auto"])
    x.add_argument(
        "--workers",
        type=int,
        help="Reserved for future parallel scheduling; execution is always serial.",
    )
    x.add_argument("--repair-attempts", type=int)
    x.add_argument("--deploy", choices=["local_docker", "none", "cloud"])
    x.add_argument("--github", choices=["private", "public", "none"])
    x.add_argument("--spend", choices=["free_first", "approved_budget", "none"])
    x.set_defaults(func=cmd_run)

    x = sub.add_parser("journal")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="status",
        choices=["status", "inspect", "verify", "recover"],
    )
    x.add_argument("--run")
    x.add_argument("--force", action="store_true")
    x.add_argument("--limit", type=int, default=200)
    x.set_defaults(func=cmd_journal)

    x = sub.add_parser("review")
    review_sub = x.add_subparsers(dest="view", required=True)
    for view in ("diff", "evidence"):
        y = review_sub.add_parser(view)
        y.add_argument("project", nargs="?")
        y.add_argument("--path")
        y.add_argument("--step")
        y.set_defaults(func=cmd_review)

    x = sub.add_parser("telemetry")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--cost", action="store_true", help="include cost breakdowns")
    x.add_argument("--traces", action="store_true", help="include recent spans")
    x.add_argument("--limit", type=int, default=50)
    x.add_argument("--otel-out", help="write OTLP JSON spans to this file")
    x.add_argument("--otlp-endpoint", help="POST OTLP JSON spans to this collector URL")
    x.add_argument(
        "--export-otel",
        action="store_true",
        help=f"export using --otlp-endpoint or {otel.OTLP_ENDPOINT_ENV}",
    )
    x.set_defaults(func=cmd_telemetry)

    x = sub.add_parser("compress")
    x.add_argument("--path", required=True)
    x.add_argument("--limit", type=int)
    x.add_argument("--output")
    x.set_defaults(func=cmd_compress)

    x = sub.add_parser("router")
    x.add_argument("action", choices=["status", "route", "budget"])
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--kind")
    x.add_argument("--stage")
    x.add_argument("--risk", choices=["low", "medium", "high", "critical"])
    x.set_defaults(func=cmd_router)

    x = sub.add_parser("skill")
    x.add_argument("action", choices=["build", "validate", "eval", "list"])
    x.add_argument("--path")
    x.add_argument("--output")
    x.add_argument("--golden-root")
    x.add_argument("--force", action="store_true")
    x.set_defaults(func=cmd_skill)

    x = sub.add_parser("portfolio")
    x.add_argument("--all", action="store_true", help="include archived projects")
    x.set_defaults(func=cmd_portfolio)

    x = sub.add_parser("eval")
    eval_commands = x.add_subparsers(dest="eval_action", required=True)
    y = eval_commands.add_parser("list")
    y.add_argument("--root")
    y.set_defaults(func=cmd_eval)

    for action in ("run", "gate"):
        y = eval_commands.add_parser(action)
        y.add_argument("cases", nargs="*")
        y.add_argument("--root")
        y.add_argument("--workspace")
        y.add_argument("--project")
        y.add_argument("--repeat", type=int, default=1)
        y.add_argument("--output")
        if action == "gate":
            y.add_argument("--allow-regression", action="store_true")
        y.set_defaults(func=cmd_eval)

    y = eval_commands.add_parser("report")
    y.add_argument("--output")
    y.set_defaults(func=cmd_eval)

    x = sub.add_parser("migrate")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--dry-run", action="store_true")
    x.set_defaults(func=cmd_migrate)

    x = sub.add_parser("extension")
    x.add_argument(
        "action",
        choices=[
            "list",
            "catalog",
            "validate",
            "install",
            "remove",
            "sign",
            "keygen",
            "trust",
            "registry",
        ],
    )
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--source")
    x.add_argument("--id")
    x.add_argument("--require-signature", action="store_true")
    x.add_argument("--force", action="store_true")
    x.add_argument("--algorithm", choices=["hmac-sha256", "ed25519"])
    x.add_argument("--key-file")
    x.add_argument("--out")
    x.add_argument("--trust-file")
    x.add_argument(
        "--trust-action",
        choices=["status", "list", "add", "remove", "revoke"],
    )
    x.add_argument("--key-id")
    x.add_argument("--public-key")
    x.add_argument("--publisher")
    x.add_argument("--expires")
    x.add_argument("--reason")
    x.add_argument("--registry")
    x.add_argument(
        "--registry-action",
        choices=["verify", "list", "search", "show", "install", "sign"],
    )
    x.add_argument("--version")
    x.add_argument("--query")
    x.add_argument("--index-file")
    x.set_defaults(func=cmd_extension)

    x = sub.add_parser("deploy")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--environment")
    x.add_argument("--action", default="status", choices=["status", "approve", "run", "revoke"])
    x.add_argument("--reviewer")
    x.add_argument("--approval")
    x.add_argument("--ttl", type=int)
    x.set_defaults(func=cmd_deploy)

    x = sub.add_parser("github")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--action", default="status", choices=["status", "setup", "sync", "publish"])
    x.add_argument("--dry-run", action="store_true")
    x.add_argument("--public", action="store_true")
    x.add_argument("--no-push", action="store_true")
    x.add_argument("--message")
    x.add_argument("--version")
    x.add_argument("--notes")
    x.set_defaults(func=cmd_github)

    x = sub.add_parser("policy")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--step")
    x.add_argument(
        "--kind",
        default="research",
        choices=[
            "research",
            "artifacts",
            "implementation",
            "verification",
            "repository",
            "ci",
            "publish",
            "deploy",
        ],
    )
    x.set_defaults(func=cmd_policy)

    x = sub.add_parser("stack")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--action", default="detect", choices=["detect", "baseline"])
    x.set_defaults(func=cmd_stack)

    x = sub.add_parser("desktop")
    x.add_argument("project", nargs="?")
    x.add_argument("--project", dest="project_flag")
    x.add_argument("--port", type=int, default=0)
    x.add_argument("--check", action="store_true")
    x.set_defaults(func=cmd_desktop)

    x = sub.add_parser("validate")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--changed", action="append")
    x.add_argument("--test", action="append")
    x.add_argument("--full", action="store_true")
    x.add_argument("--record", action="store_true")
    cache_group = x.add_mutually_exclusive_group()
    cache_group.add_argument("--use-cache", action="store_true")
    cache_group.add_argument("--no-cache", action="store_true")
    x.set_defaults(func=cmd_validate)

    x = sub.add_parser("invariant")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--rules")
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_invariant)

    x = sub.add_parser("context")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="graph",
        choices=[
            "graph",
            "find",
            "impact",
            "test-plan",
            "docs",
            "decision",
            "handoff",
            "brief",
            "index",
        ],
    )
    x.add_argument("--query")
    x.add_argument("--target", action="append")
    x.add_argument("--changed", action="append")
    x.add_argument("--test", action="append")
    x.add_argument("--step")
    x.add_argument("--depth", type=int, default=3)
    x.add_argument("--limit", type=int, default=20)
    x.add_argument("--write", action="store_true")
    x.set_defaults(func=cmd_context)

    x = sub.add_parser("incident")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        required=True,
        choices=[
            "open",
            "update",
            "investigate",
            "mitigate",
            "resolve",
            "close",
            "reopen",
            "postmortem",
            "action-add",
            "action-update",
            "list",
            "show",
            "audit",
        ],
    )
    x.add_argument("--incident")
    x.add_argument("--title")
    x.add_argument("--severity")
    x.add_argument("--owner")
    x.add_argument("--impact")
    x.add_argument("--summary")
    x.add_argument("--environment")
    x.add_argument("--stage")
    x.add_argument("--service", action="append")
    x.add_argument("--deployment")
    x.add_argument("--note")
    x.add_argument("--root-cause")
    x.add_argument("--factor", action="append")
    x.add_argument("--lesson", action="append")
    x.add_argument("--author")
    x.add_argument("--actor")
    x.add_argument("--finalize", action="store_true")
    x.add_argument("--item")
    x.add_argument("--status")
    x.add_argument("--due")
    x.add_argument("--waiver-reason")
    x.set_defaults(func=cmd_incident)

    x = sub.add_parser("gateway")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="status",
        choices=["status", "models", "spend", "complete", "chat"],
    )
    x.add_argument("--model")
    x.add_argument("--prompt")
    x.add_argument("--prompt-file")
    x.add_argument("--messages-file")
    x.add_argument("--system")
    x.add_argument("--max-tokens", type=int)
    x.add_argument("--temperature", type=float)
    x.add_argument("--stage")
    x.set_defaults(func=cmd_gateway)

    x = sub.add_parser("cache")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="status",
        choices=[
            "status",
            "list",
            "inspect",
            "verify",
            "prune",
            "clear",
            "put",
            "get",
            "push",
            "pull",
        ],
    )
    x.add_argument("--namespace")
    x.add_argument("--label")
    x.add_argument("--key")
    x.add_argument("--file")
    x.add_argument("--output")
    x.add_argument("--all", action="store_true")
    x.add_argument("--yes", action="store_true")
    x.set_defaults(func=cmd_cache)

    x = sub.add_parser("wizard")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="status",
        choices=[
            "status",
            "catalog",
            "add",
            "runbook",
            "start",
            "configure",
            "complete",
            "skip",
            "block",
            "audit",
        ],
    )
    x.add_argument("--step")
    x.add_argument("--template")
    x.add_argument("--id")
    x.add_argument("--title")
    x.add_argument("--category")
    x.add_argument("--description")
    x.add_argument("--why-human")
    x.add_argument("--runbook-line", action="append")
    x.add_argument("--env", action="append")
    x.add_argument("--file", action="append")
    x.add_argument("--stage", action="append")
    x.add_argument("--reason")
    x.add_argument("--reviewer")
    x.set_defaults(func=cmd_wizard)

    x = sub.add_parser("workspace")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="check",
        choices=["graph", "check", "impact", "brief", "order"],
    )
    x.add_argument("--target", action="append")
    x.add_argument("--changed", action="append")
    x.add_argument("--stage")
    x.add_argument("--depth", type=int, default=3)
    x.add_argument("--limit", type=int, default=20)
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_workspace)

    x = sub.add_parser("security")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument(
        "--control",
        action="append",
        choices=["secret", "sast", "sca", "licence", "license", "iac"],
    )
    x.add_argument("--secret", action="store_true")
    x.add_argument("--sast", action="store_true")
    x.add_argument("--sca", action="store_true")
    x.add_argument("--licence", "--license", dest="licence", action="store_true")
    x.add_argument("--iac", action="store_true")
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_security)

    x = sub.add_parser("mutation")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_mutation)

    x = sub.add_parser("contract")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--spec", action="append")
    x.add_argument("--url")
    x.add_argument("--start-command")
    x.add_argument("--spec-url")
    x.add_argument("--static-only", action="store_true")
    x.add_argument("--timeout", type=int)
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_contract)

    x = sub.add_parser("supply-chain")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--timeout", type=int, default=1800)
    x.add_argument("--skip-tests", action="store_true")
    x.add_argument("--record", action="store_true")
    x.add_argument("--verify", action="store_true")
    x.set_defaults(func=cmd_supply_chain)

    x = sub.add_parser("browser")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--url")
    x.add_argument("--start-command")
    x.add_argument("--journey")
    x.add_argument("--timeout", type=int, default=45)
    x.add_argument("--no-start", action="store_true")
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_browser)

    x = sub.add_parser("accessibility")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--rules")
    x.add_argument("--url")
    x.add_argument("--start-command")
    x.add_argument("--journey")
    x.add_argument("--timeout", type=int)
    x.add_argument("--fail-on", action="append", choices=list(accessibility.IMPACTS))
    x.add_argument("--max-nodes", type=int)
    x.add_argument("--exclude", action="append")
    x.add_argument("--no-start", action="store_true")
    x.add_argument("--disable", action="store_true")
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_accessibility)

    x = sub.add_parser("performance")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument("--stage")
    x.add_argument("--rules")
    x.add_argument("--url")
    x.add_argument("--start-command")
    x.add_argument("--request-path", dest="request_path", action="append")
    x.add_argument("--requests", type=int)
    x.add_argument("--concurrency", type=int)
    x.add_argument("--timeout", type=int)
    x.add_argument("--startup-timeout", type=int)
    x.add_argument("--p95-ms", type=float)
    x.add_argument("--error-rate", type=float)
    x.add_argument("--no-start", action="store_true")
    x.add_argument("--disable", action="store_true")
    x.add_argument("--record", action="store_true")
    x.set_defaults(func=cmd_performance)

    x = sub.add_parser("artifact")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action", required=True, choices=["list", "audit", "scaffold", "add", "approve"]
    )
    x.add_argument("--stage")
    x.add_argument("--key")
    x.add_argument("--file")
    x.add_argument("--title")
    x.add_argument("--artifact")
    x.add_argument("--reviewer")
    x.add_argument("--complete", action="store_true")
    x.add_argument("--register", action="store_true")
    x.add_argument("--approve", action="store_true")
    x.add_argument("--draft", action="store_true")
    cache_group = x.add_mutually_exclusive_group()
    cache_group.add_argument("--use-cache", action="store_true")
    cache_group.add_argument("--no-cache", action="store_true")
    x.set_defaults(func=cmd_artifact)

    x = sub.add_parser("upgrade")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.set_defaults(func=cmd_upgrade)

    x = sub.add_parser("menu")

    x.set_defaults(func=cmd_menu)

    x = sub.add_parser("session")
    x.add_argument("project", nargs="?")
    x.add_argument("--path")
    x.add_argument(
        "--action",
        default="home",
        choices=["home", "project", "projects", "welcome", "features", "feature"],
    )
    x.add_argument("--feature")
    x.add_argument("--category")
    x.set_defaults(func=cmd_session)

    return p


def main() -> int:

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = parser().parse_args()

    config = load_config()

    try:
        result = args.func(args, config)

        text = None
        if not args.json and args.func is cmd_run and getattr(args, "action", None) == "next":
            data = result.get("card") if isinstance(result, dict) else None
            text = card.render(data) if data else str(result.get("message") or result)
        if not args.json and args.func is cmd_review:
            renderer = card.render_diff if args.view == "diff" else card.render_evidence
            text = renderer(result)
        if not args.json and args.func is cmd_telemetry:
            text = telemetry.render(result)
        if not args.json and args.func is cmd_portfolio:
            text = telemetry.render_portfolio(result)
        if not args.json and args.func is cmd_router:
            if args.action == "route":
                primary = result.get("primary") or {}
                text = (
                    f"route {args.kind or 'implementation'}: "
                    f"{primary.get('selector', 'executor default')} "
                    f"with {max(0, len(result.get('models') or []) - 1)} fallback(s)"
                )
            else:
                text = router.render(result)
        if not args.json and args.func is cmd_gateway:
            text = gateway.render(result, args.action)
        if not args.json and args.func is cmd_cache:
            text = cache.render(result, args.action)
        if not args.json and args.func is cmd_journal:
            text = journal.render(result, args.action)
        if not args.json and args.func is cmd_session:
            text = session.render(result)
        if not args.json and args.func is cmd_extension and args.action in ("trust", "registry"):
            text = plugin_trust.render(result, args.action)
        if not args.json and args.func is cmd_wizard:
            text = wizard.render(result, args.action)
        if not args.json and args.func is cmd_workspace:
            text = workspace.render(result, args.action)
        if not args.json and args.func is cmd_compress:
            stats = result.get("stats") or {}
            text = (
                f"compressed to {result.get('path')}: {stats.get('original_chars')} -> "
                f"{stats.get('compressed_chars')} chars, "
                f"{stats.get('fatal_preserved') or 0}/{stats.get('fatal_lines') or 0} fatal lines kept"
            )
        if not args.json and args.func is cmd_skill:
            if args.action == "build":
                text = f"built {result.get('count', 0)} stage skills under {result.get('root')}"
            elif args.action == "eval":
                totals = result.get("totals") or {}
                text = (
                    f"skill evaluation: {totals.get('skills', 0)}/{totals.get('stages', 0)} skills, "
                    f"{totals.get('golden_cases', 0)} golden cases - "
                    f"{'passed' if result.get('ok') else 'failed'}"
                )
            else:
                text = (
                    f"{result.get('count', 0)} stage skills under {result.get('root')} - "
                    f"{'valid' if result.get('ok') else 'invalid'}"
                )
        if not args.json and args.func is cmd_eval:
            if args.eval_action == "list":
                text = f"{result.get('count', 0)} golden cases under {result.get('root')}"
            else:
                text = eval_engine.render(result)

        emit(result, args.json, text)

        if (
            args.func is cmd_eval
            and args.eval_action == "gate"
            and not result.get("ok")
            and not args.allow_regression
        ):
            return 2
        if args.func is cmd_invariant and not result.get("ok"):
            return 2
        if args.func is cmd_context and args.action == "impact" and not result.get("ok"):
            return 2
        if args.func is cmd_verify and not result.get("ok"):
            return 2
        if (
            args.func is cmd_workspace
            and args.action in ("check", "graph", "order")
            and not result.get("ok")
        ):
            return 2
        if args.func is cmd_incident and args.action == "audit" and not result.get("ok"):
            return 2
        if args.func is cmd_wizard and args.action == "audit" and not result.get("ok"):
            return 2
        if args.func is cmd_journal and args.action == "verify" and not result.get("ok"):
            return 2
        if (
            args.func is cmd_cache
            and args.action in ("verify", "inspect", "push", "pull")
            and not result.get("ok")
        ):
            return 2
        if (
            args.func is cmd_gateway
            and args.action in ("complete", "chat")
            and not result.get("ok")
        ):
            return 2
        if (
            args.func is cmd_gateway
            and args.action == "models"
            and result.get("configured")
            and not result.get("ok")
        ):
            return 2
        if args.func is cmd_brownfield and not result.get("ok"):
            return 2
        if args.func is cmd_skill and args.action in ("validate", "eval") and not result.get("ok"):
            return 2
        if args.func is cmd_router and args.action == "route" and not result.get("ok"):
            return 2
        return 0

    except ForgeError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc), "code": exc.code}, indent=2))

        else:
            print(f"forge: {exc}", file=sys.stderr)

        return 2

    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
