#!/usr/bin/env python3
"""Recoverable Git operations with snapshots and JSON receipts.

Each operation preserves recoverable state through refs/rescue/ snapshots,
named stash entries, or .rescue/ file moves. Receipts identify the saved state
and the operation performed for every collaborating agent.

    git_safe.py snapshot [--label L]          tracked changes -> refs/rescue/<ts>-<label>
    git_safe.py stash --tag T                 stash push -u -m T; prints the entry SHA
    git_safe.py apply --sha SHA               apply a stash while retaining its entry
    git_safe.py drop --tag T [--sha SHA]      drop the entry whose tag matches exactly
    git_safe.py reset --to REF [--apply]      snapshot, then reset --hard REF
    git_safe.py clean [--apply]               move local files to .rescue/<ts>/

Reset and clean preview their actions by default; --apply executes the plan.
Tags match `^[A-Za-z0-9._-]{3,64}$` and are compared by exact equality, so one
agent's tag can never select another agent's stash entry.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def git(*args: str, cwd: Path, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def receipt(verb: str, **fields) -> int:
    print(json.dumps({"verb": verb, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}, indent=2))
    return 0


def snapshot(cwd: Path, label: str) -> str | None:
    """Record tracked changes under refs/rescue/ while preserving the index and working tree."""
    sha = git("stash", "create", f"git_safe snapshot {label}", cwd=cwd)
    if not sha:
        sha = git("rev-parse", "HEAD", cwd=cwd)
    ref = f"refs/rescue/{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{label}"
    git("update-ref", ref, sha, cwd=cwd)
    return ref


TAG = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
STASH_PREFIX = re.compile(r"^On [^:]*: ")


def stash_entries(cwd: Path) -> list[tuple[str, str, str]]:
    out = git("stash", "list", "--format=%gd%x00%H%x00%gs", cwd=cwd)
    return [tuple(line.split("\x00")) for line in out.splitlines() if line]  # type: ignore[misc]


def _tag_of(msg: str) -> str:
    """The user message of a stash subject: `On <branch>: <tag>` -> `<tag>`."""
    return STASH_PREFIX.sub("", msg, count=1)


def valid_tag(tag: str) -> str:
    if not TAG.fullmatch(tag):
        raise argparse.ArgumentTypeError("tag must match ^[A-Za-z0-9._-]{3,64}$")
    return tag


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".")
    sub = parser.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("snapshot"); p.add_argument("--label", default="manual")
    p = sub.add_parser("stash"); p.add_argument("--tag", required=True, type=valid_tag)
    p = sub.add_parser("apply"); p.add_argument("--sha", required=True)
    p = sub.add_parser("drop"); p.add_argument("--tag", required=True, type=valid_tag)
    p.add_argument("--sha", help="expected entry SHA from the stash receipt")
    p = sub.add_parser("reset"); p.add_argument("--to", required=True); p.add_argument("--apply", action="store_true")
    p = sub.add_parser("clean"); p.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    cwd = Path(git("rev-parse", "--show-toplevel", cwd=Path(args.repo)))

    if args.verb == "snapshot":
        return receipt("snapshot", ref=snapshot(cwd, args.label), head=git("rev-parse", "HEAD", cwd=cwd))

    if args.verb == "stash":
        if any(_tag_of(msg) == args.tag for _, _, msg in stash_entries(cwd)):
            raise SystemExit(f"a stash tagged {args.tag!r} already exists; pick a unique tag")
        git("stash", "push", "-u", "-m", args.tag, cwd=cwd)
        for ref, sha, msg in stash_entries(cwd):
            if _tag_of(msg) == args.tag:
                return receipt("stash", tag=args.tag, sha=sha, entry=ref, restore=f"git_safe.py apply --sha {sha}")
        raise SystemExit("stash receipt requires a matching tagged entry; inspect the stash list")

    if args.verb == "apply":
        git("stash", "apply", args.sha, cwd=cwd)
        return receipt("apply", sha=args.sha, note="entry kept; run drop --tag after verifying")

    if args.verb == "drop":
        matches = [(ref, sha) for ref, sha, msg in stash_entries(cwd) if _tag_of(msg) == args.tag]
        if len(matches) > 1:
            raise SystemExit(f"{len(matches)} stash entries carry tag {args.tag!r}; drop by hand after inspection")
        if matches:
            ref, sha = matches[0]
            if args.sha and not sha.startswith(args.sha.lower()):
                raise SystemExit(f"stash {ref} tagged {args.tag!r} is {sha}, not the expected {args.sha}")
            # Re-read immediately before dropping: another agent may have pushed or dropped since.
            current = git("rev-parse", "--verify", f"{ref}", cwd=cwd)
            if current != sha:
                raise SystemExit(f"stash {ref} moved to {current} (expected {sha}); re-run drop to re-resolve")
            git("stash", "drop", ref, cwd=cwd)
            return receipt("drop", tag=args.tag, sha=sha, entry=ref)
        raise SystemExit(f"provide an existing stash tag: {args.tag!r}")

    if args.verb == "reset":
        target = git("rev-parse", args.to, cwd=cwd)
        if not args.apply:
            return receipt("reset", dry_run=True, to=target, dirty=git("status", "--short", cwd=cwd).splitlines())
        ref = snapshot(cwd, "pre-reset")
        git("reset", "--hard", target, cwd=cwd)
        return receipt("reset", to=target, rescue_ref=ref, restore=f"git stash apply {ref}")

    if args.verb == "clean":
        untracked = [p for p in git("ls-files", "--others", "--exclude-standard", cwd=cwd).splitlines()
                     if not p.startswith(".rescue/")]
        if not args.apply:
            return receipt("clean", dry_run=True, would_move=untracked)
        dest = cwd / ".rescue" / time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        for rel in untracked:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(cwd / rel), str(target))
        return receipt("clean", moved=len(untracked), rescue_dir=str(dest.relative_to(cwd)))
    return 1


if __name__ == "__main__":
    sys.exit(main())
