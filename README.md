# AI Workspace Blueprint

**A complete AI workstation you can install in two minutes: one human builder, one CTO/CPO
orchestrator, a five-tier staff of AI models working in parallel, and an evidence gate on every
merge.**

You set it up by talking to your AI coding agent. The agent reads this repository, learns your
machine, asks you five quick questions, and compiles a workstation tailored to your repos, your
models and your tools.

> [!IMPORTANT]
> **Install in one sentence.** Clone this repository, open your AI coding agent inside it, and say:
>
> **"Read `BOOTSTRAP_FOR_AI.md` and set up my workstation."**
>
> Prefer the terminal? Run `python3 scripts/bootstrap_workspace.py --quickstart`.

| You get | In practice |
|:---|:---|
| A CTO/CPO orchestrator | plans, routes, verifies and reports, so you spend your attention on decisions |
| A five-tier AI staff | each task goes to the most economical model that does it well |
| Isolated Git worktrees | every agent builds in its own directory, so parallel work stays clean |
| An automated evaluator | every DONE arrives with its proof, its diff and an independent review |
| A Push/Wake Bridge | the orchestrator hears about results the moment they land |
| A one-call hot path | `delegate.py` routes, carves a worktree and launches a worker in one command |
| A visual grammar for status | four canonical cards keep every update short, honest and scannable |

---

## 1. How the workstation works

The Human Builder states intent. The Orchestrator turns it into a task card, the Advisor Gate
checks the plan, the router picks the right staff tier, and each staff agent builds inside its own
Git worktree. The Evaluator and Safe Merge Gate verify every receipt, and the Push/Wake Bridge
brings the result straight back to the Orchestrator.

```mermaid
flowchart TB
  Human(["Human Builder"]) -->|"/delegate intent"| Orch["CTO/CPO Orchestrator<br/>plans, routes, verifies"]
  Orch -->|"plan + task card"| Gate{"Advisor Gate<br/>GO / GO-WITH-CHANGES"}
  Gate -->|"GO verdict"| Router["Shape Router<br/>route.py, S1-S10"]
  Router --> Staff

  subgraph Staff["5-Tier Staff, each in an isolated Git worktree"]
    direction LR
    T1["Fast Maker<br/>builder"]
    T2["Deep Refactor<br/>architect"]
    T3["Reasoning and Audit<br/>economy"]
    T4["Architecture and QA<br/>oracle"]
    T5["Reader and Foreman<br/>reader"]
  end

  Staff -->|"branch + DONE receipt"| Eval["Evaluator and Safe Merge Gate<br/>evaluator.py + merge_branch.py"]
  Eval -->|"MERGE_READY + receipt"| Repo[("Your repository")]
  Staff -->|"ACK, PROG, DONE"| Wake[("Push/Wake Bridge")]
  Wake -->|"wake on DONE, BLOCKED, ERR"| Orch
  Orch -->|"executive summary"| Human
  Hooks["Guardrail hooks"] -.->|"PreToolUse + Stop"| Orch
```

> [!TIP]
> The Orchestrator writes Markdown: plans, cards and summaries. The staff writes code. That split
> keeps your most capable model focused on judgment and your fast models focused on building.

## 2. Life of a delegated task

Here is one real request, start to finish.

```mermaid
sequenceDiagram
  autonumber
  actor User as Human Builder
  participant Orch as Orchestrator
  participant Router as Shape Router (S1-S10)
  participant Gate as Advisor Gate
  participant Maker as Isolated Worktree Maker
  participant Eval as Automated Evaluator
  participant Merge as Safe Merge

  User->>Orch: /delegate build feature
  Orch->>Router: route.py --shape S3
  Router-->>Orch: tier, envelope, map, reviewer family
  Orch->>Gate: plan + task card
  Gate-->>Orch: GO with numbered findings
  Orch->>Maker: spawn in its own worktree with the card
  Maker-->>Orch: ACK, then PROG every beat (Wake Bridge)
  Maker->>Maker: build, test, commit explicit paths
  Maker-->>Orch: DONE proof:done-file.md
  Orch->>Eval: evaluator.py --rerun
  Eval->>Eval: receipt + scope + tests + review
  Eval-->>Orch: MERGE_READY
  Orch->>Merge: merge_branch.py --apply
  Merge-->>Orch: merge receipt (base, tree, commit)
  Orch->>User: executive summary with the receipt
```

| Step | What you see |
|:---|:---|
| Ask | one `/delegate` message |
| Plan | a task card with a routing record and an advisor verdict |
| Build | a branch in its own worktree, with live heartbeats |
| Prove | a DONE file quoting the verify command and its output |
| Merge | a JSON receipt naming the merge commit |
| Report | a short executive summary that leads with the result |

### The one-call hot path

Small, scoped changes skip the hand-written card. One command validates the request, routes it,
checks for duplicates and file leases, writes the quick card, and launches the worker in its own
worktree:

```sh
python3 scripts/delegate.py submit --goal 'Fix the off-by-one in scripts/foo.py' \
  --diff 'range(1, n) becomes range(0, n) at foo.py:42' \
  --files scripts/foo.py scripts/test_foo.py --verify 'python3 -m unittest scripts.test_foo'
```

The first line of output is the whole answer: `SWARM_DISPATCHED id=<id>`, or
`SWARM_NOT_DISPATCHED reason=<duplicate|lease_conflict|capacity|route_*|invalid_request|dry_run>`
with a JSON receipt underneath. Add `--dry-run` to see the card and the worktree plan without
launching anything.

## 3. The 5-tier staff and the cost/velocity router

Every task has a **shape** (S1-S10). The router maps each shape to the tier that delivers it best,
with a ladder of substitutes ready when a pool is busy. Costs are in **VU** (value units, relative
to the Fast Maker at 1 VU), using the example values in
[`workspace.config.example.json`](workspace.config.example.json).

```mermaid
flowchart LR
  Make["S1-S6 Build work<br/>micro-fix, scoped change, feature,<br/>partitioned build, RCA, plan gate"] --> B["Fast Maker<br/>builder, 1 VU"]
  S7["S7 Review / audit"] --> E["Reasoning and Audit<br/>economy, 1 VU"]
  S8["S8 Read / summarise"] --> R["Reader and Foreman<br/>reader, 1 VU"]
  S9["S9 Research / write"] --> O["Architecture and QA<br/>oracle, 40 VU"]
  S10["S10 Visual artifact"] --> A["Deep Refactor<br/>architect, 2 VU"]
  Gate["Advisor gate on plans (C3)"] --> O
  B -.->|"diff reviewed by another family"| E
```

| Tier | Staff role | Example cost | Best at |
|:---|:---|---:|:---|
| `builder` | Fast Maker | 1 VU | mechanical code with a proving command, tests, boilerplate |
| `architect` | Deep Refactor | 2 VU | multi-file refactors, UI state, visual artifacts |
| `economy` | Reasoning and Audit | 1 VU | cross-family review, cheap drafts, oracle fallback |
| `oracle` | Architecture and QA | 40 VU | plan gates, deep research, hard bugs, final QA verdicts |
| `reader` | Reader and Foreman | 1 VU | summaries, sweeps, watching a swarm |

> [!TIP]
> Most work lands on 1 VU tiers, and the 40 VU tier spends its tokens on the decisions that
> deserve them. Quality stays high because a reviewer from a **different model family** reads
> every diff that needs review. Full matrix: [specs/ROUTING_TABLE.md](specs/ROUTING_TABLE.md).

## 4. The 2-minute co-worker install

```mermaid
flowchart LR
  C["1. Clone<br/>git clone this repo"] --> D["2. Auto-Discover<br/>your repos and tools"]
  D --> Q["3. 5-Question Tailoring<br/>models, topology, wake, guardrails, services"]
  Q --> K["4. Compile and Smoke-Test<br/>render, wire hooks, verify"]
  K --> Ready(["Your workstation is live"])

  AI["AI path:<br/>Read BOOTSTRAP_FOR_AI.md and set up my workstation"] -.-> D
  CLI["CLI path:<br/>python3 scripts/bootstrap_workspace.py --quickstart"] -.-> D
```

| Path | Start with | Best for |
|:---|:---|:---|
| AI-driven | "Read `BOOTSTRAP_FOR_AI.md` and set up my workstation" | a guided setup where your agent asks and you answer |
| CLI quickstart | `python3 scripts/bootstrap_workspace.py --quickstart` | a fast setup from the terminal |
| Preview first | `python3 scripts/bootstrap_workspace.py --dry-run` | seeing the compiled workspace in a temp directory before you commit to it |

Your agent asks before every install, and writes a `bootstrap_report.md` with every verifier's
output so you can see exactly what it built. The full walkthrough is in
[BOOTSTRAP_FOR_AI.md](BOOTSTRAP_FOR_AI.md).

---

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

## Day-one capabilities

| Capability | Where it lives | What it does for you |
|:---|:---|:---|
| Multi-Repo Router | [`templates/AGENTS.template.md`](templates/AGENTS.template.md) | renders an `AGENTS.md` that tells every agent which repo owns which work |
| Constitutional Operating Rules | [`doctrine/`](doctrine/) | C1-C19 for the orchestrator and G1-G10 for every agent, loaded into each session |
| One-Call Delegation | [`scripts/delegate.py`](scripts/delegate.py) | routes, leases, writes the quick card and launches the worker, answering with a sentinel |
| Communication Grammar v2 | [`doctrine/communication_formatting.template.md`](doctrine/communication_formatting.template.md) + [`scripts/render_card.py`](scripts/render_card.py) | Progress, Decision, Observation and Evidence cards with honest counts |
| Deterministic Shape Router | [`scripts/route.py`](scripts/route.py) | turns a shape plus a headroom snapshot into a routing record |
| Automated Receipt Evaluator | [`scripts/evaluator.py`](scripts/evaluator.py) | gates every DONE on its receipt, scope, tests and review |
| Rehearsal-First Branch Merger | [`scripts/merge_branch.py`](scripts/merge_branch.py) | trial-merges in memory, then merges with a JSON receipt |
| Pre/Post Tool Guardrails | [`hooks/`](hooks/) | keeps the orchestrator delegating, replying on time and linking to real files |
| Pluggable Adapters | [`adapters/`](adapters/) | fits your worktree manager, wake channel and OS service supervisor |

## Six pluggable adapter slots

Each slot is one choice in `workspace.config.json`, so the workstation fits the tools you already
use.

| Slot | Config key | Options |
|:---|:---|:---|
| Models | `models.tiers` | five roles (`builder`, `architect`, `oracle`, `economy`, `reader`) mapped to any provider and CLI |
| Worktree and terminal | `adapters.worktree` | `orca`, `git_tmux`, `subprocess` |
| Wake Bridge | `adapters.wake` | `jsonl`, `unix_socket`, `webhook` (Slack, Discord), `telegram`, `matrix`, `os_notify` |
| Telemetry and headroom | `adapters.telemetry` | `none`, or a snapshot file or URL your collector refreshes |
| Daemon supervisor | `adapters.daemon` | `launchd`, `systemd`, `supervisord`, `docker_compose` |
| Visual evidence | `adapters.visual` | `none`, `screenshot`, or a screen recorder you name |

---

## Repository tour

The kit has four layers. Browse them in this order and the whole system will make sense.

```mermaid
flowchart TB
  Root["Root entrypoints<br/>README, BOOTSTRAP_FOR_AI, config example"] --> L1["1. Operating doctrine<br/>doctrine/"]
  L1 --> L2["2. Master specifications<br/>specs/"]
  L2 --> L3["3. Reference control plane<br/>scripts/ + hooks/"]
  L3 --> L4["4. Adapters and templates<br/>adapters/ + templates/"]
```

### Root entrypoints

| File | What it does |
|:---|:---|
| [README.md](README.md) | this homepage: how the workstation runs and how to install it |
| [BOOTSTRAP_FOR_AI.md](BOOTSTRAP_FOR_AI.md) | the four-stage script your AI agent follows to build your workstation |
| [workspace.config.example.json](workspace.config.example.json) | a complete example config: owner, models, adapters, guardrails, projects, services |
| [PUBLISHING.md](PUBLISHING.md) | how to publish your own fork with a fresh history and zero personal data |
| [LICENSE](LICENSE) | MIT |

### Layer 1: Operating doctrine ([`doctrine/`](doctrine/))

| File | What it does |
|:---|:---|
| [cto_cpo_directive.template.md](doctrine/cto_cpo_directive.template.md) | the orchestrator's C1-C19 directive: yield, delegate, advisor gate, route, review, report |
| [user_global.template.md](doctrine/user_global.template.md) | G1-G10, the shared stance and hygiene rules every agent loads |
| [delegation_mechanics.template.md](doctrine/delegation_mechanics.template.md) | token economy, quick and full cards, envelopes, handoff and the advisor ladder |
| [git_safety_helpers.template.md](doctrine/git_safety_helpers.template.md) | the safe verbs for stash, reset, snapshot and merge in a shared checkout |
| [clickable_links.template.md](doctrine/clickable_links.template.md) | the footer contract that makes every cited file a working link |
| [communication_formatting.template.md](doctrine/communication_formatting.template.md) | visual grammar v2: duplicate-message rules D1-D3, V1-V10, icon legend, four canonical cards |
| [intent_frame.template.md](doctrine/intent_frame.template.md) | optional: the orchestrator reflects on each message and compiles an Intent Frame into the card on a dispatch word |

### Layer 2: Master specifications ([`specs/`](specs/))

| File | What it does |
|:---|:---|
| [ARCHITECTURE.md](specs/ARCHITECTURE.md) | visual tour of the five planes, worktree lifecycle, hook pipeline and adapters |
| [AI_WORKSPACE_MASTER_PRD.md](specs/AI_WORKSPACE_MASTER_PRD.md) | the product blueprint: capabilities, user journeys and velocity/quality targets |
| [AI_WORKSPACE_MASTER_ENG.md](specs/AI_WORKSPACE_MASTER_ENG.md) | the engineering design: data flow, task state, leases, rescue refs, adapter contracts |
| [RUNTIME_PROTOCOLS.md](specs/RUNTIME_PROTOCOLS.md) | swarm lifecycle state machine, heartbeats, leases and evaluator gates |
| [ROUTING_TABLE.md](specs/ROUTING_TABLE.md) | shapes S1-S10, teams F0-F6, envelopes E1-E4 and maps M0-M4 |
| [TASK_CARD.md](specs/TASK_CARD.md) | the card template that carries a worker's entire context |
| [PIDGIN.md](specs/PIDGIN.md) | the one-line status format that flows across the Wake Bridge |
| [HANDOFF_PROTOCOL.md](specs/HANDOFF_PROTOCOL.md) | how a relay handoff carries work across turn budgets |

### Layer 3: Reference control plane ([`scripts/`](scripts/), [`hooks/`](hooks/))

| File | What it does |
|:---|:---|
| [scripts/config_loader.py](scripts/config_loader.py) | loads and validates `workspace.config.json` for every other script |
| [scripts/routing_matrix.json](scripts/routing_matrix.json) | the single machine-readable source of routing truth |
| [scripts/route.py](scripts/route.py) | picks a tier, envelope and reviewer for a shape and prints the routing record |
| [scripts/delegate.py](scripts/delegate.py) | the one-call hot path: validate, route, lease, card, worktree, launch, sentinel |
| [scripts/render_card.py](scripts/render_card.py) | renders the four canonical status cards as HTML or Markdown from a small JSON payload |
| [scripts/examples/card.progress.example.json](scripts/examples/card.progress.example.json) | a worked Progress card payload (a Decision example sits beside it) |
| [scripts/evaluator.py](scripts/evaluator.py) | turns a DONE claim into MERGE_READY or QUARANTINED |
| [scripts/merge_branch.py](scripts/merge_branch.py) | rehearses a merge with `git merge-tree`, then applies it with a receipt |
| [scripts/git_safe.py](scripts/git_safe.py) | snapshot-first stash, reset and clean for shared checkouts |
| [scripts/bootstrap_workspace.py](scripts/bootstrap_workspace.py) | compiles the kit into your live workspace |
| [scripts/verify_routing_docs.py](scripts/verify_routing_docs.py) | keeps the routing table in lockstep with the JSON matrix |
| [scripts/verify_agents_disposition.py](scripts/verify_agents_disposition.py) | keeps `AGENTS.md` in lockstep with the directory disposition |
| [scripts/verify_sanitized.py](scripts/verify_sanitized.py) | scans the kit for personal data and secrets before you publish a fork |
| [scripts/verify_blueprint_integrity.py](scripts/verify_blueprint_integrity.py) | checks files, links, JSON, Python, routing, bootstrap, adapters and the hot path in one run |
| [scripts/examples/headroom.example.json](scripts/examples/headroom.example.json) | a worked headroom snapshot for the router |
| [hooks/_hook_common.py](hooks/_hook_common.py) | shared hook plumbing: config, modes and the shadow log |
| [hooks/enforce_delegation.py](hooks/enforce_delegation.py) | PreToolUse guard that keeps the orchestrator delegating code work |
| `hooks/enforce_git_safety.py` (when included) | PreToolUse guard for safe Git operations |
| [hooks/turn_budget.py](hooks/turn_budget.py) | PreToolUse guard that keeps the orchestrator replying on time |
| [hooks/enforce_links.py](hooks/enforce_links.py) | Stop guard that confirms every cited file exists |

### Layer 4: Adapters and templates ([`adapters/`](adapters/), [`templates/`](templates/))

| File | What it does |
|:---|:---|
| [adapters/worktree_adapter.py](adapters/worktree_adapter.py) | creates a worktree and terminal per agent through Orca, git plus tmux, or a subprocess |
| [adapters/wake_adapter.py](adapters/wake_adapter.py) | posts and reads Pidgin status lines on your chosen channel |
| [adapters/daemon_adapter.py](adapters/daemon_adapter.py) | renders your services for launchd, systemd, supervisord or Docker Compose |
| [templates/AGENTS.template.md](templates/AGENTS.template.md) | the multi-repo router every agent reads first |
| [templates/CLAUDE.template.md](templates/CLAUDE.template.md) | the session entrypoint that loads the doctrine |
| [templates/REBOOT_MANIFEST.template.md](templates/REBOOT_MANIFEST.template.md) | the after-reboot checklist with health probes |
| [templates/directory_disposition.template.md](templates/directory_disposition.template.md) | the keep, archive or investigate ledger for each top-level directory |
| [templates/services.template.json](templates/services.template.json) | the permanent services list the daemon adapter renders |

---

## Verify the kit

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_sanitized.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_routing_docs.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_blueprint_integrity.py
```

All three print `OK`. Before you publish your own fork, add your names to the privacy scan with
`--deny "<your name>,<your company>"`, then follow [PUBLISHING.md](PUBLISHING.md).

## License

MIT. See [LICENSE](LICENSE).

## Requirements

- Python 3.10 or newer (standard library only) and git 2.38 or newer (for `merge-tree --write-tree`).
- One or more AI coding agent CLIs. Each extra provider gives the router another lane.
- Optional: Orca or tmux for worktree terminals, Docker for services.

## Design principles

1. **The card is the prompt.** A worker receives everything it needs on one card.
2. **DONE is a claim, evidence is the answer.** The evaluator decides.
3. **Maker and reviewer come from different model families.**
4. **Isolation is a worktree**, with its own directory and HEAD.
5. **Heartbeats make progress visible**, so the system always knows who is working.
6. **Shadow, then enforce**, for every guardrail.
7. **The owner approves outward actions**: sends, pushes, purchases and host control.
