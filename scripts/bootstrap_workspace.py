#!/usr/bin/env python3
"""Discover projects and compile a personalized AI workspace.

Quickstart discovers Git repositories and stack manifests, selects the host
supervisor, and saves a reusable workspace.config.json. Every installation
renders and validates in a temporary staging directory first. Existing files
receive timestamped backups when --force is selected. Dry runs preview and
validate the complete installation in temporary storage.

    python3 scripts/bootstrap_workspace.py --quickstart --target ~/Workspace
    python3 scripts/bootstrap_workspace.py --discover ~/Workspace
    python3 scripts/bootstrap_workspace.py --config workspace.config.json --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shlex
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
BLUEPRINT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(BLUEPRINT_ROOT / "adapters"))

from config_loader import ConfigError, EXAMPLE_CONFIG, load_config, workspace_root  # noqa: E402
from daemon_adapter import render as render_daemons  # noqa: E402

PLACEHOLDER = re.compile(r"\{\{\s*([A-Z0-9_]+)\s*\}\}")
DOCTRINE_DIR = BLUEPRINT_ROOT / "doctrine"
TEMPLATES_DIR = BLUEPRINT_ROOT / "templates"
SPECS_DIR = BLUEPRINT_ROOT / "specs"

TEMPLATE_TARGETS = {
    "AGENTS.template.md": "AGENTS.md",
    "CLAUDE.template.md": "CLAUDE.md",
    "REBOOT_MANIFEST.template.md": "REBOOT_MANIFEST.md",
    "directory_disposition.template.md": "_docs/quorum/directory_disposition.md",
    "services.template.json": "services.json",
}
COPY_TREES = ("scripts", "adapters", "hooks")


def md_table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(":---" for _ in headers) + "|"]
    out.extend("| " + " | ".join(str(c).replace("|", "&#124;").replace("\n", " ").replace("\r", " ").replace("`", "&#96;").replace("<", "&lt;").replace(">", "&gt;") for c in row) + " |" for row in rows)
    return "\n".join(out)


def build_context(config: dict[str, Any]) -> dict[str, str]:
    tiers = config["models"]["tiers"]
    adapters = config["adapters"]
    owner = config["owner"]
    projects = config.get("projects", [])
    services = config.get("services", [])
    ctx = {
        "OWNER_NAME": owner["name"],
        "OWNER_HANDLE": owner.get("handle", owner["name"].split()[0].lower()),
        "OWNER_PRONOUNS": owner.get("pronouns", "they/them"),
        "WORKSPACE_ROOT": config["workspace_root"],
        "TIMEZONE": config["timezone"],
        "TOPOLOGY": config.get("topology", {}).get("kind", "umbrella"),
        "ORCHESTRATOR_NAME": config["orchestrator"].get("name", "Orchestrator"),
        "ORCHESTRATOR_TIER": config["orchestrator"].get("tier", "oracle"),
        "REPLY_INTERVAL_S": str(config["orchestrator"].get("reply_interval_s", 180)),
        "MAX_CALLS_BEFORE_REPLY": str(config["orchestrator"].get("max_calls_before_reply", 30)),
        "DEFAULT_TIER": config["models"].get("default_tier", "builder"),
        "WORKTREE_TOOL": adapters["worktree"]["kind"],
        "WAKE_CHANNEL": adapters["wake"]["kind"],
        "TELEMETRY_KIND": adapters["telemetry"]["kind"],
        "DAEMON_KIND": adapters["daemon"]["kind"],
        "VISUAL_KIND": adapters["visual"]["kind"],
        "GENERATED_AT": time.strftime("%Y-%m-%d", time.gmtime()),
        "TIER_TABLE": md_table(["Tier", "Provider", "Family", "Model", "CLI", "Cost (VU)"],
                               [[f"`{n}`", t["provider"], t["family"], f"`{t['model']}`", f"`{t['cli']}`", t.get("cost_vu", 1)]
                                for n, t in tiers.items()]),
        "GUARDRAILS_TABLE": md_table(["Guardrail", "Mode"],
                                     [[k, f"`{v}`"] for k, v in config["guardrails"].items() if isinstance(v, str)]),
        "PROJECTS_TABLE": md_table(["Path", "Kind", "Purpose", "Owner doc"],
                                   [[p["path"], p["kind"], p.get("purpose", "-"), p.get("owner_doc", "-")] for p in projects]),
        "DISPOSITION_TABLE": md_table(["Path", "Kind", "Disposition", "Evidence"],
                                      [[p["path"], p["kind"], p.get("disposition", "keep"), p.get("evidence", "bootstrap Stage 1 scan")]
                                       for p in projects]),
        "SERVICES_TABLE": md_table(["Service", "Kind", "Start", "Health probe", "Restart"],
                                   [[s["name"], s.get("kind", "daemon"), f"`{s.get('command', s.get('image', '-'))}`",
                                     f"`{s.get('health', '-')}`", s.get("restart", "always")] for s in services]),
        "SERVICES_JSON": json.dumps(services, indent=2),
    }
    for name, tier in tiers.items():
        ctx[f"TIER_{name.upper()}_MODEL"] = tier["model"]
    return ctx


def render_text(text: str, ctx: dict[str, str]) -> str:
    return PLACEHOLDER.sub(lambda m: ctx.get(m.group(1), m.group(0)), text)


def reject_symlinks(path: Path) -> None:
    # Check lexical components before resolve(), including dangling links.
    for parent in (path, *path.parents):
        if os.path.lexists(parent) and parent.is_symlink():
            raise SystemExit(f"refusing to write through symlink: {parent}")


def canonical_target(path: Path) -> Path:
    """Resolve root-owned system symlinks above the target (macOS /tmp, /var, /etc).

    Only ancestors whose link is owned by uid 0 are followed; the target itself and every
    user-owned link stay literal, so reject_symlinks still refuses them.
    """
    path = Path(os.path.abspath(path))
    changed = True
    while changed:
        changed = False
        for ancestor in reversed(path.parents):
            if os.path.lexists(ancestor) and ancestor.is_symlink() and os.lstat(ancestor).st_uid == 0:
                path = ancestor.resolve() / path.relative_to(ancestor)
                changed = True
                break
    return path


def write(target: Path, rel: str, body: str, force: bool, written: list[str]) -> None:
    path = target / rel
    reject_symlinks(path)
    if not path.resolve().is_relative_to(target.resolve()):
        raise SystemExit(f"destination escapes target: {path}")
    if os.path.lexists(path):
        if not force:
            raise SystemExit(f"existing file retained: {path}; use --force to update with a .bak copy")
        backup = path.with_name(path.name + f".bak-{time.strftime('%Y%m%dT%H%M%S')}-{time.time_ns()}")
        reject_symlinks(backup)
        with path.open("rb") as source:
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as dest:
                shutil.copyfileobj(source, dest)
    path.parent.mkdir(parents=True, exist_ok=True)
    reject_symlinks(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        if path.name == ".workspace-root":
            os.fchmod(stream.fileno(), 0o644)
        stream.write(body)
    written.append(rel)


def compile_workspace(config: dict[str, Any], target: Path, force: bool) -> list[str]:
    ctx = build_context(config)
    written: list[str] = []
    for template in sorted(DOCTRINE_DIR.glob("*.template.md")):
        write(target, f"rules/{template.name.replace('.template', '')}", render_text(template.read_text(encoding="utf-8"), ctx), force, written)
    for src, rel in TEMPLATE_TARGETS.items():
        template_context = ctx
        if src.endswith(".json"):
            template_context = {k: v if k == "SERVICES_JSON" else json.dumps(v)[1:-1] for k, v in ctx.items()}
        body = render_text((TEMPLATES_DIR / src).read_text(encoding="utf-8"), template_context)
        if src in ("AGENTS.template.md", "CLAUDE.template.md"):
            for slot in ("rules", "hooks"):
                destination = config.get("install_paths", {}).get(slot, slot).rstrip("/")
                body = body.replace(f"{slot}/", f"{destination}/")
        write(target, rel, body, force, written)
    write(target, "_docs/directory_disposition.md",
          (target / "_docs/quorum/directory_disposition.md").read_text(encoding="utf-8"), force, written)
    for spec in sorted(SPECS_DIR.glob("*.md")):
        write(target, f"_docs/{spec.name}", spec.read_text(encoding="utf-8"), force, written)
    for tree in COPY_TREES:
        for src in sorted((BLUEPRINT_ROOT / tree).rglob("*")):
            if src.is_dir() or "__pycache__" in src.parts:
                continue
            rel = f"{tree}/{src.relative_to(BLUEPRINT_ROOT / tree)}"
            body = src.read_text(encoding="utf-8")
            if rel == "scripts/routing_matrix.json":
                matrix = json.loads(body)
                for name, tier in config["models"]["tiers"].items():
                    matrix["tiers"].setdefault(name, {}).update({k: tier[k] for k in ("provider", "family", "model", "cli") if k in tier})
                body = json.dumps(matrix, indent=2) + "\n"
            write(target, rel, body, force, written)
    # Specs reference ../scripts/...; in the live layout specs sit in _docs/, so those links still resolve.
    daemon_opts = config["adapters"]["daemon"].get("options", {})
    units = render_daemons(config["adapters"]["daemon"]["kind"], config.get("services", []),
                           daemon_opts.get("label_prefix", "workspace"), str(workspace_root(config)))
    for name, body in units.items():
        write(target, f".swarm/daemon/{name}", body, force, written)
    return written


def validate(target: Path, written: list[str]) -> list[str]:
    errors: list[str] = []
    for rel in written:
        text = (target / rel).read_text(encoding="utf-8")
        if rel.startswith(("rules/", "AGENTS", "CLAUDE", "REBOOT", "_docs/quorum", "services")):
            left = sorted(set(PLACEHOLDER.findall(text)))
            if left:
                errors.append(f"{rel}: unresolved placeholders {left}")
        if rel.endswith(".json"):
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                errors.append(f"{rel}: invalid JSON ({exc})")
    checks = [
        [sys.executable, str(target / "scripts/verify_agents_disposition.py"), "--agents", str(target / "AGENTS.md"),
         "--disposition", str(target / "_docs/quorum/directory_disposition.md")],
        [sys.executable, str(target / "scripts/verify_routing_docs.py"), "--matrix", str(target / "scripts/routing_matrix.json"),
         "--doc", str(target / "_docs/ROUTING_TABLE.md")],
    ]
    for cmd in checks:
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            errors.append(f"{Path(cmd[1]).name}: {result.stdout.strip() or result.stderr.strip()}")
    return errors


STACK_MANIFESTS = {
    "package.json": "JavaScript/TypeScript", "pyproject.toml": "Python",
    "Cargo.toml": "Rust", "go.mod": "Go", "Package.swift": "Swift",
}
DISCOVERY_SKIP = {"node_modules", "vendor", "venv", "__pycache__", "target", "build", "dist"}


def git_output(root: Path, *args: str) -> str:
    """Read Git metadata with literal argument boundaries."""
    if (root / ".git").is_symlink():
        return ""
    result = subprocess.run(["git", "-c", "protocol.file.allow=never", "-c", "core.fsmonitor=false", "-C", str(root), *args], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else ""


def discover(root: Path) -> dict[str, Any]:
    """Inventory child repositories, root tracking, and manifest-based stacks."""
    root = root.expanduser().resolve()
    if root.exists() and not root.is_dir():
        raise ValueError(f"discovery requires a directory: {root}")
    root_repository = (root / ".git").exists() and git_output(root, "rev-parse", "--show-toplevel").strip() == str(root)
    tracked = set()
    if root_repository:
        tracked = set(git_output(root, "ls-files", "-z").split("\0")) - {""}
    projects = []
    if root.exists():
        for current, directories, _ in os.walk(root, followlinks=False):
            directory = Path(current)
            directories[:] = sorted(d for d in directories if not d.startswith(".")
                                    and d not in DISCOVERY_SKIP and not (directory / d).is_symlink())
            if directory == root:
                continue
            rel = directory.relative_to(root).as_posix()
            own_repo = ((directory / ".git").exists()
                        and git_output(directory, "rev-parse", "--show-toplevel").strip() == str(directory))
            root_tracks = any(p.startswith(rel + "/") for p in tracked)
            manifests = [name for name in STACK_MANIFESTS if (directory / name).is_file()]
            if own_repo or (directory.parent == root and (root_tracks or manifests)):
                kind = ("partially-shadowed" if root_tracks else "standalone") if own_repo else (
                    "root-tracked" if root_tracks else "untracked")
                stacks = [STACK_MANIFESTS[name] for name in manifests]
                safe_rel = re.sub(r"[^\w./ -]", "_", rel)[:80]
                projects.append({"path": safe_rel, "kind": kind, "stacks": stacks,
                                 "manifests": manifests, "purpose": ", ".join(stacks) or "Git project",
                                 "owner_doc": f"{safe_rel}/CLAUDE.md" if (directory / "CLAUDE.md").exists()
                                 else f"{safe_rel}/README.md", "disposition": "keep",
                                 "evidence": "Git metadata and stack manifest discovery"})
            if own_repo:
                directories[:] = []
    system = platform.system()
    return {"root": str(root), "platform": system,
            "daemon": {"Darwin": "launchd", "Linux": "systemd"}.get(system, "none"),
            "topology": "umbrella" if root_repository else "multi_repo",
            "projects": projects}


def discovery_table(projects: list[dict[str, Any]]) -> str:
    return md_table(["Path", "Topology", "Stack"],
                    [[p["path"], p["kind"], ", ".join(p.get("stacks", [])) or "Project-defined"]
                     for p in projects])


def quickstart_config(config: dict[str, Any], target: Path, owner: str | None,
                      scan: dict[str, Any]) -> dict[str, Any]:
    """Merge discovered projects with explicit owner settings and portable defaults."""
    example = Path(config["_source"]).resolve() == EXAMPLE_CONFIG.resolve()
    config["workspace_root"] = str(target)
    if owner:
        config["owner"]["name"] = owner
        config["owner"]["handle"] = re.sub(r"[^a-z0-9_-]", "", owner.lower().replace(" ", "-")) or "owner"
    if example:
        config["owner"] = {"name": owner or "Workspace Owner", "handle": config["owner"]["handle"] if owner else "owner",
                           "pronouns": "they/them", "decision_channel": "chat"}
        config["timezone"] = "UTC"
        config["topology"]["kind"] = scan["topology"]
        config["adapters"]["daemon"]["kind"] = scan["daemon"]
        config["services"] = []
        config["projects"] = []
        config["adapters"]["worktree"]["options"]["worktrees_dir"] = str(target / ".worktrees")
        config["adapters"]["wake"]["options"]["path"] = str(target / ".swarm/wake.jsonl")
        config["adapters"]["visual"]["options"]["screenshot_dir"] = str(target / ".swarm/frames")
    configured = {p["path"]: p for p in config.get("projects", [])}
    for project in scan["projects"]:
        configured[project["path"]] = {**project, **configured.get(project["path"], {})}
    for path, purpose in (("scripts", "Workspace governance and delegation"), ("_docs", "Workspace protocols and topology")):
        configured.setdefault(path, {"path": path, "kind": "root-tracked" if scan["topology"] == "umbrella" else "untracked",
                                     "purpose": purpose, "owner_doc": "AGENTS.md", "disposition": "keep"})
    config["projects"] = list(configured.values())
    return config


def dashboard(config: dict[str, Any], scan: dict[str, Any], count: int, dry_run: bool) -> None:
    print("\nAI Workspace | " + ("Validated preview" if dry_run else "Ready"))
    print(f"Owner: {config['owner']['name']} | Orchestrator: {config['orchestrator']['name']} ({config['orchestrator']['tier']})")
    print(f"Workspace: {config['workspace_root']} | Platform: {scan['platform']}")
    print("\nDiscovered / configured projects")
    print(discovery_table(config.get("projects", [])))
    print("\nActive Staff Tiers (configured roles)")
    roles = {"builder": "Fast Maker", "architect": "Deep Refactor", "economy": "Reasoning",
             "oracle": "Architecture", "reader": "Reader/Foreman"}
    tiers = config["models"]["tiers"]
    for tier in dict.fromkeys([*roles, *tiers]):
        if tier not in tiers:
            continue
        settings = tiers[tier]
        print(f"  {roles.get(tier, tier)}: {tier} | {settings['cli']} | {settings['model']}")
    print("\nActive System Adapters (configured integrations)")
    for slot, label in (("worktree", "Worktree"), ("wake", "Wake Bridge"), ("daemon", "Daemon Supervisor")):
        print(f"  {label}: {config['adapters'][slot]['kind']}")
    print(f"\nCompiled files: {count}")
    print("Next: select your model IDs in workspace.config.json, then route your first task:")
    print(f"  cd {shlex.quote(config['workspace_root'])} && python3 scripts/route.py --shape S3")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", help="configuration JSON path")
    parser.add_argument("--target", help="workspace directory (default: configured workspace_root)")
    parser.add_argument("--rules-dir", help="doctrine destination, absolute or relative to target (default: rules)")
    parser.add_argument("--hooks-dir", help="hooks destination, absolute or relative to target (default: hooks)")
    parser.add_argument("--allow-external-install-paths", action="store_true", help="allow configured hooks and rules outside target")
    parser.add_argument("--quickstart", action="store_true", help="discover projects, personalize defaults, and compile")
    parser.add_argument("--discover", metavar="DIR", help="print repository discovery as JSON and a Markdown table")
    parser.add_argument("--owner", help="owner display name for quickstart")
    parser.add_argument("--dry-run", action="store_true", help="render and validate in temporary storage")
    parser.add_argument("--force", action="store_true", help="update existing compiled files with timestamped backups")
    args = parser.parse_args(argv)
    try:
        if args.discover:
            scan = discover(Path(args.discover))
            print(json.dumps(scan, indent=2))
            print("\n" + discovery_table(scan["projects"]))
            return 0
        source = args.config
        if args.quickstart and not source:
            candidate = (canonical_target(Path(args.target).expanduser()) if args.target else Path.cwd()) / "workspace.config.json"
            if os.path.lexists(candidate):
                raise ValueError(f"found {candidate}; pass --config explicitly after reviewing it")
            source = str(EXAMPLE_CONFIG)
        config = load_config(source)
        target = canonical_target(Path(args.target).expanduser() if args.target else workspace_root(config))
        reject_symlinks(target)
        target = target.resolve()
        config["workspace_root"] = str(target)
        scan = discover(target) if args.quickstart else {}
        if args.quickstart:
            config = quickstart_config(config, target, args.owner, scan)
        for slot in ("rules", "hooks"):
            explicit = getattr(args, f"{slot}_dir")
            value = explicit or config.get("install_paths", {}).get(slot, slot)
            destination = Path(value).expanduser()
            if not destination.is_absolute():
                destination = target / destination
            reject_symlinks(destination)
            if not explicit and not args.allow_external_install_paths and not destination.resolve().is_relative_to(target):
                raise ValueError(f"configured {slot} path must stay inside target; use --allow-external-install-paths")
            setattr(args, f"{slot}_dir", value)
        config["install_paths"] = {"rules": args.rules_dir, "hooks": args.hooks_dir}
        with tempfile.TemporaryDirectory(prefix="blueprint-stage-") as tmp:
            stage = Path(tmp).resolve()
            written = compile_workspace(config, stage, force=False)
            write(stage, "hooks/.workspace-root", str(target) + "\n", False, written)
            digest = hashlib.sha256((stage / "scripts/config_loader.py").read_bytes()).hexdigest()
            write(stage, "hooks/.config_loader.sha256", digest + "\n", False, written)
            saved = {k: v for k, v in config.items() if not k.startswith("_")}
            write(stage, "workspace.config.json", json.dumps(saved, indent=2) + "\n", False, written)
            errors = validate(stage, written)
            if errors:
                for error in errors:
                    print(f"FAIL {error}")
                return 1
            if not args.dry_run:
                destinations = []
                for rel in written:
                    path = target / rel
                    for prefix, override in (("rules", args.rules_dir), ("hooks", args.hooks_dir)):
                        if override and rel.startswith(prefix + "/"):
                            base = Path(override).expanduser()
                            path = (base if base.is_absolute() else target / base) / Path(rel).relative_to(prefix)
                    reject_symlinks(path)
                    destinations.append((rel, path))
                resolved = [path.resolve() for _, path in destinations]
                if len(set(resolved)) != len(resolved):
                    raise ValueError("choose distinct destinations for generated files")
                conflicts = [str(path) for rel, path in destinations
                             if os.path.lexists(path) and rel != "workspace.config.json"]
                if conflicts and not args.force:
                    raise ValueError("existing files retained; use --force for backed-up updates: " + ", ".join(conflicts))
                for rel, path in destinations:
                    if rel == "workspace.config.json" and path.exists():
                        continue
                    write(path.parent, path.name, (stage / rel).read_text(encoding="utf-8"), args.force, [])
        mode = "dry-run" if args.dry_run else "compiled"
        print(f"OK bootstrap {mode}: {len(written)} files rendered and validated (config: {Path(config['_source']).name})")
        if args.quickstart:
            dashboard(config, scan, len(written), args.dry_run)
        return 0
    except (ConfigError, ValueError, OSError) as exc:
        print(f"FAIL bootstrap: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
