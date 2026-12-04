---
id: ENG-AIW-001
title: AI Workspace Master Engineering Specification
type: eng
status: template
related: [PRD-AIW-001, ARC-WORKSPACE-001]
---

# AI Workspace Master Engineering Specification

How the control plane in [AI_WORKSPACE_MASTER_PRD.md](AI_WORKSPACE_MASTER_PRD.md) is built.
Topology diagrams are in [ARCHITECTURE.md](ARCHITECTURE.md); runtime state machines in
[RUNTIME_PROTOCOLS.md](RUNTIME_PROTOCOLS.md).

> [!IMPORTANT]
> Every component reads its paths from `workspace.config.json`, supports a dry run for each side
> effect, and prints a JSON receipt for each action it takes.

## 1. Evidence rules

| Claim | Evidence that settles it |
|:---|:---|
| a service is healthy | a read-back of its health probe, with the identity it returns |
| a hook, daemon or rule is installed | a read-back of the installed file or job after install |
| a task cost N | telemetry or usage logs; a gap is reported as unknown |
| work is done, merged, restored or closed | a helper receipt or a read-back from the same turn |

## 2. Data flow

```mermaid
flowchart TB
  subgraph PLAN["1. Route"]
    direction LR
    Config[("Workspace config<br/>workspace.config.json")] --> Loader["Config loader<br/>config_loader.py"]
    Loader --> Route["Router<br/>route.py"]
    Matrix[("Routing matrix<br/>routing_matrix.json")] --> Route
    Snap[("Headroom snapshot")] --> Route
    Route -->|"routing record"| Card[("Task card<br/>.swarm/cards")]
  end
  subgraph RUN["2. Dispatch and run"]
    direction LR
    Lease[("Lease<br/>.swarm/leases")] --> WT["Worktree adapter<br/>worktree_adapter.py"]
    WT --> Worker["Worker<br/>own worktree"]
    Worker -->|"Pidgin"| Bus[("Wake bus<br/>.swarm/wake.jsonl")]
    Bus --> Sup["Supervisor"]
    Sup --> State[("Task state<br/>tasks_state.json")]
  end
  subgraph PROVE["3. Prove and merge"]
    direction LR
    Eval["Evaluator<br/>evaluator.py"] --> Outcomes[("Outcomes, feeds trust map<br/>outcomes.jsonl")]
    Eval -->|"MERGE_READY"| Merge["Merger<br/>merge_branch.py"]
    Merge --> Repo[("Workspace repo")]
  end
  subgraph SAFE["Safety net"]
    direction LR
    Safe["Git guard<br/>git_safe.py"] --> Rescue[("Rescue refs<br/>refs/rescue")]
  end
  PLAN -->|"task card"| RUN
  RUN -->|"DONE + branch"| PROVE
  RUN ~~~ SAFE
  class Route,Sup ctrl
  class Loader,WT,Worker,Safe infra
  class Eval gate
  class Merge ok
  class Config,Matrix,Snap,Card,Lease,Bus,State,Outcomes,Repo,Rescue store
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  style PLAN fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
  style RUN fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
  style PROVE fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
  style SAFE fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
```

| Store | Writer | Readers | Shape |
|:---|:---|:---|:---|
| `.swarm/cards/<slug>.md` | orchestrator | worker, evaluator | Markdown card, routing header on line 1 |
| `.swarm/leases/<task-id>.json` | dispatcher | supervisor | one JSON object per running task |
| `.swarm/wake.jsonl` | wake adapter | supervisor, orchestrator | one Pidgin record per line with an event id |
| `.swarm/tasks_state.json` | supervisor | orchestrator, Foreman | task id to state, attempt, tier, last event id |
| `.swarm/outcomes.jsonl` | evaluator | supervisor, router | append-only verdict rows |
| `.swarm/hooks.jsonl` | hooks | owner, reviewer | allow, deny and shadow decisions |
| `refs/rescue/<ts>-<label>` | `git_safe.py` | owner, successor agents | snapshot commits of tracked changes |

## 3. Control-plane components

| Component | File | Contract |
|:---|:---|:---|
| Config loader | [`scripts/config_loader.py`](../scripts/config_loader.py) | resolves `workspace.config.json`; every script reads paths from it |
| Router | [`scripts/route.py`](../scripts/route.py) | shape plus snapshot in, routing record out; nonzero exit on `no_eligible_tier` or `seat_unavailable` |
| Matrix | [`scripts/routing_matrix.json`](../scripts/routing_matrix.json) | single source of truth; docs verified against it |
| Evaluator | [`scripts/evaluator.py`](../scripts/evaluator.py) | DONE file plus branch in, MERGE_READY or QUARANTINED out |
| Merge helper | [`scripts/merge_branch.py`](../scripts/merge_branch.py) | trial merge, path allow-list, receipt |
| Git safety | [`scripts/git_safe.py`](../scripts/git_safe.py) | snapshot-first destructive verbs |
| Bootstrap | [`scripts/bootstrap_workspace.py`](../scripts/bootstrap_workspace.py) | renders and validates the live workspace |
| Adapters | `adapters/*.py` | one interface per slot; dry run on every side-effecting call |
| Hooks | `hooks/*.py` | off, shadow, enforce; shadow decisions logged to `.swarm/hooks.jsonl` |

## 4. Task card state

A card moves through a small set of states recorded in `.swarm/tasks_state.json`.

```mermaid
stateDiagram-v2
  [*] --> Drafted: card written
  Drafted --> Routed: route.py record
  Routed --> Gated: advisor GO (M3, M4)
  Routed --> Leased: lease (M0 to M2)
  Gated --> Leased: lease
  Leased --> Active: worker ACK
  Active --> Active: PROG beat
  Active --> Handoff: BLOCKED handoff
  Handoff --> Active: successor ACK
  Active --> Claimed: DONE + proof
  Claimed --> MergeReady: evaluator pass
  Claimed --> Quarantined: gate fails
  MergeReady --> Merged: merge receipt
  Quarantined --> Drafted: fresh card
  Merged --> [*]
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
  class Drafted,Routed ctrl
  class Gated,Claimed gate
  class Leased,Active,Handoff infra
  class MergeReady,Merged ok
  class Quarantined fail
```

`.swarm/tasks_state.json` holds one entry per task id:

```json
{
  "swarm-a1b2c3-0": {
    "state": "Active",
    "attempt": 1,
    "tier": "builder",
    "worktree": ".worktrees/swarm-a1b2c3-0",
    "last_event_id": "wke-1700000000000000000",
    "last_status": "PROG",
    "updated_at": "2026-01-01T00:00:00Z"
  }
}
```

## 5. Lease admission

Before spawn, the dispatcher takes a lease so each task id runs exactly once:

```mermaid
flowchart TB
  Start["Dispatch request"] --> Lock["Take fleet lock<br/>.swarm/fleet.lock"]
  Lock --> Count{"Leases below cap?"}
  Count -->|"at cap"| Wait["Bounded wait"]
  Wait --> Count
  Count -->|"yes"| Create{"Create lease<br/>O_CREAT + O_EXCL"}
  Create -->|"expired lease"| Archive[("Archive old lease<br/>expired.jsonl")]
  Archive --> Create
  Create -->|"created"| Spawn["Spawn worker"]
  Create -->|"live lease"| Hold["Hold: already running"]
  class Start,Lock ctrl
  class Count,Create gate
  class Wait infra
  class Archive store
  class Spawn ok
  class Hold fail
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
```

1. Create `.swarm/leases/<task-id>.json` with `O_CREAT | O_EXCL` (atomic on local filesystems).
   Contents: task id, attempt, tier, worktree, pid, `acquired_at`, `expires_at`.
2. A live lease holds the spawn. For an expired lease, the supervisor appends the old lease to
   `.swarm/leases/expired.jsonl` and replaces it.
3. Concurrency cap (C18): before taking a lease, hold `fcntl.flock` on `.swarm/fleet.lock`, count
   unexpired leases, and wait with bounded polling when the cap is reached.
4. The terminal event (DONE, ERR) or a handoff releases the lease.

## 6. Quarantine and rescue refs

Two safety nets keep work recoverable.

```mermaid
flowchart TB
  subgraph QUAR["Quarantine"]
    direction LR
    Q1["Evaluator gate fails"] --> Q2[("QUARANTINED row<br/>outcomes.jsonl")]
    Q2 --> Q3["Branch kept intact"]
    Q3 --> Q4["Fresh card cut"]
  end
  subgraph RESC["Rescue"]
    direction LR
    R1["Risky git verb<br/>git_safe.py"] --> R2[("Snapshot<br/>refs/rescue")]
    R2 --> R3["Verb runs<br/>receipt printed"]
    R3 --> R4["Restore<br/>git stash apply"]
  end
  QUAR ~~~ RESC
  class Q1 fail
  class Q2,R2 store
  class Q3,R1,R3 infra
  class Q4 ctrl
  class R4 ok
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
  style QUAR fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
  style RESC fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
```

| Net | Trigger | What is kept | How to restore |
|:---|:---|:---|:---|
| Quarantine | an evaluator gate fails | the worker's branch and DONE file, plus an outcome row | read the branch, cut a fresh card |
| Rescue ref | any destructive git verb through `git_safe.py` | tracked changes as a commit under `refs/rescue/` | `git stash apply <ref>` |
| Rescue dir | `git_safe.py clean --apply` | untracked files moved to `.rescue/<ts>/` | move them back |

Outcome rows are append-only: a re-evaluation appends a new row with a later timestamp.

## 7. Pareto routing

`route.py` implements the algorithm documented in [ROUTING_TABLE.md](ROUTING_TABLE.md):

1. Candidates: the shape's ladder. Weekly-capped provider families step aside when an alternative
   exists.
2. Admission per tier: meter freshness, a reading, trust floor, collision versus runway.
3. Selection: the primary when admitted and clear; otherwise rank eligible tiers by
   (scarcity, cost_vu, ladder index).
4. Shrink once (one envelope notch, one map step) before returning `no_eligible_tier`.
5. Reviewer: the first admitted tier of another family, default `economy`.

Trust is computed from the evaluator's outcome ledger, `.swarm/outcomes.jsonl`:
MERGE_READY / (MERGE_READY + QUARANTINED) per tier over the trailing 30 days, with 20 outcomes
before a cell's own rate counts. The supervisor writes the computed trust map into the headroom
snapshot under `trust`.

### Headroom snapshot schema

```json
{
  "snapshot_at": "2026-01-01T00:00:00Z",
  "pools": {"<tier>": {"state": "ok", "verdict": "clear|watch|collision", "runway_hr": 0.0, "weekly_percent": 0}},
  "trust": {"<tier>": 0.0},
  "fleet": {"cost_day_ratio": 0.0}
}
```

`state` of `ok` means the meter is fresh; any other value routes that pool as collision.
Producers: a telemetry collector, CLI usage logs, or a provider's usage API. With an empty `pools`
object, the router routes by shape alone and says so in its record.

## 8. Adapter contracts

```mermaid
classDiagram
  direction TB
  class WorktreeAdapter {
    <<interface>>
    +create(name, base) Worktree
    +launch(worktree, command) Worktree
    +remove(worktree) commands
  }
  class WakeAdapter {
    <<interface>>
    +post(task, status, payload, meta) event_id
    +read(task, limit) records
    +deliver(line)
  }
  class DaemonAdapter {
    <<interface>>
    +render(kind, services, prefix, root) files
  }
  WorktreeAdapter <|-- OrcaAdapter
  WorktreeAdapter <|-- GitTmuxAdapter
  WorktreeAdapter <|-- SubprocessAdapter
  WakeAdapter <|-- JsonlAdapter
  WakeAdapter <|-- UnixSocketAdapter
  WakeAdapter <|-- WebhookAdapter
  WakeAdapter <|-- TelegramAdapter
  WakeAdapter <|-- MatrixAdapter
```

| Adapter | File | Contract |
|:---|:---|:---|
| Worktree | [`adapters/worktree_adapter.py`](../adapters/worktree_adapter.py) | `create`, `launch`, `remove`; each returns the commands it ran, and `dry_run=True` returns them unrun |
| Wake | [`adapters/wake_adapter.py`](../adapters/wake_adapter.py) | `post` validates Pidgin, records to the JSONL bus first, delivers outward, returns `wke-<ns>`; `read` returns parsed records |
| Daemon | [`adapters/daemon_adapter.py`](../adapters/daemon_adapter.py) | `render` returns file name to content for `launchd`, `systemd`, `supervisord` or `docker_compose`, plus an install hint |

## 9. Wake Bridge protocol

| Concern | Rule |
|:---|:---|
| Format | [PIDGIN.md](PIDGIN.md); composed and parsed by the adapter |
| Durability | every line lands on the JSONL bus first; outward channels are best effort |
| Identity | event id `wke-<ns>`; the printed id is the proof a report landed |
| Liveness | newest line per task id; stall window `max(180, 2 x beat)` |
| Wake policy | the orchestrator is woken on DONE, BLOCKED and ERR |
| Provenance | `src:wrapper` and `src:supervisor` mark infrastructure lines |

## 10. Evaluator gates

Seven gates, listed in [RUNTIME_PROTOCOLS.md](RUNTIME_PROTOCOLS.md) section 5.

## 11. Observability

| Signal | Source | Use |
|:---|:---|:---|
| tool executions and outcomes | agent CLI telemetry (OpenTelemetry where available) | prove the verify command ran in the cycle |
| tokens and cost | CLI usage logs, deduplicated by request id | envelope enforcement and trust weighting |
| headroom | snapshot producer | routing |
| frames | visual adapter | visual evidence for S10 and UI work |
| hook decisions | `.swarm/hooks.jsonl` | shadow-mode tuning before enforce |

## 12. Trust, authorization and boundaries

| Boundary | Rule |
|:---|:---|
| Outward actions | pushes, publishing, messages to people and spending are `blast: external` and carry the owner's approval on the card |
| Secrets | env files outside the repository, loaded by the launch wrapper |
| Guard files | hooks and rule files are edited by an agent other than the one they bind |
| Config errors | a hook with a broken config fails open for availability and reports the problem |

## 13. Operator runbooks

| Task | Command |
|:---|:---|
| Validate the kit | `python3 scripts/verify_sanitized.py && python3 scripts/verify_blueprint_integrity.py` |
| Compile a workspace | `python3 scripts/bootstrap_workspace.py --target <dir>` |
| Route a card | `python3 scripts/route.py --shape S3` |
| Evaluate a DONE | `python3 scripts/evaluator.py --card <card> --done <file> --branch <b> --rerun --record` |
| Merge | `python3 scripts/merge_branch.py <branch> --allow-paths <own> --apply` |
| Read status | `python3 adapters/wake_adapter.py read --task <id>` |
| Render daemons | `python3 adapters/daemon_adapter.py --out .swarm/daemon` |

## 14. Engineering requirements

| Id | Requirement |
|:---|:---|
| ENG-1 | Every script reads its paths from config |
| ENG-2 | Every side-effecting adapter call supports dry run |
| ENG-3 | Routing docs and matrix are verified equal in CI or before every commit touching either |
| ENG-4 | AGENTS.md and directory disposition are verified equal |
| ENG-5 | Every helper that changes git state prints a JSON receipt |
| ENG-6 | Every watcher has a bounded wait and exits loudly on empty input |
| ENG-7 | Hooks ship in shadow and are promoted to enforce after reviewing the shadow log |
