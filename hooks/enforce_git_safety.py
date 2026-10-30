#!/usr/bin/env python3
"""Refuse destructive or tree-wide git verbs for every role (shared-checkout safety).

Several agents can share one checkout and one HEAD, so a bare `git reset --hard`,
`git clean -fdx`, `git stash pop`, `git add -A` or `git push --force` from one agent
destroys or captures another agent's work. This hook denies those verbs and the
`git -c` overrides that run arbitrary programs, and points the agent at
scripts/git_safe.py, which snapshots before it acts.

Mode: guardrails.git_safety (off | shadow | enforce). Applies to ALL roles.

Install (Claude Code settings.json):
  {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command",
     "command": "python3 <blueprint>/hooks/enforce_git_safety.py"}]}]}}
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hook_common import MALFORMED, config_and_mode, decide, deny_pretool, read_event  # noqa: E402

GIT = r"\bgit(?:\s+(?:-C|-c)\s*\S+|\s+--[\w-]+(?:=\S+)?)*\s+"
ARGS = r"[^;&|\n]*\s"
RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(GIT + r"reset\b[^;&|\n]*--hard\b"), "git reset --hard: use git_safe.py reset --to REF (snapshots first)"),
    (re.compile(GIT + r"clean" + ARGS + r"-[a-zA-Z]*[fdx]"), "git clean: use git_safe.py clean (moves files to .rescue/)"),
    (re.compile(GIT + r"stash\s+(?:pop|drop|clear)\b"),
     "git stash pop/drop/clear: use git_safe.py apply --sha / drop --tag (the stash stack is shared)"),
    (re.compile(GIT + r"branch" + ARGS + r"(?:-[a-zA-Z]*[dD]\b|--delete\b)"), "git branch -d/-D: branch deletion needs the owner"),
    (re.compile(GIT + r"push" + ARGS + r"(?:--force\S*|-[a-zA-Z]*f\b|\+\S)"), "git push --force: force pushes need the owner"),
    (re.compile(GIT + r"add" + ARGS + r"(?:-A\b|--all\b|\.(?=\s|$))"), "git add -A/--all/.: stage explicit paths only"),
    (re.compile(r"\bgit\b[^;&|\n]*\s-c\s*['\"]?(?:core\.(?:sshcommand|pager|editor|fsmonitor|hookspath)|alias\.)",
                re.IGNORECASE), "git -c core.*/alias.*: config overrides that run programs are refused"),
]


COMMIT = re.compile(GIT + r"commit\b")
MESSAGE_FLAGS = {"-m", "--message", "-F", "--file", "-C", "-c", "--reuse-message", "--reedit-message", "--author",
                 "--date", "-t", "--template", "--fixup", "--squash", "--trailer"}


def commit_all(raw: str) -> bool:
    """True when any `git commit` in the command auto-stages with -a/--all (message values are skipped)."""
    try:
        argv = shlex.split(raw)
    except ValueError:
        argv = raw.split()
    for i, tok in enumerate(argv):
        if tok != "commit" or "git" not in argv[max(0, i - 5):i]:
            continue
        skip = False
        for arg in argv[i + 1:]:
            if arg in (";", "&&", "||", "|"):
                break
            if skip:
                skip = False
                continue
            if arg in MESSAGE_FLAGS:
                skip = True
            elif arg == "--all" or re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*", arg):
                return True
    return False


def reason_for(event: dict) -> str | None:
    if event.get("tool_name") != "Bash":
        return None
    raw = str((event.get("tool_input") or {}).get("command", ""))
    cmd = re.sub(r"[\"']", "", raw)
    for pattern, why in RULES:
        if pattern.search(cmd):
            return f"{why}. See scripts/git_safe.py."
    if COMMIT.search(cmd) and commit_all(raw):
        return "git commit -a: stage explicit paths, then commit. See scripts/git_safe.py."
    return None


def main() -> int:
    config, mode = config_and_mode("git_safety")
    if mode == "off":
        return 0
    event = read_event()
    reason = MALFORMED if event.get("_malformed_stdin") else reason_for(event)
    return decide(config, mode, "enforce_git_safety", event, reason, deny_pretool)


if __name__ == "__main__":
    sys.exit(main())
