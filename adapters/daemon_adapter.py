#!/usr/bin/env python3
"""Daemon adapter: render permanent services into the host's supervisor format.

`services` in workspace.config.json is the one list of things that must be
running after a reboot. This adapter renders each entry for the supervisor
selected by `adapters.daemon.kind`:

  launchd         one ~/Library/LaunchAgents/<label>.plist per daemon (macOS)
  systemd         one ~/.config/systemd/user/<label>.service per daemon (Linux, WSL with systemd)
  supervisord     one [program:<name>] block per daemon in a single conf file
  docker_compose  one docker-compose.yml with every `kind: docker` service

Rendering produces reviewable service files and exact installation commands
(`install_hint`). Owner approval authorizes service installation (directive G6).
The `none` adapter produces a manual service inventory for other platforms.

    python3 adapters/daemon_adapter.py --kind systemd --out /tmp/units
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

RESTART_SYSTEMD = {"always": "always", "on-failure": "on-failure", "unless-stopped": "always", "no": "no"}


def _validate(services: list[dict[str, Any]], prefix: str, root: str) -> None:
    def scalar(value: Any) -> None:
        if not isinstance(value, str) or any(c in value for c in "\r\n\x00"):
            raise ValueError("service values must be single-line strings")

    scalar(prefix)
    scalar(root)
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", prefix) or ".." in prefix:
        raise ValueError("invalid label prefix")
    for service in services:
        name = service.get("name", "")
        scalar(name)
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", name):
            raise ValueError("invalid service name")
        for key, value in service.items():
            if isinstance(value, list):
                for item in value:
                    scalar(item)
            else:
                scalar(value)
        if "image" in service and not re.fullmatch(
                r"[a-zA-Z0-9./_-]+(?::[A-Za-z0-9._-]+)?(?:@sha256:[0-9a-f]{64})?", service["image"]):
            raise ValueError("invalid Docker image")
        for port in service.get("ports", []):
            if not re.fullmatch(r"(?:127\.0\.0\.1:)?\d{1,5}:\d{1,5}(?:/(?:tcp|udp))?", port):
                raise ValueError("invalid Docker port")


def write_output(out: Path, name: str, body: str) -> None:
    path = out / name
    if path.resolve().parent != out.resolve():
        raise ValueError("output must stay inside output directory")
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError(f"refusing to write through symlink: {component}")
    out.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(body)


def _label(prefix: str, name: str) -> str:
    return f"{prefix}.{name}" if prefix else name


def render_launchd(service: dict[str, Any], prefix: str, root: str) -> tuple[str, str]:
    _validate([service], prefix, root)
    label = _label(prefix, service["name"])
    args = "\n".join(f"    <string>{escape(a)}</string>" for a in shlex.split(service["command"]))
    keep_alive = "<true/>" if service.get("restart", "always") != "no" else "<false/>"
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{escape(label)}</string>
  <key>ProgramArguments</key>
  <array>
{args}
  </array>
  <key>WorkingDirectory</key>
  <string>{escape(root)}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  {keep_alive}
  <key>StandardOutPath</key>
  <string>{escape(root)}/.swarm/logs/{escape(label)}.out.log</string>
  <key>StandardErrorPath</key>
  <string>{escape(root)}/.swarm/logs/{escape(label)}.err.log</string>
</dict>
</plist>
"""
    return f"{label}.plist", body


def render_systemd(service: dict[str, Any], prefix: str, root: str) -> tuple[str, str]:
    _validate([service], prefix, root)
    label = _label(prefix, service["name"])
    restart = RESTART_SYSTEMD.get(service.get("restart", "always"), "always")
    body = f"""[Unit]
Description={service.get('description', service['name'])}
After=network-online.target

[Service]
Type=simple
WorkingDirectory={root}
ExecStart=/usr/bin/env {service['command']}
Restart={restart}
RestartSec=5

[Install]
WantedBy=default.target
"""
    return f"{label}.service", body


def render_supervisord(services: list[dict[str, Any]], prefix: str, root: str) -> tuple[str, str]:
    _validate(services, prefix, root)
    blocks = []
    for s in services:
        blocks.append(f"""[program:{_label(prefix, s['name'])}]
command={s['command']}
directory={root}
autostart=true
autorestart={'false' if s.get('restart') == 'no' else 'true'}
stdout_logfile={root}/.swarm/logs/{_label(prefix, s['name'])}.out.log
stderr_logfile={root}/.swarm/logs/{_label(prefix, s['name'])}.err.log
""")
    return "supervisord.workspace.conf", "\n".join(blocks)


def render_compose(services: list[dict[str, Any]]) -> tuple[str, str]:
    _validate(services, "workspace", ".")
    lines = ["services:"]
    for s in services:
        lines.append(f"  {s['name']}:")
        lines.append(f"    image: {json.dumps(s['image'])}")
        lines.append(f"    restart: {json.dumps(s.get('restart', 'unless-stopped'))}")
        if s.get("ports"):
            lines.append("    ports:")
            lines.extend(f"      - {json.dumps(p)}" for p in s["ports"])
        if s.get("volumes"):
            lines.append("    volumes:")
            lines.extend(f"      - {json.dumps(v)}" for v in s["volumes"])
    return "docker-compose.yml", "\n".join(lines) + "\n"


render_docker_compose = render_compose

INSTALL_HINTS = {
    "none": "Run configured service commands manually from the workspace root",
    "launchd": "cp <out>/*.plist ~/Library/LaunchAgents/ && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist",
    "systemd": "cp <out>/*.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now <label>",
    "supervisord": "include <out>/supervisord.workspace.conf from supervisord.conf, then supervisorctl reread && supervisorctl update",
    "docker_compose": "docker compose -f <out>/docker-compose.yml up -d",
}


def render(kind: str, services: list[dict[str, Any]], prefix: str = "workspace", root: str = ".") -> dict[str, str]:
    """Map of file name to file body for the chosen supervisor."""
    _validate(services, prefix, root)
    daemons = [s for s in services if s.get("kind", "daemon") == "daemon"]
    dockers = [s for s in services if s.get("kind") == "docker"]
    files: dict[str, str] = {}
    if kind == "launchd":
        files.update(render_launchd(s, prefix, root) for s in daemons)
    elif kind == "systemd":
        files.update(render_systemd(s, prefix, root) for s in daemons)
    elif kind == "supervisord":
        if daemons:
            files.update([render_supervisord(daemons, prefix, root)])
    elif kind == "none":
        files["manual-services.json"] = json.dumps(services, indent=2) + "\n"
        return files
    elif kind != "docker_compose":
        raise ValueError(f"unknown daemon adapter {kind!r}; choose one of {sorted(INSTALL_HINTS)}")
    if dockers:
        files.update([render_compose(dockers)])
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kind", choices=sorted(INSTALL_HINTS))
    parser.add_argument("--config")
    parser.add_argument("--out", help="write rendered files here (default: print to stdout)")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from config_loader import load_config, workspace_root  # noqa: PLC0415

    config = load_config(args.config)
    kind = args.kind or config["adapters"]["daemon"]["kind"]
    prefix = config["adapters"]["daemon"].get("options", {}).get("label_prefix", "workspace")
    files = render(kind, config.get("services", []), prefix, str(workspace_root(config)))
    if args.out:
        out = Path(args.out)
        for name, body in files.items():
            write_output(out, name, body)
    else:
        for name, body in files.items():
            print(f"===== {name}\n{body}")
    print(json.dumps({"kind": kind, "files": sorted(files), "install_hint": INSTALL_HINTS[kind]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
