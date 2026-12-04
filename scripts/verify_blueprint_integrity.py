#!/usr/bin/env python3
"""Verify the blueprint kit is complete, internally consistent, and runnable.

Checks, each reported on its own line:
  1. every required file of the four layers exists;
  2. every relative Markdown link (outside fenced code) resolves to a file;
  3. every JSON file parses (`*.template.json` is checked after rendering, in 7);
  4. every Python file compiles through py_compile in temporary storage;
  5. verify_routing_docs.py passes against specs/ROUTING_TABLE.md;
  6. route.py returns a routing record for every shape against the example snapshot;
  7. bootstrap_workspace.py --dry-run renders and validates a full workspace;
  8. quickstart discovery, previews, saved config, and installed routing round-trip;
  9. adapters: Pidgin round-trips, every daemon kind renders, every worktree kind dry-runs;
  10. hostile-input security regressions and punctuation hygiene;
  11. the hot path: delegate.py dry-runs, launches into a scratch repository, refuses a
      duplicate, and its card parses in evaluator.py; render_card.py renders every example.

Exit 0 and print `OK` when all pass; exit 1 otherwise.

    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_blueprint_integrity.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import py_compile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(ROOT / "adapters"))

REQUIRED = [
    "README.md", "BOOTSTRAP_FOR_AI.md", "workspace.config.example.json", ".gitignore",
    "doctrine/cto_cpo_directive.template.md", "doctrine/user_global.template.md",
    "doctrine/clickable_links.template.md", "doctrine/delegation_mechanics.template.md",
    "doctrine/git_safety_helpers.template.md", "doctrine/communication_formatting.template.md",
    "doctrine/intent_frame.template.md", "LICENSE", "PUBLISHING.md",
    "specs/AI_WORKSPACE_MASTER_PRD.md", "specs/AI_WORKSPACE_MASTER_ENG.md", "specs/ARCHITECTURE.md",
    "specs/RUNTIME_PROTOCOLS.md", "specs/ROUTING_TABLE.md", "specs/TASK_CARD.md", "specs/PIDGIN.md",
    "specs/HANDOFF_PROTOCOL.md",
    "scripts/config_loader.py", "scripts/routing_matrix.json", "scripts/route.py",
    "scripts/verify_routing_docs.py", "scripts/verify_agents_disposition.py", "scripts/evaluator.py",
    "scripts/git_safe.py", "scripts/merge_branch.py", "scripts/bootstrap_workspace.py",
    "scripts/verify_sanitized.py", "scripts/verify_blueprint_integrity.py",
    "scripts/examples/headroom.example.json", "scripts/delegate.py", "scripts/render_card.py",
    "scripts/examples/card.progress.example.json", "scripts/examples/card.decision.example.json",
    "adapters/worktree_adapter.py", "adapters/wake_adapter.py", "adapters/daemon_adapter.py",
    "hooks/_hook_common.py", "hooks/enforce_git_safety.py", "hooks/enforce_delegation.py", "hooks/enforce_links.py", "hooks/turn_budget.py",
    "templates/AGENTS.template.md", "templates/CLAUDE.template.md", "templates/REBOOT_MANIFEST.template.md",
    "templates/directory_disposition.template.md", "templates/services.template.json",
]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
SKIP = {".git", "__pycache__"}


def files(suffix: str):
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in filenames:
            if name.endswith(suffix):
                yield Path(dirpath) / name


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("WORKSPACE_CONFIG", None)
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env)


def check_required() -> list[str]:
    return [f"required file: {rel}" for rel in REQUIRED if not (ROOT / rel).is_file()]


def check_links() -> tuple[int, list[str]]:
    errors, count = [], 0
    for md in files(".md"):
        text = FENCE.sub("", md.read_text(encoding="utf-8"))
        text = re.sub(r"`[^`\n]*`", "", text)
        for target in LINK.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                continue
            count += 1
            path = (md.parent / target.split("#", 1)[0]).resolve()
            if not path.exists():
                errors.append(f"broken link in {md.relative_to(ROOT)}: {target}")
    return count, errors


def check_json() -> tuple[int, list[str]]:
    errors, count = [], 0
    for path in files(".json"):
        if path.name.endswith(".template.json"):
            continue
        count += 1
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"invalid JSON {path.relative_to(ROOT)}: {exc}")
    return count, errors


def check_python() -> tuple[int, list[str]]:
    errors, count = [], 0
    for path in files(".py"):
        count += 1
        try:
            with tempfile.TemporaryDirectory(prefix="blueprint-compile-") as tmp:
                py_compile.compile(str(path), cfile=str(Path(tmp) / "checked.pyc"), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"syntax error {path.relative_to(ROOT)}: {exc}")
    return count, errors


def check_routing() -> list[str]:
    result = run([sys.executable, "scripts/verify_routing_docs.py"])
    errors = [] if result.returncode == 0 else [f"verify_routing_docs: {result.stdout.strip()}"]
    matrix = json.loads((ROOT / "scripts/routing_matrix.json").read_text(encoding="utf-8"))
    for shape in matrix["shapes"]:
        r = run([sys.executable, "scripts/route.py", "--shape", shape,
                 "--headroom", "scripts/examples/headroom.example.json"])
        if r.returncode != 0 or not json.loads(r.stdout or "{}").get("selected_tier"):
            errors.append(f"route.py {shape}: rc={r.returncode} {r.stdout.strip()[:200]} {r.stderr.strip()[:200]}")
    return errors


def check_bootstrap() -> list[str]:
    result = run([sys.executable, "scripts/bootstrap_workspace.py", "--dry-run"])
    if result.returncode != 0:
        return [f"bootstrap --dry-run: {result.stdout.strip()} {result.stderr.strip()}"]
    return []


def check_quickstart() -> list[str]:
    """Exercise discovery, preview isolation, installation, and saved configuration."""
    from bootstrap_workspace import discover
    from unittest.mock import patch

    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="blueprint-quickstart-") as tmp:
        tmp = str(Path(tmp).resolve())
        root = Path(tmp) / "workspace"
        root.mkdir()
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
        fixtures = {"web-app": ("package.json", "JavaScript/TypeScript"),
                    "api-service": ("pyproject.toml", "Python"),
                    "shared-kit": ("Cargo.toml", "Rust"),
                    "gateway": ("go.mod", "Go"), "desktop": ("Package.swift", "Swift")}
        for name, (manifest, _) in fixtures.items():
            project = root / name
            project.mkdir()
            (project / manifest).write_text("{}" if manifest.endswith("json") else "", encoding="utf-8")
            if name == "shared-kit":
                subprocess.run(["git", "-C", str(root), "add", "shared-kit/Cargo.toml"],
                               check=True, capture_output=True)
            subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
        # Git's gitfile layout also identifies linked checkouts.
        metadata = root / "desktop/.git"
        detached_metadata = Path(tmp) / "desktop-git"
        metadata.rename(detached_metadata)
        metadata.write_text(f"gitdir: {detached_metadata}\n", encoding="utf-8")
        scan = discover(root)
        projects = {p["path"]: p for p in scan["projects"]}
        for name, (_, stack) in fixtures.items():
            if projects.get(name, {}).get("stacks") != [stack]:
                errors.append(f"discovery requires the {stack} stack for {name}")
        if projects["shared-kit"]["kind"] != "partially-shadowed":
            errors.append("discovery requires root-tracked nested repository classification")
        for system, daemon in (("Darwin", "launchd"), ("Linux", "systemd"), ("Other", "none")):
            with patch("bootstrap_workspace.platform.system", return_value=system):
                if discover(root)["daemon"] != daemon:
                    errors.append(f"platform {system} requires adapter {daemon}")
        cli = [sys.executable, "scripts/bootstrap_workspace.py"]
        discovery = run([*cli, "--discover", str(root)])
        if discovery.returncode or "| Path | Topology | Stack |" not in discovery.stdout:
            errors.append("discovery CLI requires JSON and Markdown inventory output")
        else:
            parsed, _ = json.JSONDecoder().raw_decode(discovery.stdout)
            if parsed["projects"] != scan["projects"]:
                errors.append("discovery CLI inventory must match the repository scan")
        before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        command = [*cli, "--quickstart", "--target", str(root), "--owner", "Test Owner"]
        preview = run([*command, "--dry-run", "--rules-dir", str(Path(tmp) / "external-rules"),
                       "--hooks-dir", str(Path(tmp) / "external-hooks")])
        after = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        if preview.returncode or before != after or (Path(tmp) / "external-rules").exists() or (Path(tmp) / "external-hooks").exists():
            errors.append(f"quickstart preview requires isolated validated output: {preview.stdout} {preview.stderr}")
        for heading in ("Owner: Test Owner", "Fast Maker", "Deep Refactor", "Reasoning", "Architecture",
                        "Reader/Foreman", "Worktree:", "Wake Bridge:", "Daemon Supervisor:", "Compiled files:"):
            if heading not in preview.stdout:
                errors.append(f"quickstart dashboard requires {heading}")
        installed = run(command)
        if installed.returncode:
            return errors + [f"quickstart installation: {installed.stdout} {installed.stderr}"]
        config_path = root / "workspace.config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if config["owner"]["name"] != "Test Owner" or config["workspace_root"] != str(root):
            errors.append("quickstart config requires the selected owner and workspace")
        if set(fixtures) - {p["path"] for p in config["projects"]}:
            errors.append("quickstart config requires every discovered repository")
        for name in ("AGENTS.md", "CLAUDE.md", "REBOOT_MANIFEST.md"):
            if "flowchart LR" not in (root / name).read_text(encoding="utf-8"):
                errors.append(f"installed {name} requires its Mermaid diagram")
        if (root / "_docs/directory_disposition.md").read_bytes() != (root / "_docs/quorum/directory_disposition.md").read_bytes():
            errors.append("directory disposition copies require matching inventories")
        routed = run([sys.executable, str(root / "scripts/route.py"), "--shape", "S3", "--config", str(config_path)])
        if routed.returncode or not json.loads(routed.stdout or "{}").get("selected_tier"):
            errors.append(f"installed router requires a selected tier: {routed.stdout} {routed.stderr}")
        saved_bytes = config_path.read_bytes()
        repeated = run([*command, "--config", str(config_path), "--force"])
        if repeated.returncode or config_path.read_bytes() != saved_bytes or not list(root.glob("AGENTS.md.bak-*")):
            errors.append("repeat installation requires config preservation and compiled-file backups")
        custom = Path(tmp) / "custom"
        legacy = run([*cli, "--config", str(config_path), "--target", str(custom),
                      "--rules-dir", "policy", "--hooks-dir", str(Path(tmp) / "custom-hooks")])
        if legacy.returncode or not (custom / "policy/user_global.md").is_file() or not (Path(tmp) / "custom-hooks/enforce_links.py").is_file():
            errors.append(f"configured installation requires custom rules and hooks: {legacy.stdout} {legacy.stderr}")
        hooks_probe = run([sys.executable, "-c",
                           "import sys; sys.path.insert(0, sys.argv[1]); import _hook_common; "
                           "print(_hook_common.config_and_mode('git_safety')[1])",
                           str(Path(tmp) / "custom-hooks")])
        if hooks_probe.returncode or hooks_probe.stdout.strip() != "enforce":
            errors.append(f"custom hooks require working configuration access: {hooks_probe.stderr}")
        retained = Path(tmp) / "retained"
        retained.mkdir()
        (retained / "AGENTS.md").write_text("Owner-maintained router\n", encoding="utf-8")
        guarded = run([*cli, "--quickstart", "--target", str(retained)])
        if guarded.returncode == 0 or sorted(p.name for p in retained.iterdir()) != ["AGENTS.md"]:
            errors.append("existing workspace content requires preflight preservation")
        if (retained / "AGENTS.md").read_text(encoding="utf-8") != "Owner-maintained router\n":
            errors.append("existing router content requires explicit update authorization")
        empty_preview = run([*cli, "--quickstart", "--target", str(Path(tmp) / "fresh"), "--dry-run"])
        if empty_preview.returncode or (Path(tmp) / "fresh").exists():
            errors.append("fresh quickstart preview requires temporary-only output")
    return errors


def check_adapters() -> list[str]:
    import daemon_adapter
    import wake_adapter
    import worktree_adapter

    errors: list[str] = []
    line = wake_adapter.format_pidgin("T-1", "DONE", "smoke test passed", {"proof": "x.md"})
    parsed = wake_adapter.parse_pidgin(line)
    if parsed != {"task": "T-1", "status": "DONE", "payload": "smoke test passed", "meta": {"proof": "x.md"}}:
        errors.append(f"pidgin round-trip mismatch: {parsed}")
    try:
        wake_adapter.format_pidgin("T-1", "DONE", "proof validation fixture")
        errors.append("pidgin DONE requires proof validation")
    except wake_adapter.PidginError:
        pass
    services = [{"name": "svc", "kind": "daemon", "command": "python3 -m http.server 9", "restart": "always"},
                {"name": "db", "kind": "docker", "image": "postgres:16", "ports": ["5432:5432"]}]
    for kind in daemon_adapter.INSTALL_HINTS:
        rendered = daemon_adapter.render(kind, services, "workspace", "/srv/workspace")
        if not rendered:
            errors.append(f"daemon adapter {kind} requires rendered output")
    for kind in worktree_adapter.ADAPTERS:
        adapter = worktree_adapter.get_adapter(kind, repo=str(ROOT), dry_run=True)
        wt = adapter.launch(adapter.create("integrity-0"), "true")
        if not wt.commands:
            errors.append(f"worktree adapter {kind} requires command output")
    return errors


def check_hot_path() -> list[str]:
    """delegate.py end to end in a scratch repository, plus render_card.py on every example payload."""
    import evaluator

    errors: list[str] = []
    for example in sorted((SCRIPT_DIR / "examples").glob("card.*.example.json")):
        for fmt in ("markdown", "html"):
            result = run([sys.executable, "scripts/render_card.py", "--input", str(example), "--format", fmt])
            if result.returncode != 0 or "Observed at" not in result.stdout:
                errors.append(f"render_card {example.name} {fmt}: {result.stderr.strip()[:200]}")
    with tempfile.TemporaryDirectory(prefix="blueprint-hotpath-") as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        git = ["git", "-C", str(repo), "-c", "user.name=smoke", "-c", "user.email=smoke@example.com"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "a.txt").write_text("hi\n", encoding="utf-8")
        subprocess.run(git + ["add", "a.txt"], check=True)
        subprocess.run(git + ["commit", "-qm", "init"], check=True)
        config = json.loads((ROOT / "workspace.config.example.json").read_text(encoding="utf-8"))
        config["workspace_root"] = str(repo)
        config["adapters"]["worktree"] = {"kind": "subprocess",
                                          "options": {"worktrees_dir": str(repo / ".worktrees"), "branch_prefix": "swarm/"}}
        for tier in config["models"]["tiers"].values():
            tier["launch"] = "true {card}"
        cfg = Path(tmp) / "config.json"
        cfg.write_text(json.dumps(config), encoding="utf-8")
        base = [sys.executable, "scripts/delegate.py", "submit", "--config", str(cfg), "--goal", "Edit a",
                "--diff", "hi becomes hello", "--files", "a.txt", "--verify", "cat a.txt",
                "--headroom", "scripts/examples/headroom.example.json"]
        dry = run(base + ["--dry-run"])
        if not dry.stdout.startswith("SWARM_NOT_DISPATCHED reason=dry_run"):
            errors.append(f"delegate dry-run: {dry.stdout[:200]} {dry.stderr[:200]}")
        live = run(base)
        first = live.stdout.splitlines()[0] if live.stdout else ""
        if not first.startswith("SWARM_DISPATCHED id="):
            errors.append(f"delegate launch: {live.stdout[:200]} {live.stderr[:200]}")
        else:
            receipt = json.loads(live.stdout.splitlines()[1])
            parsed = evaluator.parse_card(Path(receipt["card"]).read_text(encoding="utf-8"))
            if parsed["errors"] or parsed["own"] != ["a.txt"] or parsed["verify"] != "cat a.txt":
                errors.append(f"delegate card does not parse in evaluator: {parsed}")
            if not Path(receipt["worktree"]).is_dir():
                errors.append("delegate launch created no worktree")
        again = run(base)
        if not again.stdout.startswith("SWARM_NOT_DISPATCHED reason=duplicate"):
            errors.append(f"delegate duplicate refusal: {again.stdout[:200]}")
        bad = run([a if a != "cat a.txt" else "cat a.txt; rm -rf x" for a in base])
        if not bad.stdout.startswith("SWARM_NOT_DISPATCHED reason=invalid_request"):
            errors.append(f"delegate shell metacharacter refusal: {bad.stdout[:200]}")
    return errors


def check_security_regressions() -> list[str]:
    """Exercise hostile inputs without contacting endpoints or starting services."""
    import hashlib
    from unittest.mock import patch
    import bootstrap_workspace as bootstrap
    import daemon_adapter as daemon
    import wake_adapter as wake
    import worktree_adapter as worktree
    import verify_sanitized as sanitized

    errors: list[str] = []

    def rejects(label, exception, action):
        try:
            action()
        except exception:
            return
        except Exception as exc:
            errors.append(f"{label}: unexpected {type(exc).__name__}: {exc}")
            return
        errors.append(f"{label}: hostile input accepted")

    for host in ("localhost", "google.internal", "metadata.google.internal"):
        if sanitized.scan_text("fixture", host, []):
            errors.append("sanitizer must allow public cloud metadata blocklist names")
    for suffix in ("internal", "local", "lan", "home.arpa"):
        if not sanitized.scan_text("fixture", "private-host." + suffix, []):
            errors.append(f"sanitizer must reject private host suffix {suffix}")

    for kind in daemon.INSTALL_HINTS:
        for service in ({"name": "svc", "command": "true\nExecStartPost=bad"},
                        {"name": "../escaped", "command": "true"}):
            rejects(f"daemon {kind}", ValueError, lambda: daemon.render(kind, [service]))
    for field in ("description", "command", "root", "image"):
        for control in ("\r", "\n", "\x00"):
            service = {"name": "svc", "command": "true", field: "bad" + control}
            rejects(f"daemon scalar {field}", ValueError, lambda: daemon.render("systemd", [service]))
    for prefix in ("../escape", "bad/prefix", "bad\\prefix", "bad..prefix"):
        rejects("daemon prefix", ValueError, lambda: daemon.render("launchd", [{"name": "svc", "command": "true"}], prefix))
    for service in ({"name": "svc", "image": "alpine\n    privileged: true"},
                    {"name": "svc", "image": "alpine:3", "ports": ["4318:4318\nextra"]}):
        rejects("compose injection", ValueError, lambda: daemon.render_compose([service]))
    volume = 'data:/data" # : privileged: true'
    compose = daemon.render_compose([{"name": "svc", "image": "alpine:3", "volumes": [volume]}])[1]
    if json.dumps(volume) not in compose:
        errors.append("compose volume must be JSON-quoted")
    for control in ("|", "\r", "\n", "\x00"):
        rejects("wake meta", ValueError, lambda: wake.format_pidgin("task", "ACK", "hello", {"key": "bad" + control}))
        rejects("wake payload", ValueError, lambda: wake.format_pidgin("task", "ACK", "hello" + control))
        rejects("wake task", ValueError, lambda: wake.format_pidgin("task" + control, "ACK", "hello"))
        rejects("wake parse meta", ValueError, lambda: wake.parse_meta("key:bad" + control))
    with patch.object(wake.urllib.request, "build_opener") as opener:
        for url in ("file:///canary", "http://169.254.169.254/", "https://metadata.google.internal/",
                    "https://user:pass@example.com/", "https://example.test/\n", "http://localhost/"):
            rejects("wake URL", ValueError, lambda: wake._post_json(url, {}))
        if opener.called:
            errors.append("invalid URL reached network opener")
    rejects("wake redirect", ValueError, lambda: wake._NoRedirect().redirect_request(None, None, 302, "", {}, "http://169.254.169.254/"))
    with patch.object(wake.platform, "system", return_value="Darwin"), patch.object(wake.subprocess, "run") as notify:
        line = 'notification "quote" and trailing slash' + chr(92)
        wake.OsNotifyAdapter().deliver(line)
        argv = notify.call_args.args[0]
        if argv[-2:] != ["--", line] or "on run argv" not in argv[2]:
            errors.append("notification must pass text separately from AppleScript source")
    with patch.object(wake.urllib.request, "build_opener") as opener:
        opener.return_value.open.return_value.__enter__.return_value.status = 200
        wake._post_json("http://127.0.0.1/", {}, allow_loopback=True)
        if not opener.called:
            errors.append("explicit loopback HTTP must remain supported")
    for kind in worktree.ADAPTERS:
        adapter = worktree.get_adapter(kind, dry_run=True)
        for name in ("../escape", "-flag", "a/b", "a\\b"):
            rejects(f"worktree {kind}", ValueError, lambda: adapter.create(name))
        rejects("worktree base", ValueError, lambda: adapter.create("valid", "HEAD\nother"))
        rejects("worktree remove", ValueError, lambda: adapter.remove(worktree.Worktree("valid", "/outside", "valid")))

    with tempfile.TemporaryDirectory(prefix="blueprint-security-") as tmp:
        root = Path(tmp).resolve()
        victim = root / "victim"
        victim.write_text("canary", encoding="utf-8")
        with patch.object(wake.socket, "socket", side_effect=AssertionError("must reject before bind")):
            rejects("socket regular file", RuntimeError, lambda: wake.UnixSocketAdapter({"socket_path": str(victim)}).serve())
        if victim.read_text(encoding="utf-8") != "canary":
            errors.append("socket rejection changed the regular file")
        discovery = root / "discovery"
        discovery.mkdir()
        hostile = discovery / "project`<tag>|name"
        hostile.mkdir()
        (hostile / "package.json").write_text("{}", encoding="utf-8")
        inventory = bootstrap.discover(discovery)
        if inventory["projects"][0]["path"] != "project__tag__name":
            errors.append("discovery must sanitize project names")
        (hostile / ".git").symlink_to(root / "absent-git")
        with patch.object(bootstrap.subprocess, "run") as git:
            if bootstrap.git_output(hostile, "status") or git.called:
                errors.append("discovery must skip symlinked Git metadata")
        with patch.object(bootstrap.subprocess, "run") as git:
            git.return_value.returncode = 0
            git.return_value.stdout = ""
            bootstrap.git_output(discovery, "status")
            argv = git.call_args.args[0]
            if "protocol.file.allow=never" not in argv or "core.fsmonitor=false" not in argv:
                errors.append("discovery Git commands require isolated metadata options")
        link = root / "link"
        link.symlink_to(victim)
        rejects("bootstrap file symlink", SystemExit, lambda: bootstrap.write(root, "link", "bad", True, []))
        rejects("daemon output symlink", ValueError, lambda: daemon.write_output(root, "link", "bad"))
        rejects("JSONL symlink", ValueError, lambda: wake.JsonlAdapter({"path": str(link)}))
        dangling = root / "dangling"
        dangling.symlink_to(root / "absent")
        rejects("bootstrap dangling symlink", SystemExit, lambda: bootstrap.write(root, "dangling", "bad", True, []))
        parent = root / "linked-parent"
        parent.symlink_to(root, target_is_directory=True)
        rejects("bootstrap parent symlink", SystemExit, lambda: bootstrap.write(parent, "escape", "bad", True, []))
        rejects("JSONL traversal", ValueError, lambda: wake.JsonlAdapter({"path": str(root / "child/../escape")}))
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(root)}):
            socket_path = Path(wake.default_socket_path())
            if socket_path.parent.stat().st_mode & 0o777 != 0o700:
                errors.append("default socket directory permissions must be 0700")
        target = root / "workspace"
        target.mkdir()
        (target / "AGENTS.md").symlink_to(victim)
        result = run([sys.executable, "scripts/bootstrap_workspace.py", "--quickstart", "--target", str(target), "--force"])
        if result.returncode == 0 or "refusing to write through symlink" not in result.stderr:
            errors.append("bootstrap CLI must reject target symlinks during preflight")
        if victim.read_text(encoding="utf-8") != "canary" or sorted(p.name for p in target.iterdir()) != ["AGENTS.md"]:
            errors.append("bootstrap preflight must preserve target and symlink destination")
        config = json.loads((ROOT / "workspace.config.example.json").read_text(encoding="utf-8"))
        config["install_paths"] = {"hooks": str(root / "external-hooks")}
        config_file = root / "config.json"
        config_file.write_text(json.dumps(config), encoding="utf-8")
        planted = root / "planted"
        planted.mkdir()
        (planted / "workspace.config.json").write_text(json.dumps(config), encoding="utf-8")
        result = run([sys.executable, "scripts/bootstrap_workspace.py", "--quickstart", "--target", str(planted)])
        if result.returncode == 0 or sorted(p.name for p in planted.iterdir()) != ["workspace.config.json"]:
            errors.append("quickstart must require explicit trust for existing configuration")
        target = root / "fresh"
        cli = [sys.executable, "scripts/bootstrap_workspace.py", "--config", str(config_file), "--target", str(target)]
        result = run(cli)
        if result.returncode == 0 or target.exists():
            errors.append("configured external hooks must require opt-in before writes")
        result = run([*cli, "--allow-external-install-paths"])
        if result.returncode:
            errors.append(f"external hooks opt-in failed: {result.stderr}")
        else:
            hooks = root / "external-hooks"
            digest = hashlib.sha256((target / "scripts/config_loader.py").read_bytes()).hexdigest()
            if (hooks / ".config_loader.sha256").read_text().strip() != digest:
                errors.append("external hook loader digest mismatch")
            if (hooks / ".workspace-root").stat().st_mode & 0o777 != 0o644:
                errors.append("external hook pointer permissions must be 0644")
        if "&lt;" not in bootstrap.md_table(["Name"], [["<tag>`"]]) or "&#96;" not in bootstrap.md_table(["Name"], [["<tag>`"]]):
            errors.append("Markdown table must escape markup")
    for suffix in (".py", ".md", ".json"):
        for path in files(suffix):
            if chr(0x2014) in path.read_text(encoding="utf-8"):
                errors.append(f"Unicode punctuation in {path.relative_to(ROOT)}")
    return errors


def main() -> int:
    failures: list[str] = []
    report: list[str] = []

    errs = check_required(); failures += errs
    report.append(f"required files: {len(REQUIRED) - len(errs)}/{len(REQUIRED)} present")
    n, errs = check_links(); failures += errs
    report.append(f"relative markdown links: {n} checked, {len(errs)} broken")
    n, errs = check_json(); failures += errs
    report.append(f"json files: {n} parsed, {len(errs)} invalid")
    n, errs = check_python(); failures += errs
    report.append(f"python files: {n} compiled, {len(errs)} failed")
    errs = check_routing(); failures += errs
    report.append(f"routing docs and router: {'ok' if not errs else 'FAIL'}")
    errs = check_bootstrap(); failures += errs
    report.append(f"bootstrap dry-run: {'ok' if not errs else 'FAIL'}")
    errs = check_quickstart(); failures += errs
    report.append(f"quickstart discovery, dry-run, install and compatibility: {'ok' if not errs else 'FAIL'}")
    errs = check_adapters(); failures += errs
    report.append(f"adapters smoke: {'ok' if not errs else 'FAIL'}")

    errs = check_hot_path(); failures += errs
    report.append(f"hot path (delegate.py, render_card.py): {'ok' if not errs else 'FAIL'}")

    errs = check_security_regressions(); failures += errs
    report.append(f"security regressions: {'ok' if not errs else 'FAIL'}")

    for line in report:
        print(f"  {line}")
    for line in failures:
        print(f"FAIL {line}")
    if failures:
        print(f"FAIL blueprint integrity: {len(failures)} problem(s)")
        return 1
    print("OK blueprint integrity: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
