#!/usr/bin/env python3
"""Worktree adapter: give every agent its own directory, HEAD and terminal.

The control plane gives each worker a dedicated HEAD, index, directory, and
execution context through an isolated worktree using
one of these backends, selected by `adapters.worktree.kind`:

  orca        Orca-managed worktrees and terminals (keeps the IDE's state in sync)
  git_tmux    `git worktree add` plus a detached tmux session per worker
  subprocess  `git worktree add` plus a plain background process (CI, containers)

Every backend supports dry_run=True, which returns a reviewable command plan.
The integrity verifier uses these plans to validate adapter wiring in memory.

    python3 adapters/worktree_adapter.py --kind git_tmux --name demo-0 --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Worktree:
    name: str
    path: str
    branch: str
    terminal: str | None = None
    commands: list[list[str]] = field(default_factory=list)


class WorktreeAdapter:
    kind = "base"

    def __init__(self, repo: str = ".", options: dict[str, Any] | None = None, dry_run: bool = False):
        self.repo = Path(repo).expanduser()
        self.options = options or {}
        self.dry_run = dry_run
        self.worktrees_dir = Path(self.options.get("worktrees_dir", self.repo / ".worktrees")).expanduser()
        self.branch_prefix = self.options.get("branch_prefix", "swarm/")

    def _validate(self, name: str, base: str = "HEAD", path: str | None = None) -> Path:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", name):
            raise ValueError("invalid worktree name")
        for value in (base, self.branch_prefix):
            if any(c in value for c in "\r\n\x00") or value.startswith("-"):
                raise ValueError("invalid worktree ref")
        destination = Path(path) if path is not None else self.worktrees_dir / name
        if not destination.resolve().is_relative_to(self.worktrees_dir.resolve()) or destination.resolve() == self.worktrees_dir.resolve():
            raise ValueError("worktree path escapes worktrees directory")
        return destination

    def _run(self, cmd: list[str], sink: list[list[str]]) -> str:
        sink.append(cmd)
        if self.dry_run:
            return ""
        return subprocess.run(cmd, cwd=self.repo, capture_output=True, text=True, check=True).stdout.strip()

    def create(self, name: str, base: str = "HEAD") -> Worktree:
        raise NotImplementedError

    def launch(self, wt: Worktree, command: str) -> Worktree:
        raise NotImplementedError

    def remove(self, wt: Worktree) -> list[list[str]]:
        self._validate(wt.name, path=wt.path)
        sink: list[list[str]] = []
        self._run(["git", "worktree", "remove", "--", wt.path], sink)
        return sink

    def _git_create(self, name: str, base: str) -> Worktree:
        path = self._validate(name, base)
        branch = f"{self.branch_prefix}{name}"
        wt = Worktree(name=name, path=str(path), branch=branch)
        self._run(["git", "worktree", "add", "-b", branch, "--", str(path), base], wt.commands)
        return wt


class GitTmuxAdapter(WorktreeAdapter):
    kind = "git_tmux"

    def create(self, name: str, base: str = "HEAD") -> Worktree:
        return self._git_create(name, base)

    def launch(self, wt: Worktree, command: str) -> Worktree:
        session = f"agent-{wt.name}"
        self._run(["tmux", "new-session", "-d", "-s", session, "-c", wt.path, command], wt.commands)
        wt.terminal = session
        return wt

    def remove(self, wt: Worktree) -> list[list[str]]:
        self._validate(wt.name, path=wt.path)
        sink: list[list[str]] = []
        if wt.terminal:
            self._run(["tmux", "kill-session", "-t", f"=agent-{wt.name}"], sink)
        sink.extend(super().remove(wt))
        return sink


class SubprocessAdapter(WorktreeAdapter):
    kind = "subprocess"

    def create(self, name: str, base: str = "HEAD") -> Worktree:
        return self._git_create(name, base)

    def launch(self, wt: Worktree, command: str) -> Worktree:
        log = Path(wt.path) / ".agent.log"
        cmd = ["sh", "-c", f"cd {shlex.quote(wt.path)} && {command} > {shlex.quote(str(log))} 2>&1"]
        wt.commands.append(cmd)
        if not self.dry_run:
            proc = subprocess.Popen(cmd, start_new_session=True)  # noqa: S603 - operator-configured command
            wt.terminal = f"pid:{proc.pid}"
        return wt


class OrcaAdapter(WorktreeAdapter):
    """Orca owns worktrees and terminals; run `orca skills get orca-cli` for the version-matched flags."""

    kind = "orca"

    def create(self, name: str, base: str = "HEAD") -> Worktree:
        self._validate(name, base)
        repo_id = self.options.get("repo_id", "<repoId>")
        wt = Worktree(name=name, path=str(self.worktrees_dir / name), branch=f"{self.branch_prefix}{name}")
        out = self._run(["orca", "worktree", "create", "--repo", f"id:{repo_id}", "--name", name,
                         "--parent-worktree", "active", "--json"], wt.commands)
        if out:
            data = json.loads(out)
            wt.path = data.get("path", wt.path)
            wt.branch = data.get("branch", wt.branch)
        return wt

    def launch(self, wt: Worktree, command: str) -> Worktree:
        self._run(["orca", "terminal", "create", "--worktree", f"name:{wt.name}", "--command", command, "--json"], wt.commands)
        wt.terminal = f"orca:{wt.name}"
        return wt

    def remove(self, wt: Worktree) -> list[list[str]]:
        self._validate(wt.name, path=wt.path)
        sink: list[list[str]] = []
        self._run(["orca", "worktree", "rm", "--worktree", f"name:{wt.name}"], sink)
        return sink


ADAPTERS = {cls.kind: cls for cls in (GitTmuxAdapter, SubprocessAdapter, OrcaAdapter)}


def get_adapter(kind: str, **kwargs: Any) -> WorktreeAdapter:
    if kind not in ADAPTERS:
        raise ValueError(f"unknown worktree adapter {kind!r}; choose one of {sorted(ADAPTERS)}")
    return ADAPTERS[kind](**kwargs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kind", choices=sorted(ADAPTERS), required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--command", default="echo agent started")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    adapter = get_adapter(args.kind, repo=args.repo, dry_run=args.dry_run)
    wt = adapter.launch(adapter.create(args.name), args.command)
    print(json.dumps(wt.__dict__, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
