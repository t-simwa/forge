# 1. Vision and principles

## 1.1 Product statement

Forge is a local-first, single-user software product engineering engine. It takes a software idea, a plan or an existing codebase and drives it through an adaptive enterprise lifecycle from framing to production operation.

Forge is not a chat wrapper around a coding model. It is a stateful engineering system: every stage has a contract, every question is informed by research, every recommendation has evidence, every artifact has a hash, and every gate has an explicit status.

## 1.2 Primary user

One expert operator on this machine. Forge separates projects cleanly but does not implement teams, roles, billing or multi-tenant SaaS.

## 1.3 Product scope

Forge handles:

- greenfield software products;
- brownfield products that already have code, users or operational constraints;
- product tiers from internal tool to revenue-bearing production service;
- software-only artefacts: web apps, APIs, services, platforms, CLIs, data products and automations.

Forge does not handle physical products, pure business plans without software, or multi-tenant team collaboration in v1.

## 1.4 Design principles

1. **Research precedes judgement.** No stage recommendation is presented before evidence is gathered.
2. **The spec is the contract.** Requirements, properties, decisions and acceptance criteria are typed, versioned and traceable.
3. **Gates are not decoration.** A gate can pass, pass with conditions, fail or be waived only with a recorded reason.
4. **Resume is a first-class feature.** Every answer, artifact, research result, decision and gate is checkpointed.
5. **Evidence outlives the session.** Another session must be able to reconstruct why a decision was made.
6. **Local-first by default.** Network access, billed research and external side effects require explicit policy.
7. **Selective integration.** Prefer a small number of proven runtime dependencies and borrow patterns from the rest.
8. **Independent validation.** The agent that generates a change is not the only authority that accepts it.
9. **Modular monolith.** One deployable engine, clear module boundaries, no premature microservices.
10. **Documentation is an artifact.** A stage is not complete if its dossier section and evidence are missing.

## 1.5 Relationship to SDD Engine

Forge is a separate product and repository. It may reuse proven ideas from SDD Engine — project registry, stage state, question contracts, batch research and evidence gates — but it does not import SDD Engine state, share its lifecycle or depend on its runtime.

## 1.6 Relationship to Kilo

Kilo is the authoring and interaction surface. The active Kilo model writes specs, research syntheses, code and documents. Forge owns:

- lifecycle state and gates;
- project registry and resume;
- research requests and evidence ledger;
- question batches and recommendations;
- spec traceability;
- artifact manifests and documentation;
- integration policy and capability matrix.

Forge must remain usable from a terminal without Kilo, but the primary experience is `/forge` plus the `forge` CLI.

## 1.7 Non-goals

- multi-user collaboration and permissions;
- hosted SaaS operation of Forge itself;
- replacing a coding agent;
- automatic merge, deploy or purchase without approval;
- generic project management for non-software work;
- being a diagram editor or a document converter.

## 1.8 Success definition

Forge succeeds when a new session can resume a paused project with full context, show the next required action, explain why it is next, and produce a gate-ready artifact package without reconstructing history from chat.
