---
name: delegation-mechanics
description: "Companion mechanics for the C1-C19 directive: token economy, quick vs full cards, advisor gate, envelopes, Wake Bridge, handoff and rescue, advisor question ladder."
trigger: on_demand
---

# Delegation Mechanics

Read this before a full card, a non-default tier, an advisor gate, or a relaunch. Section numbers
are cited from the directive.

```mermaid
flowchart TB
  Task["New task"] --> Size{"Quick-card sized?<br/>one maker, one proof"}
  Size -->|"yes"| Quick["Quick card<br/>evaluator gates it"]
  Size -->|"no"| Full["Full card<br/>routing header + Foreman"]
  Full --> Gate{"Advisor gate<br/>GO, CHANGES, STOP"}
  Gate -->|"GO"| Run["Dispatch<br/>envelope + beat"]
  Quick --> Run
  Run --> Report["Signals<br/>ACK, PROG, DONE + proof"]
  Run <-->|"75% budget"| Relay["Relay handoff"]
  class Run ctrl
  class Report ok
  class Size,Gate gate
  class Relay infra
  class Quick,Full store
  class Task human
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef human fill:#7c3aed,stroke:#5b21b6,color:#ffffff
```

## 1. Token economy

Cost is tracked in **VU** (value units), a routing abstraction separate from dollars. Each tier's
`cost_vu` comes from `workspace.config.json`:

{{TIER_TABLE}}

The orchestrator (`{{ORCHESTRATOR_TIER}}`) is the most valuable reader in the system, so it reads
selectively and delegates generously. Report list-equivalent consumption separately from actual
billing, and report a telemetry gap as unknown cost.

## 2. Quick card vs full card

| Path | When | What it carries |
|:---|:---|:---|
| Quick card | one maker, one file set, E1, a single proving command | goal, diff intent, files, verify command; the evaluator gates it |
| Full card | multi-file, E2 and up, multi-agent, advisor work, anything `blast: shared` or `external` | the full template in `_docs/TASK_CARD.md`, routing header, Foreman |

Batch sibling one-line fixes into one quick card per file set. When a quick card outgrows one
envelope, re-cut it as a full card.

`scripts/delegate.py submit` writes the quick card, routes it, checks duplicates, leases and the
concurrency cap, and launches the worker in one call (`--dry-run` plans without launching):

| First stdout line | Meaning | Your next move |
|:---|:---|:---|
| `SWARM_DISPATCHED id=<id>` | a worker launched in its own worktree | report "Dispatched <id>", end the turn |
| `SWARM_NOT_DISPATCHED reason=duplicate` | the same goal and files are already live | follow the existing task named in the receipt |
| `SWARM_NOT_DISPATCHED reason=lease_conflict` | another live task owns one of the files | wait for its DONE or narrow `--files` |
| `SWARM_NOT_DISPATCHED reason=capacity` | the C18 cap is full | wait for a slot over the Wake Bridge |
| `SWARM_NOT_DISPATCHED reason=route_<code>` | the router refused (stale meter, pinned seat) | refresh headroom or choose another shape |
| `SWARM_NOT_DISPATCHED reason=invalid_request` | the request failed validation | fix the listed errors and resubmit |

`delegate.py status --task <id>` is one bounded snapshot read; it never waits.

## 3. The Advisor gate

| Step | Action |
|---:|:---|
| 1 | The approval turn dispatches the advisor first (`oracle`, or `economy` when the router records `oracle_collision`, `oracle_runway`, `oracle_429` or `oracle_unavailable`). |
| 2 | The advisor returns GO, GO-WITH-CHANGES or STOP with numbered findings. |
| 3 | GO-WITH-CHANGES: fold the changes into the card, then dispatch. STOP: report to the owner. |
| 4 | High blast: two independent seats (F5). Agreement binds; disagreement goes to the owner. |
| 5 | Dialectical loop: up to two rounds of advisor rebuttal, then escalate. |

## 4. Envelopes, headroom and evidence

Envelope presets and the headroom table live in `_docs/ROUTING_TABLE.md`. Read the meter at
dispatch and at every cycle boundary; headroom moves work across or down, and shape decides any
move up. Evidence classes: `diff+verify`, `doc+trace`, `verdict`, `doc`, `visual`. A `visual` card
carries a `Visual expect:` line to be dispatchable.

## 5. Wake Bridge

Workers post `ACK` at start, `PROG` at least once per beat, and exactly one terminal `DONE` (with
`proof:`) or `ERR`. `BLOCKED` is a live report, so a blocked agent is held safely until cleared.
Long operations announce themselves with `--meta kind:long_op,expect_s:<seconds>`. Channel:
`{{WAKE_CHANNEL}}`. Wire format: `_docs/PIDGIN.md`.

## 6. Handoff and rescue

At three quarters of the turn budget, on a context warning, or before a read larger than what
remains:

1. commit explicit paths (commits are the reliable carrier; the stash stack is shared);
2. write `.claudestate.md`: goal, exact next steps, files touched, verify command and expected
   result, blockers, HEAD hash;
3. post `BLOCKED --meta kind:handoff,file:<path>,hash:<HEAD>,tier:<tier>`;
4. exit 0. A successor starts in the same worktree and reads the state file first.

| Situation | Successor tier |
|:---|:---|
| clean handoff | same tier |
| deadlock | one tier up |
| mechanical remainder | one tier down |

A relaunch keeps the original task id lineage.

## 7. Turn budget

The orchestrator replies at least every {{REPLY_INTERVAL_S}} s or {{MAX_CALLS_BEFORE_REPLY}} calls.
`hooks/turn_budget.py` counts calls since the owner last wrote; past the budget it allows the
parking moves (dispatch, card write, Wake Bridge post or read) and asks for a reply.

## 8. External tools with a GUI

Design tools, DAWs, editors and browsers are driven through their own APIs or CLIs, or handed to
the owner as a named step. Keyboard and mouse input belongs to the human.

## 9. Advisor question ladder

Open questions climb one bounded call per rung before a human turn:

| Rung | Seat | Asked for |
|---:|:---|:---|
| 1 | `oracle` | resolve from evidence already in context |
| 2 | `builder` | resolve from the code |
| 3 | `economy` | an independent second read |
| 4 | {{OWNER_NAME}} | a decision only they can make |
