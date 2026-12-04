---
name: git-safety-helpers
description: "Safe stash, reset, snapshot and merge-receipt rules for a checkout shared by several agents."
trigger: on_demand
---

# Git Safety Helpers

Several agents usually share `{{WORKSPACE_ROOT}}`: one working directory, one HEAD, one index and
one stash stack. These helpers let every agent work at full speed while everyone's changes stay
recoverable. Guardrail mode: see `guardrails.git_safety` in `workspace.config.json`.

```mermaid
flowchart LR
  Intent["Risky git intent"] --> Snap["Snapshot<br/>refs/rescue/ts-label"]
  Snap --> Verb["Safe verb runs<br/>git_safe.py"]
  Verb --> Receipt[("JSON receipt")]
  Receipt --> Check{"git show --stat HEAD"}
  class Intent ctrl
  class Check gate
  class Verb infra
  class Snap,Receipt store
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
```

## The safe verbs

| Intent | Safe verb | What it protects |
|:---|:---|:---|
| set work aside | `scripts/git_safe.py stash --tag <unique>`, then `apply --sha <sha>`, then `drop --tag <unique>` | each agent restores its own entry by SHA |
| reset to a ref | `scripts/git_safe.py reset --to <ref> --apply` | uncommitted work, snapshotted to `refs/rescue/` first |
| clean untracked files | `scripts/git_safe.py clean --apply` | untracked files, moved to `.rescue/<ts>/` |
| restore one file | snapshot first, then restore that single file | every other change in the tree |
| stage changes | `git add <explicit paths>` | other agents' files stay unstaged |
| isolate work | a worktree through the `{{WORKTREE_TOOL}}` adapter | HEAD stays put for every agent in the shared checkout |
| fix a commit | a new commit | the history other agents build on |
| publish | `git push` when the owner asks | outward, owner-approved actions |

## Snapshot before anything risky

```sh
python3 scripts/git_safe.py snapshot --label before-refactor
```

The receipt names a `refs/rescue/<ts>-<label>` ref holding the tracked changes, with the index and
tree left as they were. Restore with `git stash apply <ref>`.

## Stash safely

```sh
python3 scripts/git_safe.py stash --tag task-123-wip      # receipt prints the entry SHA
python3 scripts/git_safe.py apply --sha <sha>             # restore by SHA
python3 scripts/git_safe.py drop --tag task-123-wip       # after verifying the restore
```

A temporary WIP commit on your own branch is simpler still, and is the preferred choice.

## Merge with a receipt

```sh
python3 scripts/merge_branch.py swarm/abc-0 --allow-paths web-app,_docs          # rehearsal
python3 scripts/merge_branch.py swarm/abc-0 --allow-paths web-app,_docs --apply  # merge
```

The rehearsal uses `git merge-tree --write-tree`, so the checkout stays exactly as it was. On
conflict the helper prints the paths and exits 2; the worker posts BLOCKED with those paths and
stops, so the conflict gets an explicit decision. Quote the `--apply` receipt (candidate, base,
tree, merge commit) when reporting a merge.

## After every commit

```sh
git show --stat HEAD
```

When it lists a file another agent wrote, tell {{OWNER_NAME}} right away.

## Recovering a stray branch

When an agent has created a branch in the shared checkout, keep the branch. Switch the checkout
back to the branch the board names as current, leave the stray branch in place, and report it with
`git log --oneline <stray> -5` so its owner can decide.
