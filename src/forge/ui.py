from __future__ import annotations

import copy
import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import autonomy as autonomy_engine
from . import card as card_engine
from . import telemetry
from .artifacts import audit as artifact_audit
from .artifacts import list_artifacts
from .config import Config
from .core import ForgeError, now, read_json, read_jsonl, write_json
from .lifecycle import STAGE_INDEX, STAGES, ensure_stage_state, navigator
from .questions import for_stage
from .registry import list_projects
from .state import next_action, pause, resolve_project, resume, save_project, update_registry_row

PHASES = [
    (
        "Understand",
        ["intake", "opportunity", "users", "experience", "feasibility", "business-case"],
    ),
    ("Set standards", ["constitution"]),
    ("Design", ["requirements", "architecture", "security", "data"]),
    ("Plan and build", ["plan", "build"]),
    ("Prove", ["verification", "production"]),
    ("Ship and operate", ["release", "operate"]),
]
PHASE_OF = {sid: phase for phase, ids in PHASES for sid in ids}


def active_file(config: Config) -> Path:
    return config.home / "active.json"


def set_active(config: Config, project: dict[str, Any]) -> None:
    write_json(
        active_file(config),
        {"project_id": project["id"], "slug": project["slug"], "updated_at": now()},
    )


def active_project(config: Config, ref: str | None = None) -> tuple[dict[str, Any], Path]:
    if ref:
        project, root = resolve_project(config, ref)
        set_active(config, project)
        return project, root
    data = read_json(active_file(config), {}) or {}
    ref = data.get("project_id")
    if ref:
        try:
            project, root = resolve_project(config, ref)
            return project, root
        except ForgeError:
            pass
    projects = list_projects(config)
    if not projects:
        raise ForgeError("no Forge projects; create one with `forge idea`", "no_project")
    project, root = resolve_project(config, projects[0]["id"])
    set_active(config, project)
    return project, root


def _stage_status(project: dict[str, Any], sid: str) -> str:
    state = project.get("stages", {}).get(sid, {})
    if project.get("current_stage") == sid:
        return "current"
    return state.get("status", "pending")


def _todos(project: dict[str, Any], stage_id: str) -> list[dict[str, Any]]:
    state = ensure_stage_state(project, stage_id)
    answers = state.get("answers", {})
    research = state.get("research", {})
    evidence = state.get("evidence", [])
    gate = state.get("gate_status", "open")
    questions = for_stage(stage_id)
    steps = [
        ("Research", research.get("status") == "complete", "research"),
        (f"Questions {len(answers)}/{len(questions)}", len(answers) == len(questions), "questions"),
        ("Artifact", bool(state.get("artifact_created")), "artifact"),
        (f"Evidence {len(evidence)}", bool(evidence), "evidence"),
        (f"Gate {gate}", gate in ("pass", "conditional", "waived"), "gate"),
    ]
    rows = []
    for index, (label, done, key) in enumerate(steps):
        rows.append(
            {
                "id": f"{stage_id}:{key}",
                "label": label,
                "status": "completed"
                if done
                else (
                    "in_progress"
                    if index == 0 or (not done and all(x[1] for x in steps[:index]))
                    else "pending"
                ),
                "kind": "step",
                "depth": 1,
            }
        )
    return rows


def status_view(project: dict[str, Any]) -> dict[str, Any]:
    project = copy.deepcopy(project)
    events = read_jsonl(Path(project["root"]) / ".forge" / "events.jsonl")
    revision = events[-1]["seq"] if events else 0
    current = project["current_stage"]
    stage = next(s for s in STAGES if s.id == current)
    state = ensure_stage_state(project, current)
    questions = for_stage(current)
    answered = len(state.get("answers", {}))
    stage_rows = []
    completed = 0
    for row in navigator(project):
        status = row["status"]
        if status == "complete":
            completed += 1
        stage_rows.append(
            {
                **row,
                "phase": PHASE_OF[row["id"]],
                "index": STAGE_INDEX[row["id"]],
            }
        )
    gate = state.get("gate_status", "open")
    research = state.get("research", {})
    runbook = autonomy_engine.view(project)
    tone = "neutral"
    if project.get("status") == "paused":
        tone = "paused"
    elif gate == "fail":
        tone = "error"
    elif gate in ("pass", "conditional", "waived"):
        tone = "success"
    elif research.get("status") != "complete":
        tone = "research"
    return {
        "ok": True,
        "revision": revision,
        "telemetry": telemetry.summary(project, limit=5),
        "project": {
            "id": project["id"],
            "slug": project["slug"],
            "name": project["name"],
            "status": project["status"],
            "profile": project["profile"],
            "root": project["root"],
        },
        "phase": PHASE_OF[current],
        "stage": {
            "id": stage.id,
            "index": STAGE_INDEX[current],
            "name": stage.name,
            "gate": stage.gate,
            "status": "current",
            "gate_status": gate,
            "tone": tone,
        },
        "progress": {
            "completed": completed,
            "total": len(STAGES),
            "percent": round(completed / len(STAGES) * 100),
        },
        "research": {
            "status": research.get("status", "not_started"),
            "sources": len(research.get("sources", [])),
            "budget": project.get("research_budget", {}),
        },
        "questions": {"answered": answered, "total": len(questions)},
        "gate": {"id": stage.gate, "status": gate, "evidence": len(state.get("evidence", []))},
        "todos": _todos(project, current),
        "autonomy": runbook,
        "artifacts": {
            "total": len(list_artifacts(project)),
            "current_stage": len(list_artifacts(project, current)),
            "missing": artifact_audit(project)["missing"],
        },
        "stages": stage_rows,
        "next_action": next_action(project),
        "warnings": project.get("warnings", []),
        "updated_at": now(),
    }


def _db(config: Config, ref: str | None) -> dict[str, Any]:
    project, _ = active_project(config, ref)
    return status_view(project)


def projects_view(config: Config) -> list[dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "slug": p["slug"],
            "name": p["name"],
            "status": p["status"],
            "current_stage": p["current_stage"],
        }
        for p in list_projects(config)
    ]


def portfolio_view(config: Config) -> dict[str, Any]:
    projects = []
    for row in list_projects(config):
        try:
            project, _root = resolve_project(config, row["id"])
        except ForgeError:
            continue
        projects.append(project)
    return telemetry.portfolio(projects)


DASHBOARD = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Forge Run Inspector</title>
<style>
:root{--ink:#17202c;--navy:#0d192b;--panel:#13243c;--panel2:#18304f;--gold:#b7862f;--paper:#f5f1e8;--muted:#8fa0b5;--line:#28415f;--green:#4ade80;--amber:#fbbf24;--red:#f87171;--blue:#7dd3fc}
*{box-sizing:border-box}body{margin:0;background:var(--navy);color:#e8eef7;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
header{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:18px 24px;border-bottom:1px solid var(--line);background:linear-gradient(135deg,#0a1322,#152b4a)}
h1{margin:0;font:700 24px Georgia,serif}.muted{color:var(--muted)}.wrap{max-width:1400px;margin:0 auto;padding:20px;display:grid;grid-template-columns:1.25fr .75fr;gap:16px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}.panel h2{margin:0 0 10px;font-size:14px;letter-spacing:.08em;text-transform:uppercase;color:#c9d7e8}
.current{display:flex;gap:14px;align-items:center}.dot{width:12px;height:12px;border-radius:50%;background:var(--green);box-shadow:0 0 12px currentColor}.title{font:700 24px Georgia,serif}.phase{color:var(--gold);font:700 11px Arial;text-transform:uppercase;letter-spacing:.12em}
.bar{height:10px;background:#0a1526;border:1px solid var(--line);border-radius:999px;overflow:hidden;margin:12px 0}.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--gold),#f2d28a);width:0;transition:width .4s}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.kpi{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:10px}.kpi b{display:block;font-size:20px;color:#fff}.kpi span{font-size:11px;color:var(--muted)}
.stages{display:flex;flex-direction:column;gap:2px;max-height:620px;overflow:auto}.stage{display:grid;grid-template-columns:26px 1fr auto;gap:8px;align-items:center;padding:6px 8px;border-radius:6px}.stage.current{background:rgba(183,134,47,.14);border:1px solid rgba(183,134,47,.45)}.ico{font:700 14px monospace;text-align:center}.done{color:var(--green)}.now{color:var(--blue)}.wait{color:#64748b}.bad{color:var(--red)}.skip{color:#64748b;text-decoration:line-through}.gate{font:10px monospace;color:var(--muted)}
.todos{display:flex;flex-direction:column;gap:4px}.todo{display:flex;gap:8px;padding:5px 0;border-bottom:1px solid rgba(40,65,95,.5)}.todo.done{opacity:.55;text-decoration:line-through}.todo.now{color:var(--blue);font-weight:700}
.next{background:linear-gradient(135deg,#1b3155,#2b1f3f);border:1px solid var(--gold);border-radius:10px;padding:12px;margin-top:10px}.next b{display:block;color:var(--gold);font-size:10px;letter-spacing:.12em;text-transform:uppercase}
button{background:var(--panel2);color:#e8eef7;border:1px solid var(--line);border-radius:6px;padding:7px 10px;cursor:pointer;font:600 12px inherit}button:hover{border-color:var(--gold)}
select{background:#0a1526;color:#e8eef7;border:1px solid var(--line);border-radius:6px;padding:7px}
.todo-title{margin:18px 0 6px;font-size:12px;text-transform:uppercase;letter-spacing:.1em;color:#c9d7e8}
.tabs{display:flex;gap:4px;background:#0a1526;border:1px solid var(--line);border-radius:8px;padding:3px}.tab{background:transparent;border:0;color:var(--muted);padding:5px 10px}.tab.active{background:var(--gold);color:#111;border-radius:5px}.artifact-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.artifact{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:10px}.artifact a{color:#fff;font-weight:700}.artifact .meta{color:var(--muted);font-size:11px;margin:4px 0}.artifact .badge2{display:inline-block;font:700 9px Arial;padding:1px 5px;border-radius:3px;background:#334155;color:#e2e8f0}.approved{background:#14532d!important;color:#bbf7d0!important}.draft{background:#7f1d1d!important;color:#fecaca!important}@media(max-width:950px){.wrap{grid-template-columns:1fr}.kpis{grid-template-columns:1fr 1fr}.artifact-grid{grid-template-columns:1fr}}
</style></head><body>
<header><div><div class="muted" style="font-size:11px;letter-spacing:.16em;text-transform:uppercase">Forge - live run inspector</div><h1 id="project">Loading...</h1><div class="muted" id="sub">Connecting to Forge</div></div><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><div class="tabs"><button id="tabRun" class="tab active">Run</button><button id="tabArtifacts" class="tab">Artifacts <span id="acount">0</span></button><button id="tabTelemetry" class="tab">Telemetry</button><button id="tabPortfolio" class="tab">Portfolio</button></div><select id="projects"></select><button id="pause">Pause</button><button id="resume">Resume</button></div></header>
<div class="wrap"><section id="runView" style="display:contents"><main class="panel"><div class="current"><span class="dot" id="dot"></span><div><div class="phase" id="phase">-</div><div class="title" id="stage">-</div></div></div><div class="bar"><i id="bar"></i></div><div class="kpis"><div class="kpi"><b id="pct">0%</b><span>lifecycle</span></div><div class="kpi"><b id="research">-</b><span>research</span></div><div class="kpi"><b id="questions">0/0</b><span>questions</span></div><div class="kpi"><b id="gate">-</b><span>gate</span></div></div><div class="todo-title">Current stage steps</div><div class="todos" id="todos"></div><div class="todo-title">Approval runbook</div><div id="runbook" class="todos"></div><div class="next"><b>Next action</b><span id="next">-</span></div><div class="todo-title">Lifecycle</div><div class="stages" id="stages"></div></main>
<aside class="panel"><h2>Stage detail</h2><div id="detail" class="muted">No stage selected.</div><h2 style="margin-top:18px">Warnings</h2><div id="warnings" class="muted">None.</div><h2 style="margin-top:18px">Artifacts</h2><div id="stageArtifacts" class="muted">No artifacts for this stage.</div></aside></section>
<section id="artifactView" class="panel" style="display:none;grid-column:1/-1"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px"><h2 style="margin:0">Artifact library</h2><select id="stageFilter"><option value="">All stages</option></select></div><div id="artifactList" class="artifact-grid" style="margin-top:12px"></div></section><section id="telemetryView" class="panel" style="display:none;grid-column:1/-1"><h2>Telemetry and cost</h2><div id="telemetrySummary" class="muted">No telemetry recorded yet.</div><div class="todo-title">Recent runs</div><div id="telemetryRuns" class="todos"></div><div class="todo-title">Metrics</div><div id="telemetryMetrics" class="todos"></div><div class="todo-title">Cost by stage</div><div id="telemetryCost" class="todos"></div></section><section id="portfolioView" class="panel" style="display:none;grid-column:1/-1"><h2>Portfolio</h2><div id="portfolioSummary" class="muted">No portfolio data.</div><div class="todo-title">Projects</div><div id="portfolioProjects" class="todos"></div><div class="todo-title">Stage comparison</div><div id="portfolioStages" class="todos"></div></section></div>
<script>
let data=null, selected=null;
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const glyph={complete:'OK',current:'>>',pending:'..',skipped:'-',fail:'!',pass:'OK',conditional:'!',waived:'-',open:'..'};
function cardHtml(card){const s=card.step||{},a=card.acts_on||{},c=card.changes||{},d=card.diff||{},p=card.policy||{},b=card.budget||{},ap=card.approval||{};const scope=ap.scope||{};const pv=card.preview||{},pvd=pv.diff||{},pvc=pv.commands||[],pva=pv.artifacts||[],pve=pv.environment||{},pvr=pve.repository||{},pvre=pve.release||{};const ev=(card.evidence||[]).map(r=>`<div class="muted">[${esc(r.status)}] ${esc(r.label)} - ${esc(r.detail)}</div>`).join('');const planned=(c.planned||[]).slice(0,8).map(r=>`<div class="muted">${esc(r.title||r.key||r.id||r.kind)}${r.validation?' - '+esc(r.validation):''}</div>`).join('');const files=(c.files||[]).slice(0,8).map(esc).join(', ');return `<div style="border:1px solid #334155;border-radius:10px;padding:12px;margin:8px 0"><div style="display:flex;justify-content:space-between;gap:10px"><b>${esc(s.title)}</b><span class="badge2">${esc(card.risk)} RISK</span></div><div class="muted">${esc(s.detail)}</div><div class="muted" style="margin-top:8px"><b>ACTS ON</b> ${esc(a.root)}<br>branch ${esc(a.branch||'none')} @ ${esc((a.commit||'none').slice(0,10))} - ${a.dirty?'dirty':'clean'} working tree</div><div class="muted" style="margin-top:8px"><b>CHANGES</b> ${c.planned_count||0} planned - ${esc(d.headline)}<br>${planned}${files?'<br>files: '+esc(files):''}</div><div class="muted" style="margin-top:8px"><b>PREVIEW</b> diff ${esc(pvd.headline||d.headline)}<br>${pvc.slice(0,4).map(esc).join('<br>')||'no command preview'}<br>${pva.slice(0,4).map(r=>esc((r.path||'')+' ['+(r.exists?'exists':'planned')+']')).join('<br>')||'no artifacts'}<br>root ${esc(pve.root||a.root)} - stage ${esc(pve.stage||'')} - executor ${esc(pve.executor||b.executor)} - repo ${esc((pvr.owner||'unset')+'/'+(pvr.name||'unset'))} - release ${esc(pvre.tag||'')}</div><div class="muted" style="margin-top:8px"><b>RUNS</b> ${esc((card.runs||[]).join(' | '))}</div><div class="muted" style="margin-top:8px"><b>EVIDENCE</b>${ev||' none'}</div><div class="muted" style="margin-top:8px"><b>POLICY</b> ${esc(p.profile)} - network ${esc(p.network)} - secrets ${esc(p.secrets)} - violations ${p.violations||0}</div><div class="muted" style="margin-top:8px"><b>BUDGET</b> not tracked - executor ${esc(b.executor)} - repair attempts ${esc(b.repair_attempts)} - spend ${esc(b.spend)}</div><div class="muted" style="margin-top:8px"><b>APPROVAL</b> single use - expires ${esc(ap.ttl_minutes)} min - step ${esc(scope.step_id)} - commit ${esc((scope.commit||'none').slice(0,10))}</div><div class="muted" style="margin-top:8px"><b>IF IT FAILS</b> ${esc((card.failure||{}).rollback)}<br>${esc((card.failure||{}).rejection)}</div><div style="display:flex;gap:6px;margin-top:10px;flex-wrap:wrap"><button onclick="runAction('approve','${s.id}',null,'${card.hash}')">Approve &amp; execute</button><button onclick="runReject('${s.id}')">Reject</button><button onclick="runReview('diff','${s.id}')">Diff</button><button onclick="runReview('evidence','${s.id}')">Evidence</button></div><pre id="review" class="muted" style="white-space:pre-wrap;max-height:260px;overflow:auto;margin-top:8px"></pre></div>`}
function render(d){data=d; $('project').textContent=d.project.name; $('sub').textContent=d.project.profile+' - '+d.project.status+' - revision '+d.revision;
 $('phase').textContent=d.phase; $('stage').textContent='G'+d.stage.index+' - '+d.stage.name; $('dot').style.background=d.stage.tone==='error'?'#f87171':d.stage.tone==='research'?'#7dd3fc':d.stage.tone==='paused'?'#fbbf24':'#4ade80';
 $('dot').style.color=$('dot').style.background; $('bar').style.width=d.progress.percent+'%'; $('pct').textContent=d.progress.percent+'%';
 $('research').textContent=d.research.status==='complete'?d.research.sources+' sources':d.research.status.replace('_',' '); $('questions').textContent=d.questions.answered+'/'+d.questions.total; $('gate').textContent=d.gate.status;
 $('next').textContent=d.next_action; $('todos').innerHTML=d.todos.map(t=>`<div class="todo ${t.status==='completed'?'done':t.status==='in_progress'?'now':''}"><span>${glyph[t.status]||'..'}</span><span>${esc(t.label)}</span></div>`).join('');
 const run=d.autonomy||{}; const step=run.current_step;
 $('runbook').innerHTML=run.card?cardHtml(run.card):step?`<div class="todo now"><span>${step.status==='running'?'>>':step.status==='failed'?'!':'?'}</span><span><b>${esc(step.title)}</b><br><span class="muted">${esc(step.detail)}</span></span></div>`:'<div class="muted">All steps in this stage are complete.</div>';
 $('stages').innerHTML=d.stages.map(s=>`<div class="stage ${s.current?'current':''}" data-id="${s.id}"><span class="ico ${s.status==='complete'?'done':s.current?'now':s.status==='fail'?'bad':s.status==='skipped'?'skip':'wait'}">${glyph[s.status]||'..'}</span><span>${s.number}. ${esc(s.name)}</span><span class="gate">G${s.number} ${esc(s.gate_status)}</span></div>`).join('');
 document.querySelectorAll('.stage').forEach(el=>el.onclick=()=>{selected=el.dataset.id; detail()});
 $('warnings').textContent=d.warnings?.length?d.warnings.join(' - '):'None.'; detail();}
async function loadTelemetry(){if(!data)return;try{const r=await fetch('/api/telemetry?project='+encodeURIComponent(data.project.id)+'&cost=1');const d=await r.json();const s=d.summary||{};const t=(d.metrics||{}).total||{};const tok=t.tokens||{};const cost=t.cost||{};$('telemetrySummary').innerHTML=`<b>${s.runs||0}</b> runs, <b>${s.attempts||0}</b> attempts, <b>${s.spans||0}</b> spans<br>${tok.input||0} input / ${tok.output||0} output / ${tok.reasoning||0} reasoning tokens<br>$${Number(cost.amount||0).toFixed(6)} ${cost.captured?'captured':'cost not captured'}`;$('telemetryRuns').innerHTML=(d.runs||[]).slice().reverse().map(r=>`<div class="todo"><span class="gate">${esc(r.status)}</span><div><b>${esc(r.step_kind)}</b> ${esc(r.stage)}<div class="muted">${esc(r.id)} - ${r.duration_ms||0}ms - ${r.attempts||0} attempts - trace ${esc(r.trace_id)}</div></div></div>`).join('')||'<div class="muted">No runs recorded.</div>';const keys=['step_success_rate','first_pass_verification_rate','rework_rate','approval_latency_seconds','approval_reversal_rate','escaped_defects','spec_coverage','mutation_score'];$('telemetryMetrics').innerHTML=keys.map(k=>{const m=(d.metrics||{})[k]||{};const v=m.value==null?(m.reason||'not recorded'):m.value;return `<div class="todo"><b>${esc(k.replaceAll('_',' '))}</b><span>${esc(v)}</span></div>`}).join('');const rows=((d.cost||{}).by_stage)||{};$('telemetryCost').innerHTML=Object.entries(rows).map(([k,v])=>`<div class="todo"><b>${esc(k)}</b><span>$${Number((v.cost||{}).amount||0).toFixed(6)} - ${v.duration_ms||0}ms - ${v.runs||0} runs</span></div>`).join('')||'<div class="muted">No cost recorded.</div>';}catch{$('telemetrySummary').textContent='Telemetry unavailable.'}}
async function loadPortfolio(){try{const r=await fetch('/api/portfolio');const d=await r.json();const t=d.totals||{};const c=t.cost||{};$('portfolioSummary').innerHTML=`<b>${t.projects||0}</b> projects, <b>${t.runs||0}</b> runs, <b>${t.attempts||0}</b> attempts<br>$${Number(c.amount||0).toFixed(6)} ${c.captured?'captured':'cost not captured'} - ${t.escaped_defects||0} escaped defects recorded`;const rows=(d.projects||[]).map(p=>{const e=(p.escaped_defects||{}).value;const cost=p.cost||{};const total=Object.values(p.time_per_stage||{}).reduce((a,b)=>a+Number(b||0),0);return `<div class="todo"><b>${esc(p.name)}</b><span>${esc(p.current_stage)} - ${p.runs||0} runs - ${total}ms - $${Number(cost.amount||0).toFixed(6)} - defects ${e==null?'n/r':esc(e)}</span></div>`}).join('');$('portfolioProjects').innerHTML=rows||'<div class="muted">No projects registered.</div>';const stages=(d.stages||[]).map(s=>{const cost=s.cost||{};return `<div class="todo"><b>${esc(s.stage)}</b><span>${s.avg_duration_ms||0}ms average - $${Number(cost.amount||0).toFixed(6)} - ${s.escaped_defects||0} defects - ${(s.projects||[]).length} projects</span></div>`}).join('');$('portfolioStages').innerHTML=stages||'<div class="muted">No stage telemetry recorded.</div>';}catch{$('portfolioSummary').textContent='Portfolio unavailable.'}}
async function loadArtifacts(){if(!data)return;const r=await fetch('/api/artifacts?project='+encodeURIComponent(data.project.id)+(selectedStage?'&stage='+encodeURIComponent(selectedStage):''));const d=await r.json();const rows=d.artifacts||[];const box=document.getElementById('artifactList');box.innerHTML=rows.map(a=>`<div class="artifact"><a href="${a.preview_url}" target="_blank">${esc(a.title)}</a><div class="meta">${esc(a.stage)} / ${esc(a.key)} · v${a.version}</div><span class="badge2 ${esc(a.status)}">${esc(a.status)}</span></div>`).join('')||'<div class="muted">No artifacts recorded yet.</div>';if(data) $('stageArtifacts').innerHTML=rows.length?rows.slice(0,5).map(a=>`<div><a href="${a.preview_url}" target="_blank">${esc(a.title)}</a></div>`).join(''):'No artifacts for this stage.';}
let selectedStage='';
async function runAction(action,step,reason,cardHash){const r=await fetch('/api/run',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({action,step,reason,cardHash})});const d=await r.json();if(d.status)render(d.status);else if(d.error)alert(d.error);}
async function runReject(step){const reason=prompt('Reason for rejecting this step?');if(!reason)return;await runAction('reject',step,reason);}
async function runReview(view,step){const r=await fetch('/api/run',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({action:'review',view,step})});const d=await r.json();const box=document.getElementById('review');if(!box)return;box.textContent=d.error?d.error:(view==='diff'?(d.result?.patch||d.result?.stat||'No tracked changes.'):JSON.stringify(d.result?.artifacts?{artifacts:d.result.artifacts,security:d.result.security,gate:d.result.gate,evidence:d.result.evidence?.slice(-10)}:d.result,null,2));}
function detail(){if(!data)return;const s=data.stages.find(x=>x.id===(selected||data.stage.id));if(!s){document.getElementById('detail').textContent='No stage selected.';return}
 $('detail').innerHTML=`<div class="title" style="font-size:18px">${esc(s.name)}</div><div class="muted">Status: ${esc(s.status)} - Gate: ${esc(s.gate)} ${esc(s.gate_status)}</div><div class="muted" style="margin-top:8px">${s.current?'Current stage':'Not active'}</div>`;}
function connect(){const es=new EventSource('/api/events'); es.onmessage=e=>render(JSON.parse(e.data)); es.onerror=()=>{es.close();setTimeout(connect,2000)}}
async function load(){try{const r=await fetch('/api/status');render(await r.json())}catch{};try{const r=await fetch('/api/projects');const ps=await r.json();$('projects').innerHTML=ps.map(p=>`<option value="${p.id}" ${data&&p.id===data.project.id?'selected':''}>${esc(p.name)} - ${p.current_stage}</option>`).join('')}catch{}}
$('projects').onchange=async e=>{await fetch('/api/active',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({project:e.target.value})});load();loadArtifacts();loadTelemetry()};
$('tabRun').onclick=()=>{document.getElementById('runView').style.display='contents';document.getElementById('artifactView').style.display='none';document.getElementById('telemetryView').style.display='none';document.getElementById('portfolioView').style.display='none';$('tabRun').classList.add('active');$('tabArtifacts').classList.remove('active');$('tabTelemetry').classList.remove('active');$('tabPortfolio').classList.remove('active')};
$('tabArtifacts').onclick=async()=>{document.getElementById('runView').style.display='none';document.getElementById('artifactView').style.display='block';document.getElementById('telemetryView').style.display='none';document.getElementById('portfolioView').style.display='none';$('tabArtifacts').classList.add('active');$('tabRun').classList.remove('active');$('tabTelemetry').classList.remove('active');$('tabPortfolio').classList.remove('active');await loadArtifacts()};
$('tabTelemetry').onclick=async()=>{document.getElementById('runView').style.display='none';document.getElementById('artifactView').style.display='none';document.getElementById('telemetryView').style.display='block';document.getElementById('portfolioView').style.display='none';$('tabTelemetry').classList.add('active');$('tabRun').classList.remove('active');$('tabArtifacts').classList.remove('active');$('tabPortfolio').classList.remove('active');await loadTelemetry()};
$('tabPortfolio').onclick=async()=>{document.getElementById('runView').style.display='none';document.getElementById('artifactView').style.display='none';document.getElementById('telemetryView').style.display='none';document.getElementById('portfolioView').style.display='block';$('tabPortfolio').classList.add('active');$('tabRun').classList.remove('active');$('tabArtifacts').classList.remove('active');$('tabTelemetry').classList.remove('active');await loadPortfolio()};
$('stageFilter').onchange=async e=>{selectedStage=e.target.value;await loadArtifacts()};
$('pause').onclick=async()=>{await fetch('/api/action',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({action:'pause'})});load()};
$('resume').onclick=async()=>{await fetch('/api/action',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({action:'resume'})});load()};
load();connect();setTimeout(loadTelemetry,800);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    config: Config
    initial: str | None = None

    def log_message(self, *_args: object) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value: Any, status: int = 200) -> None:
        self._send(status, json.dumps(value).encode(), "application/json")

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send(200, DASHBOARD.encode(), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/projects":
            self._json(projects_view(self.config))
            return
        if parsed.path == "/api/portfolio":
            self._json(portfolio_view(self.config))
            return
        if parsed.path == "/api/artifacts":
            ref = parse_qs(parsed.query).get("project", [None])[0]
            try:
                project, _ = active_project(self.config, ref)
                stage = parse_qs(parsed.query).get("stage", [None])[0]
                rows = list_artifacts(project, stage)
                for item in rows:
                    item["preview_url"] = f"/artifact/{item['id']}"
                self._json({"ok": True, "artifacts": rows, "audit": artifact_audit(project, stage)})
            except ForgeError as exc:
                self._json({"ok": False, "error": str(exc)}, 404)
            return
        if parsed.path.startswith("/artifact/"):
            artifact_id = parsed.path.split("/")[-1]
            try:
                project, _ = active_project(self.config, None)
                row: dict[str, Any] | None = None
                for candidate in list_artifacts(project):
                    if candidate["id"] == artifact_id:
                        row = candidate
                        break
                if row is None:
                    raise ForgeError("artifact not found", "artifact")
                path = Path(row["rendered"].get("html") or row["path"])
                ctype = {
                    ".html": "text/html; charset=utf-8",
                    ".pdf": "application/pdf",
                    ".png": "image/png",
                    ".svg": "image/svg+xml",
                    ".json": "application/json",
                    ".csv": "text/csv; charset=utf-8",
                    ".md": "text/markdown; charset=utf-8",
                }.get(path.suffix.lower(), "application/octet-stream")
                self._send(200, path.read_bytes(), ctype)
            except (ForgeError, OSError) as exc:
                self._json({"ok": False, "error": str(exc)}, 404)
            return
        if parsed.path == "/api/telemetry":
            ref = parse_qs(parsed.query).get("project", [None])[0]
            try:
                project, _ = active_project(self.config, ref)
                self._json(
                    telemetry.view(
                        project,
                        show_cost=parse_qs(parsed.query).get("cost", ["0"])[0] in ("1", "true"),
                        limit=int(parse_qs(parsed.query).get("limit", ["50"])[0]),
                    )
                )
            except (ForgeError, ValueError) as exc:
                self._json({"ok": False, "error": str(exc)}, 404)
            return
        if parsed.path == "/api/status":
            ref = parse_qs(parsed.query).get("project", [None])[0]
            try:
                self._json(_db(self.config, ref))
            except ForgeError as exc:
                self._json({"ok": False, "error": str(exc)}, 404)
            return
        if parsed.path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            last = None
            try:
                while True:
                    try:
                        data = _db(self.config, None)
                    except ForgeError as exc:
                        data = {"ok": False, "error": str(exc)}
                    payload = json.dumps(data)
                    if payload != last:
                        self.wfile.write(f"event: status\ndata: {payload}\n\n".encode())
                        self.wfile.flush()
                        last = payload
                    time.sleep(1)
            except (BrokenPipeError, ConnectionResetError):
                return
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"ok": False, "error": "invalid json"}, 400)
            return
        if self.path == "/api/active":
            try:
                project, _ = resolve_project(self.config, body.get("project"))
                set_active(self.config, project)
                self._json({"ok": True, "project": project["id"]})
            except ForgeError as exc:
                self._json({"ok": False, "error": str(exc)}, 404)
            return
        if self.path == "/api/action":
            try:
                project, _ = active_project(self.config, None)
                action = body.get("action")
                if action == "pause":
                    pause(project, body.get("reason") or "paused from Forge inspector")
                elif action == "resume":
                    resume(project)
                else:
                    raise ForgeError("action must be pause or resume", "ui_action")
                update_registry_row(self.config, project)
                self._json({"ok": True, "status": status_view(project)})
            except ForgeError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        if self.path == "/api/run":
            try:
                project, _ = active_project(self.config, None)
                action = body.get("action")
                step = body.get("step")
                if action == "approve":
                    if not step:
                        raise ForgeError("step is required", "step")
                    result = autonomy_engine.approve(
                        project,
                        step,
                        body.get("reviewer") or "inspector",
                        card_hash=body.get("cardHash"),
                    )
                elif action == "reject":
                    if not step:
                        raise ForgeError("step is required", "step")
                    result = autonomy_engine.reject(
                        project, step, body.get("reason") or "rejected in inspector"
                    )
                elif action == "settings":
                    result = {
                        "ok": True,
                        "settings": autonomy_engine.update_settings(project, body),
                    }
                    save_project(project)
                elif action == "next":
                    result = autonomy_engine.present(project)
                elif action == "review":
                    auto = autonomy_engine.sync(project, persist=False)
                    step_id = step or auto.get("current_step")
                    row = next((item for item in auto["steps"] if item["id"] == step_id), None)
                    if not row:
                        raise ForgeError("no step to review", "step")
                    if body.get("view") == "diff":
                        result = card_engine.review_diff(project, row)
                    elif body.get("view") == "evidence":
                        result = card_engine.review_evidence(project, row)
                    else:
                        raise ForgeError("review view must be diff or evidence", "ui_review")
                else:
                    raise ForgeError(
                        "action must be approve, reject, review, settings or next", "ui_run"
                    )
                update_registry_row(self.config, project)
                self._json({"ok": True, "result": result, "status": status_view(project)})
            except ForgeError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        self._send(404, b"not found", "text/plain")


def make_server(
    config: Config, ref: str | None = None, port: int = 8766
) -> tuple[ThreadingHTTPServer, dict[str, Any]]:
    project, _ = active_project(config, ref)
    set_active(config, project)
    Handler.config = config
    Handler.initial = project["id"]
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return server, project


def serve(
    config: Config, ref: str | None = None, port: int = 8766, open_browser: bool = False
) -> None:
    server, project = make_server(config, ref, port)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    print(f"Forge Run Inspector: {url}")
    print(f"Project: {project['name']} ({project['slug']})")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
