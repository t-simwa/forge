# 11. Validation and pilots

## 11.1 Validation order

1. **Synthetic product pilot** — exercises every lifecycle stage without external dependencies.
2. **Biashara benchmark** — maps a real, multi-module SME product onto the same lifecycle without changing the engine.
3. **Pesa-Settle integration** — optional later validation of a money-critical subsystem.

The first end-to-end pilot is synthetic, as requested. The engine must not claim production readiness from a external pilot until the synthetic pilot completes every gate.

## 11.2 Synthetic pilot

### Product

A small multi-tenant service with:

- authenticated users;
- one external payment-like API;
- an idempotent state machine;
- a Postgres database;
- a background reconciliation job;
- an operator dashboard;
- audit logs;
- a release and rollback path.

### Forge exercise

| Stage | Evidence produced |
|---|---|
| Intake | project and source inventory |
| Opportunity | research-backed problem and target user |
| Users | one primary job and measurable outcome |
| Feasibility | spike and constraint register |
| Business case | success metric and kill criterion |
| Constitution | quality and security principles |
| Requirements | EARS requirements and properties |
| Architecture | context, components, ADRs, threat model |
| Security | abuse cases and controls |
| Data | schema and idempotency model |
| Plan | three implementation waves |
| Build | wave code and tests |
| Verification | unit, property, integration and browser evidence |
| Production readiness | SLO, dashboard, backup, rollback |
| Release | versioned artifact and receipt |
| Operate | metrics review and maintenance backlog |

### Pass condition

Forge can pause after any answer, wave or gate, resume in a new process, and show the same next action with intact evidence.

## 11.3 Biashara benchmark

Biashara is not the first implementation pilot, but it is the realism benchmark. Its requirements must fit the lifecycle without special cases.

### Extracted product context

- Kenyan SME business OS;
- modular monolith, TypeScript and Postgres;
- multi-tenant by default with self-host single-tenant mode;
- invoicing shaped for eTIMS;
- M-Pesa payments through Pesa-Settle;
- payroll rules engine with effective-dated rates;
- statutory compliance calendar;
- receivables ageing and P&L;
- mobile-first, Swahili/English, offline-tolerant forms;
- plugin API;
- open-core hosting model.

### Stage mapping

| Biashara concern | Forge stage | Required evidence |
|---|---|---|
| Visa 81/19 demand evidence | Opportunity | source ledger and market synthesis |
| SME jobs: invoices, payroll, reports | Users | measurable job outcomes |
| US$10 VPS and self-host constraint | Feasibility | capacity and cost spike |
| Open-core revenue path | Business case | unit economics and kill criteria |
| Tenant isolation and payroll PII | Constitution/Security | threat model and property tests |
| eTIMS fields and statutory rules | Requirements | EARS rules and fixtures |
| Modular monolith and plugin boundary | Architecture | ADRs and context diagram |
| RLS and credential model | Data/Security | adversarial tests and secret flow |
| Payroll math | Verification | rate-matrix fixtures and mutation tests |
| Filing deadlines and backups | Production readiness | restore rehearsal and reminder test |
| Hosted/self-host release | Release | artifact identity and migration plan |

### Benchmark pass condition

Every Biashara requirement has a lifecycle home, a gate and an evidence type. Any requirement that cannot be mapped is an engine gap, not a reason to add a special stage.

## 11.4 Pilot evidence

The pilot dossier must include:

- all stage receipts;
- pause/resume transcript;
- source ledger;
- spec trace;
- wave evidence;
- gate results;
- operational readiness package;
- release receipt;
- final HTML/PDF dossier.

## 11.5 Failure criteria

The pilot fails if:

- resume requires chat history;
- a gate passes without evidence;
- a recommendation cannot be traced to research;
- an artifact changes after approval without invalidation;
- the dossier omits a stage or a gate;
- the engine needs a code path unique to the synthetic project.
