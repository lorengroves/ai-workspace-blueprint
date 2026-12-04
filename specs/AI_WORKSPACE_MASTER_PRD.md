---
id: PRD-AIW-001
title: AI Workspace Master Product Requirements
type: prd
status: template
related: [ENG-AIW-001, ARC-WORKSPACE-001]
---

# AI Workspace Master Product Requirements

> [!IMPORTANT]
> The product is a personal control plane: one builder delegates work to a staff of AI agents
> running concurrently on one machine and gets back verified, reviewable results. Success is
> measured in **accepted results per unit of owner attention**.

## 1. The opportunity

A builder with several model subscriptions and several projects can run many coding agents at
once. The workstation turns that raw parallelism into dependable output:

| Capability | What it gives the builder |
|:---|:---|
| Isolated execution | each agent builds in its own worktree, so parallel work merges cleanly |
| Evidence-backed completion | each DONE arrives with the command output that proves it and an independent review |
| Economical routing | mechanical edits run on 1 VU tiers and deep reasoning runs where it pays off |
| Live status | heartbeats show who is working, and quota pressure reroutes work automatically |
| Calm attention | the orchestrator replies on a steady cadence and wakes the builder for decisions |

## 2. Capability map

```mermaid
flowchart LR
  Root(["AI Workspace"])
  Root --> Plan["Plan"]
  Root --> Build["Build"]
  Root --> Prove["Prove"]
  Root --> Run["Run"]
  Plan --> P1["Task cards"]
  Plan --> P2["Shape router"]
  Plan --> P3["Advisor gate"]
  Build --> B1["Isolated worktrees"]
  Build --> B2["5-tier staff"]
  Build --> B3["Foreman watcher"]
  Prove --> V1["Receipt evaluator"]
  Prove --> V2["Cross-family review"]
  Prove --> V3["Rehearsal-first merge"]
  Run --> R1["Wake Bridge"]
  Run --> R2["Guardrail hooks"]
  Run --> R3["Reboot manifest"]
  class Root human
  class Plan,P1,P2,P3 ctrl
  class Build,B1,B2,B3 infra
  class Prove,V1,V2,V3 ok
  class Run,R1,R2,R3 store
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef human fill:#7c3aed,stroke:#5b21b6,color:#ffffff
```

## 3. Personas

| Persona | Need | Successful outcome |
|:---|:---|:---|
| Builder (owner) | delegate with clear scope, keep consequential decisions | a reviewable result, its evidence, explicit blockers |
| Orchestrator agent | plan, route and verify while staff writes code | cards that workers finish from the card alone |
| Worker agent | find the right repo, work in its claimed paths, prove its work | correct worktree, scoped claim, reproducible verify command |
| Reviewer agent | judge independently of the maker | diff, verify output, a different model family |
| Operator (often the owner) | bring services back after a reboot | a manifest, health probes, read-back evidence |

## 4. User journeys

### The builder

```mermaid
journey
  title A builder's day
  section Morning
    Read overnight summary: 5: Builder
    Approve plans with /delegate: 5: Builder
  section Midday
    Answer one BLOCKED decision: 4: Builder
    Glance at heartbeats: 5: Builder
  section Evening
    Review merge receipts: 5: Builder
    Queue the next wave: 5: Builder
```

### The AI staff

```mermaid
journey
  title One task through the AI staff
  section Plan
    Write the card: 5: Orchestrator
    Return GO: 5: Advisor
  section Build
    ACK in worktree: 5: Maker
    PROG each beat: 5: Maker
    Commit and write DONE: 5: Maker
  section Prove
    Cross-family diff review: 5: Reviewer
    Rerun, return MERGE_READY: 5: Evaluator
```

| Journey | Flow | Evidence |
|:---|:---|:---|
| Approved work | intent, card, route, isolated worker, verify, review, merge | routing record, DONE file, review PASS, merge receipt |
| Advisor request | the named seat answers, or reports `seat_unavailable` | the observed model matches the pinned seat |
| Relay handoff | commit, state file, BLOCKED handoff, successor ACK | HEAD hash in the handoff meta |
| Service recovery | read the manifest, probe identity, repair with approval | health response bodies with timestamps |
| New project | Stage 1 scan classifies it, AGENTS.md and disposition updated together | `verify_agents_disposition.py` OK |

## 5. Velocity and quality targets

| Target | Measure | Goal |
|:---|:---|:---|
| Isolated execution | workers with their own worktree path and branch | 100 percent |
| Trustworthy completion | merges backed by verify output, plus review where the team requires one | 100 percent |
| Economical routing | dispatches carrying a routing record | 100 percent |
| Durable status | tasks ending in exactly one DONE or ERR, or a BLOCKED handoff | 100 percent |
| Owner attention | orchestrator replies within the turn budget | every turn |
| Tier trust | MERGED / (MERGED + QUARANTINED) per tier, trailing 30 days | at or above the 0.50 floor |
| Kit privacy | `verify_sanitized.py` result before publishing | `OK` |

## 6. Requirements

| Id | Requirement | Acceptance |
|:---|:---|:---|
| PRD-1 | Every task is described by a card that is the worker's entire prompt | a cold worker finishes from the card alone |
| PRD-2 | Every dispatch is routed by shape and headroom, with a routing record | `route.py` output is pasted on the card |
| PRD-3 | Every worker runs isolated | each task has its own worktree path and branch |
| PRD-4 | Every worker reports through the Wake Bridge on a heartbeat | silence beyond the stall window triggers a respawn |
| PRD-5 | DONE is a claim until the evaluator returns MERGE_READY | QUARANTINED work stays off the main branch |
| PRD-6 | The orchestrator writes Markdown | the delegation hook routes code writes to staff in `enforce` |
| PRD-7 | Work carries across budget limits | handoff file plus BLOCKED; successor resumes in the same worktree |
| PRD-8 | Outward actions carry owner approval | sends, pushes, purchases and host control are gated |
| PRD-9 | Every adapter slot is replaceable | models, worktree, wake, telemetry, daemon and visual chosen in config |
| PRD-10 | The kit is clean to share | `verify_sanitized.py` exits 0 before publishing |

## 7. Safeguards

| Situation | Safeguard |
|:---|:---|
| a merged commit and an installed behavior | read installed files and jobs back after install |
| a guardrail in shadow mode | AGENTS.md lists each guardrail's mode |
| a gap in telemetry | reported as unknown cost |
| a state file and the repository disagree | successors reconcile with `git log` before acting |
| a provider outage | ladders span two or more provider families |

## 8. Architecture

```mermaid
flowchart LR
  Owner["Owner<br/>intent, decisions"] --> Card["Task card<br/>and routing"]
  Card --> Worker["Isolated worker"]
  Worker --> Result[("Artifact<br/>verify output")]
  Result --> Review["Cross-family<br/>review"]
  Review --> Receipt["Evaluator<br/>merge receipt"]
  Worker -.-> Status[("Wake Bridge<br/>status")]
  Worker -.-> Metrics[("Telemetry<br/>headroom")]
  Status -.->|"updates"| Owner
  Metrics -.->|"informs"| Card
  class Owner human
  class Card ctrl
  class Worker infra
  class Result,Status,Metrics store
  class Review gate
  class Receipt ok
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef human fill:#7c3aed,stroke:#5b21b6,color:#ffffff
```

Details: [AI_WORKSPACE_MASTER_ENG.md](AI_WORKSPACE_MASTER_ENG.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

## 9. Scope

The workstation is one owner's platform, running on their own machine. It works alongside each
project's own PRD, CI and release process, and it keeps outward actions in the owner's hands.
