# Task Card (v4)

The card is the prompt. A worker starts fresh with the card as its entire context, so the card
carries everything the worker needs to finish, verify and report. Routing values come from
[ROUTING_TABLE.md](ROUTING_TABLE.md); run `scripts/route.py --shape <S>` and paste its record.

> [!IMPORTANT]
> A good card lets a cold worker finish with zero follow-up questions: it names the outcome, the
> paths it owns, the command that proves it, and how to report.

## How a card structures agent context

```mermaid
flowchart TB
  subgraph Card["Task card"]
    direction LR
    H["Routing header<br/>shape, team, envelope"]
    G["Goal + Done means"]
    C["Context<br/>orient, traps"]
    K["Constraints<br/>standing rules"]
    D["Deliverable<br/>Path, Own, DONE file"]
    V["Verification<br/>Run + Expect"]
    R["Return format<br/>+ Handoff"]
  end
  H -->|"budget, beat"| Foreman["Foreman"]
  G & C & K & D --> Worker["Worker agent"]
  H -->|"parsed"| Eval{"evaluator.py"}
  D -->|"Own scope"| Eval
  V -->|"rerun"| Eval
  Worker --> Done[("DONE detail file")]
  R --> Done
  style Card fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  class H,G,C,K,D,V,R,Done store
  class Foreman ctrl
  class Worker infra
  class Eval gate
```

| Card section | Who reads it | What it drives |
|:---|:---|:---|
| Routing header | evaluator, Foreman, router | tier, envelope limits, beat, review map |
| Goal and `Done means:` | worker | the target outcome in one testable sentence |
| Deliverable and `Own:` | worker, evaluator | the paths the worker changes, and the scope gate |
| Context | worker | what to read first, and traps earlier attempts found |
| Verification | worker, evaluator | the command the worker runs and the evaluator reruns |
| Return format and Handoff | worker | the DONE file layout and the relay procedure |

## Rules

| Rule | Because |
|:---|:---|
| Line 1 is the plain-text routing header | the evaluator parses it as written |
| `Done means:` is written in EARS form and names a command whose exit code proves it | completion becomes a fact the evaluator can rerun |
| `Own:` lists every path the worker may change, and is never empty | the evaluator checks every changed file against it, with renames split into a deletion plus an addition |
| Control-plane paths (`hooks/`, `scripts/`, `.claude/`, `.github/`, `.gitattributes`, `.gitmodules`, `workspace.config*`) appear in `Own:` by name | a broad entry such as `.` never grants them; the evaluator and `merge_branch.py` refuse them otherwise |
| `## Verification` holds exactly one `- Run:` line whose command sits in backticks and has no shell metacharacters (`;`, `\|`, `&`, `>`, `<`, `$`, backticks) | `--rerun` executes only that line, as an argv list without a shell; a second `Run:` line is a parse error |
| The DONE file quotes the full verify command | the evaluator matches the whole command, not a prefix |
| Every `review-*.md` counts | one `FAIL` quarantines the task; a later `PASS` cannot override it |
| Every card names a verify command, a reviewer, or both | each claim has a way to be proven |
| `blast: external` cards (publish, send, spend) carry the owner's approval | outward actions stay in the owner's hands |
| Reference inputs (mocks, schemas, specs) are committed before dispatch | the worker inherits complete ground truth |

## EARS `Done means:` patterns

| Pattern | Template |
|:---|:---|
| Ubiquitous | THE `<system>` SHALL `<response>` |
| Event-driven | WHEN `<trigger>` THE `<system>` SHALL `<response>` |
| State-driven | WHILE `<state>` THE `<system>` SHALL `<response>` |
| Unwanted | IF `<condition>` THEN THE `<system>` SHALL `<response>` |
| Optional | WHERE `<feature is present>` THE `<system>` SHALL `<response>` |

Example: WHEN `python3 scripts/verify_routing_docs.py` runs THE command SHALL exit 0 AND print `OK`.

## Template

```markdown
shape: S3 | team: F1 | envelope: E3 | map: M3 | headroom: <tier>:<verdict>/<runway>h
tier: builder | why_tier: shape_default | blast: worktree | context: medium | verify: yes | evidence: diff+verify
routing: selected_tier=builder rejected_tier=- reason_code=shape_default snapshot_at=<UTC> driver=shape

# Card: <slug>

## Goal
<one paragraph: the outcome, for whom, and why now>

Done means: WHEN <command> runs THE command SHALL exit 0 AND <observable state>.

## Deliverable
- Path: <paths>
- Own: <comma-separated paths the worker may change>
- Commit: yes, explicit paths on the current branch before DONE
- DONE detail file: _docs/swarms/<swarm-id>/done-<task-id>.md

## Context
- Orient per G2 before editing.
- Read first: <files, with why>
- Known traps: <what previous attempts learned>

## Constraints
- Envelope: E3 (turns 120, wall 120 min, cost $30, beat 120 s)
- Scope: paths listed in Own
- Standing: G1, G4, G5, C10

## Verification
- Run: `<exact command, one line, no shell metacharacters>`
- Expect: <exit code and the line that proves it>
- Visual expect: <app, window title, visible state>   (visual cards only)

## Return format
1. Changed: files and commits
2. Verify: the command and its full output in a fenced code block
3. Verified vs believed: what was observed live, what is inferred
4. Brief gaps: where the card needed more detail
5. Out-of-scope noticed: items seen outside Own

## Handoff
At three quarters of turns, on a context warning, or before a read that will exceed what remains: commit
explicit paths, write .claudestate.md, post BLOCKED --meta kind:handoff, exit 0.
```

## Mission header (phased projects)

Mission cards add a second header line whose labels and order match `mission_header_fields` in the
routing matrix:

```text
mission: example | wave: wave-1 | piece: 0 | contract_sha: aaaaaaaa | locked_tests: tests/
```

`locked_tests` names tests that stay fixed for the maker; the evaluator checks the diff leaves
them untouched.

## DONE detail file

```mermaid
flowchart LR
  W["Worker"] -->|"writes"| F[("done-task-id.md<br/>5 sections + verify fence")]
  F -->|"path in proof:"| P["DONE Pidgin line"]
  P --> E{"evaluator.py<br/>checks sections, fence"}
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  class W infra
  class F,P store
  class E gate
```

The worker writes `_docs/swarms/<swarm-id>/done-<task-id>.md` before posting DONE. It contains the
five return-format sections and a fenced code block with the verify command and its stdout.
[`scripts/evaluator.py`](../scripts/evaluator.py) checks for both.
