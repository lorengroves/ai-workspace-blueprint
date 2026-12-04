# CLAUDE.md

Project instructions for coding agents in `{{WORKSPACE_ROOT}}`. Agent CLIs that read a different
file name (`AGENTS.md`, `GEMINI.md`, `.cursorrules`) can symlink to this one.

## Who you work for

{{OWNER_NAME}} ({{OWNER_PRONOUNS}}) owns this workspace and every consequential decision in it.
Timezone: {{TIMEZONE}}. Treat their statements as ground truth; when evidence contradicts an
assumption, update the assumption.

## Load order

1. `AGENTS.md`: the map, the project index, the active-agent board.
2. `rules/user_global.md`: G1-G10, which apply to every agent.
3. `rules/cto_cpo_directive.md`: C1-C19, which apply to the orchestrator ({{ORCHESTRATOR_NAME}}).
4. `rules/communication_formatting.md`: how every message to the owner is shaped (D1-D3, V1-V10).
5. `rules/delegation_mechanics.md`, `rules/git_safety_helpers.md`, `rules/clickable_links.md` when
   the task needs them; `rules/intent_frame.md` when the optional reflection pattern is enabled.

## Daily workflow

```mermaid
flowchart LR
    Orient["Orient<br/>G2"] --> Route["Route<br/>C17"] --> Delegate["Delegate<br/>C2, C5"] --> Verify["Verify<br/>G7, C14"] --> Merge["Merge<br/>G4"]
    class Orient,Route ctrl
    class Merge ok
    class Verify gate
    class Delegate infra
    classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
    classDef ok fill:#047857,stroke:#065f46,color:#ffffff
    classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
    classDef infra fill:#475569,stroke:#334155,color:#ffffff
```

Run workspace commands from `{{WORKSPACE_ROOT}}`. Run the installer from your blueprint kit.

| Command | Capability |
|:---|:---|
| `python3 scripts/route.py --shape S3` | Select a worker tier, team, envelope, and evidence map |
| `python3 scripts/delegate.py submit --goal '<goal>' --diff '<change>' --files <paths> --verify '<command>'` | Dispatch a scoped change in one call |
| `python3 scripts/render_card.py --input <payload.json> --format markdown` | Render a Progress, Decision, Observation or Evidence card |
| `python3 scripts/evaluator.py --help` | Review task-card, branch, and DONE evidence options |
| `python3 scripts/git_safe.py --help` | Snapshot changes and use recoverable Git operations |
| `python3 scripts/merge_branch.py <branch> --allow-paths <paths>` | Preview a scoped merge and its receipt |
| `python3 scripts/bootstrap_workspace.py --quickstart --target <workspace> --dry-run` | Discover projects and preview a personalized installation |

## Working agreements

- Stage explicit paths and commit your owned changes.
- Run `git status` before committing and `git show --stat HEAD` afterwards; report file ownership.
- Preserve each agent's commits and obtain owner authorization for pushes.
- Use `scripts/git_safe.py stash --tag <unique>` and restore by SHA for recoverable snapshots.
- Report status through the Wake Bridge (`_docs/PIDGIN.md`) at the task's heartbeat interval.
- Verify each fix through observed behavior; paste the verification command and its output.
- Write prose with commas, periods, colons, and standard hyphens.

## Handoff

At three quarters of your turn budget, on a context warning, or as your remaining budget
approaches the next step's size: commit explicit paths, write `.claudestate.md`, post
`BLOCKED --meta kind:handoff`, and exit 0 (`_docs/HANDOFF_PROTOCOL.md`).
