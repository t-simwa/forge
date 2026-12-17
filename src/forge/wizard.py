from __future__ import annotations

import contextlib
import getpass
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .core import ForgeError, now, write_json
from .lifecycle import STAGE_BY_ID

MANIFEST_FILES = ("human-steps.json", ".forge/human-steps.json")
ROOT = Path(".forge") / "wizard"
ENV_FILE = ".env.local"
CATEGORIES = ("credentials", "infrastructure")
STATUSES = ("pending", "in_progress", "completed", "skipped", "blocked")
MANIFEST_KEYS = {"schema_version", "steps"}
STEP_KEYS = {
    "id",
    "template",
    "title",
    "category",
    "description",
    "why_human",
    "runbook",
    "env",
    "files",
    "stages",
}
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
STEP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

CATALOG: list[dict[str, Any]] = [
    {
        "id": "github-auth",
        "title": "GitHub access token",
        "category": "credentials",
        "why_human": "Only a human should create or grant repository tokens; agents must never see the value.",
        "description": "Create a scoped GitHub token or sign in through the GitHub CLI outside the agent session.",
        "env": ["GITHUB_TOKEN"],
        "files": [],
        "stages": ["repository", "release"],
        "runbook": [
            "Open GitHub Settings > Developer settings > Personal access tokens in your browser.",
            "Create a fine-grained token limited to the project repository with contents and pull-request access.",
            "Do not paste the token into an agent prompt, chat, issue or commit.",
            "Run `forge wizard <project> --action configure --step github-auth` in your own terminal to enter it with hidden input.",
        ],
    },
    {
        "id": "cloud-credentials",
        "title": "Cloud provider credentials",
        "category": "infrastructure",
        "why_human": "Only a human should create cloud identities, grant billing or production permissions and hold the keys.",
        "description": "Provision a least-privilege cloud identity and access key in the provider console.",
        "env": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        "files": [],
        "stages": ["production", "release", "operate"],
        "runbook": [
            "Sign in to the cloud provider console and create a dedicated deployment identity.",
            "Grant only the permissions the project needs for the target environment; avoid administrator keys.",
            "Create a scoped access key and enable MFA on the human account that owns it.",
            "Enter the key values with the Forge wizard in your own terminal; never place them in prompts or commits.",
        ],
    },
    {
        "id": "deployment-target",
        "title": "Deployment target access",
        "category": "credentials",
        "why_human": "Production deployment credentials are granted by a human and must stay out of agent context.",
        "description": "Provision the token or account the deployment adapter uses to reach the target environment.",
        "env": ["FORGE_DEPLOY_TOKEN"],
        "files": [],
        "stages": ["release", "operate"],
        "runbook": [
            "Create a deployment token or service account for the target environment in the provider console.",
            "Scope it to the specific application and environment.",
            "Store the value through the local wizard or your external secret manager.",
            "Record the deployment target configuration without writing the secret into project files.",
        ],
    },
    {
        "id": "domain-dns",
        "title": "Domain and DNS control",
        "category": "infrastructure",
        "why_human": "Domain ownership, DNS delegation and registrar changes require the account owner.",
        "description": "Point the project domain at the hosting target and provision DNS API access.",
        "env": ["DNS_API_TOKEN"],
        "files": [],
        "stages": ["production", "release", "operate"],
        "runbook": [
            "Sign in to the domain registrar or DNS provider as the account owner.",
            "Create or delegate the DNS zone for the production domain.",
            "Add the records required by the hosting target and verify propagation.",
            "Create a scoped DNS API token only if automated certificate or DNS updates are needed.",
        ],
    },
    {
        "id": "database",
        "title": "Production database credentials",
        "category": "credentials",
        "why_human": "Database administrators or account owners must create production credentials and approve access.",
        "description": "Provision the production database role and connection string outside the agent session.",
        "env": ["DATABASE_URL"],
        "files": [],
        "stages": ["production", "operate"],
        "runbook": [
            "Create a dedicated application role with the minimum schema permissions.",
            "Enable backups, TLS and network restrictions for the production database.",
            "Copy the connection string directly into the local wizard; never place it in code, tests or prompts.",
            "Run a migration rehearsal after the credentials are configured.",
        ],
    },
    {
        "id": "payment-provider",
        "title": "Payment provider credentials",
        "category": "credentials",
        "why_human": "Payment accounts, KYC and webhook secrets require the business owner and must never be exposed to an agent.",
        "description": "Create payment provider API keys and webhook signing secrets in the provider dashboard.",
        "env": ["PAYMENT_API_KEY", "PAYMENT_WEBHOOK_SECRET"],
        "files": [],
        "stages": ["production", "operate"],
        "runbook": [
            "Sign in to the payment provider dashboard as the business owner.",
            "Complete any required verification and create restricted API keys for the environment.",
            "Register the webhook endpoint and copy the signing secret.",
            "Enter both values with the wizard in your own terminal and keep test keys separate from live keys.",
        ],
    },
    {
        "id": "messaging-oauth",
        "title": "Messaging and OAuth secrets",
        "category": "credentials",
        "why_human": "OAuth clients, messaging senders and their secrets are owned by a human administrator.",
        "description": "Create OAuth client secrets and messaging provider API keys in the provider consoles.",
        "env": ["OAUTH_CLIENT_SECRET", "MESSAGING_API_KEY"],
        "files": [],
        "stages": ["production", "operate"],
        "runbook": [
            "Create an OAuth application with the exact redirect URIs for the environment.",
            "Create a scoped messaging API key or sender credential.",
            "Register callback URLs in the provider consoles and verify ownership.",
            "Enter the secrets through the hidden local wizard prompt.",
        ],
    },
]

_BUILTIN = {row["id"]: row for row in CATALOG}


def manifest_path(project: dict[str, Any]) -> Path | None:
    root = Path(project["root"])
    for relative in MANIFEST_FILES:
        candidate = root / relative
        if candidate.is_file():
            return candidate
    return None


def _state(project: dict[str, Any]) -> dict[str, Any]:
    state = project.setdefault("wizard", {})
    if not isinstance(state, dict):
        raise ForgeError("project wizard state is corrupt", "wizard_state")
    state.setdefault("schema_version", 1)
    steps = state.setdefault("steps", [])
    if not isinstance(steps, list):
        raise ForgeError("project wizard steps state is corrupt", "wizard_state")
    return state


def _text(value: Any) -> str:
    return str(value or "").strip()


def _string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ForgeError(f"{field} must be a list of strings", "wizard_manifest")
    return [item.strip() for item in value if item.strip()]


def _env_names(value: Any) -> list[str]:
    names = _string_list(value, "env")
    seen: set[str] = set()
    for name in names:
        if not ENV_NAME.match(name):
            raise ForgeError(f"invalid environment variable name: {name}", "wizard_manifest")
        if name in seen:
            raise ForgeError(f"duplicate environment variable name: {name}", "wizard_manifest")
        seen.add(name)
    return names


def _files(project: dict[str, Any], value: Any) -> list[str]:
    files = _string_list(value, "files")
    root = Path(project["root"]).resolve()
    result: list[str] = []
    for name in files:
        text = name.replace("\\", "/")
        if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or "\x00" in text:
            raise ForgeError(f"required file path must be relative: {name}", "wizard_manifest")
        path = (root / text).resolve()
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError as exc:
            raise ForgeError(
                f"required file path must stay inside the project: {name}",
                "wizard_manifest",
            ) from exc
        if relative not in result:
            result.append(relative)
    return result


def _stages(value: Any, field: str = "stages") -> list[str]:
    rows = _string_list(value, field)
    if not rows:
        raise ForgeError("stages must contain at least one stage", "wizard_manifest")
    result: list[str] = []
    for stage in rows:
        if stage not in STAGE_BY_ID:
            raise ForgeError(f"unknown stage: {stage}", "wizard_manifest")
        if stage not in result:
            result.append(stage)
    return result


def _runbook_lines(value: Any) -> list[str]:
    return _string_list(value, "runbook")


def _definition(
    project: dict[str, Any],
    entry: dict[str, Any],
    index: int,
    *,
    default_stage: str | None = None,
) -> dict[str, Any]:
    for key in sorted(set(entry) - STEP_KEYS):
        raise ForgeError(f"wizard step {index + 1}: unknown setting: {key}", "wizard_manifest")
    template = entry.get("template")
    if template is not None:
        if not isinstance(template, str) or template not in _BUILTIN:
            raise ForgeError(
                f"wizard step {index + 1}: unknown template: {template}",
                "wizard_manifest",
            )
        base = _BUILTIN[template]
    else:
        base = {}
    step_id = entry.get("id") or base.get("id")
    if not isinstance(step_id, str) or not STEP_ID.match(step_id):
        raise ForgeError(
            f"wizard step {index + 1}: id is required and must be a safe identifier",
            "wizard_manifest",
        )
    title = entry.get("title") if entry.get("title") is not None else base.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ForgeError(f"wizard step {step_id}: title is required", "wizard_manifest")
    category = (
        entry.get("category")
        if entry.get("category") is not None
        else base.get("category") or "credentials"
    )
    if category not in CATEGORIES:
        raise ForgeError(
            f"wizard step {step_id}: category must be credentials or infrastructure",
            "wizard_manifest",
        )
    raw_stages = entry.get("stages") if entry.get("stages") is not None else base.get("stages")
    if raw_stages is None:
        if default_stage is None:
            raise ForgeError(f"wizard step {step_id}: stages is required", "wizard_manifest")
        raw_stages = [default_stage]
    stages = _stages(raw_stages)
    env = _env_names(entry.get("env") if entry.get("env") is not None else base.get("env", []))
    files = _files(
        project, entry.get("files") if entry.get("files") is not None else base.get("files", [])
    )
    runbook = _runbook_lines(
        entry.get("runbook") if entry.get("runbook") is not None else base.get("runbook", [])
    )
    return {
        "id": step_id,
        "template": template,
        "title": title.strip(),
        "category": category,
        "description": _text(
            entry.get("description")
            if entry.get("description") is not None
            else base.get("description")
        ),
        "why_human": _text(
            entry.get("why_human") if entry.get("why_human") is not None else base.get("why_human")
        ),
        "runbook": runbook,
        "env": env,
        "files": files,
        "stages": stages,
    }


def _manifest_definitions(project: dict[str, Any]) -> list[dict[str, Any]]:
    path = manifest_path(project)
    if path is None:
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ForgeError(f"invalid human-steps manifest: {exc}", "wizard_manifest") from exc
    if not isinstance(data, dict):
        raise ForgeError("human-steps manifest must be a JSON object", "wizard_manifest")
    for key in sorted(set(data) - MANIFEST_KEYS):
        raise ForgeError(f"human-steps manifest: unknown setting: {key}", "wizard_manifest")
    if data.get("schema_version", 1) != 1:
        raise ForgeError("human-steps manifest: schema_version must be 1", "wizard_manifest")
    raw = data.get("steps", [])
    if not isinstance(raw, list):
        raise ForgeError("human-steps manifest: steps must be a list", "wizard_manifest")
    definitions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ForgeError(f"wizard step {index + 1} must be an object", "wizard_manifest")
        definition = _definition(project, entry, index)
        if definition["id"] in seen:
            raise ForgeError(f"duplicate wizard step id: {definition['id']}", "wizard_manifest")
        seen.add(definition["id"])
        definitions.append(definition)
    return definitions


def _history(step: dict[str, Any], actor: str, action: str, detail: str = "") -> None:
    step.setdefault("history", []).append(
        {"at": now(), "actor": actor, "action": action, "detail": detail}
    )


def _new_step(definition: dict[str, Any], source: str) -> dict[str, Any]:
    stamp = now()
    step: dict[str, Any] = {
        "schema_version": 1,
        **definition,
        "source": source,
        "status": "pending",
        "created_at": stamp,
        "updated_at": stamp,
        "started_at": None,
        "completed_at": None,
        "completed_by": None,
        "skipped_at": None,
        "skip_reason": None,
        "blocked_at": None,
        "blocked_reason": None,
        "last_checked_at": None,
        "checks": {},
        "history": [],
    }
    _history(step, "system", "created", f"source: {source}")
    return step


def sync_steps(project: dict[str, Any]) -> list[dict[str, Any]]:
    path = manifest_path(project)
    existing_state = project.get("wizard")
    if path is None and not isinstance(existing_state, dict):
        return []
    state = _state(project)
    steps: list[dict[str, Any]] = state["steps"]
    definitions = _manifest_definitions(project)
    by_id = {row.get("id"): row for row in steps if isinstance(row, dict)}
    manifest_ids = {item["id"] for item in definitions}
    changed = False
    for definition in definitions:
        existing = by_id.get(definition["id"])
        if existing is None:
            row = _new_step(definition, "manifest")
            steps.append(row)
            by_id[definition["id"]] = row
            changed = True
            continue
        fields = (
            "template",
            "title",
            "category",
            "description",
            "why_human",
            "runbook",
            "env",
            "files",
            "stages",
        )
        updated_fields = [name for name in fields if existing.get(name) != definition[name]]
        if updated_fields or existing.get("source") != "manifest":
            for name in fields:
                existing[name] = definition[name]
            existing["source"] = "manifest"
            existing["updated_at"] = now()
            _history(
                existing,
                "system",
                "manifest_updated",
                "changed: " + ", ".join(updated_fields)
                if updated_fields
                else "adopted by manifest",
            )
            changed = True
    removed = [
        row.get("id")
        for row in steps
        if isinstance(row, dict)
        and row.get("source") == "manifest"
        and row.get("id") not in manifest_ids
    ]
    if removed:
        state["steps"] = [
            row for row in steps if not (isinstance(row, dict) and row.get("id") in removed)
        ]
        changed = True
    _ = changed
    return [row for row in state["steps"] if isinstance(row, dict)]


def _find(project: dict[str, Any], step_id: str) -> dict[str, Any]:
    for row in sync_steps(project):
        if row.get("id") == step_id:
            return row
    raise ForgeError(f"unknown wizard step: {step_id}", "wizard_step")


def _parse_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _dotenv_ignored(root: Path) -> bool:
    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        return False
    try:
        lines = gitignore.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    patterns = {
        line.strip().lstrip("/")
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    }
    return bool(patterns & {ENV_FILE, ".env.*", ".env*", "**/.env*"})


def _ensure_gitignore(root: Path) -> bool:
    if _dotenv_ignored(root):
        return False
    gitignore = root / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    gitignore.write_text(existing + prefix + ENV_FILE + "\n", encoding="utf-8")
    return True


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _write_dotenv(root: Path, values: dict[str, str]) -> bool:
    gitignore_updated = _ensure_gitignore(root)
    path = root / ENV_FILE
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    names = set(values)
    kept: list[str] = []
    replaced: set[str] = set()
    for line in lines:
        stripped = line.strip()
        target = stripped
        if target.startswith("export "):
            target = target[len("export ") :].strip()
        if "=" in target and not target.startswith("#"):
            key = target.split("=", 1)[0].strip()
            if key in names:
                if key not in replaced:
                    kept.append(f"{key}={_quote(values[key])}")
                    replaced.add(key)
                continue
        kept.append(line)
    for key in values:
        if key not in replaced:
            kept.append(f"{key}={_quote(values[key])}")
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return gitignore_updated


def _value_present(value: str | None) -> bool:
    return bool(value and value.strip())


def _checks(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    root = Path(project["root"])
    dotenv_path = root / ENV_FILE
    dotenv = _parse_dotenv(dotenv_path)
    env_checks: dict[str, bool] = {}
    for name in step.get("env") or []:
        env_checks[name] = _value_present(os.environ.get(name)) or _value_present(dotenv.get(name))
    file_checks: dict[str, bool] = {}
    for name in step.get("files") or []:
        path = (root / name).resolve()
        file_checks[name] = path.exists()
    manual = not env_checks and not file_checks
    return {
        "env": env_checks,
        "files": file_checks,
        "presence_ok": all(env_checks.values()) and all(file_checks.values()),
        "manual_required": manual,
        "dotenv_present": dotenv_path.is_file(),
        "dotenv_ignored": True if not dotenv_path.is_file() else _dotenv_ignored(root),
    }


def _summary(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    checks = _checks(project, step)
    return {
        "id": step.get("id"),
        "template": step.get("template"),
        "title": step.get("title"),
        "category": step.get("category"),
        "why_human": step.get("why_human"),
        "description": step.get("description"),
        "env": list(step.get("env") or []),
        "files": list(step.get("files") or []),
        "stages": list(step.get("stages") or []),
        "runbook": list(step.get("runbook") or []),
        "source": step.get("source"),
        "status": step.get("status"),
        "created_at": step.get("created_at"),
        "updated_at": step.get("updated_at"),
        "started_at": step.get("started_at"),
        "completed_at": step.get("completed_at"),
        "completed_by": step.get("completed_by"),
        "skipped_at": step.get("skipped_at"),
        "skip_reason": step.get("skip_reason"),
        "blocked_at": step.get("blocked_at"),
        "blocked_reason": step.get("blocked_reason"),
        "last_checked_at": step.get("last_checked_at"),
        "checks": checks,
        "_checks_ok": bool(checks["presence_ok"]),
    }


def _public_summary(project: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    data = _summary(project, step)
    data.pop("_checks_ok", None)
    return data


def add_step(
    project: dict[str, Any],
    *,
    template: str | None = None,
    step_id: str | None = None,
    title: str | None = None,
    category: str | None = None,
    description: str | None = None,
    why_human: str | None = None,
    runbook: list[str] | None = None,
    env: list[str] | None = None,
    files: list[str] | None = None,
    stages: list[str] | None = None,
) -> dict[str, Any]:
    sync_steps(project)
    if template is not None and template not in _BUILTIN:
        raise ForgeError(f"unknown wizard template: {template}", "wizard_template")
    entry: dict[str, Any] = {}
    if template:
        entry["template"] = template
        entry["id"] = step_id or template
    else:
        entry["id"] = step_id
    if title is not None:
        entry["title"] = title
    if category is not None:
        entry["category"] = category
    if description is not None:
        entry["description"] = description
    if why_human is not None:
        entry["why_human"] = why_human
    if runbook is not None:
        entry["runbook"] = runbook
    if env is not None:
        entry["env"] = env
    if files is not None:
        entry["files"] = files
    if stages is not None:
        entry["stages"] = stages
    definition = _definition(
        project,
        entry,
        0,
        default_stage=project.get("current_stage") or "operate",
    )
    if any(row.get("id") == definition["id"] for row in sync_steps(project)):
        raise ForgeError(f"wizard step already exists: {definition['id']}", "wizard_duplicate")
    source = "builtin" if template else "custom"
    step = _new_step(definition, source)
    _state(project)["steps"].append(step)
    return step


def start(project: dict[str, Any], step_id: str, reviewer: str | None = None) -> dict[str, Any]:
    step = _find(project, step_id)
    if step.get("status") == "completed":
        raise ForgeError("completed wizard step cannot be restarted", "wizard_state")
    step["status"] = "in_progress"
    if not step.get("started_at"):
        step["started_at"] = now()
    step["updated_at"] = now()
    _history(step, _text(reviewer) or "human", "started", "step started")
    return step


def configure(
    project: dict[str, Any],
    step_id: str,
    prompt_func: Callable[[str], str] | None = None,
    reviewer: str | None = None,
) -> dict[str, Any]:
    step = _find(project, step_id)
    if step.get("status") in ("completed", "skipped"):
        raise ForgeError(
            "configure requires a pending, in-progress or blocked step", "wizard_state"
        )
    root = Path(project["root"])
    dotenv_path = root / ENV_FILE
    dotenv = _parse_dotenv(dotenv_path)
    missing = [
        name
        for name in step.get("env") or []
        if not _value_present(os.environ.get(name)) and not _value_present(dotenv.get(name))
    ]
    captured: list[str] = []
    gitignore_updated = False
    if missing:
        prompt = prompt_func or getpass.getpass
        updates: dict[str, str] = {}
        for name in missing:
            value = prompt(f"{name} (hidden): ")
            if not isinstance(value, str) or not value:
                raise ForgeError(f"no value entered for {name}", "wizard_secret")
            if "\n" in value or "\r" in value or "\x00" in value:
                raise ForgeError(
                    f"value for {name} must be a single line without NUL bytes",
                    "wizard_secret",
                )
            updates[name] = value
        gitignore_updated = _write_dotenv(root, updates)
        captured = list(updates)
    step["status"] = "in_progress"
    if not step.get("started_at"):
        step["started_at"] = now()
    step["blocked_at"] = None
    step["blocked_reason"] = None
    step["checks"] = _checks(project, step)
    step["last_checked_at"] = now()
    step["updated_at"] = now()
    _history(
        step,
        _text(reviewer) or "human",
        "configured",
        f"captured {len(captured)} variable(s)" if captured else "configuration verified",
    )
    return {
        "step": step,
        "captured": captured,
        "env_file": ENV_FILE if captured else None,
        "gitignore_updated": gitignore_updated,
    }


def complete(project: dict[str, Any], step_id: str, reviewer: str) -> dict[str, Any]:
    actor = _text(reviewer)
    if not actor:
        raise ForgeError("completing a human step requires --reviewer", "wizard_reviewer")
    step = _find(project, step_id)
    checks = _checks(project, step)
    if not checks["presence_ok"]:
        missing = [
            *[name for name, ok in checks["env"].items() if not ok],
            *[name for name, ok in checks["files"].items() if not ok],
        ]
        raise ForgeError(
            "required credential values or files are missing: " + ", ".join(missing),
            "wizard_checks",
        )
    gitignore_updated = False
    if checks["dotenv_present"] and not checks["dotenv_ignored"]:
        gitignore_updated = _ensure_gitignore(Path(project["root"]))
    step["status"] = "completed"
    step["completed_at"] = now()
    step["completed_by"] = actor
    step["skipped_at"] = None
    step["skip_reason"] = None
    step["blocked_at"] = None
    step["blocked_reason"] = None
    step["checks"] = checks
    step["last_checked_at"] = now()
    step["updated_at"] = now()
    detail = (
        "manual acknowledgement"
        if checks["manual_required"]
        else "credential and file checks passed"
    )
    _history(step, actor, "completed", detail)
    return {"step": step, "gitignore_updated": gitignore_updated}


def skip(project: dict[str, Any], step_id: str, reviewer: str, reason: str) -> dict[str, Any]:
    actor = _text(reviewer)
    why = _text(reason)
    if not actor:
        raise ForgeError("skipping a human step requires --reviewer", "wizard_reviewer")
    if not why:
        raise ForgeError("skipping a human step requires --reason", "wizard_reason")
    step = _find(project, step_id)
    step["status"] = "skipped"
    step["skipped_at"] = now()
    step["skip_reason"] = why
    step["updated_at"] = now()
    _history(step, actor, "skipped", why)
    return step


def block(project: dict[str, Any], step_id: str, reviewer: str, reason: str) -> dict[str, Any]:
    actor = _text(reviewer)
    why = _text(reason)
    if not actor:
        raise ForgeError("blocking a human step requires --reviewer", "wizard_reviewer")
    if not why:
        raise ForgeError("blocking a human step requires --reason", "wizard_reason")
    step = _find(project, step_id)
    step["status"] = "blocked"
    step["blocked_at"] = now()
    step["blocked_reason"] = why
    step["updated_at"] = now()
    _history(step, actor, "blocked", why)
    return step


def step_summary(project: dict[str, Any], step_id: str) -> dict[str, Any]:
    return _public_summary(project, _find(project, step_id))


def catalog(project: dict[str, Any] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ok": True,
        "built_in": CATALOG,
        "manifest_path": None,
        "manifest_steps": [],
    }
    if project is not None:
        path = manifest_path(project)
        data["manifest_path"] = str(path) if path else None
        data["manifest_steps"] = _manifest_definitions(project)
    return data


def runbook(project: dict[str, Any], step_id: str | None = None) -> dict[str, Any]:
    steps = sync_steps(project)
    if step_id:
        selected = [row for row in steps if row.get("id") == step_id]
        if not selected:
            raise ForgeError(f"unknown wizard step: {step_id}", "wizard_step")
    else:
        selected = steps
    project_ref = project.get("slug") or project.get("name") or "<project>"
    blocks: list[str] = []
    summaries: list[dict[str, Any]] = []
    for step in selected:
        summary = _public_summary(project, step)
        summaries.append(summary)
        lines = [
            f"## Human-only step: {summary['title']} (`{summary['id']}`)",
            "",
            f"- Category: {summary['category']}",
            f"- Status: {summary['status']}",
            f"- Required stages: {', '.join(summary['stages']) or 'none'}",
            f"- Why human-only: {summary['why_human'] or 'sensitive human action'}",
            "- Required environment variables: "
            + (", ".join(f"`{name}`" for name in summary["env"]) or "none"),
            "- Required files: " + (", ".join(f"`{name}`" for name in summary["files"]) or "none"),
            "",
            "### Runbook",
            "",
        ]
        if summary["runbook"]:
            lines.extend(f"{index}. {item}" for index, item in enumerate(summary["runbook"], 1))
        else:
            lines.append("1. Follow the project's documented human procedure.")
        lines += [
            "",
            "Never paste secret values into an agent prompt, chat or commit.",
            f"After the external setup, run `forge wizard {project_ref} --action configure --step {summary['id']}`",
            "in your own terminal to enter any missing values with hidden input, or set them in your",
            "environment / `.env.local`, then run:",
            "",
            f'`forge wizard {project_ref} --action complete --step {summary["id"]} --reviewer "<name>"`',
            "",
        ]
        blocks.append("\n".join(lines))
    return {
        "ok": True,
        "count": len(summaries),
        "steps": summaries,
        "markdown": "\n".join(blocks),
    }


def _audit_report(project: dict[str, Any], stage: str | None, write: bool) -> dict[str, Any]:
    try:
        steps = sync_steps(project)
    except ForgeError as exc:
        failed_report = {
            "schema_version": 1,
            "checked_at": now(),
            "ok": False,
            "stage": stage,
            "counts": {
                "total": 0,
                "required": 0,
                "pending": 0,
                "in_progress": 0,
                "completed": 0,
                "skipped": 0,
                "blocked": 0,
            },
            "blockers": [{"step": None, "code": "manifest", "message": str(exc)}],
            "warnings": [],
            "errors": [str(exc)],
            "steps": [],
        }
        if write:
            write_json(Path(project["root"]) / ROOT / "report.json", failed_report)
        return failed_report
    rows = [row for row in steps if stage is None or stage in (row.get("stages") or [])]
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    dotenv_path = Path(project["root"]) / ENV_FILE
    dotenv_present = dotenv_path.is_file()
    dotenv_ok = (not dotenv_present) or _dotenv_ignored(Path(project["root"]))
    if not dotenv_ok:
        blockers.append(
            {
                "step": None,
                "code": "secret_file_not_ignored",
                "message": ".env.local exists but is not listed in .gitignore",
            }
        )
    for step in rows:
        summary = _public_summary(project, step)
        summaries.append(summary)
        status = step.get("status")
        checks = summary["checks"]
        step_id = str(step.get("id"))
        if status == "completed":
            if not checks["presence_ok"]:
                missing = [
                    *[name for name, ok in checks["env"].items() if not ok],
                    *[name for name, ok in checks["files"].items() if not ok],
                ]
                blockers.append(
                    {
                        "step": step_id,
                        "code": "checks_failed",
                        "missing": missing,
                        "message": f"{step_id} is completed but missing: {', '.join(missing)}",
                    }
                )
        elif status == "skipped":
            if step.get("skip_reason"):
                warnings.append(
                    {
                        "step": step_id,
                        "code": "skipped",
                        "message": f"{step_id} skipped: {step['skip_reason']}",
                    }
                )
            else:
                blockers.append(
                    {
                        "step": step_id,
                        "code": "skip_reason_missing",
                        "message": f"{step_id} is skipped without a reason",
                    }
                )
        elif status == "blocked":
            blockers.append(
                {
                    "step": step_id,
                    "code": "blocked",
                    "message": f"{step_id} is blocked: {step.get('blocked_reason') or 'no reason'}",
                }
            )
        elif status in ("pending", "in_progress"):
            blockers.append(
                {
                    "step": step_id,
                    "code": str(status),
                    "message": f"{step_id} is {status}",
                }
            )
        else:
            blockers.append(
                {
                    "step": step_id,
                    "code": "invalid_status",
                    "message": f"{step_id} has an invalid status",
                }
            )
    counts = {
        "total": len(rows),
        "required": len(rows),
        "pending": sum(1 for row in rows if row.get("status") == "pending"),
        "in_progress": sum(1 for row in rows if row.get("status") == "in_progress"),
        "completed": sum(1 for row in rows if row.get("status") == "completed"),
        "skipped": sum(1 for row in rows if row.get("status") == "skipped"),
        "blocked": sum(1 for row in rows if row.get("status") == "blocked"),
    }
    report: dict[str, Any] = {
        "schema_version": 1,
        "checked_at": now(),
        "ok": not blockers,
        "stage": stage,
        "counts": counts,
        "blockers": blockers,
        "warnings": warnings,
        "errors": [],
        "steps": summaries,
    }
    if write:
        write_json(Path(project["root"]) / ROOT / "report.json", report)
    return report


def audit(project: dict[str, Any], stage: str | None = None, write: bool = False) -> dict[str, Any]:
    return _audit_report(project, stage, write)


def require(project: dict[str, Any], stage: str) -> dict[str, Any]:
    report = audit(project, stage)
    if not report["ok"]:
        raise ForgeError(
            "human-only steps blocked: "
            + "; ".join(str(item.get("message")) for item in report["blockers"]),
            "wizard_gate",
        )
    return report


def step_ready(project: dict[str, Any], step_id: str) -> bool:
    try:
        step = _find(project, step_id)
    except ForgeError:
        return False
    if step.get("status") == "skipped":
        return bool(step.get("skip_reason"))
    if step.get("status") != "completed":
        return False
    return bool(_checks(project, step)["presence_ok"])


def status(project: dict[str, Any]) -> dict[str, Any]:
    steps = sync_steps(project)
    report = _audit_report(project, None, False)
    return {
        "ok": True,
        "manifest_path": str(manifest_path(project) or ""),
        "counts": report["counts"],
        "blockers": report["blockers"],
        "warnings": report["warnings"],
        "steps": report["steps"],
        "catalog": CATALOG,
        "steps_total": len(steps),
    }


def summary(project: dict[str, Any]) -> dict[str, Any]:
    try:
        report = _audit_report(project, None, False)
    except ForgeError as exc:
        return {
            "ok": False,
            "counts": {},
            "blockers": [{"step": None, "code": "manifest", "message": str(exc)}],
            "pending": [],
        }
    return {
        "ok": report["ok"],
        "counts": report["counts"],
        "blockers": report["blockers"],
        "pending": [
            {
                "id": row["id"],
                "title": row["title"],
                "status": row["status"],
                "stages": row["stages"],
            }
            for row in report["steps"]
            if row["status"] in ("pending", "in_progress", "blocked")
        ],
    }


def render(result: dict[str, Any], action: str) -> str:
    if action == "runbook":
        return str(result.get("markdown") or "")
    if action == "catalog":
        lines = ["human-only wizard catalog:"]
        for row in result.get("built_in") or []:
            lines.append(
                f"- {row.get('id')}: {row.get('title')} "
                f"[{row.get('category')}] env={','.join(row.get('env') or []) or '-'} "
                f"stages={','.join(row.get('stages') or []) or '-'}"
            )
        for row in result.get("manifest_steps") or []:
            lines.append(
                f"- {row.get('id')}: {row.get('title')} (manifest) "
                f"stages={','.join(row.get('stages') or []) or '-'}"
            )
        if result.get("manifest_path"):
            lines.append(f"manifest: {result['manifest_path']}")
        return "\n".join(lines)
    if action in ("status", "audit"):
        counts = result.get("counts") or {}
        status = "pass" if result.get("ok", action == "status") else "fail"
        lines = [
            f"human-only wizard ({action}): {status}",
            f"- steps: {counts.get('total', 0)}; pending: {counts.get('pending', 0)}; "
            f"in progress: {counts.get('in_progress', 0)}; completed: {counts.get('completed', 0)}; "
            f"skipped: {counts.get('skipped', 0)}; blocked: {counts.get('blocked', 0)}",
        ]
        for row in result.get("steps") or []:
            checks = row.get("checks") or {}
            env_names = row.get("env") or []
            lines.append(
                f"- {row.get('id')} [{row.get('status')}]: {row.get('title')} "
                f"(stages={','.join(row.get('stages') or [])}; "
                f"env={','.join(env_names) or '-'}; files={','.join(row.get('files') or []) or '-'})"
            )
            if env_names:
                missing = [name for name, ok in (checks.get("env") or {}).items() if not ok]
                if missing:
                    lines.append("  missing env: " + ", ".join(missing))
        for row in result.get("blockers") or []:
            lines.append(f"- blocker [{row.get('code')}]: {row.get('message')}")
        for row in result.get("warnings") or []:
            lines.append(f"- warning [{row.get('code')}]: {row.get('message')}")
        return "\n".join(lines)
    step = result.get("step") or {}
    lines = [f"human-only wizard ({action}): {step.get('id')} [{step.get('status')}]"]
    if result.get("captured"):
        lines.append("- captured variables: " + ", ".join(result["captured"]))
    if result.get("env_file"):
        lines.append("- wrote hidden values to " + str(result["env_file"]))
    if result.get("gitignore_updated"):
        lines.append("- added .env.local to .gitignore")
    for row in result.get("evidence") or []:
        lines.append(f"- evidence: {row.get('id')} ({row.get('kind')})")
    return "\n".join(lines)


def record_evidence(
    project: dict[str, Any], step: dict[str, Any], action: str
) -> list[dict[str, Any]]:
    from .delivery import record_evidence as delivery_record

    summary_data = _public_summary(project, step)
    summary_data.pop("runbook", None)
    payload = {
        "command": f"forge wizard {action} {step['id']}",
        "cwd": project["root"],
        "exit_code": 0,
        "stdout": json.dumps(
            {
                "step": step["id"],
                "action": action,
                "status": step.get("status"),
                "env_names": summary_data.get("env"),
                "files": summary_data.get("files"),
                "env_checks": (summary_data.get("checks") or {}).get("env"),
                "file_checks": (summary_data.get("checks") or {}).get("files"),
                "completed_by": step.get("completed_by"),
                "reviewer": step.get("completed_by"),
            }
        ),
        "stderr": "",
        "artifact_hashes": [],
        "kind": "human-step",
    }
    entries: list[dict[str, Any]] = []
    stages = list(step.get("stages") or [])
    if not stages:
        stages = [str(project.get("current_stage") or "operate")]
    for stage_id in stages:
        entries.append(delivery_record(project, stage_id, payload))
    return entries
