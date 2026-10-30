# Inter-Agent Pidgin Protocol (v1.0)

A compact, machine-parseable status line for agent-to-orchestrator reports over the Wake Bridge.
Every word carries signal. The reference implementation is
[`adapters/wake_adapter.py`](../adapters/wake_adapter.py); agents call it to compose and parse
lines.

> [!IMPORTANT]
> One line, four fields, five status codes. A worker says ACK when it starts, PROG every beat, and
> exactly one DONE or ERR at the end. The printed event id is the proof the report landed.

## How a wake digest flows

```mermaid
flowchart LR
  W["Worker"] -->|"wake_adapter.py post"| V{"Validate<br/>status, 15-word payload, DONE proof"}
  V -->|"valid"| Bus[("JSONL bus<br/>durable history")]
  Bus --> Out["Outward channel<br/>socket, webhook, telegram, matrix, desktop"]
  Bus --> Sup["Supervisor<br/>newest line per task id"]
  Sup --> State[("tasks_state.json")]
  Sup --> Push{"Push router"}
  Push -->|"DONE, BLOCKED, ERR"| Orch["Orchestrator wakes"]
  Push -->|"ACK, PROG"| Live["Liveness only"]
  V -->|"event id wke-ns"| W
```

## Syntax

```text
[PIDGIN] <TASK_ID> | <STATUS> | <PAYLOAD> | <METADATA>
```

| Field | Rule |
|:---|:---|
| `[PIDGIN]` | mandatory header |
| `TASK_ID` | the id the dispatcher assigned, for example `swarm-a1b2c3-0`; task id and payload stay free of the `\|` separator |
| `STATUS` | one of `ACK`, `PROG`, `BLOCKED`, `ERR`, `DONE` |
| `PAYLOAD` | 1 to 15 words; long detail goes in a file whose path is referenced here |
| `METADATA` | `key:value` pairs separated by commas, or `-` |

## Status codes

```mermaid
stateDiagram-v2
  [*] --> ACK
  ACK --> PROG
  PROG --> PROG: every beat
  PROG --> BLOCKED: dependency, decision or handoff
  BLOCKED --> PROG: cleared
  PROG --> DONE: proof attached
  PROG --> ERR: log attached
  DONE --> [*]
  ERR --> [*]
  BLOCKED --> [*]: handoff to successor
```

| Code | Meaning | Metadata |
|:---|:---|:---|
| `ACK` | task understood, starting | `tier:<tier>` recommended |
| `PROG` | still working | `kind:long_op,expect_s:<n>` before any run longer than one beat |
| `BLOCKED` | halted on a dependency or decision | `kind:handoff,file:<state>,hash:<HEAD>` for handoffs |
| `ERR` | failed; ready for intervention or fallback | `file:<path>` when there is a log |
| `DONE` | complete | `proof:<evidence>` (required) |

Each task ends in exactly one terminal `DONE` or `ERR`. A handoff posts `BLOCKED` and leaves the
terminal report to the successor.

## Heartbeat

Workers post at their envelope's beat (E1 30 s, E2 60 s, E3 120 s, E4 300 s), even when the news is
simply that they are still going. The heartbeat is the liveness signal: the supervisor treats
quiet beyond `max(180, 2 x beat)` seconds as a stopped worker and respawns the task one tier down.
`BLOCKED` counts as a live report, so a blocked agent is held safely until it is cleared.

## Provenance: the `src` key

By default a report is the agent speaking about itself. Infrastructure-generated reports name
their source:

| `src` | Posted by | Notes |
|:---|:---|:---|
| (absent) | the agent | first-party self-assessment |
| `src:wrapper` | the shell exit trap around the agent process | carries `rc:<exit code>`; first party, reported by the process itself |
| `src:supervisor` | the supervisor mirroring an escalation | addressed to `<task>-decision`, so it stays separate from the real task's liveness |

The supervisor records its own conclusions, such as a stall, in its state file, keeping the bus a
pure record of what agents and their wrappers said.

## Examples

```text
[PIDGIN] swarm-a1b2c3-0 | ACK | starting blueprint build | tier:builder
[PIDGIN] swarm-a1b2c3-0 | PROG | test suite running | kind:long_op,expect_s:600
[PIDGIN] swarm-a1b2c3-0 | BLOCKED | handoff: write integration tests | kind:handoff,file:.claudestate.md,hash:8f4c2a9
[PIDGIN] swarm-a1b2c3-0 | ERR | build failed in parser module | file:_docs/swarms/a1b2c3/err.log
[PIDGIN] swarm-a1b2c3-0 | DONE | verifiers pass, merged | proof:_docs/swarms/a1b2c3/done-0.md
```

## Tooling

```sh
python3 adapters/wake_adapter.py post --task <id> --status PROG --payload "<15 words max>" --meta k:v
python3 adapters/wake_adapter.py read --task <id> --limit 20
```

`post` prints an event id (`wke-<ns>`) on success. That printed id is the proof the report landed,
and agents quote it when they claim to have reported.
