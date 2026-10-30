# Directory disposition

One row per top-level directory of `{{WORKSPACE_ROOT}}`, produced by bootstrap Stage 1 and kept
current by whoever adds or retires a directory. `scripts/verify_agents_disposition.py` verifies agreement between
this table and the `AGENTS.md` project index.

Kinds: `standalone`, `root-tracked`, `partially-shadowed`, `untracked`. Dispositions: `keep`
(listed in AGENTS.md), `archive` (move under `_archive/`), `investigate` (owner decision pending).
Each disposition records an explicit next step for the directory owner.

## Disposition

{{DISPOSITION_TABLE}}

## How each kind was classified

| Kind | Test |
|:---|:---|
| `standalone` | `git -C <dir> rev-parse --show-toplevel` equals `<dir>` |
| `root-tracked` | the root repo's `git ls-files <dir>` lists files and owns the directory's Git history |
| `partially-shadowed` | `<dir>` has its own `.git` and the root repo also tracks paths inside it |
| `untracked` | local work area ready for an owner-selected tracking strategy |
