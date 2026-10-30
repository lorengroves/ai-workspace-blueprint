#!/usr/bin/env python3
"""Reference evaluator: gate a worker's DONE claim before anything merges.

The evaluator turns a DONE post into a verdict using independently checkable evidence:

  1. the card parses: routing header line, at least one `Own:` path, and exactly one
     `- Run:` line, command in backticks, inside the `## Verification` section;
  2. the DONE detail file exists and carries a fenced code block;
  3. the DONE file quotes the card's full verify command;
  4. for `diff+verify` evidence, the branch has at least one commit past the base;
  5. every changed file sits inside the card's `Own:` paths, with renames split into
     a deletion plus an addition; control-plane paths (hooks/, scripts/, .claude/,
     .github/, .gitattributes, .gitmodules, workspace.config*) need an `Own:` entry
     at or below that protected path;
  6. for teams other than F0 / F1-J, every `review-*.md` next to the DONE file is
     read: any `FAIL` verdict, or no `PASS` verdict, quarantines;
     --no-review-required selects the direct evaluation mode;
  7. with --rerun, and only after every other check passed, the verify command runs
     as an argv list (no shell; shell metacharacters are refused) with a scrubbed
     environment, and must exit 0 within the timeout.

Verdict `MERGE_READY` exits 0; `QUARANTINED` exits 1 and lists every failed
check. With --record, one outcome row is appended to the outcomes ledger
(`<workspace_root>/.swarm/outcomes.jsonl`), which feeds router trust.

    python3 scripts/evaluator.py --card .swarm/cards/abc.md --done _docs/swarms/abc/done-abc-0.md \
        --branch swarm/abc-0 --base main --rerun --record
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import load_config, workspace_root  # noqa: E402

HEADER = re.compile(r"^shape:\s*(S\d{1,2})\s*\|\s*team:\s*(F\d(?:-J)?)\s*\|\s*envelope:\s*(E\d)\s*\|\s*map:\s*(M\d)", re.MULTILINE)
OWN = re.compile(r"^-?\s*Own:\s*(.+)$", re.MULTILINE)
VERIFY_SECTION = re.compile(r"^## Verification\s*$\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
RUN = re.compile(r"^-\s*Run:\s*`([^`\n]+)`\s*$", re.MULTILINE)
RUN_LINE = re.compile(r"^-?\s*Run:", re.MULTILINE)
FENCE = re.compile(r"^```", re.MULTILINE)
SHELL_META = re.compile(r"[;|&><$`\n]")
NO_REVIEW_TEAMS = {"F0", "F1-J"}
PROTECTED_DIRS = {"hooks", "scripts", ".claude", ".github"}
PROTECTED_FILES = {".gitattributes", ".gitmodules"}
RERUN_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TERM")
RERUN_TIMEOUT_S = 1800


def parse_card(text: str) -> dict:
    header = HEADER.search(text)
    own = OWN.search(text)
    section = VERIFY_SECTION.search(text)
    body = section.group(1) if section else ""
    runs = RUN.findall(body)
    errors: list[str] = []
    if len(RUN_LINE.findall(body)) > 1:
        errors.append("card ## Verification must carry exactly one `- Run:` line")
        runs = []
    elif RUN_LINE.search(body) and not runs:
        errors.append("card `Run:` command must be a single backticked command")
    return {
        "shape": header.group(1) if header else None,
        "team": header.group(2) if header else None,
        "envelope": header.group(3) if header else None,
        "map": header.group(4) if header else None,
        "own": [o for o in (p.strip().strip("`").strip().rstrip("/") for p in own.group(1).split(",")) if o]
               if own else [],
        "verify": runs[0].strip() if len(runs) == 1 else None,
        "errors": errors,
    }


def protected_root(path: str) -> str | None:
    """Return the control-plane prefix that `path` falls under, or None."""
    parts = path.split("/")
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if (part in PROTECTED_DIRS and not last) or part in PROTECTED_FILES or part.startswith("workspace.config"):
            return "/".join(parts[: i + 1])
    return None


def covered(path: str, prefixes: list[str]) -> bool:
    return any(path == p or path.startswith(p + "/") for p in prefixes)


def protected_violations(changed: list[str], allowed: list[str]) -> list[str]:
    """Changed control-plane files not explicitly granted by an entry at or below their protected root."""
    out = []
    for f in changed:
        root = protected_root(f)
        if root is None:
            continue
        grants = [a for a in allowed if a == root or a.startswith(root + "/")]
        if not covered(f, grants):
            out.append(f)
    return out


def git_diff_names(repo: Path | None, spec: str) -> list[str]:
    """Changed paths for a diff spec, renames split into delete + add, NUL separated."""
    out = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", "--end-of-options", spec],
                         cwd=repo, capture_output=True, text=True, check=True).stdout
    return [p for p in out.split("\0") if p]


def changed_files(repo: Path, base: str, branch: str) -> tuple[int, list[str]]:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout
    commits = int(git("rev-list", "--count", "--end-of-options", f"{base}..{branch}").strip() or 0)
    return commits, git_diff_names(repo, f"{base}...{branch}")


def rerun_verify(command: str, repo: Path) -> tuple[int | None, str | None]:
    """Run the card's verify command without a shell. Returns (rc, failure)."""
    if SHELL_META.search(command):
        return None, "verify command contains shell metacharacters; --rerun runs argv only"
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        return None, f"verify command does not parse as argv: {exc}"
    if not argv:
        return None, "verify command is empty"
    env = {k: os.environ[k] for k in RERUN_ENV_KEYS if k in os.environ}
    try:
        result = subprocess.run(argv, shell=False, cwd=repo, env=env, capture_output=True, text=True,
                                timeout=RERUN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return None, f"verify command timed out after {RERUN_TIMEOUT_S}s on rerun"
    except OSError as exc:
        return None, f"verify command could not start: {exc}"
    if result.returncode != 0:
        return result.returncode, (f"verify command exited {result.returncode} on rerun: "
                                   f"{result.stdout[-300:]}{result.stderr[-300:]}")
    return 0, None


def evaluate(card_path: Path, done_path: Path, repo: Path, branch: str | None, base: str,
             rerun: bool, review_required: bool) -> dict:
    failures: list[str] = []
    card = parse_card(card_path.read_text(encoding="utf-8")) if card_path.exists() else {}
    if not card:
        failures.append(f"provide a task card at: {card_path}")
    elif not card["shape"]:
        failures.append("card requires a routing header line (shape | team | envelope | map)")
    if card:
        failures.extend(card.get("errors", []))
        if not card.get("verify") and not card.get("errors"):
            failures.append("card requires one `- Run:` line (command in backticks) inside ## Verification")
        if not card.get("own"):
            failures.append("card must declare at least one Own: path")

    done = done_path.read_text(encoding="utf-8") if done_path.exists() else ""
    if not done:
        failures.append(f"provide DONE evidence at: {done_path}")
    elif len(FENCE.findall(done)) < 2:
        failures.append("DONE evidence requires a fenced block with verification output")
    if done and card.get("verify") and card["verify"] not in done:
        failures.append("DONE evidence requires the card's verification command")

    changed: list[str] = []
    if branch:
        try:
            commits, changed = changed_files(repo, base, branch)
        except subprocess.CalledProcessError as exc:
            failures.append(f"git comparison diagnostic for {base}..{branch}: {exc.stderr.strip() if exc.stderr else exc}")
            commits = 0
        if commits == 0:
            failures.append(f"branch {branch} requires a commit past {base}")
        own = card.get("own", [])
        outside = [f for f in changed if not covered(f, own)]
        if outside:
            failures.append(f"changed files outside Own: {outside[:10]}")
        guarded = protected_violations(changed, own)
        if guarded:
            failures.append(f"changed control-plane files need an explicit Own: entry: {guarded[:10]}")

    if review_required and card.get("team") and card["team"] not in NO_REVIEW_TEAMS:
        reviews = sorted(done_path.parent.glob("review-*.md"))
        verdicts = {r.name: r.read_text(encoding="utf-8").lstrip() for r in reviews}
        failed = [name for name, text in verdicts.items() if text.startswith("FAIL")]
        if not reviews:
            failures.append(f"team {card['team']} requires a review-*.md next to the DONE file")
        elif failed:
            failures.append(f"review verdict FAIL in {failed}; a later review cannot override it")
        elif not any(text.startswith("PASS") for text in verdicts.values()):
            failures.append("team review requires a PASS verdict")

    rerun_rc = None
    if rerun and card.get("verify") and not failures:
        rerun_rc, problem = rerun_verify(card["verify"], repo)
        if problem:
            failures.append(problem)
    elif rerun and failures:
        failures.append("verify rerun skipped: earlier checks failed")

    return {
        "verdict": "QUARANTINED" if failures else "MERGE_READY",
        "card": str(card_path), "done": str(done_path), "branch": branch, "base": base,
        "shape": card.get("shape"), "team": card.get("team"), "changed": changed,
        "rerun_rc": rerun_rc, "failures": failures,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--card", required=True)
    parser.add_argument("--done", required=True)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--branch")
    parser.add_argument("--base", default="main")
    parser.add_argument("--rerun", action="store_true", help="run the card's verify command yourself")
    parser.add_argument("--no-review-required", action="store_true")
    parser.add_argument("--record", action="store_true", help="append the outcome to the outcomes ledger")
    parser.add_argument("--tier", help="maker tier, recorded for router trust")
    parser.add_argument("--config")
    args = parser.parse_args(argv)
    result = evaluate(Path(args.card), Path(args.done), Path(args.repo), args.branch, args.base,
                      args.rerun, not args.no_review_required)
    result["tier"] = args.tier
    if args.record:
        ledger = workspace_root(load_config(args.config)) / ".swarm" / "outcomes.jsonl"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({k: result[k] for k in ("verdict", "shape", "tier", "branch", "at")}) + "\n")
        result["ledger"] = str(ledger)
    print(json.dumps(result, indent=2))
    return 0 if result["verdict"] == "MERGE_READY" else 1


if __name__ == "__main__":
    sys.exit(main())
