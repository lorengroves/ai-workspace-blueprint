#!/usr/bin/env python3
"""Verify final-answer links through local paths and URL structure.

Implements the clickable-links contract: reads the final assistant message,
resolves local Markdown links against the session directory, and verifies
remote URLs through their scheme and host. Every stop reason receives the
same check, including plain-prose completion.

Mode: guardrails.link_verification (off | shadow | enforce). The
stop_hook_active marker grants completion on a repeated stop invocation.
Malformed stdin blocks in enforce mode instead of crashing open.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hook_common import MALFORMED, block_stop, config_and_mode, decide, read_event  # noqa: E402

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def last_assistant_text(transcript: Path) -> str:
    text = ""
    if not transcript.exists():
        return text
    for line in transcript.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = row.get("message", row)
        if message.get("role") != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if parts:
                text = "\n".join(parts)
    return text


def broken_links(text: str, cwd: Path) -> list[str]:
    broken: list[str] = []
    for target in LINK.findall(text):
        parsed = urlparse(target)
        if parsed.scheme in ("http", "https"):
            if not parsed.netloc:
                broken.append(target)
            continue
        if parsed.scheme not in ("", "file"):
            continue
        raw = unquote(parsed.path if parsed.scheme == "file" else target.split("#", 1)[0])
        raw = re.sub(r":\d+(?::\d+)?$", "", raw)  # Resolve the file portion of a :line[:col] location.
        if not raw:
            continue
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = cwd / path
        if not path.exists():
            broken.append(target)
    return broken


def main() -> int:
    config, mode = config_and_mode("link_verification")
    if mode == "off":
        return 0
    event = read_event()
    if event.get("_malformed_stdin"):
        return decide(config, mode, "enforce_links", event, MALFORMED, block_stop)
    if event.get("stop_hook_active"):
        return 0
    text = last_assistant_text(Path(event.get("transcript_path", "")).expanduser())
    missing = broken_links(text, Path(event.get("cwd", ".")))
    reason = None
    if missing:
        reason = "Provide verified destinations for these links: " + ", ".join(missing[:10])
    return decide(config, mode, "enforce_links", event, reason, block_stop)


if __name__ == "__main__":
    sys.exit(main())
