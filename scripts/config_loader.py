#!/usr/bin/env python3
"""Load portable workspace settings through a shared configuration contract.

Resolution order:
  1. an explicit path passed to load_config(path) or --config on any CLI;
  2. the WORKSPACE_CONFIG environment variable, accepted only when it names an
     existing regular file owned by the current user and not world-writable;
  3. <blueprint>/workspace.config.json (written by the bootstrap AI in Stage 3);
  4. <blueprint>/workspace.config.example.json (the shipped example).

`~` and `$VARS` in string values under workspace_root and adapters.*.options
are expanded in memory through expand(), preserving the saved configuration.
guardrail() raises ConfigError on an unknown mode instead of guessing, so a typo
can never silently switch a guardrail off.

    python3 scripts/config_loader.py            # print the resolved config
    python3 scripts/config_loader.py --source   # print which file was used
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
BLUEPRINT_ROOT = SCRIPT_DIR.parent
LIVE_CONFIG = BLUEPRINT_ROOT / "workspace.config.json"
EXAMPLE_CONFIG = BLUEPRINT_ROOT / "workspace.config.example.json"

REQUIRED_KEYS = ("owner", "workspace_root", "timezone", "orchestrator", "models", "adapters", "guardrails")
ADAPTER_SLOTS = ("worktree", "wake", "telemetry", "daemon", "visual")
GUARDRAIL_MODES = ("off", "shadow", "enforce")
VALID_MODES = GUARDRAIL_MODES


class ConfigError(ValueError):
    """Report the configuration fields and values required by the schema."""


def config_path(path: str | os.PathLike[str] | None = None) -> Path:
    if path:
        return Path(path).expanduser()
    env = os.environ.get("WORKSPACE_CONFIG")
    if env:
        return trusted_env_config(Path(env).expanduser())
    return LIVE_CONFIG if LIVE_CONFIG.exists() else EXAMPLE_CONFIG


def trusted_env_config(path: Path) -> Path:
    """Accept a WORKSPACE_CONFIG path only if it is a regular, user-owned, non-world-writable file."""
    try:
        info = path.stat()
    except OSError as exc:
        raise ConfigError(f"WORKSPACE_CONFIG requires an existing file: {path} ({exc.strerror})") from None
    if not stat.S_ISREG(info.st_mode):
        raise ConfigError(f"WORKSPACE_CONFIG requires a regular file: {path}")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise ConfigError(f"WORKSPACE_CONFIG requires a file owned by the current user: {path}")
    if info.st_mode & 0o002:
        raise ConfigError(f"WORKSPACE_CONFIG must not be world-writable: {path}")
    return path


def expand(value: str) -> str:
    """Expand `~` and environment variables in a path-like config string."""
    return os.path.expandvars(os.path.expanduser(value))


def validate(config: dict[str, Any]) -> list[str]:
    """Return one human-readable line per schema problem; empty means valid."""
    errors: list[str] = []
    for key in REQUIRED_KEYS:
        if key not in config:
            errors.append(f"required top-level key: {key}")
    tiers = config.get("models", {}).get("tiers", {})
    if not tiers:
        errors.append("models.tiers must declare at least one tier")
    for name, tier in tiers.items():
        for field in ("provider", "family", "model", "cli"):
            if field not in tier:
                errors.append(f"models.tiers.{name} requires {field}")
    default = config.get("models", {}).get("default_tier")
    if default and default not in tiers:
        errors.append(f"models.default_tier requires a declared tier; received {default!r}")
    adapters = config.get("adapters", {})
    for slot in ADAPTER_SLOTS:
        if slot not in adapters or "kind" not in adapters.get(slot, {}):
            errors.append(f"adapters.{slot}.kind is required")
    for rail, mode in config.get("guardrails", {}).items():
        if rail in ("delegation_only", "git_safety", "turn_budget", "link_verification") and mode not in GUARDRAIL_MODES:
            errors.append(f"guardrails.{rail} must be one of {GUARDRAIL_MODES}, got {mode!r}")
    return errors


def load_config(path: str | os.PathLike[str] | None = None, *, strict: bool = True) -> dict[str, Any]:
    """Read, validate and return the config dict, with `_source` set to its path."""
    source = config_path(path)
    if not source.exists():
        raise ConfigError(f"provide a configuration file at: {source}")
    config = json.loads(source.read_text(encoding="utf-8"))
    errors = validate(config)
    if errors and strict:
        raise ConfigError("; ".join(errors))
    config = copy.deepcopy(config)
    config["_source"] = str(source)
    return config


def workspace_root(config: dict[str, Any]) -> Path:
    return Path(expand(config["workspace_root"]))


def adapter_options(config: dict[str, Any], slot: str) -> dict[str, Any]:
    """Options for one adapter slot with path strings expanded."""
    options = dict(config.get("adapters", {}).get(slot, {}).get("options", {}))
    return {k: expand(v) if isinstance(v, str) else v for k, v in options.items()}


def guardrail(config: dict[str, Any], name: str) -> str:
    mode = config.get("guardrails", {}).get(name, "off")
    if mode not in VALID_MODES:
        raise ConfigError(f"guardrails.{name} must be one of {VALID_MODES}, got {mode!r}")
    return mode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config")
    parser.add_argument("--source", action="store_true", help="print only the resolved config path")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except (ConfigError, json.JSONDecodeError, OSError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    if args.source:
        print(config["_source"])
    else:
        print(json.dumps(config, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
