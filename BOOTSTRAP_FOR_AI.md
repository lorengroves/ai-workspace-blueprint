# BOOTSTRAP_FOR_AI.md

**Welcome. You are an AI coding agent, and your owner has asked you to set up their AI
workstation from this repository.** This guide walks you, and the co-worker reading along, through
four stages. Each stage has clear commands, a clear output, and a clear moment where the owner
says yes.

> [!IMPORTANT]
> **What you are building:** a working multi-agent control plane in the owner's own workspace.
> It includes operating doctrine for every agent, a router for their models, an isolated worktree
> per agent, a status bus, an evaluator that gates every merge, guardrail hooks, and a reboot
> manifest for their services.

```mermaid
flowchart LR
  S1["Stage 1: Environment Discovery<br/>read-only scan"] --> S2["Stage 2: 5-Question Co-Worker Interview<br/>multiple choice"]
  S2 --> S3["Stage 3: Template Compilation and Hook Wiring<br/>owner approves installs"]
  S3 --> S4["Stage 4: End-to-End Smoke Test<br/>every verifier + a dry-run dispatch"]
  S4 --> Live(["Workstation live"])
  S1 -.-> O1[("discovery.md")]
  S2 -.-> O2[("workspace.config.json")]
  S3 -.-> O3[("compiled workspace")]
  S4 -.-> O4[("bootstrap_report.md")]
```

| Stage | You do | Owner does | Output |
|:---|:---|:---|:---|
| 1. Discover | scan the environment and repositories, read-only | relaxes | `discovery.md` |
| 2. Interview | ask five multiple-choice questions | answers | `workspace.config.json` draft |
| 3. Compile | render templates, wire adapters, stage hooks and daemons | approves installs | the live workspace |
| 4. Verify | run every verifier and a dry-run dispatch | reads the report | `bootstrap_report.md` |

### Ground rules for the whole run

| Rule | Because |
|:---|:---|
| Treat the owner's answers as ground truth, and label anything you inferred `[ASSUMPTION]` | the owner stays in control of every choice |
| Wait for the owner's yes at every step marked **[APPROVAL]** | installs, starts, sends and pushes are the owner's call |
| Keep secrets in env files outside the repository; config holds env var **names** | the kit and the workspace stay safe to share |
| Hand GUI steps to the owner as a named step | real keyboard and mouse input belongs to the human at the keyboard |
| Report a step as done after you ran its check and saw the output, and paste that output into `bootstrap_report.md` | the report doubles as proof |
| Write prose with commas, periods, colons or hyphens | it keeps every doc consistent with the kit's style |

---

## Stage 1: Environment discovery

This stage is read-only: you look, list and record. Write the results to `discovery.md` in the
kit's root (it is gitignored by convention and stays local).

```mermaid
flowchart TB
  A["1.1 OS and shell"] --> B["1.2 Installed CLIs"]
  B --> C["1.3 Workspace root and projects"]
  C --> D["1.4 Existing agent conventions"]
  D --> E["1.5 discovery.md"]
```

### 1.1 Operating system and shell

```sh
uname -a
sw_vers 2>/dev/null || cat /etc/os-release 2>/dev/null
grep -qi microsoft /proc/version 2>/dev/null && echo "WSL detected"
echo "$SHELL"; "$SHELL" --version 2>/dev/null | head -1
python3 --version
```

Classify the host as `macos`, `linux` or `wsl`. This picks the daemon supervisor you recommend in
Stage 2: `launchd` on macOS, `systemd` on Linux and WSL with systemd, `supervisord` elsewhere.

### 1.2 Installed CLIs

```sh
for c in git tmux orca docker claude codex gemini gh jq; do
  printf '%-8s ' "$c"; command -v "$c" >/dev/null && ("$c" --version 2>/dev/null | head -1 || echo present) || echo "-"
done
```

Record each CLI and its version. `git` and `python3` (3.10 or newer) power the core. Every other
CLI unlocks an adapter choice:

| CLI | Unlocks |
|:---|:---|
| `orca` | the `orca` worktree adapter |
| `tmux` | the `git_tmux` worktree adapter |
| `docker` | `docker_compose` daemon output and containerized services |
| `claude`, `codex`, `gemini` | model tiers whose `cli` is that tool |
| `gh` | publishing and pull request flows |

### 1.3 Workspace root and project classification

Look first, ask later. Candidate roots are the current directory's parent and any directory the
owner mentioned. For the chosen candidate, classify every top-level directory:

```sh
ROOT="<candidate root>"
git -C "$ROOT" rev-parse --show-toplevel 2>/dev/null && echo "root is a git repo" || echo "root is a plain folder"
for d in "$ROOT"/*/; do
  d="${d%/}"; name="$(basename "$d")"
  own=$( [ -e "$d/.git" ] && echo yes || echo no )
  tracked=$(git -C "$ROOT" ls-files -- "$name" 2>/dev/null | head -1)
  if [ "$own" = yes ] && [ -n "$tracked" ]; then kind=partially-shadowed
  elif [ "$own" = yes ]; then kind=standalone
  elif [ -n "$tracked" ]; then kind=root-tracked
  else kind=untracked; fi
  printf '%s\t%s\n' "$name" "$kind"
done
```

| Kind | Meaning | What it implies |
|:---|:---|:---|
| `standalone` | the directory is its own git repository | commits happen inside it; the root points at it |
| `root-tracked` | the root repository tracks it | commits happen at the root |
| `partially-shadowed` | its own repository, and the root also tracks paths inside it | flag it for the owner in Stage 2 so they choose one home |
| `untracked` | a plain folder | ask whether it becomes a project, an archive, or an ignored path |

For each project, note its manifest (`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`,
`project.yml`) and whether it has a `README.md`. Record names and kinds only, so private content
stays private.

### 1.4 Existing agent conventions

```sh
ls -a "$ROOT" | grep -Ei '^(AGENTS|CLAUDE|GEMINI)\.md$|^\.cursorrules$|^\.agents-active\.md$|^REBOOT_MANIFEST\.md$|^services\.json$'
```

When any of these exist, Stage 3 **merges** with them. The compiler protects existing files: it
stops and lists them, and with `--force` it keeps a `.bak-<timestamp>` copy of each before writing.

### 1.5 Discovery summary

Write `discovery.md` with the OS class, shell, Python version, CLI table, candidate root,
directory classification table, existing conventions, and the open questions for Stage 2.

---

## Stage 2: The 5-question co-worker interview

Ask **one question per message**, as multiple choice, with your recommended option first and
marked "(recommended)" based on what Stage 1 found. Short answers ("1", "b", "yes") are final.
After each answer, update a draft `workspace.config.json` (start by copying
[`workspace.config.example.json`](workspace.config.example.json)). Ask once for the owner's name,
preferred pronouns and timezone, unless you already know them.

```mermaid
flowchart LR
  Q1["Q1 Models"] --> Q2["Q2 Topology"]
  Q2 --> Q3["Q3 Wake + worktrees"]
  Q3 --> Q4["Q4 Guardrails"]
  Q4 --> Q5["Q5 Services"]
  Q5 --> V{"config_loader.py<br/>validates"}
  V -->|"OK"| Approve["[APPROVAL] compile?"]
```

| Question | Config keys it fills |
|:---|:---|
| 1. Models and subscriptions | `models.tiers` |
| 2. Workspace topology | `topology.kind`, `workspace_root`, `projects` |
| 3. Wake Bridge, worktrees, telemetry, visuals | `adapters.wake`, `adapters.worktree`, `adapters.telemetry`, `adapters.visual` |
| 4. Guardrail strictness | `guardrails.*` |
| 5. Permanent services | `services`, `adapters.daemon` |

### Question 1: Models and subscriptions

> "Which model subscriptions or API keys do you have? Pick all that apply, and tell me which you
> want as your most capable and your most economical."
>
> a. Anthropic (Claude Code)  b. OpenAI (Codex CLI)  c. Google (Gemini CLI)
> d. A low-cost API provider (open-weights or similar)  e. Local models (Ollama, LM Studio)
> f. Other: name it

Build `models.tiers` by mapping the five **roles** to what they have:

| Role | Staff name | Pick | With a single provider |
|:---|:---|:---|:---|
| `builder` | Fast Maker | the most economical reliable coding model | the same model as `architect` |
| `architect` | Deep Refactor | the strongest coding model | the one model they have |
| `oracle` | Architecture and QA | the strongest reasoning model | `architect` |
| `economy` | Reasoning and Audit | the most economical model from a **different family** than `architect` | a local model, or the same family with a note that review stays in-family |
| `reader` | Reader and Foreman | the fastest economical model | `builder` |

Set `family` to the provider family (`anthropic`, `openai`, `google`, `local`, ...). The
maker-and-reviewer rule compares families. Set `cost_vu` relative to `builder = 1`. Ask which env
var name holds each key, and record that name.

### Question 2: Workspace topology and project roots

> "How is your code organised?"
>
> a. One umbrella git repository with projects as subdirectories
> b. A plain folder of independent repositories (I want a pointer index at the root)
> c. A mix: show me what you found in Stage 1 and I will confirm each one

Set `topology.kind` (`umbrella` or `multi_repo`) and `workspace_root`. Turn the Stage 1
classification into `projects`: one entry per directory they keep, with `path`, `kind`, `purpose`
(ask in one batch if unclear), `owner_doc`, and optionally `disposition` (`keep`, `archive`,
`investigate`). Walk the owner through each `partially-shadowed` directory and record their choice.

### Question 3: Wake Bridge and notification channel

> "Where should agents report status (ACK, PROG, DONE, BLOCKED, ERR)?"
>
> a. A local JSONL file (recommended to start; zero setup)
> b. A local Unix socket listener (a small daemon writes the JSONL file)
> c. Slack incoming webhook  d. Discord webhook  e. Telegram bot  f. Matrix room
> g. Desktop notifications

Set `adapters.wake.kind` to `jsonl`, `unix_socket`, `webhook` (for c and d), `telegram`, `matrix`
or `os_notify`. For outward channels, record the **env var names** for URLs, tokens and room ids.
The JSONL bus always runs alongside as the durable history.

Then ask three short follow-ups:

| Follow-up | Options | Sets |
|:---|:---|:---|
| "Which tool should give each agent its own worktree and terminal?" | a. Orca  b. git worktree plus tmux  c. git worktree plus background process | `adapters.worktree.kind`: `orca`, `git_tmux`, `subprocess` |
| "Where should usage and headroom come from?" | `none`, `otel`, or a named collector | `adapters.telemetry` |
| "How should agents capture visual evidence?" | `none`, `screenshot`, or a named screen recorder | `adapters.visual` |

### Question 4: Orchestrator guardrail strictness

> "How strict should the guardrails be? Each can be off, shadow (log what it would block), or
> enforce (block)."
>
> a. Shadow everything for the first week, then review the log (recommended)
> b. Enforce git safety, shadow the rest  c. Enforce everything now  d. Off for now; I will turn them on later

Set `guardrails.delegation_only`, `git_safety`, `turn_budget` and `link_verification`. Ask for the
turn budget (default 30 tool calls between orchestrator replies) and set
`guardrails.turn_budget_calls`.

### Question 5: Permanent services and Docker stacks

> "What should be running after a reboot? List services, databases and containers, or tell me you are starting fresh."

For each, record `name`, `kind` (`daemon` or `docker`), `command` or `image`, `ports`, `health` (a
URL, `socket:<path>` or `file:<path>`; a probe that returns identity is best), and `restart`.
Confirm the daemon supervisor (`launchd`, `systemd`, `supervisord`, or `docker_compose`) and set
`adapters.daemon.kind`.

### Interview close

Show the owner the complete draft `workspace.config.json` and a one-paragraph summary, then
validate it:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/config_loader.py --config workspace.config.json --source
```

Resolve every reported item, then ask: **[APPROVAL]** "Shall I compile the workspace at
`<workspace_root>` now?"

---

## Stage 3: Template compilation and hook wiring

```mermaid
flowchart TB
  Dry["3.1 Dry run<br/>OK bootstrap dry-run"] --> Comp["3.2 Compile to workspace_root"]
  Comp --> Wire["3.3 Wire doctrine into each CLI"]
  Wire --> Hooks["3.4 Install hooks [APPROVAL]"]
  Hooks --> Daemons["3.5 Install daemons [APPROVAL]"]
  Daemons --> Board["3.6 Create the active-agent board"]
```

### 3.1 Dry run first

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/bootstrap_workspace.py --config workspace.config.json --dry-run
```

It prints `OK bootstrap dry-run`. When it reports a problem, adjust the config; the templates stay
as shipped.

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

### 3.2 Compile

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/bootstrap_workspace.py --config workspace.config.json --target "<workspace_root>"
```

This writes, under the target:

| Output | From |
|:---|:---|
| `AGENTS.md`, `CLAUDE.md`, `REBOOT_MANIFEST.md`, `services.json` | `templates/` |
| `_docs/quorum/directory_disposition.md` | `templates/directory_disposition.template.md` |
| `rules/cto_cpo_directive.md`, `rules/user_global.md`, `rules/communication_formatting.md`, `rules/delegation_mechanics.md`, `rules/clickable_links.md`, `rules/git_safety_helpers.md`, `rules/intent_frame.md` | `doctrine/` |
| `_docs/*.md` | `specs/` |
| `scripts/`, `adapters/`, `hooks/` | copied, with `routing_matrix.json` merged with the owner's models |
| `.swarm/daemon/*` | rendered by the daemon adapter, ready for the owner to install in 3.5 |

When files already exist (Stage 1.4), the compiler pauses and lists them. Show the owner that list
and ask whether to merge by hand or rerun with `--force`, which keeps backups. **[APPROVAL]**

Copy `workspace.config.json` to the target root as well, so its scripts resolve the same config.
If the workspace is a git repository, add `.swarm/`, `.agents-active.md`, `.claudestate.md` and
`workspace.config.json` to its `.gitignore`.

### 3.3 Wire the doctrine into each agent CLI

Every session loads the rules from its CLI's instruction file. For each CLI the owner uses:

| CLI | Wiring |
|:---|:---|
| Claude Code | `CLAUDE.md` at the root loads automatically; add `@rules/user_global.md` and `@rules/communication_formatting.md`, and, for the orchestrator session, `@rules/cto_cpo_directive.md` |
| Codex CLI | `AGENTS.md` at the root loads automatically; append a "Rules" section pointing at `rules/user_global.md` |
| Gemini CLI | symlink or copy into the CLI's rules or context file location |
| Others | point the CLI's project-instructions file at `AGENTS.md` and `rules/user_global.md` |

`rules/intent_frame.md` is optional. Ask the owner whether they want the orchestrator to reflect
on each message before dispatching (the Intent Frame pattern); wire it into the orchestrator
session only on a yes.

### 3.4 Install the hooks **[APPROVAL]**

The hooks form a pipeline around every tool call:

```mermaid
flowchart LR
  Prompt["UserPromptSubmit<br/>turn_budget.py resets the count"] --> Pre["PreToolUse<br/>enforce_delegation.py + enforce_git_safety.py + turn_budget.py"]
  Pre --> Tool["Tool execution"]
  Tool --> Stop["Stop<br/>enforce_links.py"]
```

Show the owner the exact settings change, then apply it. For Claude Code, in
`<workspace_root>/.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [{"matcher": "*", "hooks": [
      {"type": "command", "command": "python3 <workspace_root>/hooks/enforce_delegation.py"},
      {"type": "command", "command": "python3 <workspace_root>/hooks/enforce_git_safety.py"},
      {"type": "command", "command": "python3 <workspace_root>/hooks/turn_budget.py"}]}],
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "python3 <workspace_root>/hooks/turn_budget.py"}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "python3 <workspace_root>/hooks/enforce_links.py"}]}]
  }
}
```

Include the `hooks/enforce_git_safety.py` command when that hook is present in the kit.

The delegation and turn-budget hooks activate for the session that runs with
`WORKSPACE_ROLE=orchestrator`. Workers run with `WORKSPACE_ROLE=worker`. Set `WORKSPACE_CONFIG` to
the config path when the hooks live outside the workspace. Read the settings file back after
writing it.

### 3.5 Install the daemons **[APPROVAL]**

```sh
PYTHONDONTWRITEBYTECODE=1 python3 adapters/daemon_adapter.py --config workspace.config.json --out "<workspace_root>/.swarm/daemon"
```

The output ends with an `install_hint`. Show the owner the rendered files and the exact install
commands, and run them once they say yes. Then read each service's health probe back and record
the response in the `REBOOT_MANIFEST.md` read-back checklist.

### 3.6 Create the active-agent board

Create `<workspace_root>/.agents-active.md` with the block format shown in the generated
`AGENTS.md`, and add your own block for this bootstrap run. Mark it `done` at the end of Stage 4.

---

## Stage 4: End-to-end smoke test

Run every command from the **workspace root** unless noted, and paste each command with its full
output into `<workspace_root>/bootstrap_report.md`.

```mermaid
sequenceDiagram
  autonumber
  participant You as Bootstrap agent
  participant Router as route.py
  participant WT as worktree_adapter.py
  participant Wake as wake_adapter.py
  participant Eval as evaluator.py
  You->>Router: --shape S1
  Router-->>You: routing record
  You->>WT: --name bootstrap-smoke-0 --dry-run
  WT-->>You: worktree plan
  You->>Wake: post ACK
  Wake-->>You: event id wke-...
  You->>Eval: --card ... --done ... --rerun
  Eval-->>You: MERGE_READY
  You->>Wake: post DONE proof:done-file
```

### 4.1 Kit verifiers (run in the kit directory)

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_sanitized.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_routing_docs.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_blueprint_integrity.py
```

Each prints `OK`. Before the owner publishes their own fork of this kit, rerun the privacy scan
with their identifiers: `--deny "<their name>,<their company>"`.

### 4.2 Workspace verifiers

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_routing_docs.py --doc _docs/ROUTING_TABLE.md
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_agents_disposition.py --agents AGENTS.md --disposition _docs/quorum/directory_disposition.md --root .
```

Both print `OK`. The `--root` check also confirms every listed project path exists.

### 4.3 Dry-run dispatch

Prove the control plane end to end at zero model cost:

1. Write `.swarm/cards/bootstrap-smoke.md` from `_docs/TASK_CARD.md` with shape S1,
   `Own: _docs/swarms`, and `Run: python3 scripts/verify_routing_docs.py --doc _docs/ROUTING_TABLE.md`.
2. Route it: `python3 scripts/route.py --shape S1`, and paste the record onto the card.
3. Plan the spawn: `python3 adapters/worktree_adapter.py --kind <your kind> --name bootstrap-smoke-0 --dry-run`.
4. Report: `python3 adapters/wake_adapter.py post --task bootstrap-smoke-0 --status ACK --payload "bootstrap smoke test"`,
   then `read --task bootstrap-smoke-0`, and confirm the line came back with an event id.
5. Write `_docs/swarms/bootstrap-smoke/done-bootstrap-smoke-0.md` with the verify command and its
   output in a fenced block, then evaluate it:
   `python3 scripts/evaluator.py --card .swarm/cards/bootstrap-smoke.md --done _docs/swarms/bootstrap-smoke/done-bootstrap-smoke-0.md --no-review-required --rerun`.
   The verdict is `MERGE_READY`.
6. Post `DONE` with `--meta proof:_docs/swarms/bootstrap-smoke/done-bootstrap-smoke-0.md`.
7. Plan the one-call hot path the orchestrator will use every day:
   `python3 scripts/delegate.py submit --goal 'Smoke test' --diff 'no change' --files AGENTS.md --verify 'python3 scripts/verify_routing_docs.py' --dry-run`.
   The first line is `SWARM_NOT_DISPATCHED reason=dry_run` and the receipt carries the card path,
   the routed tier and the worktree plan. Without `--dry-run` it prints `SWARM_DISPATCHED id=<id>`.
8. Render a status card: `python3 scripts/render_card.py --input scripts/examples/card.progress.example.json --format markdown`.
   It ends with an `Observed at` line.

### 4.4 Report to the owner

`bootstrap_report.md` lists what was compiled where, every verifier output, the smoke test
outputs, each guardrail's mode, which installs were approved and read back, and every open
`[ASSUMPTION]`. Lead with one line: everything passed, or the exact items to resolve.

Then hand the owner the keys:

> [!TIP]
> Start the orchestrator session with `WORKSPACE_ROLE=orchestrator`, and give it a first task:
> `/delegate add a health endpoint to web-app`. The workstation takes it from there.
