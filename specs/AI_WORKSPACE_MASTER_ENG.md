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
flowchart LR
  Config[("workspace.config.json")] --> Loader["config_loader.py"]
  Loader --> Route["route.py"]
  Matrix[("routing_matrix.json")] --> Route
  Snap[("headroom snapshot")] --> Route
  Card[(".swarm/cards/task.md")] --> Route
  Route -->|"routing record"| Card
  Card --> Lease[(".swarm/leases/task-id.json")]
  Lease --> WT["worktree_adapter.py"]
  WT --> Worker["Worker in its worktree"]
  Worker -->|"Pidgin"| Bus[(".swarm/wake.jsonl")]
  Bus --> Sup["Supervisor"]
  Sup --> State[(".swarm/tasks_state.json")]
  Worker -->|"DONE file + branch"| Eval["evaluator.py"]
  Eval --> Outcomes[(".swarm/outcomes.jsonl")]
  Outcomes -->|"trust map"| Snap
  Eval -->|"MERGE_READY"| Merge["merge_branch.py"]
  Merge --> Repo[("workspace repo")]
  Safe["git_safe.py"] --> Rescue[("refs/rescue/ts-label")]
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
  [*] --> Drafted: orchestrator writes the card
  Drafted --> Routed: route.py record pasted
  Routed --> Gated: advisor GO (M3, M4)
  Routed --> Leased: lease acquired (M0, M1, M2)
  Gated --> Leased: lease acquired
  Leased --> Active: worker ACK
  Active --> Active: PROG each beat
  Active --> Handoff: BLOCKED kind handoff
  Handoff --> Active: successor ACK kind resume
  Active --> Claimed: DONE with proof
  Claimed --> MergeReady: evaluator passes
  Claimed --> Quarantined: evaluator gate fails
  MergeReady --> Merged: merge receipt
  Quarantined --> Drafted: fresh card cut
  Merged --> [*]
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
flowchart TD
  Start["Dispatch request"] --> Lock["flock .swarm/fleet.lock"]
  Lock --> Count{"Unexpired leases below the cap?"}
  Count -->|"yes"| Create{"Create lease file with O_CREAT and O_EXCL"}
  Count -->|"at cap"| Wait["Bounded polling wait"] --> Count
  Create -->|"created"| Spawn["Spawn the worker"]
  Create -->|"live lease exists"| Hold["Hold: task already running"]
  Create -->|"expired lease"| Archive["Append old lease to expired.jsonl"] --> Create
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
flowchart LR
  subgraph Quarantine
    Q1["Evaluator gate fails"] --> Q2["QUARANTINED row in outcomes.jsonl"]
    Q2 --> Q3["Branch stays intact for inspection"]
    Q3 --> Q4["Orchestrator cuts a fresh card"]
  end
  subgraph Rescue
    R1["git_safe.py reset, clean or stash"] --> R2["Snapshot to refs/rescue/ts-label"]
    R2 --> R3["Verb runs, receipt printed"]
    R3 --> R4["Restore with git stash apply ref"]
  end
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
  class WorktreeAdapter {
    +create(name, base) Worktree
    +launch(worktree, command) Worktree
    +remove(worktree) commands
  }
  class WakeAdapter {
    +post(task, status, payload, meta) event_id
    +read(task, limit) records
    +deliver(line)
  }
  class DaemonAdapter {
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
