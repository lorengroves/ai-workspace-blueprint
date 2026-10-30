#!/usr/bin/env python3
"""Merge a worker branch after a validated trial, with a receipt.

The orchestrator uses this helper to:
  1. verify a clean target checkout;
  2. run an isolated trial with `git merge-tree --write-tree`;
  3. list changed files relative to the merge base (renames split into delete + add,
     so a rename cannot hide a deletion) and check --allow-paths;
  4. refuse control-plane paths (hooks/, scripts/, .claude/, .github/, .gitattributes,
     .gitmodules, workspace.config*) unless --allow-paths names that protected path;
  5. apply `git merge --no-ff` with --apply and print a receipt binding
     the candidate SHA, base SHA, resulting tree and merge commit.

Exit 2 reports conflict paths for coordinated resolution. Exit 3 reports
paths requiring alignment with the task card's ownership scope.

    python3 scripts/merge_branch.py swarm/abc123-0
    python3 scripts/merge_branch.py swarm/abc123-0 --allow-paths web-app,_docs --apply
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluator import covered, git_diff_names, protected_violations  # noqa: E402


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("branch")
    parser.add_argument("--into", default="HEAD", help="target ref (default: current HEAD)")
    parser.add_argument("--allow-paths", help="comma-separated path prefixes the branch may touch")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)

    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        print(json.dumps({"ok": False, "reason": "target checkout has uncommitted tracked changes"}))
        return 1
    candidate = git("rev-parse", "--verify", "--end-of-options", f"{args.branch}^{{commit}}").stdout.strip()
    target = git("rev-parse", "--verify", "--end-of-options", f"{args.into}^{{commit}}").stdout.strip()
    base = git("merge-base", target, candidate).stdout.strip()
    try:
        changed = git_diff_names(None, f"{target}...{candidate}")
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"git diff failed: {exc.stderr.strip() if exc.stderr else exc}")

    allowed = [p.strip().rstrip("/") for p in (args.allow_paths or "").split(",") if p.strip()]
    if allowed:
        outside = [f for f in changed if not covered(f, allowed)]
        if outside:
            print(json.dumps({"ok": False, "reason": "branch touches paths outside its card", "paths": outside}, indent=2))
            return 3
    guarded = protected_violations(changed, allowed)
    if guarded:
        print(json.dumps({"ok": False, "reason": "branch touches control-plane paths; name them in --allow-paths",
                          "paths": guarded}, indent=2))
        return 3

    trial = git("merge-tree", "--write-tree", "--name-only", target, candidate, check=False)
    lines = trial.stdout.splitlines()
    if trial.returncode != 0:
        conflicts = [line for line in lines[1:] if line and not line.startswith(("Auto-merging", "CONFLICT"))]
        print(json.dumps({"ok": False, "reason": "conflict", "paths": conflicts or lines[1:]}, indent=2))
        return 2
    tree = lines[0] if lines else None

    record = {"ok": True, "branch": args.branch, "candidate": candidate, "base": base, "target": target,
              "trial_tree": tree, "changed": changed, "applied": False}
    if args.apply:
        git("merge", "--no-ff", "-m", f"Merge {args.branch}", candidate)
        record.update(applied=True, merge_commit=git("rev-parse", "HEAD").stdout.strip(),
                      tree=git("rev-parse", "HEAD^{tree}").stdout.strip(),
                      at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    print(json.dumps(record, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
