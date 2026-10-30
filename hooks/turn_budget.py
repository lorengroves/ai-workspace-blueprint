#!/usr/bin/env python3
"""Maintain a responsive orchestrator through a per-session tool-call budget (C1).

UserPromptSubmit resets the counter. PreToolUse counts tool calls and reserves
capacity for dispatch, card writing, and wake reporting once the configured
budget is reached. The next owner prompt begins a fresh tool-call budget.

A parking command is a single command (comments stripped, no `;`, `&&`, `||`,
`|`, newline, backtick or `$(`) that runs a dispatch or wake helper, or a
Write/Edit whose path resolves to a `.md` file inside `.swarm/cards/`.

Mode: guardrails.turn_budget (off | shadow | enforce). Applies to
WORKSPACE_ROLE=orchestrator. Counter state lives in a 0700 per-user directory
under the system temporary directory, one file per session ID, opened without
following symlinks; corrupt state counts as over budget.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hook_common import MALFORMED, config_and_mode, decide, deny_pretool, read_event  # noqa: E402

PARKING = re.compile(r"^\s*(?:python3?\s+)?\S*?(?:wake_adapter\.py|worktree_adapter\.py|route\.py|delegate)(?:\s|$)")
SEPARATORS = re.compile(r";|&&|\|\||\||\n|`|\$\(")
COMMENT = re.compile(r"#.*$", re.MULTILINE)
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def state_dir() -> Path:
    path = os.path.join(tempfile.gettempdir(), f"workspace-turn-budget-{os.getuid()}")
    os.makedirs(path, mode=0o700, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise OSError(f"turn budget state dir is not a private directory: {path}")
    if stat.S_IMODE(info.st_mode) != 0o700:
        os.chmod(path, 0o700)
    return Path(path)


def state_file(session: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session or "default")
    return state_dir() / f"{safe}.json"


def read_calls(path: Path, budget: int) -> int:
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except FileNotFoundError:
        return 0
    except OSError:
        return budget + 1
    try:
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            calls = json.load(fh)["calls"]
        return calls if isinstance(calls, int) and calls >= 0 else budget + 1
    except (OSError, ValueError, KeyError, TypeError):
        return budget + 1


def write_calls(path: Path, calls: int) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"calls": calls}, fh)


def is_parking(event: dict) -> bool:
    params = event.get("tool_input", {}) or {}
    tool = event.get("tool_name")
    if tool == "Bash":
        cmd = COMMENT.sub("", str(params.get("command", ""))).strip()
        return bool(cmd) and not SEPARATORS.search(cmd) and bool(PARKING.search(cmd))
    if tool not in ("Write", "Edit"):
        return False
    raw = str(params.get("file_path", "")).strip().strip("'\"")
    if not raw:
        return False
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = Path(event.get("cwd") or os.getcwd()) / target
    resolved = target.resolve()
    parts = resolved.parts
    inside = any(parts[i] == ".swarm" and parts[i + 1] == "cards" for i in range(len(parts) - 2))
    return inside and resolved.suffix == ".md"


def main() -> int:
    if os.environ.get("WORKSPACE_ROLE", "worker") != "orchestrator":
        return 0
    config, mode = config_and_mode("turn_budget")
    if mode == "off":
        return 0
    event = read_event()
    if event.get("_malformed_stdin"):
        return decide(config, mode, "turn_budget", event, MALFORMED, deny_pretool)
    budget = int(config.get("guardrails", {}).get("turn_budget_calls", 30))
    try:
        path = state_file(str(event.get("session_id", "")))
        if event.get("hook_event_name") == "UserPromptSubmit":
            write_calls(path, 0)
            return 0
        calls = read_calls(path, budget) + 1
        write_calls(path, calls)
    except OSError:
        calls = budget + 1
    reason = None
    if calls > budget and not is_parking(event):
        reason = (f"turn budget: {calls} calls since the owner last wrote (budget {budget}). "
                  "Reply in prose now, or park the work with a dispatch.")
    return decide(config, mode, "turn_budget", event, reason, deny_pretool)


if __name__ == "__main__":
    sys.exit(main())
