#!/usr/bin/env python3
"""Enforce delegation boundaries for orchestrator and worker roles (C2).

WORKSPACE_ROLE=orchestrator enables Markdown planning and routes code edits,
inline interpreters, shell file writes, and tree changes to worker task cards.
Worker and default roles retain their normal tool access.
Mode: guardrails.delegation_only (off | shadow | enforce).

For the orchestrator role:
  * control-plane paths (hooks/, scripts/, adapters/, .claude/, .git/,
    workspace.config*) are never written, by edit tools or by Bash;
  * edit-tool targets are resolved through symlinks and checked against the code
    extensions (config `guardrails.code_extensions` plus a hardened default set);
  * Bash refuses interpreters (except the approved blueprint scripts), pipes into
    interpreters, in-place editors, build and package runners, destructive git,
    and variable, subshell, backtick or backslash obfuscation;
  * any tool outside the read/search/orchestration allowlist is denied (this
    covers MCP tools that write files); `guardrails.orchestrator_extra_tools`
    extends the allowlist.

Install (Claude Code settings.json):
  {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command",
     "command": "python3 <blueprint>/hooks/enforce_delegation.py"}]}]}}
"""

from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hook_common import MALFORMED, config_and_mode, decide, deny_pretool, read_event  # noqa: E402

WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
ALLOWED_TOOLS = {"Read", "Glob", "Grep", "TodoWrite", "Agent", "Task", *WRITE_TOOLS, "Bash"}
DEFAULT_EXTENSIONS = (".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".sh", ".bash", ".zsh",
                      ".json", ".ipynb", ".envrc")
CODE_BASENAMES = {"makefile", "gnumakefile", "dockerfile", "justfile", "rakefile", "gemfile", "procfile"}
CONTROL_DIRS = {"hooks", "scripts", "adapters", ".claude", ".git"}

APPROVED_SCRIPT = re.compile(
    r"^(?:\./)?(?:[\w.-]+/)*(?:scripts/(?:route|evaluator|merge_branch|git_safe|bootstrap_workspace|verify_\w+)\.py"
    r"|adapters/\w+\.py)$")
INTERPRETER = re.compile(r"^(?:python[\d.]*|pypy\d*|node|nodejs|ruby|perl|deno|bun|sh|bash|zsh|dash|ksh|fish|"
                         r"osascript|php|lua|tclsh|Rscript)$")
WRAPPERS = {"env", "command", "exec", "nice", "nohup", "time", "sudo", "doas", "xargs", "timeout", "stdbuf"}
RUNNERS = {"make", "gmake", "ninja", "npm", "npx", "yarn", "pnpm", "pip", "pip3", "pipx", "uv", "cargo", "gem",
           "bundle", "patch", "unzip", "source", ".", "eval", "base64", "dd", "tee", "unlink", "truncate"}

OBFUSCATION = re.compile(r"\$[\w{(]|`|\\|>\|")
PIPE_TO_INTERP = re.compile(r"\|\s*(?:env\s+)?(?:python[\d.]*|node|ruby|perl|deno|bun|sh|bash|zsh)\b")
FETCH_TO_SHELL = re.compile(r"\b(?:curl|wget)\b[^|]*\|")
IN_PLACE = re.compile(r"\b(?:sed|gsed)\s+(?:[^|;&]*\s)?(?:-i|--in-place)\b|\bperl\s+(?:[^|;&]*\s)?-\w*i")
AWK_SYSTEM = re.compile(r"\b[gmn]?awk\b.*\bsystem\s*\(")
FIND_EXEC = re.compile(r"\bfind\b.*\s-(?:exec|execdir|ok|okdir|delete)\b")
RM_FORCE = re.compile(r"\brm\s+(?:-\S*\s+)*-[a-zA-Z]*[rRf]")
CHMOD = re.compile(r"\b(?:chmod|chown|chflags|chattr)\b")
GIT = r"\bgit(?:\s+(?:-C|-c)\s*\S+|\s+--[\w-]+(?:=\S+)?)*\s+"
DESTRUCTIVE_GIT = re.compile("|".join([
    GIT + r"reset\b[^;&|\n]*--hard",
    GIT + r"clean\b",
    GIT + r"push\b[^;&|\n]*\s(?:--force\S*|-[a-zA-Z]*f\b|\+\S)",
    GIT + r"branch\b[^;&|\n]*\s(?:-[a-zA-Z]*[dD]\b|--delete\b)",
    GIT + r"stash\s+(?:drop|pop|clear)\b",
    GIT + r"(?:checkout|switch|restore|apply|am|rebase)\b",
    GIT + r"worktree\s+add\b",
    r"\bgit\b[^;&|\n]*\s-c\s*['\"]?(?:core\.sshcommand|alias\.)",
]), re.IGNORECASE)
WRITE_VERBS = re.compile(r"(?:^|[\s;&|(])(?:mv|cp|install|rsync|ln|rm|unlink|touch|truncate|tee|dd|chmod|chown)\b|>")
CONTROL_REF = re.compile(r"(?:^|[\s/'\"=:])(?:hooks|scripts|adapters|\.claude|\.git)(?:/|\s|$)|workspace\.config|"
                         r"\.workspace-root", re.IGNORECASE)
SEGMENT_SPLIT = re.compile(r"\|\||&&|[;|&\n]")


def clean_path(raw: str) -> str:
    return raw.strip().strip("'\"").strip()


def is_code(name: str, extensions: tuple[str, ...]) -> bool:
    name = clean_path(name).lower()
    base = name.rsplit("/", 1)[-1]
    return name.endswith(extensions) or base in CODE_BASENAMES


def is_control_path(path: str | Path) -> bool:
    parts = [p.lower() for p in Path(str(path)).parts]
    if any(p in CONTROL_DIRS for p in parts[:-1]):
        return True
    return bool(parts) and (parts[-1].startswith("workspace.config") or parts[-1] == ".workspace-root")


def write_reason(path: str, extensions: tuple[str, ...], cwd: Path) -> str | None:
    raw = clean_path(path)
    if not raw:
        return "write target requires a file path (C2)"
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = cwd / target
    resolved = target.resolve()
    try:
        rel: str | Path = resolved.relative_to(cwd.resolve())
    except ValueError:
        rel = resolved
    if is_control_path(raw) or is_control_path(rel) or is_control_path(resolved):
        return f"orchestrator never writes control-plane paths (C2): {raw}"
    if is_code(raw, extensions) or is_code(resolved.name, extensions):
        return f"orchestrator writes Markdown only (C2): delegate the change to {Path(raw).name} on a task card"
    return None


def segment_argv(segment: str) -> list[str]:
    try:
        argv = shlex.split(segment, comments=False)
    except ValueError:
        argv = segment.split()
    argv = [a.strip("'\"") for a in argv]
    while argv and (re.match(r"^\w+=", argv[0]) or argv[0] in WRAPPERS or argv[0].startswith("-")):
        argv = argv[1:]
    return argv


def bash_reason(cmd: str, extensions: tuple[str, ...]) -> str | None:
    unquoted = re.sub(r"[\"']", "", cmd)
    if OBFUSCATION.search(cmd):
        return "shell variables, subshells, backticks and backslashes need a task card (C2)"
    if PIPE_TO_INTERP.search(unquoted) or FETCH_TO_SHELL.search(unquoted):
        return "delegate inline code through a task card (C2): pipe into an interpreter"
    if DESTRUCTIVE_GIT.search(unquoted):
        return "use scripts/git_safe.py or delegate tree changes (C2)"
    if IN_PLACE.search(unquoted) or AWK_SYSTEM.search(unquoted) or FIND_EXEC.search(unquoted):
        return "in-place edits and exec-style commands need a task card (C2)"
    if RM_FORCE.search(unquoted):
        return "recursive or forced removal needs a task card (C2)"
    if CHMOD.search(unquoted) and CONTROL_REF.search(unquoted):
        return "permission changes on control-plane paths need a task card (C2)"
    if WRITE_VERBS.search(unquoted) and CONTROL_REF.search(unquoted):
        return "orchestrator never writes control-plane paths (C2)"
    for segment in SEGMENT_SPLIT.split(unquoted):
        argv = segment_argv(segment)
        if not argv:
            continue
        prog = argv[0].rsplit("/", 1)[-1]
        if INTERPRETER.match(prog):
            if len(argv) < 2 or not APPROVED_SCRIPT.match(argv[1]) or ".." in argv[1].split("/"):
                return f"delegate interpreter use through a task card (C2): {prog} {' '.join(argv[1:2])}".rstrip()
        elif prog in RUNNERS:
            return f"{prog} runs or writes arbitrary content; delegate it on a task card (C2)"
        elif prog in ("tar", "bsdtar", "gtar") and any(re.match(r"^-?[a-zA-Z]*x", a) for a in argv[1:2]):
            return "archive extraction needs a task card (C2)"
        elif prog in ("mv", "cp", "install", "rsync", "ln") and any(is_code(a, extensions) for a in argv[1:]):
            return "delegate moves and copies into code paths (C2)"
    redirect_targets = re.findall(r"\d*>>?\s*(\S+)", unquoted)
    if any(is_code(t, extensions) for t in redirect_targets):
        return "delegate code-file output to a worker (C2)"
    return None


def reason_for(event: dict, extensions: tuple[str, ...], cwd: Path | None = None,
               extra_tools: frozenset[str] = frozenset()) -> str | None:
    extensions = tuple(sorted(set(extensions) | set(DEFAULT_EXTENSIONS)))
    cwd = cwd or Path(event.get("cwd") or os.getcwd())
    tool = event.get("tool_name", "")
    params = event.get("tool_input", {}) or {}
    if tool in WRITE_TOOLS:
        return write_reason(str(params.get("file_path") or params.get("notebook_path") or ""), extensions, cwd)
    if tool == "Bash":
        return bash_reason(str(params.get("command", "")), extensions)
    if tool in ALLOWED_TOOLS or tool in extra_tools:
        return None
    return f"tool {tool or '?'} is not on the orchestrator allowlist (C2); delegate it on a task card"


def main() -> int:
    if os.environ.get("WORKSPACE_ROLE", "worker") != "orchestrator":
        return 0
    config, mode = config_and_mode("delegation_only")
    if mode == "off":
        return 0
    event = read_event()
    if event.get("_malformed_stdin"):
        return decide(config, mode, "enforce_delegation", event, MALFORMED, deny_pretool)
    rails = config.get("guardrails", {})
    extensions = tuple(rails.get("code_extensions", DEFAULT_EXTENSIONS))
    extra = frozenset(rails.get("orchestrator_extra_tools", []))
    return decide(config, mode, "enforce_delegation", event, reason_for(event, extensions, None, extra), deny_pretool)


if __name__ == "__main__":
    sys.exit(main())
