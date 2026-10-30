#!/usr/bin/env python3
"""Check AGENTS.md's project index against the directory disposition table.

Two documents describe the same workspace topology and drift independently:

  * AGENTS.md, section `## Project index`: one row per project,
    `| <path> | <kind> | <purpose> | <owner doc> |`;
  * _docs/quorum/directory_disposition.md: one row per top-level directory,
    `| <path> | <kind> | <disposition> | <evidence> |`.

Every project in AGENTS.md must appear in the disposition table with the same
kind, every disposition row marked `keep` must appear in AGENTS.md, and with
--root the paths must exist on disk. Kinds are standalone, root-tracked,
partially-shadowed and untracked (see BOOTSTRAP_FOR_AI.md Stage 1).

Exit 0 and print `OK` on agreement; exit 1 with one line per disagreement.

    python3 scripts/verify_agents_disposition.py --agents AGENTS.md \
        --disposition _docs/quorum/directory_disposition.md --root .
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

KINDS = {"standalone", "root-tracked", "partially-shadowed", "untracked"}


def table_after(doc: str, heading: str) -> list[list[str]]:
    match = re.search(rf"^##+ {re.escape(heading)}.*?$(.*?)(?=^## |\Z)", doc, re.MULTILINE | re.DOTALL)
    body = match.group(1) if match else doc
    rows: list[list[str]] = []
    for line in body.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if not cells or set(cells[0]) <= set(":- ") or cells[0].lower() in ("path", "directory"):
            continue
        rows.append(cells)
    return rows


def check(agents_doc: str, disposition_doc: str, root: Path | None) -> list[str]:
    errors: list[str] = []
    projects = {r[0]: r for r in table_after(agents_doc, "Project index") if len(r) >= 2}
    dispositions = {r[0]: r for r in table_after(disposition_doc, "Disposition") if len(r) >= 3}
    if not projects:
        errors.append("AGENTS.md requires `## Project index` rows")
    if not dispositions:
        errors.append("directory_disposition.md requires `## Disposition` rows")
    for path, row in projects.items():
        if row[1] not in KINDS:
            errors.append(f"AGENTS.md: {path} kind {row[1]!r}; choose from {sorted(KINDS)}")
        other = dispositions.get(path)
        if other is None:
            errors.append(f"{path}: add the matching directory_disposition.md entry")
        elif other[1] != row[1]:
            errors.append(f"{path}: kind {row[1]!r} in AGENTS.md != {other[1]!r} in disposition")
        if root is not None and not (root / path).exists():
            errors.append(f"{path}: listed in AGENTS.md but absent under {root}")
    for path, row in dispositions.items():
        if row[2].lower() == "keep" and path not in projects:
            errors.append(f"{path}: disposition keep requires an AGENTS.md project entry")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agents", default="AGENTS.md")
    parser.add_argument("--disposition", default="_docs/quorum/directory_disposition.md")
    parser.add_argument("--root", help="also require each project path to exist under this root")
    args = parser.parse_args(argv)
    try:
        agents = Path(args.agents).read_text(encoding="utf-8")
        disposition = Path(args.disposition).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        print(f"FAIL {exc}")
        return 1
    errors = check(agents, disposition, Path(args.root) if args.root else None)
    for line in errors:
        print(f"FAIL {line}")
    if not errors:
        print("OK AGENTS.md project index matches directory_disposition.md")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
