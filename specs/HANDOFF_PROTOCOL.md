# Handoff Protocol

A relay handoff carries work across turn, token and context budgets. When one agent reaches its
budget, the next agent starts exactly where it left off, in the same worktree, with every commit
and every finding intact.

> [!IMPORTANT]
> Four steps, in order: **commit, write the state file, post BLOCKED, exit 0.** The successor reads
> the state file, reconciles it with the repository, and keeps going.

## The relay at a glance

```mermaid
sequenceDiagram
  autonumber
  participant A as Agent n
  participant Git as Branch
  participant File as .claudestate.md
  participant Bus as Wake bus
  participant Sup as Supervisor
  participant B as Agent n+1
  A->>Git: commit explicit paths
  A->>File: goal, next steps, HEAD, verify
  A->>Bus: BLOCKED kind:handoff
  A->>A: exit 0
  Bus->>Sup: handoff event
  Sup->>B: launch, same worktree
  B->>File: read state
  B->>Git: git log, git status
  B->>Bus: ACK kind:resume
  B->>B: continue Exact Next Steps
```

## When to hand off

Hand off at the first of:

| Trigger | Example |
|:---|:---|
| three quarters of the envelope's turn budget | E3: turn 90 of 120 |
| 75 percent of the context budget, or a context warning from the harness | the harness prints a context notice |
| a read or a run larger than what remains | a full test suite with ten turns left |

## The four steps, in order

1. **Commit** what you have to the current branch, using explicit paths. Commits are the reliable
   carrier: the stash stack is shared across agents, and a commit is always findable by hash.
2. **Write `.claudestate.md`** in the worktree root using the template below.
3. **Post** `BLOCKED` with handoff metadata:

   ```sh
   python3 adapters/wake_adapter.py post --task <id> --status BLOCKED \
     --payload "handoff: <next step>" \
     --meta kind:handoff,file:<worktree>/.claudestate.md,hash:<HEAD>,tier:<tier>
   ```

4. **Exit 0.** The successor posts the terminal DONE or ERR. The supervisor starts it in the same
   worktree.

## `.claudestate.md` template

```markdown
# Agent Save State

## Current High-Level Goal
- [ ] <the card's goal, one line>

## Exact Next Steps (Immediate Actions)
1. <the very next command or edit, specific enough to run directly>
2. ...

## Crucial Data & Variables
- **HEAD:** <hash>
- **Modified Files:** <paths>
- **Verify command:** `<command>`  **Expected:** <exit code and output line>
- **Key names:** <schemas, endpoints, ids the successor needs>

## Unresolved Blockers / Context Notes
- <what failed, with the exact error text>
- <what you ruled out, so the successor can skip it>
```

## Successor duties

1. Read `.claudestate.md` first, then reconcile it with the repository: `git log --oneline -10`,
   `git status --short`, and the active-agent board. The state file is a hint and the repository is
   the truth, since other agents may have committed since it was written.
2. Post `ACK --meta kind:resume,from:<hash>`.
3. Continue from "Exact Next Steps". Overwrite the state file at each new milestone.

## Rescue ladder

```mermaid
flowchart TB
  H["Handoff received"] --> Q{"How is it going?"}
  Q -->|"on track"| Same["Same tier<br/>clean handoff"]
  Q -->|"stuck"| Up["One tier up<br/>deadlock, repeat failure"]
  Q -->|"mechanical"| Down["One tier down<br/>tests, format, docs"]
  Same --> Eval["Evaluator gates<br/>unreviewed work"]
  Up --> Eval
  Down --> Eval
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  class H store
  class Q,Eval gate
  class Same,Up,Down ctrl
```

| Situation | Successor tier |
|:---|:---|
| clean handoff, work on track | same tier |
| deadlock, repeated failure, design confusion | one tier up |
| mechanical remainder (tests, formatting, docs) | one tier down |

A relaunch keeps the original task id lineage and increments the attempt counter, so the whole
relay reads as one task. Work that a reviewer has yet to see goes through the evaluator before
merge.

## What the protocol guarantees

| Guarantee | How |
|:---|:---|
| successors build on the latest state | they reconcile with `git log` before acting |
| a handoff is distinguishable from a quiet exit | the wrapper's exit trap posts `src:wrapper,rc:<n>`, and the handoff posts BLOCKED with a hash |
| every byte of work is recoverable | work travels as commits on the task branch, addressed by hash |
