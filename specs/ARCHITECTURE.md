# Architecture: the multi-agent workstation

> [!IMPORTANT]
> One human owner, one orchestrator, many isolated workers. The orchestrator plans and verifies;
> workers build in their own worktrees; evidence gates every claim on its way to a merge.

This is a visual tour. Each section answers one question a co-worker asks when they first open the
repository, with a diagram first and the detail underneath.

## 1. The five planes

The workstation turns an owner's approved intent into verified, merged results while several AI
agents run at once on one machine. Five planes share the work:

```mermaid
flowchart LR
  D["Decision plane<br/>classify, card, route, dispatch"] --> X["Execution plane<br/>build and test in isolation"]
  X --> S["Status plane<br/>Pidgin heartbeats"]
  X --> E["Evidence plane<br/>evaluator and merge receipts"]
  O["Observation plane<br/>tokens, headroom, frames"] --> D
  S --> D
  E --> D
```

| Plane | Responsibility | Reference implementation |
|:---|:---|:---|
| Decision | classify, card, route, dispatch, read verdicts | orchestrator session + `rules/` doctrine + [`scripts/route.py`](../scripts/route.py) |
| Execution | build, test, debug inside isolation | worker agents via [`adapters/worktree_adapter.py`](../adapters/worktree_adapter.py) |
| Status | liveness and terminal reports | Pidgin over [`adapters/wake_adapter.py`](../adapters/wake_adapter.py) |
| Evidence | prove claims before merge | [`scripts/evaluator.py`](../scripts/evaluator.py), [`scripts/merge_branch.py`](../scripts/merge_branch.py), review files |
| Observation | tokens, cost, headroom, frames | telemetry and visual adapters, headroom snapshot |

## 2. The four-layer stack

The kit itself is organised in four layers. Bootstrap compiles them into a live workspace.

```mermaid
flowchart TB
  subgraph L1["Layer 1: Operating doctrine"]
    C["C1-C19 directive"]
    G["G1-G10 global rules"]
    DM["delegation mechanics, git safety, links"]
    CF["communication formatting v2, optional Intent Frame"]
  end
  subgraph L2["Layer 2: Master specifications"]
    SP["PRD, ENG, architecture, runtime, routing, card, Pidgin, handoff"]
  end
  subgraph L3["Layer 3: Reference control plane"]
    SC["delegate.py, route.py, evaluator.py, merge_branch.py, git_safe.py, render_card.py"]
    HK["hooks: delegation, git safety, turn budget, links"]
  end
  subgraph L4["Layer 4: Adapters and templates"]
    AD["worktree, wake, daemon adapters"]
    TP["AGENTS, CLAUDE, reboot manifest, services"]
  end
  L1 --> L2 --> L3 --> L4
  L4 -->|"bootstrap_workspace.py"| Live[("Live workspace<br/>rules/, _docs/, scripts/, hooks/")]
```

| Layer | Directory | Compiles to |
|:---|:---|:---|
| 1. Operating doctrine | `doctrine/` | `rules/*.md`, loaded by every session |
| 2. Master specifications | `specs/` | `_docs/*.md`, the reference every card points to |
| 3. Reference control plane | `scripts/`, `hooks/` | the same paths in the workspace, with the owner's models merged in |
| 4. Adapters and templates | `adapters/`, `templates/` | `AGENTS.md`, `CLAUDE.md`, `REBOOT_MANIFEST.md`, `services.json`, daemon units |

## 3. System context

```mermaid
flowchart LR
  Owner(["Owner"]) -->|"intent, approvals"| Orch["Orchestrator"]
  Orch -->|"task card"| Router["route.py"]
  Router -->|"routing record"| Orch
  Orch -->|"spawn"| WT["Worktree adapter"]
  WT --> W1["Worker 0"]
  WT --> W2["Worker 1"]
  W1 -->|"Pidgin"| Wake[("Wake Bridge bus")]
  W2 -->|"Pidgin"| Wake
  Wake --> Sup["Supervisor and Foreman"]
  Sup -->|"DONE, BLOCKED, ERR"| Orch
  W1 -->|"branch + DONE file"| Eval["evaluator.py"]
  Eval -->|"MERGE_READY"| Merge["merge_branch.py"]
  Merge --> Repo[("Workspace repo")]
  Meter[("Headroom snapshot")] --> Router
  Tel[("Telemetry")] --> Meter
```

## 4. Multi-agent topology

```mermaid
flowchart TB
  subgraph Decision
    O["Orchestrator: Markdown author"]
    A["Advisor seat: oracle or economy"]
  end
  subgraph Execution
    F["Foreman: reader tier"]
    M1["Maker: builder or architect"]
    R1["Reviewer: other family"]
  end
  O -->|"C3 gate"| A
  A -->|"GO verdict"| O
  O -->|"full card"| F
  F -->|"build"| M1
  M1 -->|"diff"| R1
  R1 -->|"PASS or KICKBACK"| F
  F -->|"digest"| O
```

The topology follows four rules:

| Rule | Effect |
|:---|:---|
| The orchestrator authors Markdown (C2), backed by a hook | the most capable model spends its tokens on judgment |
| Maker and reviewer come from different model families | every review is a genuinely independent read |
| Every worker has its own worktree | the shared checkout stays on one branch for everyone |
| The Foreman does the waiting | the orchestrator's channel stays open for the owner (C1) |

## 5. Worktree isolation lifecycle

Each worker gets its own directory, branch and terminal through the worktree adapter, and the
worktree is torn down only after its branch holds every change and the merge receipt exists.

```mermaid
sequenceDiagram
  autonumber
  participant Orch as Orchestrator
  participant WT as worktree_adapter.py
  participant Work as Worker (own worktree)
  participant Eval as evaluator.py
  participant Merge as merge_branch.py
  participant Sup as Supervisor
  Orch->>WT: create(task-id)
  WT-->>Orch: path, branch, terminal handle
  Orch->>WT: launch(card + Wake instruction)
  WT->>Work: start with WORKSPACE_ROLE=worker
  Work->>Work: build, verify, commit explicit paths
  Work-->>Orch: DONE proof:done-file
  Orch->>Eval: --rerun on the branch
  Eval-->>Orch: MERGE_READY
  Orch->>Merge: --allow-paths Own --apply
  Merge-->>Orch: receipt
  Sup->>Work: git status --short is clean, receipt present
  Sup->>WT: remove worktree
```

| Adapter kind | Creates | Terminal |
|:---|:---|:---|
| `orca` | an Orca-managed worktree | an Orca terminal tab |
| `git_tmux` | `git worktree add` under `worktrees_dir` | a tmux window |
| `subprocess` | `git worktree add` under `worktrees_dir` | a background process with a log file |

## 6. Hook enforcement pipeline

Guardrail hooks wrap every tool call. Each hook runs in one of three modes: `off`, `shadow` (log
the decision to `.swarm/hooks.jsonl`) or `enforce` (block).

```mermaid
flowchart LR
  P["UserPromptSubmit<br/>turn_budget.py<br/>resets the call count"] --> Pre{"PreToolUse<br/>enforce_delegation.py<br/>enforce_git_safety.py<br/>turn_budget.py"}
  Pre -->|"allow"| T["Tool execution"]
  Pre -->|"deny (enforce)"| Park["Agent parks: dispatch or reply"]
  Pre -.->|"shadow decision"| Log[("hooks.jsonl")]
  T --> Stop{"Stop<br/>enforce_links.py"}
  Stop -->|"every link resolves"| Done(["Turn ends"])
  Stop -->|"fix links"| Fix["Agent repairs the footer"]
  Fix --> Stop
```

| Guardrail | Mechanism | Modes |
|:---|:---|:---|
| Delegation only | [`hooks/enforce_delegation.py`](../hooks/enforce_delegation.py) | off, shadow, enforce |
| Turn budget | [`hooks/turn_budget.py`](../hooks/turn_budget.py) | off, shadow, enforce |
| Link verification | [`hooks/enforce_links.py`](../hooks/enforce_links.py) | off, shadow, enforce |
| Git safety | `hooks/enforce_git_safety.py` (when included), [`scripts/git_safe.py`](../scripts/git_safe.py), [`scripts/merge_branch.py`](../scripts/merge_branch.py), doctrine | off, shadow, enforce |
| Secrets | env files outside the repo; the privacy scan before publishing | always on |
| Host control | owner approval (G6); GUI steps handed to the human | always on |

> [!TIP]
> Roll each guardrail out in `shadow`, read `.swarm/hooks.jsonl` for false positives, then switch
> it to `enforce`.

## 7. Adapter plug-ins

Every host-specific choice is an adapter slot selected in `workspace.config.json`.

```mermaid
flowchart TB
  Config[("workspace.config.json")] --> Models["models.tiers<br/>any provider and CLI"]
  Config --> Wt["adapters.worktree<br/>orca, git_tmux, subprocess"]
  Config --> Wk["adapters.wake<br/>jsonl, unix_socket, webhook, telegram, matrix, os_notify"]
  Config --> Tl["adapters.telemetry<br/>none or a headroom snapshot"]
  Config --> Dm["adapters.daemon<br/>launchd, systemd, supervisord, docker_compose"]
  Config --> Vs["adapters.visual<br/>none, screenshot, named recorder"]
```

| Component | Kind | Inputs | Outputs |
|:---|:---|:---|:---|
| Doctrine (`rules/`) | Markdown | rendered from templates | the behavior contract every session loads |
| Router | Python CLI | shape, headroom snapshot, config | routing record JSON |
| Worktree adapter | Python module | task name, command | worktree path, branch, terminal handle |
| Wake adapter | Python module + optional daemon | Pidgin fields | event id; JSONL bus line; outward delivery |
| Supervisor | daemon (owner-built) | wake bus | task state file, respawns |
| Evaluator | Python CLI | card, DONE file, branch | verdict JSON, outcome row |
| Merge helper | Python CLI | branch, allowed paths | merge receipt |
| Git safety | `hooks/enforce_git_safety.py` (when included), Python CLI | verb | receipt with rescue refs |
| Hooks | Python scripts | agent hook events | allow, deny or block decisions; shadow log |
| Daemon adapter | Python module | services list | launchd, systemd, supervisord or compose files |

Bootstrap accepts reviewed settings through `--config`; quickstart uses portable defaults when
that flag is omitted on a fresh target. An existing configuration requires an explicit
`--config` selection after review. Configured rules and hooks stay inside the target unless
`--allow-external-install-paths` is selected. Explicit `--rules-dir` and `--hooks-dir`
select trusted destinations. Installation paths must have symlink-free components.
External hooks receive a `.workspace-root` pointer (mode 0644) and a
`.config_loader.sha256` digest of the installed loader.

Wake socket defaults use a private per-user runtime directory (mode 0700), with a
socket mode of 0600. Set an explicit socket path only in a trusted directory;
the example `wake.sock` is relative to the workspace. Wake HTTP delivery uses HTTPS
and blocks redirects. Local HTTP endpoints require the explicit `allow_loopback=True`
API option. Create `.swarm/logs` under the workspace before installing launchd or
supervisord services so their private log destinations are ready.

## 8. Task lifecycle and data flow

```mermaid
sequenceDiagram
  participant Owner
  participant Orch as Orchestrator
  participant Router
  participant Worker
  participant Bus as Wake bus
  participant Eval as Evaluator
  Owner->>Orch: /delegate intent
  Orch->>Router: route.py --shape S3
  Router-->>Orch: tier, envelope, map, reviewer
  Orch->>Worker: spawn with card
  Worker->>Bus: ACK
  loop every beat
    Worker->>Bus: PROG
  end
  Worker->>Bus: DONE proof:done-file
  Bus-->>Orch: wake on DONE
  Orch->>Eval: evaluator.py --rerun
  Eval-->>Orch: MERGE_READY
  Orch->>Owner: verdict with receipt
```

## 9. The one-call hot path

A scoped change (1-4 files, one proving command) needs no hand-written card. `delegate.py submit`
does the whole dispatch in one call and answers with a sentinel the orchestrator acts on.

```mermaid
sequenceDiagram
  autonumber
  participant Orch as Orchestrator
  participant Del as delegate.py
  participant Route as route.py
  participant State as .swarm/tasks_state.json
  participant WT as Worktree adapter
  Orch->>Del: submit --goal --diff --files --verify
  Del->>Del: validate request (paths, single command)
  Del->>Route: shape + headroom snapshot
  Route-->>Del: routing record (tier, envelope, map)
  Del->>State: lock, refuse duplicate / lease_conflict / capacity
  Del->>Del: write quick card to .swarm/cards/
  Del->>WT: create worktree, launch the tier CLI with the card
  WT-->>Del: path, branch, terminal
  Del->>State: row RUNNING
  Del-->>Orch: SWARM_DISPATCHED id=... + JSON receipt
```

| Sentinel | Orchestrator move |
|:---|:---|
| `SWARM_DISPATCHED id=<id>` | report "Dispatched", end the turn; the Wake Bridge brings DONE back |
| `SWARM_NOT_DISPATCHED reason=<r>` | nothing launched; report the reason and act on it in the same turn |

Status to the owner then follows `rules/communication_formatting.md`: plain prose for
conversation, one upscale line for small deltas, and one canonical card from
`scripts/render_card.py` (Progress, Decision, Observation, Evidence) for three or more rows.

## 10. Observation and verification

| Question | Instrument that answers it |
|:---|:---|
| Did the worker run the verify command? | the DONE file's fenced output, plus the evaluator's own rerun |
| Is the UI right? | frames captured by the visual adapter, read by a reviewer from another family |
| How much did it cost? | telemetry or CLI usage logs, deduplicated by request id |
| Is a pool scarce? | the headroom snapshot, re-read each cycle |
| Is a service up? | its health probe returning the expected identity |

## 11. Recovery paths

| Event | Detection | Recovery |
|:---|:---|:---|
| a worker goes quiet | stall detector, wrapper exit trap | respawn in the same worktree, one tier down |
| provider 429 or quota | reason code `oracle_429`, weekly cap | next eligible tier; owner approves any bypass |
| merge conflict | `merge_branch.py` exit 2 | BLOCKED with the paths, for an explicit decision |
| stale headroom meter | snapshot state other than `ok` | treat the pool as collision |
| a watcher reads an empty probe | bounded wait exits nonzero | a loud failure that wakes the orchestrator |
| two agents want one path | active-agent board claims | coordinate through the board |

## 12. Glossary

| Term | Meaning |
|:---|:---|
| Card | the full prompt for one task, see [TASK_CARD.md](TASK_CARD.md) |
| Shape, team, envelope, map | routing axes S, F, E, M, see [ROUTING_TABLE.md](ROUTING_TABLE.md) |
| Foreman | an economical watcher agent that runs a swarm's map and does the waiting |
| Headroom | remaining capacity per model pool: verdict and runway hours |
| Pidgin | the one-line status format, see [PIDGIN.md](PIDGIN.md) |
| Receipt | JSON printed by a helper that proves an action happened |
| VU | value unit, the routing cost abstraction |
