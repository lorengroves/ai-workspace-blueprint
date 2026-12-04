# Routing Table (v3)

The matrix behind directive C17: how every task finds the right staff tier, team, budget and
review map. The card format is in [TASK_CARD.md](TASK_CARD.md). The machine-readable copy is
[`scripts/routing_matrix.json`](../scripts/routing_matrix.json);
[`scripts/route.py`](../scripts/route.py) loads it, and `python3 scripts/verify_routing_docs.py`
keeps this file and the JSON in lockstep.

> [!IMPORTANT]
> Four axes describe every task: **shape** S1-S10 (what kind of work), **team** F0-F6 (who works
> on it), **envelope** E1-E4 (how much budget) and **map** M0-M4 (how it is built and reviewed).
> The router reads them plus a live headroom snapshot and prints one routing record per dispatch.

## Routing at a glance

```mermaid
flowchart TB
  Card[("Task card<br/>shape")] --> Ladder["Load tier ladder<br/>routing_matrix.json"]
  Ladder --> Weekly{"Weekly pool<br/>at 90% or more?"}
  Weekly -->|"yes"| Move["Switch maker family"]
  Weekly -->|"no"| Admit
  Move --> Admit["Admit each tier<br/>meter, trust, runway"]
  Admit --> Primary{"Primary tier clear?"}
  Primary -->|"yes"| Select["Use primary tier<br/>shape_default"]
  Primary -->|"busy"| Rank["Rank admitted tiers<br/>scarcity, cost, order"]
  Rank --> Any{"Any tier admitted?"}
  Any -->|"yes"| Select2["Use best-ranked tier<br/>reason code"]
  Any -->|"none: shrink once"| Shrink["Shrink one notch<br/>envelope and map"]
  Shrink --> Admit
  Select --> Reviewer["Pick reviewer<br/>other family"]
  Select2 --> Reviewer
  Reviewer --> Record[("Routing record<br/>on the card")]
  class Card,Record store
  class Ladder,Move,Rank,Reviewer ctrl
  class Weekly,Admit,Primary,Any gate
  class Select,Select2 ok
  class Shrink fail
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
```

Tier ids are **roles**. `workspace.config.json` maps each role to a concrete provider, family and
model during bootstrap Stage 3:

| Role | Staff name | Route here | Hand to another tier for |
|:---|:---|:---|:---|
| `builder` | Fast Maker | mechanical code with a proving command, unit tests, boilerplate | judgment calls, `blast: shared` or `external`, visual makers |
| `architect` | Deep Refactor | multi-file refactors, visual artifacts, reviewer of `economy` work | pure reading, one-line diffs |
| `oracle` | Architecture and QA | plan gates, research, hard bugs, final QA verdicts | micro-fixes, supervising |
| `economy` | Reasoning and Audit | default cross-family reviewer, first fallback for `oracle`, cheap drafts | outward sends, reviewing its own family |
| `reader` | Reader and Foreman | read and summarise, Foreman watching | S3 and above, adversarial review of its own family |

Every headroom figure in this file is a **worked example**. Live routing reads the configured
meter (`adapters.telemetry.options.headroom_snapshot`) at dispatch and again at each cycle
boundary.

## 0. Quick reference

```text
DO IT YOURSELF when: one read-only command, one .md edit, one read < 150 lines, or answerable from context.
HEADER:   shape S1-S10 | team F0-F6 | envelope E1-E4 | map M0-M4 | tier | blast | context | verify | evidence
SHAPE ROWS (ladder / team / envelope / map / evidence):
  S1 builder->economy->architect / F0 / E1 / M1 / diff+verify
  S2 builder->economy->architect / F0 / E2 / M1 / diff+verify
  S3 builder->architect->economy / F1 / E3 / M3 / diff+verify
  S4 builder->architect->economy / F3 / E2 / M4 / diff+verify
  S5 builder->architect->economy / F4 / E3 / M3 / doc+trace
  S6 builder->oracle->economy / F5 / E1 / M0 / verdict
  S7 economy->oracle->architect / F1-J / E2 / M0 / doc
  S8 reader->economy->architect / F0 / E1 / M1 / doc
  S9 oracle->architect->economy / F1 / E3 / M3 / doc
  S10 architect / F1 / E4 / M2 / visual
FAMILIES: reviewer family differs from maker family. economy is the default reviewer of other families' work.
FALLBACK: admitted tiers ranked by scarcity, then cost_vu, then ladder order. Record on every dispatch:
          selected_tier, rejected_tier, reason_code, snapshot_at, driver=shape|headroom|seat|failure.
ENVELOPE: E1 15t/8k/15m/$3/30s | E2 40t/16k/45m/$10/60s | E3 120t/32k/120m/$30/120s | E4 E3 + gpu, 240m, $60, 300s, one at a time
HEADROOM: stale meter -> collision | empty reading -> reviewer seats only | collision and runway < 2 x task -> substitute or shrink
          collision but covered -> dispatch with a cross-family reviewer | weekly >= 90% -> makers to another provider
MAP:      M0 review->done | M1 (build->verify)1 | M2 (build->verify)n->review | M3 gate->(build->verify)n->review | M4 gate->pieces->integrate->review
BLAST:    shared -> host-capable maker, claim the config board | external -> F5 panel + owner approves
```

Mission task cards carry a second header line after the routing header. Its labels and order match
`mission_header_fields` in the matrix:

```text
mission: example | wave: wave-1 | piece: 0 | contract_sha: aaaaaaaa | locked_tests: tests/
```

## 1. Shapes and evidence classes

| Shape | Deliverable | Evidence class | Proved by |
|:---|:---|:---|:---|
| S1 Micro-fix | commit; test or command in card | `diff+verify` | verify output in the DONE file |
| S2 Scoped change | commit plus command output | `diff+verify` | same |
| S3 Feature / refactor | commit; review file | `diff+verify` (+ `visual` if UI) | reviewer reads diff and telemetry rollup |
| S4 Partitionable build | per-piece branches; integration card | per piece, then `diff+verify` on the whole | same, per piece |
| S5 Investigation / RCA | RCA doc | `doc+trace` | falsified alternatives cite trace spans, frames or samples by id |
| S6 Plan / design gate | verdict doc | `verdict` | panel agreement or the single seat's verdict |
| S7 Review / audit | findings doc | `doc` | each finding has a reproducing command |
| S8 Read / summarise | answer file | `doc` | the answer file itself |
| S9 Research / write | doc in worktree | `doc` | the doc itself |
| S10 Visual artifact | artifact plus screenshot | `visual` | frames captured by the visual adapter that match the card's `Visual expect:` line |

**Overrides that outrank every default:** `blast: shared` goes to a host-capable maker and claims
the config board; `blast: external` carries the owner's approval on the card; every dispatchable
card names a verify command, a reviewer, or both; pinning `--seat oracle` for implementation
carries a `why_tier:` line. Decompose on disjoint files, keep each piece within one envelope, and
name integration as its own card.

## 2. The routing matrix

| Shape | Tier ladder | Team | Envelope | Map | Evidence | Reviewer family | Headroom note (worked example) |
|:---|:---|:---|:---|:---|:---|:---|:---|
| S1 Micro-fix | builder -> economy -> architect | F0 | E1 | M1 | diff+verify | solo, verify output gates it | dispatch while the builder pool is clear |
| S2 Scoped change | builder -> economy -> architect | F0 | E2 | M1 | diff+verify | economy for builder | same |
| S3 Feature / refactor | builder -> architect -> economy | F1 | E3 | M3 | diff+verify | economy for builder or architect | architect in collision with 28 h runway: covered, dispatch, cross-family reviewer |
| S4 Partitionable build | builder -> architect -> economy | F3 | E2 | M4 | diff+verify | per piece; whole by oracle or economy | fleet throttle serialises pieces per pool |
| S5 Investigation / RCA | builder -> architect -> economy | F4 | E3 | M3 | doc+trace | economy for anthropic makers | cite spans, frames, samples |
| S6 Plan / design gate | builder -> oracle -> economy | F5 | E1 | M0 | verdict | panel | high blast: two independent seats |
| S7 Review / audit | economy -> oracle -> architect | F1-J | E2 | M0 | doc | a family other than the maker's | economy is the default reviewer |
| S8 Read / summarise | reader -> economy -> architect | F0 | E1 | M1 | doc | solo, the answer file gates it | reader often shares the architect pool |
| S9 Research / write | oracle -> architect -> economy | F1 | E3 | M3 | doc | economy for anthropic makers | oracle in collision with 0 h runway: `oracle_collision`, economy selected |
| S10 Visual artifact | architect | F1 | E4 | M2 | visual | economy reads the frames | fleet throttle holds new E4 work |

**Capability gate:** a maker tier that passes the current telemetry conformance check takes its
full row. A tier still working toward conformance runs at E1/E2 and M1/M2
(`telemetry_restricted`) until it passes.

### Reason codes

| Reason code | Fires when | Effect |
|:---|:---|:---|
| `shape_default` | the matrix row already names the tier | primary tier selected; record it anyway |
| `oracle_collision` | the oracle pool is in collision with too little runway | select the next eligible tier |
| `oracle_runway` | oracle runway below two task durations | same |
| `oracle_429` | the oracle call returns 429 | relaunch the same card on the substitute |
| `oracle_unavailable` | the oracle fails to start or ACK in time | relaunch, same worktree, same task lineage |
| `weekly_cap` | a provider's weekly pool is at or above 90 percent | makers move to another provider family |
| `cost_efficient_advisor` | the card requests the cost-efficient advisor path | select `economy` |
| `telemetry_restricted` | the selected tier is working toward conformance | keep the tier, shrink to E1/E2 and M1/M2 |
| `manual_override` | `--seat` with `why_tier:` | blast and approval rules still apply in full |
| `seat_unavailable` | a pinned seat fails admission | exit nonzero so the orchestrator re-plans explicitly |
| `no_eligible_tier` | every tier is busy even after one shrink | exit nonzero; re-shape the card |

Rules the fallback always keeps: cost breaks ties among already-eligible tiers, and the evidence
gate applies to every one of them; a relaunch keeps the original task id lineage; a high-blast S6
keeps two independent seats; outward sends and self-review stay outside every promotion.

### Formations

| Formation | Shape | Evidence the Foreman holds before DONE |
|:---|:---|:---|
| F0 Solo | one maker | verify output in the DONE file |
| F1 Maker + Reviewer | maker, then a reviewer of another family | F0 plus `review-<n>.md` whose first line is `PASS` |
| F1-J Reviewer only | verdict on existing work | verdict file |
| F2 Gate, then build | GO verdict, then F1 | GO verdict path in the card, then F1 |
| F3 Partition | disjoint pieces plus integration card | per piece as F1; integration reviewed on the whole |
| F4 Investigator + Hostile | RCA, then a hostile reproduction | RCA cites instrument rows; hostile pass reproduces one citation |
| F5 Panel | two seats independently; agreement binds, disagreement to the owner | both verdicts |
| F6 Quorum | three named seats; majority (2 of 3) binds | three verdicts; every seat clears admission |

Healthy pairings: every reviewer comes from a family other than the maker's, every `visual` review
cites a frame id, and economy-made work is reviewed by `architect` or `oracle`.

```mermaid
flowchart LR
  Maker["Maker<br/>family A"] -->|"diff + verify"| Rev["Reviewer<br/>family B"]
  Rev -->|"KICKBACK"| Maker
  Rev -->|"PASS"| Fore["Foreman<br/>holds evidence"]
  Fore -->|"DONE + proof"| Eval["Evaluator<br/>evaluator.py"]
  class Maker infra
  class Rev,Eval gate
  class Fore ctrl
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
```

## 3. Envelope presets

| Preset | Name | Turns | Wall min | Cost USD | Beat s | Typical shapes |
|:---|:---|---:|---:|---:|---:|:---|
| E1 | Lean | 15 | 15 | 3 | 30 | S1, S8, each S6 seat |
| E2 | Standard | 40 | 45 | 10 | 60 | S2, S4 pieces, S7 |
| E3 | Extended | 120 | 120 | 30 | 120 | S3, S5, S9 |
| E4 | Compute | 120 | 240 | 60 | 300 | S10 renders, local inference; one at a time |

`beat` is the heartbeat interval the Foreman expects. A maker posts
`PROG --meta kind:long_op,expect_s:<n>` before any run longer than one beat. Handoff fires at three
quarters of turns (see [HANDOFF_PROTOCOL.md](HANDOFF_PROTOCOL.md)).

## 4. Headroom table

Apply the rows in order; the first matching row decides. Headroom moves a task across or down,
and shape decides any move up. Every row lands on the spawn line
(`--meta envelope:E2,headroom:collision,why_tier:collision`).

| # | Condition (chosen pool) | Action | Printed reason |
|---:|:---|:---|:---|
| 0 | meter state is other than `ok` | treat the pool as `collision`, the safe reading of a stale meter | `meter_stale` |
| 1 | the pool has an empty reading | treat it as scarce; reviewer seats only | `no_reading` |
| 2 | `collision` and `runway_hr < 2 x (wall_min x map cap) / 60` | substitute tier; if every tier is busy, shrink one preset notch and lower the map cap by one | `collision` |
| 3 | `collision` and runway covers the task | dispatch; reviewer from another family; re-read each cycle | `collision_reviewer` |
| 4 | a provider's weekly pool `>= 90` percent | every maker to another provider family | `weekly_cap` |
| 5 | prepaid wallet below the configured floor | treat as row 2 | `wallet` |
| 6 | builder pool `collision` or runway below 24 h | treat as row 2 | `collision` |
| 7 | fleet cost-per-day ratio above 5 | hold new E4 work; one E3 maker per pool; S6 panels run one seat | `fleet_throttle` |
| 8 | otherwise | preset as is | `shape_default` |

**Worked example, illustrative numbers.** With the shipped
[`headroom.example.json`](../scripts/examples/headroom.example.json): an S9 card defaults to the
oracle at E3/M3. The task needs 120 x 3 / 60 = 6 h; the oracle reads `collision` with 0 h runway,
so row 2 moves on with `oracle_collision`. The architect is in collision with 28 h of runway,
which covers 2 x 6 h, so it is admitted (row 3). Economy is clear and lower cost, so the ranking
picks economy and the reviewer comes from another family. Re-derive all of this from the snapshot
you actually read.

## 5. Execution and review maps

```mermaid
flowchart LR
  subgraph M3["M3 Gated"]
    direction LR
    G["gate"] --> B1["build"] --> V1["verify"]
    V1 -->|"next cycle"| B1
    V1 --> R1["review"] --> D1(["done"])
  end
  class G,R1 gate
  class B1,V1 infra
  class D1 ok
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  style M3 fill:none,stroke:#94a3b8,stroke-dasharray:4 3,color:#7d8590
```

| Map | Grammar | Cap | Evidence required at `done` |
|:---|:---|---:|:---|
| M0 Verdict | `review -> done` | 1 | verdict file; routing record |
| M1 Direct | `(build -> verify)1 -> done` | 1 | verify output in the DONE file |
| M2 Reviewed | `(build -> verify)n -> review -> done` | 2 | plus `review-<n>.md` PASS; frame ids if `visual` |
| M3 Gated | `gate -> (build -> verify)n -> review -> done` | 3 | plus GO verdict path |
| M4 Partitioned | `gate -> parallel pieces -> integrate -> review(whole) -> done` | 4 | per piece as M2; whole as M2 |

Reaching the cap, or a pool running dry, is a Foreman exception. The default answer is to re-shape
the card into smaller pieces.

## 6. Seat admission and trust

Optional header: `seat: <tier>`, or `route.py --seat <tier> --why-tier "<reason>"`. A pinned seat
that fails headroom or trust returns `seat_unavailable` and exits nonzero, so the orchestrator
chooses the next move explicitly. A completed pinned task whose observed model differs from the
pinned one is quarantined with `reason_code: seat_mismatch`.

Trust is MERGED / (MERGED + QUARANTINED) over evaluator outcomes in the trailing 30 days. A
shape/tier cell uses its own rate once it has 20 outcomes, and inherits the tier rate before that.
Each shape's trust floor defaults to 0.50 and is an admission gate before ranking, including
overrides and retries.
