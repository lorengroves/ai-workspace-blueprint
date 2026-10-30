#!/usr/bin/env python3
"""Reference Pareto/headroom router for task cards.

Reads scripts/routing_matrix.json (the shape ladders, envelopes, maps, teams
and headroom rows) and a headroom snapshot (a live meter URL or a JSON file),
then prints one routing record:

    selected_tier, model, rejected_tier, reason_code, snapshot_at, driver,
    envelope, map, team, reviewer_tier, header

Selection follows the shape ladder, meter freshness, trust floor, runway,
weekly capacity, and configured tier cost. Covered collisions select a
reviewer from another provider family. The primary tier wins when its runway
supports the task. Eligible alternatives are ranked by capacity and cost.
A smaller envelope provides a second admission pass. Exit 2 requests refreshed
capacity; exit 3 requests an admitted pinned seat. --seat preserves the
operator's chosen tier and --why-tier records its justification.

    python3 scripts/route.py --shape S3
    python3 scripts/route.py --shape S6 --headroom scripts/examples/headroom.example.json
    python3 scripts/route.py --shape S1 --seat architect --why-tier "needs refactor judgment"
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import BLUEPRINT_ROOT, load_config  # noqa: E402

MATRIX_PATH = SCRIPT_DIR / "routing_matrix.json"
ENVELOPE_ORDER = ["E1", "E2", "E3", "E4"]
EXIT_NO_ELIGIBLE = 2
EXIT_SEAT_UNAVAILABLE = 3


def load_matrix(path: Path = MATRIX_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_snapshot(source: str | None, config: dict[str, Any]) -> dict[str, Any]:
    """Headroom snapshot from a URL, a file, or the configured example file."""
    if source is None:
        source = config.get("adapters", {}).get("telemetry", {}).get("options", {}).get("headroom_snapshot")
    if not source:
        return {"snapshot_at": None, "pools": {}}
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=5) as resp:  # noqa: S310 - operator-configured meter
            return json.loads(resp.read().decode("utf-8"))
    path = Path(source).expanduser()
    if not path.is_absolute():
        path = BLUEPRINT_ROOT / path
    return json.loads(path.read_text(encoding="utf-8"))


def tier_family(tier: str, matrix: dict[str, Any], config: dict[str, Any]) -> str:
    configured = config.get("models", {}).get("tiers", {}).get(tier, {})
    return configured.get("family") or matrix["tiers"].get(tier, {}).get("family", tier)


def tier_cost(tier: str, config: dict[str, Any]) -> float:
    return float(config.get("models", {}).get("tiers", {}).get(tier, {}).get("cost_vu", 1))


def task_hours(envelope: dict[str, Any], map_cap: int) -> float:
    return envelope["wall_min"] * map_cap / 60.0


def admit(tier: str, snapshot: dict[str, Any], need_hr: float, trust_floor: float) -> tuple[bool, str, bool, bool]:
    """(admitted, reason_if_rejected, scarce, collision_covered) for one tier."""
    pool = snapshot.get("pools", {}).get(tier)
    if not snapshot.get("pools"):
        # Shape-based routing provides the default for an empty meter configuration.
        return True, "", False, False
    if pool is None or pool.get("reading") == "none":
        return False, "no_reading", True, False
    trust = snapshot.get("trust", {}).get(tier)
    if trust is not None and trust < trust_floor:
        return False, "trust_floor", True, False
    verdict = pool.get("verdict", "clear")
    if pool.get("state", "ok") != "ok":
        verdict = "collision"  # Row 0 applies conservative admission to stale meters.
    runway = float(pool.get("runway_hr", 0.0))
    if verdict == "collision":
        if runway < 2 * need_hr:
            return False, "collision", True, False
        return True, "", False, True
    scarce = runway < 2 * need_hr
    return True, "", scarce, False


def weekly_capped_families(snapshot: dict[str, Any], matrix: dict[str, Any], config: dict[str, Any]) -> set[str]:
    capped = set()
    for tier, pool in snapshot.get("pools", {}).items():
        if float(pool.get("weekly_percent", 0)) >= 90:
            capped.add(tier_family(tier, matrix, config))
    return capped


def pick_reviewer(maker: str, matrix: dict[str, Any], config: dict[str, Any], snapshot: dict[str, Any]) -> str | None:
    maker_family = tier_family(maker, matrix, config)
    order = [matrix["reviewer_rules"]["default_reviewer"], "oracle", "architect", "builder", "reader"]
    for tier in dict.fromkeys(order):
        if tier == maker or tier not in matrix["tiers"]:
            continue
        if tier_family(tier, matrix, config) == maker_family:
            continue
        ok, _, _, _ = admit(tier, snapshot, 0.25, 0.0)
        if ok:
            return tier
    return None


def route(shape: str, *, snapshot: dict[str, Any], config: dict[str, Any], matrix: dict[str, Any],
          seat: str | None = None, why_tier: str | None = None) -> tuple[int, dict[str, Any]]:
    if shape not in matrix["shapes"]:
        raise SystemExit(f"unknown shape {shape!r}; expected one of {sorted(matrix['shapes'])}")
    row = matrix["shapes"][shape]
    envelope_id, map_id, team = row["default_envelope"], row["default_map"], row["default_team"]
    ladder = [row["primary_tier"], *row["substitute_tiers"]]
    trust_floor = float(matrix.get("trust", {}).get("trust_floor", 0.5))
    notes: list[str] = []

    if float(snapshot.get("fleet", {}).get("cost_day_ratio", 0)) > 5 and envelope_id == "E4":
        envelope_id = "E3"
        notes.append("fleet_throttle: E3 capacity selected")

    capped = weekly_capped_families(snapshot, matrix, config)
    if capped:
        uncapped = [t for t in ladder if tier_family(t, matrix, config) not in capped]
        if uncapped:
            ladder = uncapped
            notes.append(f"weekly_cap: excluded families {sorted(capped)}")

    record: dict[str, Any] = {
        "shape": shape, "team": team, "snapshot_at": snapshot.get("snapshot_at"),
        "selected_tier": None, "rejected_tier": None, "reason_code": None, "driver": "shape",
    }

    for attempt in range(2):
        envelope = matrix["envelopes"][envelope_id]
        map_cap = matrix["maps"][map_id]["cap"]
        need = task_hours(envelope, map_cap)
        verdicts = {t: admit(t, snapshot, need, trust_floor) for t in ladder}

        if seat:
            ok, why, _, covered = admit(seat, snapshot, need, trust_floor) if seat in matrix["tiers"] else (False, "unknown_tier", True, False)
            if not ok:
                record.update(reason_code="seat_unavailable", rejected_tier=seat, detail=why)
                return EXIT_SEAT_UNAVAILABLE, record
            record.update(selected_tier=seat, reason_code="manual_override", driver="seat", why_tier=why_tier)
            break

        eligible = [t for t in ladder if verdicts[t][0]]
        primary = ladder[0]
        if eligible and primary in eligible and not verdicts[primary][2]:
            record.update(selected_tier=primary, reason_code="shape_default" if primary == row["primary_tier"] else "weekly_cap")
            if primary != row["primary_tier"]:
                record.update(rejected_tier=row["primary_tier"], driver="headroom")
            break
        if eligible:
            ranked = sorted(eligible, key=lambda t: (verdicts[t][2], tier_cost(t, config), ladder.index(t)))
            choice = ranked[0]
            lost = verdicts[primary][1] or ("scarce" if verdicts[primary][2] else "cost_efficient_advisor")
            reason = lost
            if primary == "oracle" and lost in ("collision", "scarce"):
                reason = "oracle_collision" if lost == "collision" else "oracle_runway"
            record.update(selected_tier=choice, rejected_tier=None if choice == primary else primary,
                          reason_code=reason, driver="headroom")
            break
        if attempt == 0 and ENVELOPE_ORDER.index(envelope_id) > 0:
            envelope_id = ENVELOPE_ORDER[ENVELOPE_ORDER.index(envelope_id) - 1]
            lower_map = f"M{max(0, int(map_id[1]) - 1)}"
            map_id = lower_map if lower_map in matrix["maps"] else map_id
            notes.append("retrying admission with a smaller envelope")
            continue
        record.update(reason_code="no_eligible_tier", rejected_tier=ladder[0], envelope=envelope_id, map=map_id, notes=notes)
        return EXIT_NO_ELIGIBLE, record

    maker = record["selected_tier"]
    record["model"] = config.get("models", {}).get("tiers", {}).get(maker, {}).get("model")
    record["envelope"], record["map"] = envelope_id, map_id
    covered = admit(maker, snapshot, task_hours(matrix["envelopes"][envelope_id], matrix["maps"][map_id]["cap"]), trust_floor)[3]
    record["reviewer_tier"] = None if team in ("F0",) else pick_reviewer(maker, matrix, config, snapshot)
    if covered:
        notes.append("collision covered by runway: cross-family reviewer, re-read headroom each cycle")
    record["notes"] = notes
    record["header"] = f"shape: {shape} | team: {team} | envelope: {envelope_id} | map: {map_id} | tier: {maker}"
    return 0, record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shape", required=True)
    parser.add_argument("--headroom", help="snapshot URL or JSON file; default: adapters.telemetry.options.headroom_snapshot")
    parser.add_argument("--seat", help="pin one tier and report its admission status")
    parser.add_argument("--why-tier", help="required justification when --seat is used")
    parser.add_argument("--config")
    args = parser.parse_args(argv)
    if args.seat and not args.why_tier:
        parser.error("--seat requires --why-tier")
    config = load_config(args.config)
    code, record = route(args.shape.upper(), snapshot=load_snapshot(args.headroom, config), config=config,
                         matrix=load_matrix(), seat=args.seat, why_tier=args.why_tier)
    print(json.dumps(record, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
