from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from . import journal, questioning, registry, ui
from .config import Config
from .core import ForgeError, now, read_json
from .lifecycle import STAGES, stage_def
from .state import resolve_project

SESSION_PROTOCOL = "forge-session-v1"
SESSION_VERSION = 1


def _choice(
    choice_id: str,
    label: str,
    description: str,
    kind: str,
    *,
    command: str | None = None,
    recommended: bool = False,
    mutating: bool = False,
    needs_input: dict[str, Any] | None = None,
    project: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": choice_id,
        "label": label,
        "description": description,
        "kind": kind,
        "mutating": mutating,
        "recommended": recommended,
    }
    if command is not None:
        row["command"] = command
    if needs_input is not None:
        row["needs_input"] = needs_input
    if project is not None:
        row["project"] = project
    return row


def _question(
    header: str,
    prompt: str,
    choices: list[dict[str, Any]],
    *,
    multiple: bool = False,
) -> dict[str, Any]:
    return {
        "header": header[:30],
        "question": prompt,
        "multiple": multiple,
        "options": [
            {"label": row["label"], "description": row["description"]}
            for row in choices
            if row.get("label")
        ],
    }


def _envelope(
    screen: str,
    *,
    headline: str,
    message: str,
    narration: list[str],
    choices: list[dict[str, Any]],
    question_header: str,
    question_prompt: str,
    project: dict[str, Any] | None = None,
    progress: dict[str, Any] | None = None,
    question_batches: list[dict[str, Any]] | None = None,
    questions: list[dict[str, Any]] | None = None,
    card: dict[str, Any] | None = None,
    feature_hub: dict[str, Any] | None = None,
    feature: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    recommended = next((row["id"] for row in choices if row.get("recommended")), None)
    payload: dict[str, Any] = {
        "ok": True,
        "session": SESSION_PROTOCOL,
        "session_version": SESSION_VERSION,
        "screen": screen,
        "generated_at": now(),
        "headline": headline,
        "message": message,
        "narration": narration,
        "project": project,
        "progress": progress or {},
        "recommended": recommended,
        "choices": choices,
        "question": _question(question_header, question_prompt, choices, multiple=False),
    }
    if question_batches is not None:
        payload["question_batches"] = question_batches
    if questions is not None:
        payload["questions"] = questions
    if card is not None:
        payload["card"] = card
    if feature_hub is not None:
        payload["feature_hub"] = feature_hub
    if feature is not None:
        payload["feature"] = feature
    if extra:
        payload.update(extra)
    return payload


def _act(label: str, command: str, *, mutating: bool = False) -> dict[str, Any]:
    return {"label": label, "command": command, "mutating": mutating}


FEATURES: list[dict[str, Any]] = [
    {
        "id": "idea",
        "category": "start",
        "label": "Start a project",
        "summary": "Turn an idea, document or existing repository into a new Forge project.",
        "good_for": "The very beginning, before any planning or code.",
        "project_required": False,
        "actions": [
            _act(
                "Start from idea",
                'forge --json idea "<idea>" --name "<name>" --profile product',
                mutating=True,
            ),
            _act(
                "Start from document",
                'forge --json idea --name "<name>" --doc "<path>" --profile product',
                mutating=True,
            ),
            _act(
                "Start from repository",
                'forge --json idea --name "<name>" --repo "<path>" --profile brownfield',
                mutating=True,
            ),
            _act("Check setup", "forge --json doctor"),
        ],
        "notes": [
            "Ask for the idea, project name and profile with the question tool before running a start command.",
            "Profiles: prototype, product, regulated, brownfield.",
        ],
    },
    {
        "id": "stage_flow",
        "category": "start",
        "label": "Run stage steps manually",
        "summary": "Record research, recommendations, answers, evidence and gates yourself instead of using the guided runbook.",
        "good_for": "Power users or when you want fine control over a single stage.",
        "project_required": True,
        "actions": [
            _act(
                "Record research",
                'forge --json research "<project>" --stage <stage> --file "<research.json>"',
                mutating=True,
            ),
            _act(
                "Record recommendations",
                'forge --json recommend "<project>" --stage <stage> --batch 1 --file "<recommendations.json>"',
                mutating=True,
            ),
            _act(
                "Record an answer",
                'forge --json answer "<project>" --stage <stage> --question <question-id> --value "<value>"',
                mutating=True,
            ),
            _act(
                "Record evidence",
                'forge --json evidence "<project>" --stage <stage> --file "<evidence.json>"',
                mutating=True,
            ),
            _act(
                "Run gate",
                'forge --json gate "<project>" --stage <stage> --action pass',
                mutating=True,
            ),
            _act(
                "Advance stage",
                'forge --json stage "<project>" --stage <stage> --action next',
                mutating=True,
            ),
        ],
        "notes": [
            "Normally the guided runbook performs these steps with a decision card and approval.",
        ],
    },
    {
        "id": "spec_plan",
        "category": "start",
        "label": "Specifications and plans",
        "summary": "Show or derive the project specification, delivery plan and task state.",
        "good_for": "Reviewing or updating the written plan between stages.",
        "project_required": True,
        "actions": [
            _act("Show spec", 'forge --json spec "<project>" --action show'),
            _act("Derive spec", 'forge --json spec "<project>" --action derive', mutating=True),
            _act("Show plan", 'forge --json plan "<project>"'),
            _act(
                "Start task",
                'forge --json task "<project>" --task <task-id> --action start',
                mutating=True,
            ),
            _act(
                "Complete task",
                'forge --json task "<project>" --task <task-id> --action complete --evidence-file "<evidence.json>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "docs",
        "category": "start",
        "label": "Generate project documents",
        "summary": "Build the project dossier as Markdown, HTML and PDF under .forge/docs.",
        "good_for": "Sharing a readable project summary or audit pack.",
        "project_required": True,
        "actions": [
            _act(
                "Generate docs", 'forge --json docs "<project>" --format md,html,pdf', mutating=True
            ),
            _act(
                "Generate Markdown only", 'forge --json docs "<project>" --format md', mutating=True
            ),
        ],
    },
    {
        "id": "project_admin",
        "category": "start",
        "label": "Pause, resume, migrate or transfer",
        "summary": "Manage project lifecycle state, schema migrations, upgrades and archives.",
        "good_for": "Stopping for the day, moving a project or upgrading an old project.",
        "project_required": False,
        "actions": [
            _act("List projects", "forge --json projects"),
            _act(
                "Pause project", 'forge --json pause "<project>" --reason "<reason>"', mutating=True
            ),
            _act("Resume project", 'forge --json resume "<project>"', mutating=True),
            _act("Preview migration", 'forge --json migrate "<project>" --dry-run'),
            _act("Upgrade project", 'forge --json upgrade "<project>"', mutating=True),
            _act(
                "Export project",
                'forge --json export "<project>" --output "<archive.zip>"',
                mutating=True,
            ),
            _act(
                "Import project",
                'forge --json import "<archive.zip>" --root "<destination>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "verify_records",
        "category": "start",
        "label": "Verify records and signatures",
        "summary": "Check the append-only event hash chain, approval records, optional signatures and the project manifest.",
        "good_for": "Before trusting a history or after moving a project.",
        "project_required": True,
        "actions": [
            _act("Verify project", 'forge --json verify "<project>"'),
            _act("Require signatures", 'forge --json verify "<project>" --require-signatures'),
            _act("Show manifest", 'forge --json manifest "<project>"'),
        ],
    },
    {
        "id": "runbook",
        "category": "runbook",
        "label": "Guided approval runbook",
        "summary": "Advance one carefully approved step at a time from research to release and operations.",
        "good_for": "The main way to build a project end to end.",
        "project_required": True,
        "actions": [
            _act("Prepare next step", 'forge --json run next "<project>"', mutating=True),
            _act(
                "Approve and run",
                'forge --json run "<project>" --action approve --step "<step-id>" --card-hash "<card-hash>" --reviewer user',
                mutating=True,
            ),
            _act(
                "Reject step",
                'forge --json run "<project>" --action reject --step "<step-id>" --reason "<reason>"',
                mutating=True,
            ),
            _act("Show runbook status", 'forge --json run "<project>" --action status'),
            _act(
                "Use manual executor",
                'forge --json run "<project>" --action settings --executor manual',
                mutating=True,
            ),
            _act(
                "Use Kilo executor",
                'forge --json run "<project>" --action settings --executor kilo',
                mutating=True,
            ),
        ],
    },
    {
        "id": "review",
        "category": "runbook",
        "label": "Review diff, evidence and policy",
        "summary": "Inspect exactly what a step would change and which evidence or policy controls apply.",
        "good_for": "Before approving a step or investigating a failure.",
        "project_required": True,
        "actions": [
            _act("Review diff", 'forge --json review diff "<project>" --step "<step-id>"'),
            _act("Review evidence", 'forge --json review evidence "<project>" --step "<step-id>"'),
            _act("Review policy", 'forge --json policy "<project>" --step "<step-id>"'),
        ],
    },
    {
        "id": "journal",
        "category": "runbook",
        "label": "Journal and crash recovery",
        "summary": "Inspect the durable SQLite journal, verify it, recover stale activities and resume an interrupted step.",
        "good_for": "After a crash, a killed agent process or an uncertain side effect.",
        "project_required": True,
        "actions": [
            _act("Journal status", 'forge --json journal "<project>" --action status'),
            _act(
                "Inspect activities",
                'forge --json journal "<project>" --action inspect --run "<run-id>"',
            ),
            _act("Verify journal", 'forge --json journal "<project>" --action verify'),
            _act(
                "Recover stale activities",
                'forge --json journal "<project>" --action recover --force',
                mutating=True,
            ),
            _act(
                "Resume interrupted step",
                'forge --json run "<project>" --action resume --step "<step-id>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "validate",
        "category": "quality",
        "label": "Validate tests and builds",
        "summary": "Run stack-aware install, lint, test and build commands with optional affected-test selection or cache reuse.",
        "good_for": "Checking code before recording evidence or passing a gate.",
        "project_required": True,
        "actions": [
            _act(
                "Run validation",
                'forge --json validate "<project>" --stage <stage> --record',
                mutating=True,
            ),
            _act(
                "Run changed tests",
                'forge --json validate "<project>" --stage <stage> --changed "<path>" --record',
                mutating=True,
            ),
            _act(
                "Use cache",
                'forge --json validate "<project>" --stage <stage> --use-cache --record',
                mutating=True,
            ),
            _act("Bypass cache", 'forge --json validate "<project>" --stage <stage> --no-cache'),
        ],
    },
    {
        "id": "invariants",
        "category": "quality",
        "label": "Architecture invariants",
        "summary": "Check dependency direction, forbidden imports, cycles and architecture rules.",
        "good_for": "Preventing structural drift before review.",
        "project_required": True,
        "actions": [
            _act(
                "Run invariants",
                'forge --json invariant "<project>" --stage <stage> --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "security",
        "category": "quality",
        "label": "Security checks",
        "summary": "Run secret, static analysis, dependency, licence and infrastructure controls and generate report evidence.",
        "good_for": "Before verification, release or production gates.",
        "project_required": True,
        "actions": [
            _act(
                "Run security checks",
                'forge --json security "<project>" --stage <stage> --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "browser",
        "category": "quality",
        "label": "Browser journeys",
        "summary": "Exercise the running app in a real browser and record screenshots, traces, console logs and network evidence.",
        "good_for": "Web apps that need real user-path proof.",
        "project_required": True,
        "actions": [
            _act(
                "Run browser check",
                'forge --json browser "<project>" --stage <stage> --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "accessibility",
        "category": "quality",
        "label": "Accessibility audit",
        "summary": "Check WCAG 2.2 AA rules against the running interface.",
        "good_for": "Preventing keyboard, focus, contrast and labelling problems.",
        "project_required": True,
        "actions": [
            _act(
                "Run accessibility audit",
                'forge --json accessibility "<project>" --stage <stage> --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "performance",
        "category": "quality",
        "label": "Performance smoke test",
        "summary": "Measure response-time and error-rate budgets under a small load.",
        "good_for": "Catching obvious latency and stability problems early.",
        "project_required": True,
        "actions": [
            _act(
                "Run performance test",
                'forge --json performance "<project>" --stage <stage> --url "<url>" --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "mutation",
        "category": "quality",
        "label": "Mutation testing",
        "summary": "Change the code on purpose to see whether tests actually catch bugs.",
        "good_for": "Strengthening tests for critical modules.",
        "project_required": True,
        "actions": [
            _act(
                "Run mutation tests",
                'forge --json mutation "<project>" --stage <stage> --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "contract",
        "category": "quality",
        "label": "API contract checks",
        "summary": "Compare OpenAPI or AsyncAPI specifications with the running service.",
        "good_for": "Catching breaking API changes before release.",
        "project_required": True,
        "actions": [
            _act(
                "Run contract tests",
                'forge --json contract "<project>" --stage <stage> --record',
                mutating=True,
            ),
            _act(
                "Static contract check",
                'forge --json contract "<project>" --stage <stage> --static-only --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "supply_chain",
        "category": "quality",
        "label": "Supply-chain evidence",
        "summary": "Generate the real SBOM, JUnit report, coverage and provenance attestation for the current commit.",
        "good_for": "Release gates and security review.",
        "project_required": True,
        "actions": [
            _act(
                "Generate evidence",
                'forge --json supply-chain "<project>" --stage release --record',
                mutating=True,
            ),
            _act(
                "Verify evidence", 'forge --json supply-chain "<project>" --stage release --verify'
            ),
        ],
    },
    {
        "id": "context",
        "category": "code",
        "label": "Context and impact queries",
        "summary": "Find symbols, trace impact, pick tests and build context handoffs without loading the entire repository.",
        "good_for": "Understanding a large codebase or preparing a focused task.",
        "project_required": True,
        "actions": [
            _act(
                "Find symbol", 'forge --json context "<project>" --action find --query "<symbol>"'
            ),
            _act(
                "Analyze impact",
                'forge --json context "<project>" --action impact --changed "<path>"',
            ),
            _act(
                "Plan tests",
                'forge --json context "<project>" --action test-plan --changed "<path>"',
            ),
            _act(
                "Build handoff",
                'forge --json context "<project>" --action handoff --write',
                mutating=True,
            ),
            _act("Build brief", 'forge --json context "<project>" --action brief'),
        ],
    },
    {
        "id": "workspace",
        "category": "code",
        "label": "Workspace and multi-repo graph",
        "summary": "Map monorepo or multi-repository dependencies, build order, changed targets and architecture rules.",
        "good_for": "Projects that span several packages or repositories.",
        "project_required": True,
        "actions": [
            _act("Show graph", 'forge --json workspace "<project>" --action graph'),
            _act("Check workspace", 'forge --json workspace "<project>" --action check'),
            _act(
                "Analyze impact",
                'forge --json workspace "<project>" --action impact --changed "<path>"',
            ),
            _act("Show brief", 'forge --json workspace "<project>" --action brief'),
        ],
    },
    {
        "id": "brownfield",
        "category": "code",
        "label": "Brownfield compatibility",
        "summary": "Baseline an existing codebase, assess change risk and verify compatibility without breaking current behavior.",
        "good_for": "Existing repositories and legacy systems.",
        "project_required": True,
        "actions": [
            _act(
                "Baseline repository",
                'forge --json brownfield "<project>" --action baseline',
                mutating=True,
            ),
            _act(
                "Assess change risk",
                'forge --json brownfield "<project>" --action risk --changed "<path>"',
            ),
            _act(
                "Check compatibility",
                'forge --json brownfield "<project>" --action check --record',
                mutating=True,
            ),
        ],
    },
    {
        "id": "stack",
        "category": "code",
        "label": "Stack detection and CI files",
        "summary": "Detect the language and framework stack and generate a deterministic CI/container baseline.",
        "good_for": "Setting up or refreshing delivery automation.",
        "project_required": True,
        "actions": [
            _act("Detect stack", 'forge --json stack "<project>" --action detect'),
            _act(
                "Generate baseline",
                'forge --json stack "<project>" --action baseline',
                mutating=True,
            ),
        ],
    },
    {
        "id": "github",
        "category": "delivery",
        "label": "GitHub repository and releases",
        "summary": "Create or sync a private repository, configure protection, set up CI and publish releases after gates pass.",
        "good_for": "Shipping code through reviewed pull requests.",
        "project_required": True,
        "actions": [
            _act("GitHub status", 'forge --json github "<project>" --action status'),
            _act(
                "Set up repository", 'forge --json github "<project>" --action setup', mutating=True
            ),
            _act(
                "Sync repository",
                'forge --json github "<project>" --action sync --message "<message>"',
                mutating=True,
            ),
            _act(
                "Publish release",
                'forge --json github "<project>" --action publish --version "<version>" --notes "<release notes>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "deploy",
        "category": "delivery",
        "label": "Remote deployment",
        "summary": "Approve and run staging or production deployments through safe command or webhook adapters with health checks.",
        "good_for": "Deploying to a real environment after local rehearsal passes.",
        "project_required": True,
        "actions": [
            _act(
                "Deployment status",
                'forge --json deploy "<project>" --action status --environment staging',
            ),
            _act(
                "Approve deployment",
                'forge --json deploy "<project>" --action approve --environment staging --reviewer user',
                mutating=True,
            ),
            _act(
                "Run deployment",
                'forge --json deploy "<project>" --action run --environment staging',
                mutating=True,
            ),
            _act(
                "Revoke approval",
                'forge --json deploy "<project>" --action revoke --environment staging',
                mutating=True,
            ),
        ],
    },
    {
        "id": "incident",
        "category": "delivery",
        "label": "Incidents and postmortems",
        "summary": "Track incidents from open through resolution, run postmortems and manage corrective actions.",
        "good_for": "When something goes wrong in operation.",
        "project_required": True,
        "actions": [
            _act("List incidents", 'forge --json incident "<project>" --action list'),
            _act(
                "Open incident",
                'forge --json incident "<project>" --action open --title "<title>" --severity sev2 --owner "<owner>" --impact "<impact>"',
                mutating=True,
            ),
            _act(
                "Draft postmortem",
                'forge --json incident "<project>" --action postmortem --incident "<incident-id>" --root-cause "<cause>"',
                mutating=True,
            ),
            _act("Audit incidents", 'forge --json incident "<project>" --action audit'),
            _act(
                "Add corrective action",
                'forge --json incident "<project>" --action action-add --incident "<incident-id>" --title "<title>" --owner "<owner>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "wizard",
        "category": "delivery",
        "label": "Human-only setup wizard",
        "summary": "Guide a person through account, credential and infrastructure steps without putting secrets in prompts or state.",
        "good_for": "GitHub login, cloud accounts, domains, certificates or other human-only setup.",
        "project_required": True,
        "actions": [
            _act("Wizard status", 'forge --json wizard "<project>" --action status'),
            _act("Browse templates", 'forge --json wizard "<project>" --action catalog'),
            _act(
                "Show runbook",
                'forge --json wizard "<project>" --action runbook --step "<step-id>"',
            ),
            _act(
                "Configure step",
                'forge --json wizard "<project>" --action configure --step "<step-id>"',
                mutating=True,
            ),
            _act(
                "Complete step",
                'forge --json wizard "<project>" --action complete --step "<step-id>" --reviewer user',
                mutating=True,
            ),
        ],
    },
    {
        "id": "portfolio",
        "category": "delivery",
        "label": "Portfolio dashboard",
        "summary": "Compare all registered projects by stage, cost, duration, cache reuse and recorded defects.",
        "good_for": "Managing several products at once.",
        "project_required": False,
        "actions": [
            _act("Show portfolio", "forge --json portfolio"),
            _act("Include archived", "forge --json portfolio --all"),
        ],
    },
    {
        "id": "router",
        "category": "ai",
        "label": "Model routing and budgets",
        "summary": "Inspect or tune which model handles each kind of work and how spending limits are enforced.",
        "good_for": "Controlling model cost and quality.",
        "project_required": True,
        "actions": [
            _act("Router status", 'forge --json router status "<project>"'),
            _act(
                "Preview route",
                'forge --json router route "<project>" --kind implementation --risk medium',
            ),
            _act("Show budget", 'forge --json router budget "<project>"'),
        ],
    },
    {
        "id": "gateway",
        "category": "ai",
        "label": "Provider-neutral model gateway",
        "summary": "Check the configured OpenAI-compatible gateway, test models or make a recorded completion.",
        "good_for": "Using LiteLLM, OpenRouter, vLLM, Ollama or another compatible endpoint.",
        "project_required": True,
        "actions": [
            _act("Gateway status", 'forge --json gateway "<project>" --action status'),
            _act("List models", 'forge --json gateway "<project>" --action models'),
            _act("Show spend", 'forge --json gateway "<project>" --action spend'),
            _act(
                "Send chat",
                'forge --json gateway "<project>" --action chat --prompt "<prompt>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "compress",
        "category": "ai",
        "label": "Prompt and log compression",
        "summary": "Shrink long prompts, handoffs and logs while keeping fatal lines and important context.",
        "good_for": "Very large logs or prompts approaching model limits.",
        "project_required": False,
        "actions": [
            _act(
                "Compress a file",
                'forge --json compress --path "<file>" --limit 12000 --output "<output.txt>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "cache",
        "category": "ai",
        "label": "Artifact cache",
        "summary": "Reuse successful verification results, build outputs, docs and research, and sync with a shared or HTTP remote.",
        "good_for": "Repeated verification runs and multi-project reuse.",
        "project_required": True,
        "actions": [
            _act("Cache status", 'forge --json cache "<project>" --action status'),
            _act("Verify cache", 'forge --json cache "<project>" --action verify'),
            _act("List entries", 'forge --json cache "<project>" --action list'),
            _act("Prune cache", 'forge --json cache "<project>" --action prune', mutating=True),
            _act("Push all", 'forge --json cache "<project>" --action push --all', mutating=True),
            _act("Pull all", 'forge --json cache "<project>" --action pull --all', mutating=True),
        ],
    },
    {
        "id": "artifact",
        "category": "extend",
        "label": "Artifacts and reports",
        "summary": "List, audit, scaffold, add or approve authored stage artifacts and reports.",
        "good_for": "Creating or reviewing required stage documents.",
        "project_required": True,
        "actions": [
            _act("List artifacts", 'forge --json artifact "<project>" --action list'),
            _act("Audit artifacts", 'forge --json artifact "<project>" --action audit'),
            _act(
                "Scaffold artifact",
                'forge --json artifact "<project>" --action scaffold --stage <stage> --key <key>',
                mutating=True,
            ),
            _act(
                "Add artifact",
                'forge --json artifact "<project>" --action add --stage <stage> --key <key> --file "<file>"',
                mutating=True,
            ),
            _act(
                "Approve artifact",
                'forge --json artifact "<project>" --action approve --artifact "<artifact-id>" --reviewer user',
                mutating=True,
            ),
        ],
    },
    {
        "id": "extension",
        "category": "extend",
        "label": "Extensions and presets",
        "summary": "Discover, validate, install or remove declarative extensions, presets, workflows and overlays.",
        "good_for": "Adding reusable capabilities or gate requirements.",
        "project_required": True,
        "actions": [
            _act("List installed", 'forge --json extension list "<project>"'),
            _act("Show catalog", 'forge --json extension catalog "<project>"'),
            _act(
                "Validate manifest",
                'forge --json extension validate "<project>" --path "<manifest.json>" --require-signature',
            ),
            _act(
                "Install extension",
                'forge --json extension install "<project>" --source "<id-or-path>" --require-signature',
                mutating=True,
            ),
            _act(
                "Remove extension",
                'forge --json extension remove "<project>" --id "<extension-id>" --force',
                mutating=True,
            ),
        ],
    },
    {
        "id": "trust_registry",
        "category": "extend",
        "label": "Ed25519 trust and signed registry",
        "summary": "Generate publisher keys, pin trust, sign manifests and install from a signed shared or HTTPS extension registry.",
        "good_for": "Safe third-party extensions and plugins.",
        "project_required": True,
        "actions": [
            _act("Generate key", 'forge --json extension keygen --out "<key-file>"', mutating=True),
            _act(
                "Add trusted key",
                'forge --json extension trust "<project>" --trust-action add --public-key "<public-key>" --publisher "<publisher>"',
                mutating=True,
            ),
            _act(
                "Sign manifest",
                'forge --json extension sign --path "<manifest.json>" --key-file "<key-file>"',
                mutating=True,
            ),
            _act(
                "Registry list",
                'forge --json extension registry "<project>" --registry "<registry>" --registry-action list',
            ),
            _act(
                "Registry install",
                'forge --json extension registry "<project>" --registry "<registry>" --registry-action install --id "<extension-id>" --version "<version>"',
                mutating=True,
            ),
        ],
    },
    {
        "id": "telemetry",
        "category": "insight",
        "label": "Telemetry and OpenTelemetry",
        "summary": "Inspect runs, costs, traces and quality metrics, or export OTLP JSON to a file or collector.",
        "good_for": "Understanding speed, cost, failures and external observability.",
        "project_required": True,
        "actions": [
            _act("Telemetry and cost", 'forge --json telemetry "<project>" --cost --traces'),
            _act(
                "Export OTLP JSON",
                'forge --json telemetry "<project>" --otel-out "<traces.json>"',
                mutating=True,
            ),
            _act("Post OTLP JSON", 'forge --json telemetry "<project>" --otlp-endpoint "<url>"'),
            _act("Use env endpoint", 'forge --json telemetry "<project>" --export-otel'),
        ],
    },
    {
        "id": "inspector",
        "category": "insight",
        "label": "Web and desktop inspectors",
        "summary": "Open a visual inspector for the current stage, approval card, artifacts, telemetry and portfolio.",
        "good_for": "Seeing the whole project at a glance.",
        "project_required": True,
        "actions": [
            _act("Serve web inspector", 'forge --json serve "<project>"'),
            _act("Check desktop support", 'forge --json desktop "<project>" --check'),
            _act("Open desktop inspector", 'forge --json desktop "<project>"'),
        ],
    },
    {
        "id": "eval",
        "category": "insight",
        "label": "Golden evaluation and trajectory grading",
        "summary": "Run the five hidden-test cases, grade safe trajectories and gate regressions.",
        "good_for": "Measuring product quality and checking that agents use safe paths.",
        "project_required": False,
        "actions": [
            _act("List cases", "forge --json eval list"),
            _act("Run suite", "forge --json eval run"),
            _act("Run gate", "forge --json eval gate"),
            _act("Show report", "forge --json eval report"),
        ],
    },
    {
        "id": "skills",
        "category": "insight",
        "label": "Portable stage skills",
        "summary": "Build, validate, evaluate or list the 17 portable stage skills.",
        "good_for": "Using Forge stages outside this session or checking skill coverage.",
        "project_required": False,
        "actions": [
            _act("List skills", "forge --json skill list"),
            _act("Validate skills", "forge --json skill validate"),
            _act("Build skills", "forge --json skill build --force", mutating=True),
            _act("Evaluate skills", "forge --json skill eval"),
        ],
    },
]

CATEGORIES = [
    {
        "id": "start",
        "label": "Start and plan",
        "description": "Create a project, manage it, write specs/plans and generate documents.",
    },
    {
        "id": "runbook",
        "label": "Approval runbook",
        "description": "Move step by step, review changes and recover from crashes.",
    },
    {
        "id": "quality",
        "label": "Quality gates",
        "description": "Tests, security, invariants, browser, accessibility, performance, mutation, contracts and supply chain.",
    },
    {
        "id": "code",
        "label": "Code intelligence",
        "description": "Context queries, workspace graphs, brownfield compatibility and stack setup.",
    },
    {
        "id": "delivery",
        "label": "Delivery and operations",
        "description": "GitHub, deployment, incidents, human setup wizard and portfolio.",
    },
    {
        "id": "ai",
        "label": "AI and efficiency",
        "description": "Model routing, gateway, compression and artifact cache.",
    },
    {
        "id": "extend",
        "label": "Extensions and trust",
        "description": "Artifacts, extensions/overlays, Ed25519 keys and signed registries.",
    },
    {
        "id": "insight",
        "label": "Observability and evaluation",
        "description": "Telemetry, OpenTelemetry, inspectors, golden evaluation and stage skills.",
    },
]


def _feature(feature_id: str) -> dict[str, Any] | None:
    return next((row for row in FEATURES if row["id"] == feature_id), None)


def feature_catalog() -> dict[str, Any]:
    return {
        "ok": True,
        "count": len(FEATURES),
        "categories": copy.deepcopy(CATEGORIES),
        "features": copy.deepcopy(FEATURES),
    }


def _filter_features(category: str | None = None) -> list[dict[str, Any]]:
    rows = FEATURES if not category else [f for f in FEATURES if f["category"] == category]
    return copy.deepcopy(rows)


def _feature_detail(feature: dict[str, Any], project: dict[str, Any] | None) -> dict[str, Any]:
    row = copy.deepcopy(feature)
    actions = []
    for action in row.get("actions", []):
        command = str(action["command"])
        if project is not None:
            command = command.replace('"<project>"', f'"{project.get("slug") or project["id"]}"')
            command = command.replace("<stage>", str(project.get("current_stage") or "intake"))
        actions.append(
            {
                "label": action["label"],
                "command": command,
                "mutating": bool(action.get("mutating", False)),
                "needs_input": [],
            }
        )
    row["actions"] = actions
    row["requires_project"] = bool(row.get("project_required", True))
    row["project_missing"] = bool(row.get("project_required", True) and project is None)
    return row


def _project_public(project: dict[str, Any], view: dict[str, Any]) -> dict[str, Any]:
    stage_id = project["current_stage"]
    stage = stage_def(stage_id)
    index = next((i for i, row in enumerate(STAGES) if row.id == stage_id), 0)
    return {
        "id": project["id"],
        "slug": project["slug"],
        "name": project["name"],
        "root": project["root"],
        "profile": project["profile"],
        "status": project["status"],
        "stage": {
            "id": stage.id,
            "name": stage.name,
            "number": index,
            "total": len(STAGES),
            "gate": stage.gate,
            "purpose": getattr(stage, "purpose", ""),
            "gate_status": view.get("stage", {}).get("gate_status", "open"),
        },
        "progress": {
            "percent": view.get("progress", {}).get("percent", 0),
            "completed_stages": view.get("progress", {}).get("completed", 0),
            "total_stages": view.get("progress", {}).get("total", len(STAGES)),
            "questions_answered": view.get("questions", {}).get("answered", 0),
            "questions_total": view.get("questions", {}).get("total", 0),
            "research_status": view.get("research", {}).get("status", "not_started"),
            "research_sources": view.get("research", {}).get("sources", 0),
            "gate_status": view.get("gate", {}).get("status", "open"),
        },
        "warnings": view.get("warnings") or [],
        "next_action": view.get("next_action"),
    }


def _todos(view: dict[str, Any]) -> list[dict[str, Any]]:
    runbook = view.get("autonomy") or {}
    rows = runbook.get("steps") or []
    current = runbook.get("current_step") or {}
    current_id = current.get("id")
    todos: list[dict[str, Any]] = []
    if rows:
        for row in rows[-15:]:
            status = row.get("status")
            if status == "complete":
                todo_status = "completed"
            elif row.get("id") == current_id or status in ("running", "failed", "rejected"):
                todo_status = "in_progress"
            else:
                todo_status = "pending"
            todos.append(
                {
                    "content": f"{row.get('title')} ({row.get('kind')})",
                    "status": todo_status,
                }
            )
        return todos
    for row in view.get("todos") or []:
        status = row.get("status")
        todos.append(
            {
                "content": str(row.get("label") or "Stage step"),
                "status": "completed"
                if status == "completed"
                else ("in_progress" if status == "in_progress" else "pending"),
            }
        )
    return todos


def _base_view(project: dict[str, Any]) -> dict[str, Any]:
    return ui.status_view(project)


def _screen_welcome() -> dict[str, Any]:
    choices = [
        _choice(
            "start_idea",
            "Start with an idea",
            "Describe the product in plain language and let Forge create the project.",
            "start_form",
            recommended=True,
            needs_input={
                "template": "idea",
                "fields": [
                    {
                        "id": "idea",
                        "label": "Product idea",
                        "prompt": "What do you want to build? Describe it in plain language.",
                        "kind": "text",
                        "required": True,
                    },
                    {
                        "id": "name",
                        "label": "Project name",
                        "prompt": "What short name should Forge use for this project?",
                        "kind": "text",
                        "required": True,
                    },
                    {
                        "id": "profile",
                        "label": "Project rigour",
                        "prompt": "How strict should the process be?",
                        "kind": "choice",
                        "required": True,
                        "default": "product",
                        "options": [
                            {
                                "label": "Product (recommended)",
                                "description": "Full 17-stage lifecycle for a real product.",
                                "value": "product",
                            },
                            {
                                "label": "Prototype",
                                "description": "Lighter lifecycle for a quick experiment.",
                                "value": "prototype",
                            },
                            {
                                "label": "Regulated",
                                "description": "Extra controls for regulated work.",
                                "value": "regulated",
                            },
                            {
                                "label": "Brownfield",
                                "description": "For an existing codebase.",
                                "value": "brownfield",
                            },
                        ],
                    },
                ],
            },
        ),
        _choice(
            "start_document",
            "Start from a document",
            "Turn a PDF, Word document or Markdown file into a project.",
            "start_form",
            needs_input={
                "template": "document",
                "fields": [
                    {
                        "id": "path",
                        "label": "Document path",
                        "prompt": "Where is the document file?",
                        "kind": "text",
                        "required": True,
                    },
                    {
                        "id": "name",
                        "label": "Project name",
                        "prompt": "What short name should Forge use?",
                        "kind": "text",
                        "required": True,
                    },
                ],
            },
        ),
        _choice(
            "start_repository",
            "Start from a repository",
            "Bring an existing code repository into Forge as a brownfield project.",
            "start_form",
            needs_input={
                "template": "repository",
                "fields": [
                    {
                        "id": "path",
                        "label": "Repository path",
                        "prompt": "Where is the repository folder?",
                        "kind": "text",
                        "required": True,
                    },
                    {
                        "id": "name",
                        "label": "Project name",
                        "prompt": "What short name should Forge use?",
                        "kind": "text",
                        "required": True,
                    },
                ],
            },
        ),
        _choice(
            "start_import",
            "Import a project",
            "Restore a project from a Forge archive.",
            "start_form",
            needs_input={
                "template": "import",
                "fields": [
                    {
                        "id": "archive",
                        "label": "Archive path",
                        "prompt": "Where is the .forge.zip archive?",
                        "kind": "text",
                        "required": True,
                    },
                    {
                        "id": "root",
                        "label": "Destination folder",
                        "prompt": "Where should the imported project live?",
                        "kind": "text",
                        "required": True,
                    },
                ],
            },
        ),
        _choice(
            "features",
            "Explore features",
            "Browse every Forge capability by category.",
            "feature_hub",
        ),
        _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
    ]
    return _envelope(
        "welcome",
        headline="Welcome to Forge",
        message="Forge helps you build a real product from an idea to operations, one safe and approved step at a time. Nothing changes without your permission.",
        narration=[
            "Forge is a careful project partner: it plans, builds with an agent or with you, checks the work, records proof and only moves forward when a gate passes.",
            "You can start from an idea, a document or an existing repository. You can also explore every feature first.",
        ],
        choices=choices,
        question_header="Forge",
        question_prompt="What would you like to build today?",
    )


def _screen_projects(projects: list[dict[str, Any]], active_id: str | None) -> dict[str, Any]:
    rows = sorted(
        projects,
        key=lambda p: (p.get("id") != active_id, p.get("name", "").lower()),
    )
    choices: list[dict[str, Any]] = []
    for row in rows[:10]:
        label = f"Continue {row['name']}"
        if any(c["label"] == label for c in choices):
            label = f"Continue {row['name']} ({row.get('slug') or row['id']})"
        recommended = row.get("id") == active_id
        choices.append(
            _choice(
                f"project:{row['id']}",
                label,
                f"Stage {row.get('current_stage')} · {row.get('profile')} · {row.get('status')}",
                "project",
                recommended=recommended,
                project=row.get("slug") or row["id"],
            )
        )
    if not any(c.get("recommended") for c in choices) and choices:
        choices[0]["recommended"] = True
    if len(rows) > 10:
        choices.append(
            _choice(
                "more_projects",
                "Show more projects",
                f"{len(rows) - 10} more registered projects exist. Ask Forge to list them.",
                "projects",
            )
        )
    choices.extend(
        [
            _choice(
                "start_new",
                "Start a new project",
                "Create another Forge project from an idea, document or repository.",
                "start_form",
                needs_input={"template": "idea"},
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice(
                "portfolio",
                "Portfolio overview",
                "Compare all projects by stage, speed, cost and cache reuse.",
                "command",
                command="forge --json portfolio",
            ),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
    )
    return _envelope(
        "project_picker",
        headline="Choose a project",
        message=f"You have {len(projects)} Forge project{'s' if len(projects) != 1 else ''}. Pick one to continue, or start something new.",
        narration=[
            "Forge keeps each product in its own project folder with its plan, approvals, evidence and settings.",
            "Choose a project to continue from its current stage. Nothing is changed until you approve a step.",
        ],
        choices=choices,
        question_header="Choose project",
        question_prompt="Which project would you like to work on?",
        extra={"projects": rows},
    )


def _question_screen(
    project: dict[str, Any], view: dict[str, Any], batches: list[dict[str, Any]]
) -> dict[str, Any]:
    public = _project_public(project, view)
    first = batches[0]
    questions: list[dict[str, Any]] = []
    for batch in batches:
        tool_batch = batch.get("question_tool") or {}
        for row in tool_batch.get("questions") or []:
            options = [
                {
                    "label": option.get("label"),
                    "value": option.get("value"),
                    "description": option.get("description", ""),
                    "recommended": bool(option.get("recommended")),
                }
                for option in row.get("options") or []
            ]
            questions.append(
                {
                    "id": row.get("id"),
                    "batch": batch.get("batch"),
                    "header": row.get("header"),
                    "question": row.get("question"),
                    "options": options,
                    "multiple": bool(row.get("multiple")),
                    "research_required": bool(batch.get("research_required")),
                    "record_command_template": (
                        f'forge --json answer "{project["slug"]}" --stage {project["current_stage"]} '
                        f'--question {row.get("id")} --value "<value>"'
                    ),
                }
            )
    research_required = bool(first.get("research_required"))
    choices = [
        _choice(
            "ask_questions",
            "Answer questions now",
            f"Ask the {len(questions)} pending question(s) with the question tool and record the answers.",
            "ask_questions",
            recommended=not research_required,
        )
    ]
    if research_required:
        choices.append(
            _choice(
                "research_batch",
                "Research first",
                str(
                    first.get("batch_research_request", {}).get(
                        "record_with", "Research and record recommendations first."
                    )
                ),
                "command",
                command=(
                    f'forge --json recommend "{project["slug"]}" --stage {project["current_stage"]} '
                    f'--batch {first.get("batch")} --file "<recommendations.json>"'
                ),
                mutating=True,
                recommended=True,
            )
        )
    choices.extend(
        [
            _choice(
                "pause",
                "Pause project",
                "Save your place and stop for now.",
                "command",
                command=f'forge --json pause "{project["slug"]}" --reason "paused from interactive Forge session"',
                mutating=True,
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
    )
    message = (
        f"{len(questions)} question(s) still need your answer before Forge can finish this stage's questions step. "
        "Each choice has a recommended option when research supports it."
    )
    return _envelope(
        "questions",
        headline=f"Questions for {public['stage']['name']}",
        message=message,
        narration=[
            "Forge needs a few decisions from you before it can keep building.",
            "For each question, pick the option that fits your product. Recommended choices are marked, and you can explain your answer in your own words.",
            "If research is required, Forge will gather current evidence first and then ask you with the research-backed options.",
        ],
        project=public,
        progress={
            "percent": public["progress"]["percent"],
            "todos": _todos(view),
            "gate": view.get("gate"),
        },
        question_batches=batches,
        questions=questions,
        choices=choices,
        question_header="Stage questions",
        question_prompt="How would you like to handle the pending questions?",
    )


def _screen_project(project: dict[str, Any]) -> dict[str, Any]:
    view = _base_view(project)
    public = _project_public(project, view)
    runbook = view.get("autonomy") or {}
    step = runbook.get("current_step")
    card = runbook.get("card")
    progress = {
        "percent": public["progress"]["percent"],
        "completed_stages": public["progress"]["completed_stages"],
        "total_stages": public["progress"]["total_stages"],
        "stage": public["stage"],
        "gate": view.get("gate"),
        "counts": runbook.get("counts") or {},
        "todos": _todos(view),
    }
    if project.get("status") == "paused":
        choices = [
            _choice(
                "resume",
                "Resume project",
                "Continue from the exact checkpoint.",
                "command",
                command=f'forge --json resume "{project["slug"]}"',
                mutating=True,
                recommended=True,
            ),
            _choice(
                "status",
                "Show project status",
                "Inspect the stage, gate and pending work.",
                "command",
                command=f'forge --json status "{project["slug"]}"',
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        return _envelope(
            "paused",
            headline=f"{project['name']} is paused",
            message=f"This project is paused: {project.get('pause_reason') or 'no reason recorded'}. Resume when you are ready; Forge will continue from the exact checkpoint.",
            narration=[
                f"{project['name']} is currently paused at {public['stage']['name']}.",
                "Nothing will run while it is paused. Choose Resume to continue from the saved checkpoint.",
            ],
            project=public,
            progress=progress,
            choices=choices,
            question_header="Paused project",
            question_prompt="What would you like to do with this paused project?",
        )
    if project.get("status") in ("complete", "completed"):
        choices = [
            _choice(
                "docs",
                "Generate documents",
                "Build the final project dossier.",
                "command",
                command=f'forge --json docs "{project["slug"]}" --format md,html,pdf',
                mutating=True,
                recommended=True,
            ),
            _choice(
                "verify",
                "Verify records",
                "Check the event chain, approvals and manifest.",
                "command",
                command=f'forge --json verify "{project["slug"]}"',
            ),
            _choice(
                "eval",
                "Run golden evaluation",
                "Check Forge with its hidden-test and trajectory suite.",
                "command",
                command="forge --json eval run",
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        return _envelope(
            "completed",
            headline=f"{project['name']} has finished the lifecycle",
            message="The project has completed its Forge lifecycle. You can generate final documents, verify the record, run evaluation or start another project.",
            narration=[
                f"{project['name']} has completed all Forge lifecycle stages.",
                "Well done. Generate the dossier, verify the records or start another project whenever you are ready.",
            ],
            project=public,
            progress=progress,
            choices=choices,
            question_header="Project complete",
            question_prompt="What would you like to do next?",
        )
    if not step:
        stage_complete = public["stage"]["gate_status"] in ("pass", "conditional", "waived")
        choices = [
            _choice(
                "refresh",
                "Check next steps",
                "Ask Forge to calculate and persist the next required step.",
                "command",
                command=f'forge --json run next "{project["slug"]}"',
                mutating=True,
                recommended=True,
            ),
            _choice(
                "docs",
                "Generate documents",
                "Build the project dossier.",
                "command",
                command=f'forge --json docs "{project["slug"]}" --format md,html,pdf',
                mutating=True,
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        message = (
            f"All listed steps for {public['stage']['name']} are complete."
            if stage_complete
            else f"No step is currently active in {public['stage']['name']}. Check the next steps to refresh the runbook."
        )
        return _envelope(
            "stage_complete",
            headline=f"{project['name']} · {public['stage']['name']}",
            message=message,
            narration=[
                f"All the current steps for {public['stage']['name']} look complete.",
                "Ask Forge to check what comes next. It will show a decision card before running anything.",
            ],
            project=public,
            progress=progress,
            choices=choices,
            question_header="Stage complete",
            question_prompt="What would you like to do next?",
        )
    step_id = step["id"]
    slug = project["slug"]
    status = step.get("status")
    kind = step.get("kind")
    step_result = step.get("result") if isinstance(step.get("result"), dict) else {}
    if kind == "questions" and status not in ("running", "failed", "rejected"):
        batches = questioning.batches(copy.deepcopy(project), project["current_stage"])
        if batches:
            return _question_screen(project, view, batches)
    if status == "awaiting_human":
        human_steps = step_result.get("blockers") or (step_result.get("steps") or [])
        choices = [
            _choice(
                "wizard_status",
                "Open wizard status",
                "See which human-only setup steps remain and what they need.",
                "command",
                command=f'forge --json wizard "{slug}" --action status',
                recommended=True,
            ),
            _choice(
                "wizard_runbook",
                "Show human step runbook",
                "Read the exact instructions for the next human step.",
                "command",
                command=f'forge --json wizard "{slug}" --action runbook --step "<step-id>"',
            ),
            _choice(
                "refresh",
                "Refresh after setup",
                "Re-check the human steps after you finish them.",
                "command",
                command=f'forge --json run next "{slug}"',
                mutating=True,
            ),
            _choice(
                "pause",
                "Pause project",
                "Save your place and stop for now.",
                "command",
                command=f'forge --json pause "{slug}" --reason "waiting for human setup"',
                mutating=True,
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        return _envelope(
            "human_wait",
            headline="A person needs to finish setup first",
            message="Forge is waiting for a human-only step, such as logging into an account or entering a secret locally.",
            narration=[
                "Some setup must be done by a person, such as signing in or creating an account.",
                "Forge never asks you to paste secrets into chat. The setup wizard keeps secret values hidden and local.",
                "Finish the setup step, then ask Forge to refresh.",
            ],
            project=public,
            progress=progress,
            choices=choices,
            question_header="Human setup",
            question_prompt="How would you like to finish the human-only setup?",
            extra={"human_steps": human_steps},
        )
    if status == "awaiting_execution":
        prompt_path = step_result.get("prompt") or str(
            Path(project["root"]) / ".forge" / "autonomy" / step_id / "prompt.md"
        )
        choices = [
            _choice(
                "manual_done",
                "I finished the prompt",
                "Create a fresh approval card so Forge can check your work.",
                "command",
                command=f'forge --json run next "{slug}"',
                mutating=True,
                recommended=True,
            ),
            _choice(
                "pause",
                "Pause project",
                "Save your place and stop for now.",
                "command",
                command=f'forge --json pause "{slug}" --reason "manual step paused"',
                mutating=True,
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        return _envelope(
            "manual_wait",
            headline="A manual prompt is ready",
            message="Forge wrote a prompt for you to run with an agent. When the output is ready, ask Forge for a fresh approval card.",
            narration=[
                f"Run the prompt at {prompt_path} with your agent or by hand.",
                "When the work is finished, choose 'I finished the prompt'. Forge will validate the result and ask you to approve the next step.",
            ],
            project=public,
            progress=progress,
            choices=choices,
            question_header="Manual step",
            question_prompt="What would you like to do next?",
            extra={"prompt_path": prompt_path, "step_id": step_id, "card": card},
        )
    linked_run = next(
        (row for row in project.get("runs", []) if row.get("id") == step.get("run_id")),
        None,
    )
    if status == "running" or (
        status not in ("failed", "rejected")
        and linked_run
        and linked_run.get("status") == "running"
    ):
        journal_status = None
        if (Path(project["root"]) / ".forge" / "journal.db").is_file():
            try:
                journal_status = journal.summary(project, run_id=step.get("run_id"))
            except ForgeError:
                journal_status = None
        choices = [
            _choice(
                "resume",
                "Resume interrupted step",
                "Continue from the durable journal using the original approval.",
                "command",
                command=f'forge --json run "{slug}" --action resume --step "{step_id}"',
                mutating=True,
                recommended=True,
            ),
            _choice(
                "journal_status",
                "Inspect journal",
                "See completed, running and uncertain activities.",
                "command",
                command=f'forge --json journal "{slug}" --action status',
            ),
            _choice(
                "inspect_journal",
                "Inspect run details",
                "Show the activities for this run.",
                "command",
                command=f'forge --json journal "{slug}" --action inspect --run "{step.get("run_id") or "<run-id>"}"',
            ),
            _choice(
                "review_diff",
                "Review diff",
                "Inspect working-tree changes before resuming.",
                "command",
                command=f'forge --json review diff "{slug}" --step "{step_id}"',
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        return _envelope(
            "interrupted",
            headline="This step was interrupted",
            message="Forge found an unfinished step with run state still in progress. It can resume from the durable journal without repeating completed work.",
            narration=[
                "This step did not finish because the process was interrupted.",
                "Forge saved the progress in its journal. Resuming will continue from the last safe point and avoid repeating completed side effects.",
                "The original approval must still be valid and nothing in the project may have changed since it was approved.",
            ],
            project=public,
            progress=progress,
            card=card,
            choices=choices,
            question_header="Interrupted step",
            question_prompt="Would you like to resume this step?",
            extra={
                "step_id": step_id,
                "run_id": step.get("run_id"),
                "journal": journal_status,
            },
        )
    if status in ("failed", "rejected"):
        choice_id = "failed" if status == "failed" else "rejected"
        choices = [
            _choice(
                "retry",
                "Prepare fresh approval",
                "Create a new approval card so you can review and try again.",
                "command",
                command=f'forge --json run next "{slug}"',
                mutating=True,
                recommended=True,
            ),
            _choice(
                "review_diff",
                "Review diff",
                "See what changed before retrying.",
                "command",
                command=f'forge --json review diff "{slug}" --step "{step_id}"',
            ),
            _choice(
                "review_evidence",
                "Review evidence",
                "See which checks passed or failed.",
                "command",
                command=f'forge --json review evidence "{slug}" --step "{step_id}"',
            ),
            _choice(
                "features",
                "Explore features",
                "Browse every Forge capability by category.",
                "feature_hub",
            ),
            _choice(
                "pause",
                "Pause project",
                "Save your place and stop for now.",
                "command",
                command=f'forge --json pause "{slug}" --reason "paused after failed step"',
                mutating=True,
            ),
            _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
            _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
        ]
        error_text = step.get("error") or "The previous attempt did not finish."
        return _envelope(
            choice_id,
            headline="The previous step did not finish",
            message=f"{error_text} You can review the details or prepare a fresh approval card.",
            narration=[
                "The last step did not finish.",
                f"The reason Forge recorded is: {error_text}",
                "You can inspect the diff or evidence, or prepare a fresh approval card to try again.",
            ],
            project=public,
            progress=progress,
            card=card,
            choices=choices,
            question_header="Step needs attention",
            question_prompt="What would you like to do?",
            extra={"step_id": step_id, "error": error_text},
        )
    # Normal approval screen
    risk = str((card or {}).get("risk") or "medium").lower()
    diff = (card or {}).get("diff") or {}
    raw_tree = diff.get("working_tree")
    tree: dict[str, Any] = raw_tree if isinstance(raw_tree, dict) else {}
    has_changes = bool(tree.get("dirty") or diff.get("patch"))
    approve_command = (
        f'forge --json run "{slug}" --action approve --step "{step_id}" '
        f'--card-hash "{(card or {}).get("hash", "<card-hash>")}" --reviewer user'
    )
    approve_recommended = not has_changes and risk not in ("high", "critical")
    choices = [
        _choice(
            "approve",
            "Approve and run",
            "Approve this exact card and let Forge execute the step.",
            "command",
            command=approve_command,
            mutating=True,
            recommended=approve_recommended,
        ),
        _choice(
            "review_diff",
            "Review diff",
            "See the exact code changes before approving.",
            "command",
            command=f'forge --json review diff "{slug}" --step "{step_id}"',
            recommended=has_changes or risk in ("high", "critical"),
        ),
        _choice(
            "review_evidence",
            "Review evidence",
            "Inspect artifacts, security, browser, verification and gate evidence.",
            "command",
            command=f'forge --json review evidence "{slug}" --step "{step_id}"',
        ),
        _choice(
            "reject",
            "Reject step",
            "Stop this step and tell Forge what must change.",
            "input_command",
            command=f'forge --json run "{slug}" --action reject --step "{step_id}" --reason "<reason>"',
            mutating=True,
            needs_input={
                "id": "reason",
                "prompt": "What should change before this step can run?",
                "required": True,
            },
        ),
        _choice(
            "pause",
            "Pause project",
            "Save your place and stop for now.",
            "command",
            command=f'forge --json pause "{slug}" --reason "paused from interactive Forge session"',
            mutating=True,
        ),
        _choice(
            "features",
            "Explore features",
            "Browse every Forge capability by category.",
            "feature_hub",
        ),
        _choice("switch", "Switch project", "Choose another Forge project.", "projects"),
        _choice("exit", "Exit Forge", "Leave the interactive session.", "exit"),
    ]
    failure = (card or {}).get("failure") or {}
    acts_on = (card or {}).get("acts_on") or {}
    runs = (card or {}).get("runs") or []
    changes = (card or {}).get("changes") or {}
    step_title = step.get("title") or "Next step"
    detail = step.get("detail") or "Forge is ready to run the next approved step."
    rollback = (
        failure.get("rollback")
        or failure.get("rejection")
        or "Forge stops and keeps the previous state."
    )
    narration = [
        f"Next up: {step_title}.",
        detail,
        f"It works inside {acts_on.get('root') or project['root']} and is rated {risk} risk.",
    ]
    if runs:
        narration.append("It will run: " + "; ".join(str(row) for row in runs[:4]) + ".")
    planned_count = changes.get("planned_count")
    if planned_count:
        narration.append(f"It plans {planned_count} change(s).")
    narration.append(f"If it fails: {rollback}")
    message = (
        f"Forge is ready for the next step: {step_title}. Review the card below. "
        f"Approve only if this exact action, folder and plan look right."
    )
    return _envelope(
        "approval",
        headline=f"Approve: {step_title}",
        message=message,
        narration=narration,
        project=public,
        progress=progress,
        card=card,
        choices=choices,
        question_header="Approve step?",
        question_prompt="What would you like to do with this step?",
        extra={
            "step_id": step_id,
            "step": {
                "id": step_id,
                "kind": kind,
                "title": step_title,
                "detail": detail,
                "status": status,
                "workspace": step.get("workspace"),
            },
            "card_hash": (card or {}).get("hash"),
            "approval": {
                "single_use": True,
                "ttl_minutes": ((card or {}).get("approval") or {}).get("ttl_minutes", 30),
                "needs_explicit_confirmation": True,
            },
        },
    )


def _features_hub(
    project: dict[str, Any] | None = None, category: str | None = None
) -> dict[str, Any]:
    if category:
        cat = next((row for row in CATEGORIES if row["id"] == category), None)
        if cat is None:
            raise ForgeError(f"unknown feature category: {category}", "session_feature")
        features = _filter_features(category)
        choices = [
            _choice(
                f"feature:{row['id']}",
                row["label"],
                row["summary"],
                "feature",
                project=(project.get("slug") if project else None),
            )
            for row in features
        ]
        choices.append(
            _choice(
                "back_categories",
                "Back to categories",
                "Return to the feature categories.",
                "feature_hub",
            )
        )
        if project:
            choices.append(
                _choice(
                    "back_project",
                    "Back to project",
                    "Return to your project dashboard.",
                    "project",
                    project=project.get("slug"),
                )
            )
        choices.append(_choice("exit", "Exit Forge", "Leave the interactive session.", "exit"))
        return _envelope(
            "feature_category",
            headline=cat["label"],
            message=cat["description"],
            narration=[f"{cat['label']}: {cat['description']}"],
            project=_project_public(project, _base_view(project)) if project else None,
            choices=choices,
            question_header=cat["label"][:30],
            question_prompt="Which capability would you like to use?",
            feature_hub={
                "category": cat,
                "features": features,
                "categories": copy.deepcopy(CATEGORIES),
            },
        )
    choices = [
        _choice(
            f"category:{row['id']}",
            row["label"],
            row["description"],
            "feature_hub",
        )
        for row in CATEGORIES
    ]
    if project:
        choices.append(
            _choice(
                "back_project",
                "Back to project",
                "Return to your project dashboard.",
                "project",
                project=project.get("slug"),
            )
        )
    else:
        choices.append(
            _choice("back_home", "Back to home", "Return to the welcome screen.", "home")
        )
    choices.append(_choice("exit", "Exit Forge", "Leave the interactive session.", "exit"))
    return _envelope(
        "feature_hub",
        headline="Explore Forge features",
        message="Every Forge capability is grouped into friendly categories. Pick a category, then a capability, and Forge will show the exact actions and commands.",
        narration=[
            "This is the Forge feature library. Nothing here runs until you choose an action.",
            "Pick a category to see what Forge can do there.",
        ],
        project=_project_public(project, _base_view(project)) if project else None,
        choices=choices,
        question_header="Feature categories",
        question_prompt="Which area of Forge would you like to explore?",
        feature_hub={"categories": copy.deepcopy(CATEGORIES), "count": len(FEATURES)},
    )


def _feature_screen(project: dict[str, Any] | None, feature_id: str) -> dict[str, Any]:
    feature = _feature(feature_id)
    if feature is None:
        raise ForgeError(f"unknown Forge feature: {feature_id}", "session_feature")
    detail = _feature_detail(feature, project)
    choices = [
        _choice(
            f"action:{idx}:{action['label']}",
            action["label"],
            ("Runs: " + action["command"])[:300],
            "command",
            command=action["command"],
            mutating=bool(action.get("mutating", False)),
        )
        for idx, action in enumerate(detail["actions"][:8])
    ]
    if detail.get("project_missing"):
        choices.insert(
            0,
            _choice(
                "choose_project",
                "Choose a project",
                "Select a Forge project so commands can be filled in.",
                "projects",
                recommended=True,
            ),
        )
    category = next((c for c in CATEGORIES if c["id"] == detail["category"]), None)
    choices.append(
        _choice(
            "back_category",
            f"Back to {category['label'] if category else 'category'}",
            "Return to this feature category.",
            "feature_hub",
            project=project.get("slug") if project else None,
        )
    )
    if project:
        choices.append(
            _choice(
                "back_project",
                "Back to project",
                "Return to your project dashboard.",
                "project",
                project=project.get("slug"),
            )
        )
    choices.append(_choice("exit", "Exit Forge", "Leave the interactive session.", "exit"))
    narration = [
        f"{detail['label']}: {detail['summary']}",
        f"Best used for: {detail['good_for']}",
    ]
    if detail.get("notes"):
        narration.extend(str(row) for row in detail["notes"])
    narration.append(
        "Choose an action below. Forge will ask for any missing details before running it; mutating actions still require your explicit confirmation."
    )
    return _envelope(
        "feature_detail",
        headline=detail["label"],
        message=detail["summary"],
        narration=narration,
        project=_project_public(project, _base_view(project)) if project else None,
        choices=choices,
        question_header=detail["label"][:30],
        question_prompt="What would you like to do?",
        feature=detail,
        feature_hub={
            "category": category,
            "categories": copy.deepcopy(CATEGORIES),
            "count": len(FEATURES),
        },
    )


def build(
    config: Config,
    *,
    project_ref: str | None = None,
    project_path: str | Path | None = None,
    action: str = "home",
    feature_id: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    project: dict[str, Any] | None = None
    if project_ref or project_path:
        project, _root = resolve_project(
            config, project_ref, Path(project_path) if project_path else None
        )
        project = copy.deepcopy(project)
    if action == "features":
        return _features_hub(project, category)
    if action == "feature":
        if not feature_id:
            raise ForgeError("session feature requires --feature", "session_feature")
        return _feature_screen(project, feature_id)
    if action == "welcome":
        return _screen_welcome()
    if action == "projects":
        projects = registry.list_projects(config)
        active_id = None
        active = read_json(ui.active_file(config), {}) or {}
        if isinstance(active, dict):
            active_id = active.get("project_id")
        return _screen_projects(projects, active_id)
    if action == "project":
        if project is None:
            raise ForgeError("session project requires a project name or --path", "session_project")
        return _screen_project(project)
    if action != "home":
        raise ForgeError(
            "session action must be home, project, projects, welcome, features or feature",
            "session_action",
        )
    if project is not None:
        return _screen_project(project)
    projects = registry.list_projects(config)
    if not projects:
        return _screen_welcome()
    active = read_json(ui.active_file(config), {}) or {}
    active_id = active.get("project_id") if isinstance(active, dict) else None
    return _screen_projects(projects, active_id)


def render(result: dict[str, Any]) -> str:
    lines = [str(result.get("headline") or "Forge"), "", str(result.get("message") or "")]
    narration = result.get("narration") or []
    if narration:
        lines.append("")
        lines.extend(str(row) for row in narration)
    choices = result.get("choices") or []
    if choices:
        lines.append("")
        lines.append("Choices:")
        for index, row in enumerate(choices, 1):
            marker = " (recommended)" if row.get("recommended") else ""
            lines.append(f"  {index}. {row.get('label')}{marker} - {row.get('description')}")
    return "\n".join(lines).strip()
