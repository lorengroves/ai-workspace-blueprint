# Runtime Protocols

How a task card becomes a running agent, how that agent reports, how the system keeps track of its
liveness, and how its work is gated on the way to a merge. Companion to
[ARCHITECTURE.md](ARCHITECTURE.md); wire format in [PIDGIN.md](PIDGIN.md); handoffs in
[HANDOFF_PROTOCOL.md](HANDOFF_PROTOCOL.md).

> [!IMPORTANT]
> Every swarm task walks one lifecycle: `SPAWNED -> RUNNING -> PHASE:VERIFICATION -> DONE`, then
> `EVALUATED -> MERGED`. Heartbeats keep it visible the whole way, and leases guarantee each task
> id runs once.

## 1. Swarm lifecycle

```mermaid
stateDiagram-v2
  state "PHASE:VERIFICATION" as VERIFY
  [*] --> CARDED: card committed
  CARDED --> ADMITTED: routing + lease
  ADMITTED --> SPAWNED: create + launch
  SPAWNED --> RUNNING: ACK
  RUNNING --> RUNNING: PROG in beat
  RUNNING --> VERIFY: build complete
  VERIFY --> RUNNING: verify fails
  VERIFY --> DONE: DONE + proof
  RUNNING --> BLOCKED: needs input
  BLOCKED --> RUNNING: cleared or successor
  RUNNING --> STALLED: missed deadline
  STALLED --> SPAWNED: respawn
  RUNNING --> ERR: ERR + log
  DONE --> EVALUATED: evaluator rerun
  EVALUATED --> MERGED: merge receipt
  EVALUATED --> QUARANTINED: gate fails
  MERGED --> TORN_DOWN: clean teardown
  QUARANTINED --> [*]
  ERR --> [*]
  TORN_DOWN --> [*]
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
  class CARDED, ADMITTED ctrl
  class SPAWNED, RUNNING infra
  class VERIFY, EVALUATED, BLOCKED gate
  class DONE, MERGED, TORN_DOWN ok
  class STALLED, ERR, QUARANTINED fail
```

| State | Entered when | Owner | Leaves when |
|:---|:---|:---|:---|
| `CARDED` | the card is committed | orchestrator | routing record and lease are in place |
| `ADMITTED` | `route.py` printed a record and the lease file exists | router, dispatcher | the worktree adapter launches |
| `SPAWNED` | the worktree and terminal exist | worktree adapter | the worker posts ACK |
| `RUNNING` | ACK, then PROG every beat | worker | verify starts, BLOCKED, ERR, or a stall |
| `PHASE:VERIFICATION` | the worker runs the card's verify command | worker | DONE with proof, or another build cycle |
| `BLOCKED` | a dependency, a decision or a handoff | orchestrator or successor | the block clears or a successor ACKs |
| `DONE` | `DONE --meta proof:<file>` landed with an event id | worker | the evaluator runs |
| `EVALUATED` | the evaluator has a verdict | evaluator | MERGE_READY merges; QUARANTINED stops |
| `MERGED` | `merge_branch.py --apply` printed a receipt | orchestrator | teardown |

### Spawn rules

| Step | Owner | Rule |
|:---|:---|:---|
| Card | orchestrator | committed before spawn so the worker inherits it |
| Admission | router | one routing record per dispatch; a lease file per task id keeps it single |
| Spawn | worktree adapter | own directory, own branch, own terminal |
| Launch wrapper | spawner | appends the Wake Bridge instruction; installs an exit trap that posts `src:wrapper,rc:<n>` |
| Teardown | supervisor | after the branch holds every change (`git status --short` empty) and the merge receipt exists |

### Launch wrapper properties

- The agent command runs with `WORKSPACE_ROLE=worker`; the orchestrator session runs with
  `WORKSPACE_ROLE=orchestrator`, which activates the delegation and turn-budget hooks.
- Secrets reach the agent through environment variables loaded from a file outside the
  repository; the card carries env var names.
- The exit trap reports the process exit code, so the supervisor can tell a clean handoff from a
  quiet exit.

## 2. Heartbeats and leases

```mermaid
sequenceDiagram
  autonumber
  participant D as Dispatcher
  participant L as Lease file
  participant W as Worker
  participant B as Wake bus
  participant S as Supervisor
  D->>L: O_EXCL create lease
  Note over L: task, attempt, tier, expires_at
  D->>W: launch
  W->>B: ACK tier:builder
  loop every beat
    W->>B: PROG
    S->>B: read newest line per task
    S->>S: deadline = last + max(180, 2 x beat)
  end
  W->>B: PROG kind:long_op,expect_s:600
  S->>S: deadline = expect_s + beat
  W->>B: DONE proof:done-file
  S->>L: release lease
```

| Rule | Value |
|:---|:---|
| Beat | the envelope's `beat_s`: E1 30 s, E2 60 s, E3 120 s, E4 300 s |
| Stall window | `max(180, 2 x beat)` seconds since the newest line |
| Long operation | `PROG --meta kind:long_op,expect_s:<n>` extends the deadline to `n + beat` |
| Lease lifetime | from spawn to the terminal event or handoff |
| Lease release | DONE, ERR or a BLOCKED handoff; the supervisor archives expired leases to `expired.jsonl` |
| Concurrency cap | `fcntl.flock` on `.swarm/fleet.lock`, then count unexpired leases (C18) |

## 3. Wake Bridge intake

1. A worker calls `wake_adapter.py post`; the adapter validates status, payload length and DONE
   proof, records the line on the JSONL bus, and delivers it on the configured channel.
2. The supervisor reads the bus, updates its task state file (`.swarm/tasks_state.json`), and
   decides liveness from the newest line per task id.
3. A push router wakes the orchestrator on `DONE`, `BLOCKED` or `ERR`. `ACK` and `PROG` carry
   liveness, so the owner's conversation stays calm.
4. Each event id is processed once: the supervisor stores the last id it consumed per task.

## 4. Liveness signals

| Signal | Interpretation | Action |
|:---|:---|:---|
| quiet for `max(180, 2 x beat)` s | the worker has stopped | close the terminal, respawn on the next tier down in the same worktree |
| `PROG kind:long_op,expect_s:n` | a planned long run | extend the deadline to `n + beat` |
| `BLOCKED` | waiting on a human or dependency | held safely and surfaced to the orchestrator |
| `src:wrapper,rc:0` with DONE still pending | the worker ended on prose | respawn with the handoff file if present |
| heartbeats and an unchanged branch for three cycles | livelock | Foreman kicks back; on a repeat, a fresh agent |

Every watcher validates its inputs and has a bounded wait, so a bad probe ends in a loud, visible
failure.

## 5. Tier step-down ladder

On a stall or an `oracle_429`/`oracle_unavailable`, the relaunch walks the shape's ladder in
[`routing_matrix.json`](../scripts/routing_matrix.json) (primary, then substitutes), skipping tiers
that fail admission. The relaunch keeps the task id, increments `attempt`, and records
`driver=failure`.

## 6. Evaluator gates

[`scripts/evaluator.py`](../scripts/evaluator.py) is the gate between DONE and merge.

```mermaid
flowchart LR
  In["DONE claim"] --> Gates
  subgraph Gates["Seven evaluator gates"]
    direction LR
    G1["card"] --> G2["DONE file"] --> G3["quote"] --> G4["commits"] --> G5["ownership"] --> G6["review"] --> G7["rerun"]
  end
  Gates -->|"all pass"| MR(["MERGE_READY"])
  Gates -.->|"any fails"| Q(["QUARANTINED"])
  style Gates fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
  class In infra
  class G1,G2,G3,G4,G5,G6,G7 gate
  class MR ok
  class Q fail
```

| Gate | Passes when |
|:---|:---|
| card | the card has a routing header, an `Own:` line and a `Run:` line |
| DONE file | the file exists and holds a fenced code block |
| quote | the DONE file quotes the card's verify command |
| commits | `diff+verify` work has commits past the base |
| ownership | every changed file is inside `Own:` |
| review | teams other than F0 and F1-J have a `review-*.md` starting `PASS` |
| rerun | the evaluator's own run of the verify command exits 0 |

`MERGE_READY` goes to `merge_branch.py`. `QUARANTINED` closes that attempt: the outcome row feeds
the tier's trust, and a fresh card is cut if the work is still wanted.

## 7. Config drift guard

At supervisor start, installed hooks, daemon units and rule files are compared against the
rendered copies by hash. A mismatch is reported for the owner to decide, because the installed
copy may be the newer one.
