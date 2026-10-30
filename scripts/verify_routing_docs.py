#!/usr/bin/env python3
"""Check that specs/ROUTING_TABLE.md agrees with scripts/routing_matrix.json.

The JSON is the single source of truth. The Markdown restates it twice, and
restatements drift, so this verifier compares:

  * section 0 (quick reference): one `S<n> <ladder> / <team> / <env> / <map> / <evidence>`
    entry per shape;
  * section 2 (routing matrix table): tier ladder, team, envelope, map and
    evidence class per shape;
  * section 3 (envelope presets): turns, wall minutes and beat per preset;
  * the mission header line, whose labels must match mission_header_fields.

Exit 0 and print `OK` when every check passes; exit 1 with one line per
disagreement otherwise.

    python3 scripts/verify_routing_docs.py
    python3 scripts/verify_routing_docs.py --doc path/to/ROUTING_TABLE.md --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
BLUEPRINT_ROOT = SCRIPT_DIR.parent
DEFAULT_MATRIX = SCRIPT_DIR / "routing_matrix.json"
DEFAULT_DOC = BLUEPRINT_ROOT / "specs" / "ROUTING_TABLE.md"

_QUICK = re.compile(r"\bS(\d{1,2})\s+([a-z>\-\s]+?)\s*/\s*(F[0-9](?:-J)?)\s*/\s*(E\d)\s*/\s*(M\d)\s*/\s*([a-z+]+)")


def tier_sequence(text: str, tiers: list[str]) -> list[str]:
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, tiers)) + r")\b")
    seen: list[str] = []
    for word in pattern.findall(text.lower()):
        if word not in seen:
            seen.append(word)
    return seen


def section(doc: str, prefix: str) -> str:
    match = re.search(rf"^## {re.escape(prefix)}.*?$(.*?)(?=^## |\Z)", doc, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def table_rows(body: str, key_pattern: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in body.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip().strip("*") for c in line.strip().strip("|").split("|")]
        head = re.match(key_pattern, cells[0]) if cells else None
        if head:
            rows.setdefault(head.group(0), cells)
    return rows


def check(matrix: dict[str, Any], doc: str) -> list[str]:
    errors: list[str] = []
    tiers = list(matrix["tiers"])
    shapes = matrix["shapes"]

    quick = section(doc, "0.")
    seen: dict[str, tuple[str, ...]] = {}
    for found in _QUICK.finditer(quick):
        seen.setdefault(f"S{found.group(1)}", found.groups()[1:])
    for shape, row in shapes.items():
        ladder = [row["primary_tier"], *row["substitute_tiers"]]
        got = seen.get(shape)
        if got is None:
            errors.append(f"section 0: {shape} requires a quick-reference entry")
            continue
        if tier_sequence(got[0], tiers) != ladder:
            errors.append(f"section 0: {shape} ladder {tier_sequence(got[0], tiers)} != matrix {ladder}")
        for label, value, want in (("team", got[1], row["default_team"]), ("envelope", got[2], row["default_envelope"]),
                                   ("map", got[3], row["default_map"]), ("evidence", got[4], row["evidence_class"])):
            if value != want:
                errors.append(f"section 0: {shape} {label} {value!r} != matrix {want!r}")

    table = table_rows(section(doc, "2."), r"S\d{1,2}\b")
    for shape, row in shapes.items():
        cells = table.get(shape)
        if cells is None or len(cells) < 6:
            errors.append(f"section 2: {shape} requires a complete row")
            continue
        ladder = [row["primary_tier"], *row["substitute_tiers"]]
        if tier_sequence(cells[1], tiers) != ladder:
            errors.append(f"section 2: {shape} ladder {tier_sequence(cells[1], tiers)} != matrix {ladder}")
        for idx, label, want in ((2, "team", row["default_team"]), (3, "envelope", row["default_envelope"]),
                                 (4, "map", row["default_map"]), (5, "evidence", row["evidence_class"])):
            if cells[idx] != want:
                errors.append(f"section 2: {shape} {label} {cells[idx]!r} != matrix {want!r}")

    presets = table_rows(section(doc, "3."), r"E\d\b")
    for env_id, env in matrix["envelopes"].items():
        cells = presets.get(env_id)
        if cells is None or len(cells) < 6:
            errors.append(f"section 3: {env_id} requires a preset row")
            continue
        for idx, label, want in ((2, "turns", env["turns"]), (3, "wall_min", env["wall_min"]), (5, "beat_s", env["beat_s"])):
            if cells[idx] != str(want):
                errors.append(f"section 3: {env_id} {label} {cells[idx]!r} != matrix {want!r}")

    fields = matrix.get("mission_header_fields", [])
    if fields:
        found_line = None
        for line in doc.splitlines():
            labels = re.findall(r"(?:^|\|)\s*([a-z_]+)\s*:", line)
            if labels and set(fields) <= set(labels):
                found_line = labels
                break
        if found_line is None:
            errors.append("mission header line required")
        elif found_line != fields:
            errors.append(f"mission header order {found_line} != matrix {fields}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--matrix", default=str(DEFAULT_MATRIX))
    parser.add_argument("--doc", default=str(DEFAULT_DOC))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    matrix = json.loads(Path(args.matrix).read_text(encoding="utf-8"))
    doc_path = Path(args.doc)
    if not doc_path.exists():
        print(f"FAIL provide a routing document at: {doc_path}")
        return 1
    errors = check(matrix, doc_path.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors}, indent=2))
    else:
        for line in errors:
            print(f"FAIL {line}")
        if not errors:
            print("OK routing docs match routing_matrix.json")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
