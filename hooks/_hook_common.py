"""Shared plumbing for the reference hooks: config, mode, decision output, shadow log.

Hooks speak the Claude Code hook protocol (JSON on stdin; a JSON decision on
stdout). Other agent CLIs with PreToolUse or Stop hooks take the same shape
with small field renames; adapt read_event() if yours differs.

Modes come from `guardrails.<name>` in workspace.config.json:
  off      the hook exits 0 immediately;
  shadow   the hook decides, logs what it would have done to .swarm/hooks.jsonl, allows;
  enforce  the hook decides and the denial or block is returned to the agent.

Failure handling is closed: a missing, corrupt or invalid config yields `enforce`,
and malformed stdin yields an event marked `_malformed_stdin` that each hook denies.

`hooks/.workspace-root` (written by bootstrap) points the hooks at an installed
workspace. It is honoured only when it is a regular file owned by the current user
and not group- or world-writable. When `hooks/.config_loader.sha256` exists, the
target `scripts/config_loader.py` must match that digest before it is imported.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import time
from pathlib import Path
from typing import Any

HOOK_DIR = Path(__file__).resolve().parent
WORKSPACE_POINTER = HOOK_DIR / ".workspace-root"
LOADER_DIGEST = HOOK_DIR / ".config_loader.sha256"


def _trusted_pointer(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022:
        return False
    return not hasattr(os, "getuid") or info.st_uid == os.getuid()


def _loader_matches(workspace: Path) -> bool:
    if not LOADER_DIGEST.exists():
        return True
    if not _trusted_pointer(LOADER_DIGEST):
        return False
    try:
        expected = LOADER_DIGEST.read_text(encoding="utf-8").split()[0].lower()
        actual = hashlib.sha256((workspace / "scripts" / "config_loader.py").read_bytes()).hexdigest()
    except (OSError, IndexError):
        return False
    return actual == expected


def _hook_workspace() -> Path:
    if _trusted_pointer(WORKSPACE_POINTER):
        try:
            candidate = Path(WORKSPACE_POINTER.read_text(encoding="utf-8").strip()).expanduser()
        except OSError:
            candidate = None
        if candidate and candidate.is_absolute() and _loader_matches(candidate):
            return candidate
    return HOOK_DIR.parent


HOOK_WORKSPACE = _hook_workspace()
sys.path.insert(0, str(HOOK_WORKSPACE / "scripts"))

try:
    from config_loader import ConfigError, guardrail, load_config, workspace_root  # noqa: E402
except ImportError:  # No loader reachable: every guardrail fails closed below.
    load_config = None  # type: ignore[assignment]

    class ConfigError(ValueError):  # type: ignore[no-redef]
        pass


def read_event() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return {"_malformed_stdin": True}
    return event if isinstance(event, dict) else {"_malformed_stdin": True}


def config_and_mode(rail: str) -> tuple[dict[str, Any], str]:
    if load_config is None:
        return {}, "enforce"
    try:
        config = load_config()
        return config, guardrail(config, rail)
    except (ConfigError, json.JSONDecodeError, OSError, ValueError):
        return {}, "enforce"  # A broken config never disables a guardrail.


def shadow_log(config: dict[str, Any], hook: str, decision: str, reason: str, event: dict[str, Any]) -> None:
    try:
        path = workspace_root(config) / ".swarm" / "hooks.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": time.time(), "hook": hook, "decision": decision, "reason": reason,
                                 "tool": event.get("tool_name"), "session": event.get("session_id")}) + "\n")
    except (OSError, KeyError, TypeError, ValueError, NameError):
        pass


def deny_pretool(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


def block_stop(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))


def decide(config: dict[str, Any], mode: str, hook: str, event: dict[str, Any], reason: str | None, emit) -> int:
    """Apply the mode to a would-deny `reason` (None means allow)."""
    if reason is None:
        return 0
    if mode == "enforce":
        shadow_log(config, hook, "deny", reason, event)
        emit(reason)
    elif mode == "shadow":
        shadow_log(config, hook, "would_deny", reason, event)
    return 0


MALFORMED = "malformed hook event payload"
