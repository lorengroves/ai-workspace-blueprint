#!/usr/bin/env python3
"""Wake adapter: carry Pidgin status lines from workers to the orchestrator.

Workers call `post`, which
validates the status code and the 15-word payload cap, builds the line, and
hands it to one backend selected by `adapters.wake.kind`:

  jsonl        append-only JSONL bus on disk (default; zero dependencies)
  unix_socket  send to a local Unix domain socket; `serve` writes what it receives to the JSONL bus
  webhook      POST to a Slack or Discord incoming webhook (URL read from an env var)
  telegram     Bot API sendMessage (token and chat id read from env vars)
  matrix       client-server API send (homeserver, token and room read from env vars)
  os_notify    a desktop notification (osascript on macOS, notify-send on Linux)

The JSONL bus is always written as well when it is configured, so `read` has
one durable history across all outward channels.

    python3 adapters/wake_adapter.py post --task T-1 --status ACK --payload "starting"
    python3 adapters/wake_adapter.py read --task T-1
    python3 adapters/wake_adapter.py serve        # unix_socket listener
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import stat
import tempfile
import urllib.parse
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

STATUSES = ("ACK", "PROG", "BLOCKED", "ERR", "DONE")
MAX_PAYLOAD_WORDS = 15


class PidginError(ValueError):
    pass


def _safe_fields(*values: str) -> None:
    if any(any(c in value for c in "|\r\n\x00") for value in values):
        raise PidginError("Pidgin fields must be single-line, pipe-free text")


def _safe_path(path: Path) -> None:
    if ".." in path.parts:
        raise ValueError("parent traversal is not allowed")
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError(f"symlink path is not allowed: {component}")


def default_socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    directory = Path(runtime) / "ai-workspace" if runtime else Path(tempfile.gettempdir()).resolve() / f"ai-workspace-{os.getuid()}"
    _safe_path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = directory.lstat()
    if st.st_uid != os.getuid() or not stat.S_ISDIR(st.st_mode):
        raise RuntimeError("socket directory must be owned by the current user")
    directory.chmod(0o700)
    return str(directory / "wake.sock")


def format_pidgin(task: str, status: str, payload: str, meta: dict[str, str] | None = None) -> str:
    if status not in STATUSES:
        raise PidginError(f"status must be one of {STATUSES}")
    _safe_fields(task, status, payload, *((meta or {}).keys()), *((meta or {}).values()))
    if any("," in value for pair in (meta or {}).items() for value in pair):
        raise PidginError("meta entries must be comma-free")
    words = payload.split()
    if not words or len(words) > MAX_PAYLOAD_WORDS:
        raise PidginError(f"payload must be 1-{MAX_PAYLOAD_WORDS} words, got {len(words)}")
    if "|" in payload or "|" in task:
        raise PidginError("task id and payload use pipe-free text")
    if status == "DONE" and not (meta or {}).get("proof"):
        raise PidginError("DONE requires --meta proof:<evidence>")
    meta_text = ",".join(f"{k}:{v}" for k, v in (meta or {}).items()) or "-"
    return f"[PIDGIN] {task} | {status} | {payload} | {meta_text}"


def parse_pidgin(line: str) -> dict[str, Any]:
    if not line.startswith("[PIDGIN] "):
        raise PidginError("[PIDGIN] header required")
    parts = [p.strip() for p in line[len("[PIDGIN] "):].split(" | ")]
    if len(parts) != 4:
        raise PidginError("expected 4 fields: task | status | payload | meta")
    task, status, payload, meta_text = parts
    if status not in STATUSES:
        raise PidginError(f"unknown status {status!r}")
    meta = {} if meta_text == "-" else parse_meta(meta_text)
    format_pidgin(task, status, payload, meta)
    return {"task": task, "status": status, "payload": payload, "meta": meta}


def parse_meta(text: str | None) -> dict[str, str]:
    if not text:
        return {}
    _safe_fields(text)
    return dict(kv.split(":", 1) for kv in text.split(",") if ":" in kv)


class WakeAdapter:
    kind = "base"

    def __init__(self, options: dict[str, Any] | None = None, dry_run: bool = False):
        self.options = options or {}
        self.dry_run = dry_run
        self.bus = Path(os.path.expanduser(self.options.get("path", ".swarm/wake.jsonl")))
        _safe_path(self.bus)

    def _record(self, line: str) -> str:
        event_id = f"wke-{time.time_ns()}"
        if not self.dry_run:
            _safe_path(self.bus)
            self.bus.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.bus, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"id": event_id, "at": time.time(), "line": line, **parse_pidgin(line)}) + "\n")
        return event_id

    def deliver(self, line: str) -> None:
        """Outward delivery; the JSONL backend has none."""

    def post(self, task: str, status: str, payload: str, meta: dict[str, str] | None = None) -> str:
        line = format_pidgin(task, status, payload, meta)
        event_id = self._record(line)
        if not self.dry_run:
            self.deliver(line)
        return event_id

    def read(self, task: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        _safe_path(self.bus)
        if not self.bus.exists():
            return []
        fd = os.open(self.bus, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            rows = [json.loads(x) for x in stream if x.strip()]
        if task:
            rows = [r for r in rows if r.get("task") == task]
        return rows[-limit:]


class JsonlAdapter(WakeAdapter):
    kind = "jsonl"


class UnixSocketAdapter(WakeAdapter):
    kind = "unix_socket"

    def deliver(self, line: str) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect((self.options.get("socket_path") or default_socket_path()))
            sock.sendall((line + "\n").encode("utf-8"))

    def serve(self) -> None:
        path = (self.options.get("socket_path") or default_socket_path())
        parent = Path(path).parent
        _safe_path(parent)
        st = parent.stat()
        if st.st_uid != os.getuid() or st.st_mode & 0o022:
            raise RuntimeError("socket parent must be owned by the current user and private to writes")
        if os.path.lexists(path):
            st = os.lstat(path)
            if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid():
                raise RuntimeError("refusing to unlink non-socket or foreign-owned path")
            os.unlink(path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            old_umask = os.umask(0o177)
            try:
                server.bind(path)
            finally:
                os.umask(old_umask)
            os.chmod(path, 0o600)
            server.listen(16)
            while True:
                conn, _ = server.accept()
                with conn:
                    data = conn.recv(65536).decode("utf-8").strip()
                    for line in data.splitlines():
                        try:
                            self._record(line)
                        except PidginError as exc:
                            print(f"rejected: {exc}", file=sys.stderr)

    def post(self, task: str, status: str, payload: str, meta: dict[str, str] | None = None) -> str:
        line = format_pidgin(task, status, payload, meta)
        if self.dry_run:
            return "dry-run"
        self.deliver(line)  # The listener owns durable recording for socket delivery.
        return f"sent-{time.time_ns()}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("wake redirects are disabled")


def _post_json(url: str, body: dict[str, Any], *, allow_loopback: bool = False,
               method: str = "POST", headers: dict[str, str] | None = None) -> None:
    if any(c in url for c in "\r\n\x00"):
        raise ValueError("invalid wake URL")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (not host or parsed.username is not None or parsed.password is not None
            or host in {"169.254.169.254", "metadata.google.internal"}
            or not (parsed.scheme == "https" or
                    (parsed.scheme == "http" and allow_loopback and host in {"127.0.0.1", "localhost"}))):
        raise ValueError("wake URL requires HTTPS without credentials or metadata endpoints")
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=10) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"wake delivery failed: HTTP {resp.status}")


class WebhookAdapter(WakeAdapter):
    kind = "webhook"

    def deliver(self, line: str) -> None:
        url = os.environ.get(self.options.get("webhook_url_env", "WAKE_WEBHOOK_URL"), "")
        if not url:
            raise RuntimeError("set the webhook URL environment variable")
        key = "content" if "discord" in url else "text"
        _post_json(url, {key: line})


class TelegramAdapter(WakeAdapter):
    kind = "telegram"

    def deliver(self, line: str) -> None:
        token = os.environ[self.options.get("token_env", "TELEGRAM_BOT_TOKEN")]
        chat = os.environ[self.options.get("chat_env", "TELEGRAM_CHAT_ID")]
        _post_json(f"https://api.telegram.org/bot{token}/sendMessage", {"chat_id": chat, "text": line})


class MatrixAdapter(WakeAdapter):
    kind = "matrix"

    def deliver(self, line: str) -> None:
        base = os.environ[self.options.get("homeserver_env", "MATRIX_HOMESERVER")].rstrip("/")
        token = os.environ[self.options.get("token_env", "MATRIX_TOKEN")]
        room = urllib.parse.quote(os.environ[self.options.get("room_env", "MATRIX_WAKE_ROOM")], safe="")
        url = f"{base}/_matrix/client/v3/rooms/{room}/send/m.room.message/{time.time_ns()}"
        _post_json(url, {"msgtype": "m.text", "body": line}, method="PUT",
                   headers={"Authorization": f"Bearer {token}"})


class OsNotifyAdapter(WakeAdapter):
    kind = "os_notify"

    def deliver(self, line: str) -> None:
        if platform.system() == "Darwin":
            subprocess.run(["osascript", "-e", 'on run argv\ndisplay notification (item 1 of argv) with title "Wake"\nend run', "--", line], check=False)
        else:
            subprocess.run(["notify-send", "Wake", line], check=False)


ADAPTERS = {cls.kind: cls for cls in (JsonlAdapter, UnixSocketAdapter, WebhookAdapter, TelegramAdapter, MatrixAdapter, OsNotifyAdapter)}


def get_adapter(kind: str, **kwargs: Any) -> WakeAdapter:
    if kind not in ADAPTERS:
        raise ValueError(f"unknown wake adapter {kind!r}; choose one of {sorted(ADAPTERS)}")
    return ADAPTERS[kind](**kwargs)


def _from_config(config_path: str | None, kind: str | None, dry_run: bool) -> WakeAdapter:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from config_loader import adapter_options, load_config  # noqa: PLC0415

    config = load_config(config_path)
    return get_adapter(kind or config["adapters"]["wake"]["kind"], options=adapter_options(config, "wake"), dry_run=dry_run)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config")
    parser.add_argument("--kind", choices=sorted(ADAPTERS))
    parser.add_argument("--dry-run", action="store_true")
    sub = parser.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("post")
    p.add_argument("--task", required=True)
    p.add_argument("--status", required=True, choices=STATUSES)
    p.add_argument("--payload", required=True)
    p.add_argument("--meta")
    p = sub.add_parser("read")
    p.add_argument("--task")
    p.add_argument("--limit", type=int, default=50)
    sub.add_parser("serve")
    args = parser.parse_args(argv)
    adapter = _from_config(args.config, args.kind, args.dry_run)
    if args.verb == "post":
        try:
            print(adapter.post(args.task, args.status, args.payload, parse_meta(args.meta)))
        except PidginError as exc:
            print(f"rejected: {exc}", file=sys.stderr)
            return 2
    elif args.verb == "read":
        for row in adapter.read(args.task, args.limit):
            print(row["line"])
    elif args.verb == "serve":
        if not isinstance(adapter, UnixSocketAdapter):
            print("serve is only meaningful for the unix_socket backend", file=sys.stderr)
            return 2
        adapter.serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
