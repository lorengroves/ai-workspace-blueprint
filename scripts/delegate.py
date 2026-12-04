#!/usr/bin/env python3
"""delegate.py: the single-command delegation hot path.

One call turns a scoped change into a routed quick card and a worker running in
its own worktree:

    python3 scripts/delegate.py submit \\
        --goal "Fix the off-by-one in scripts/foo.py" \\
        --diff "range(1, n) becomes range(0, n) at foo.py:42; nothing else changes" \\
        --files scripts/foo.py scripts/test_foo.py \\
        --verify "python3 -m unittest scripts.test_foo"

    python3 scripts/delegate.py status --task swarm-1a2b3c-0

What submit does, in order:
  1. checks the request: goal, diff and verify present, 1-4 files inside the repo,
     a single verify command with no shell metacharacters;
  2. routes the shape through route.py (live headroom, ladders, trust floor);
  3. refuses duplicates and lease conflicts against live rows in
     .swarm/tasks_state.json, and holds the C18 concurrency cap under a file lock;
  4. writes the quick card to .swarm/cards/ (the evaluator parses it later);
  5. creates a worktree and launches the routed tier's CLI through the worktree
     adapter, then records the task row.

The first stdout line is a sentinel the orchestrator acts on, followed by one
JSON receipt line:

    SWARM_DISPATCHED id=<task-id>              a worker was launched; end the turn
    SWARM_NOT_DISPATCHED reason=<reason>       nothing launched; report the reason

Reasons: dry_run, invalid_request, route_<code>, duplicate, lease_conflict,
capacity, launch_failed. Exit 0 on SWARM_DISPATCHED and dry_run, 1 otherwise.
Standard library only.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import shlex
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "adapters"))

from config_loader import ConfigError, adapter_options, load_config, workspace_root  # noqa: E402
import route as router  # noqa: E402

MAX_FILES = 4
LIVE = {"QUEUED", "RUNNING", "BLOCKED", "EVALUATING"}
SHELL_META = re.compile(r"[;|&><$`\n]")
PROOF_LEVELS = ("P1", "P2", "P3", "P4")


def sentinel(dispatched: bool, value: str, receipt: dict) -> int:
    print(f"SWARM_DISPATCHED id={value}" if dispatched else f"SWARM_NOT_DISPATCHED reason={value}")
    print(json.dumps(receipt, sort_keys=True))
    return 0 if dispatched or value == "dry_run" else 1


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "task"


def check_request(args: argparse.Namespace, root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    for name in ("goal", "diff", "verify"):
        if not (getattr(args, name) or "").strip():
            errors.append(f"--{name} is required")
    if args.verify and SHELL_META.search(args.verify):
        errors.append("--verify must be one command without shell metacharacters")
    files = args.files or []
    if not 1 <= len(files) <= MAX_FILES:
        errors.append(f"--files takes 1 to {MAX_FILES} paths; split larger work into a full card")
    clean: list[str] = []
    for name in files:
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()):
            errors.append(f"path escapes the repo: {name}")
            continue
        clean.append(str(path.relative_to(root.resolve())))
    if args.proof and not args.outcome:
        errors.append("--proof needs --outcome so the evaluator knows what the proof shows")
    return clean, errors


def card_text(args: argparse.Namespace, files: list[str], record: dict, task_id: str, root: Path) -> str:
    header = record["header"]
    expect = args.expect or (f"output that shows: {args.outcome}" if args.outcome
                             else "exit 0, and quote the output line that proves the Goal")
    lines = [
        header,
        f"origin: {args.origin} | proof: {args.proof or 'P2'}",
        "",
        f"# Card: {task_id}",
        "",
        "## Goal",
        args.goal.strip(),
    ]
    if args.outcome:
        lines.append(f"Outcome: {args.outcome.strip()}")
    lines += [
        "",
        "## Deliverable",
        f"- Path: {', '.join(files)}",
        f"- Own: {', '.join(files)}",
        "- Commit: yes, explicit paths on the current branch before DONE",
        f"- DONE detail file: _docs/swarms/{task_id}/done-{task_id}.md",
        "",
        "## Context",
        "- Orient per G2 before editing.",
        f"- Exact change: {args.diff.strip()}",
        f"- Repository: {root}",
        "",
        "## Constraints",
        f"- Envelope: {record['envelope']}",
        "- Scope: paths listed in Own",
        "- Standing: G1, G4, G7, C10",
        "",
        "## Verification",
        f"- Run: `{args.verify.strip()}`",
        f"- Expect: {expect}",
        "",
        "## Return format",
        "- DONE detail file: what changed, the verify output pasted verbatim, observed versus believed.",
        "",
        "## Reporting",
        f"Post status with `python3 adapters/wake_adapter.py post --task {task_id} --status <ACK|PROG|BLOCKED|ERR|DONE> "
        "--payload \"<15 words max>\"` (see `_docs/PIDGIN.md`). Post ACK on start, PROG every beat, and exactly one "
        "DONE (with `--meta proof:<done file>`) or ERR.",
        "",
        "## Handoff",
        "At three quarters of the turn budget: commit explicit paths, write `.claudestate.md`, post "
        "BLOCKED with `--meta kind:handoff`, exit 0 (`_docs/HANDOFF_PROTOCOL.md`).",
        "",
    ]
    return "\n".join(lines)


@contextmanager
def fleet_lock(root: Path):
    lock_path = root / ".swarm" / "fleet.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def load_state(root: Path) -> dict:
    path = root / ".swarm" / "tasks_state.json"
    if not path.is_file():
        return {"tasks": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(root: Path, state: dict) -> None:
    path = root / ".swarm" / "tasks_state.json"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tasks_state-")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(state, stream, indent=2, sort_keys=True)
    os.replace(tmp, path)


def collision(state: dict, goal: str, files: list[str]) -> tuple[str, str] | None:
    for task_id, row in state.get("tasks", {}).items():
        if row.get("status") not in LIVE:
            continue
        if row.get("goal", "").strip().lower() == goal.strip().lower() and sorted(row.get("own", [])) == sorted(files):
            return "duplicate", task_id
        shared = set(row.get("own", [])) & set(files)
        if shared:
            return "lease_conflict", task_id
    return None


def launch_command(tier: dict, card: Path) -> str:
    template = tier.get("launch") or "{cli} \"$(cat {card})\""
    return template.replace("{cli}", tier["cli"]).replace("{card}", shlex.quote(str(card)))


def submit(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        return sentinel(False, "invalid_request", {"errors": [str(exc)]})
    root = Path(args.repo_root).expanduser().resolve() if args.repo_root else workspace_root(config).resolve()
    files, errors = check_request(args, root)
    if errors:
        return sentinel(False, "invalid_request", {"errors": errors})

    seat = args.tier
    code, record = router.route(args.shape.upper(), snapshot=router.load_snapshot(args.headroom, config),
                                config=config, matrix=router.load_matrix(), seat=seat,
                                why_tier=args.why_tier or ("operator pinned via delegate.py --tier" if seat else None))
    if code != 0:
        return sentinel(False, f"route_{record.get('reason_code', code)}", {"route": record})

    task_id = f"swarm-{secrets.token_hex(3)}-0"
    tier_name = record["selected_tier"]
    tier = config["models"]["tiers"][tier_name]
    text = card_text(args, files, record, task_id, root)

    if args.dry_run:
        card = Path(tempfile.mkdtemp(prefix="delegate-dry-")) / f"{task_id}.md"
        card.write_text(text, encoding="utf-8")
        adapter = worktree_adapter(config, root, dry_run=True)
        wt = adapter.launch(adapter.create(task_id), launch_command(tier, card))
        return sentinel(False, "dry_run", {"task": task_id, "card": str(card), "tier": tier_name,
                                           "route": record, "plan": wt.commands})

    with fleet_lock(root):
        state = load_state(root)
        hit = collision(state, args.goal, files)
        if hit:
            return sentinel(False, hit[0], {"existing": hit[1], "own": files})
        live = sum(1 for row in state.get("tasks", {}).values() if row.get("status") in LIVE)
        cap = int(config.get("orchestrator", {}).get("max_active_tasks", 8))
        if live >= cap:
            return sentinel(False, "capacity", {"live": live, "cap": cap})
        cards = root / ".swarm" / "cards"
        cards.mkdir(parents=True, exist_ok=True)
        card = cards / f"{slugify(args.goal)}-{task_id}.md"
        fd = os.open(card, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        row = {"status": "QUEUED", "goal": args.goal, "own": files, "card": str(card), "tier": tier_name,
               "header": record["header"], "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        state.setdefault("tasks", {})[task_id] = row
        save_state(root, state)
        try:
            adapter = worktree_adapter(config, root, dry_run=False)
            wt = adapter.launch(adapter.create(task_id), launch_command(tier, card))
        except Exception as exc:  # noqa: BLE001 - every launch failure becomes a refusal receipt
            row.update(status="ERR", error=str(exc)[:300])
            save_state(root, state)
            return sentinel(False, "launch_failed", {"task": task_id, "card": str(card), "error": str(exc)[:300]})
        row.update(status="RUNNING", worktree=wt.path, branch=wt.branch, terminal=wt.terminal)
        save_state(root, state)
    return sentinel(True, task_id, {"task": task_id, "card": str(card), "tier": tier_name,
                                    "worktree": wt.path, "branch": wt.branch, "terminal": wt.terminal,
                                    "header": record["header"]})


def worktree_adapter(config: dict, root: Path, dry_run: bool):
    from worktree_adapter import get_adapter  # noqa: PLC0415

    return get_adapter(config["adapters"]["worktree"]["kind"], repo=str(root),
                       options=adapter_options(config, "worktree"), dry_run=dry_run)


def status(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    root = Path(args.repo_root).expanduser().resolve() if args.repo_root else workspace_root(config).resolve()
    row = load_state(root).get("tasks", {}).get(args.task)
    print(json.dumps({"task": args.task, "found": row is not None, **(row or {})}, sort_keys=True))
    return 0 if row else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="verb", required=True)
    sb = sub.add_parser("submit")
    sb.add_argument("--goal", required=True)
    sb.add_argument("--diff", required=True, help="the exact change, in one or two sentences")
    sb.add_argument("--files", nargs="+", required=True)
    sb.add_argument("--verify", required=True, help="one command that proves the change")
    sb.add_argument("--expect", default="", help="the output line that proves it")
    sb.add_argument("--outcome", help="what the owner observes when this is done")
    sb.add_argument("--proof", choices=PROOF_LEVELS)
    sb.add_argument("--origin", choices=("user_report", "feature", "internal"), default="internal")
    sb.add_argument("--shape", default="S2", help="routing shape, default S2 (scoped change)")
    sb.add_argument("--tier", help="pin a tier; route.py still checks admission")
    sb.add_argument("--why-tier")
    sb.add_argument("--headroom", help="headroom snapshot file or URL")
    sb.add_argument("--repo-root")
    sb.add_argument("--config")
    sb.add_argument("--dry-run", action="store_true", help="plan the dispatch; launch nothing")
    st = sub.add_parser("status")
    st.add_argument("--task", required=True)
    st.add_argument("--repo-root")
    st.add_argument("--config")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return submit(args) if args.verb == "submit" else status(args)


if __name__ == "__main__":
    sys.exit(main())
