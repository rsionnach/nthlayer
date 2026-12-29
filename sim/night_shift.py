"""Night Shift CLI (opensrm-ukja: ``plan``; the run loop is opensrm-xjgb.2).

    python sim/night_shift.py plan --incidents 300 --hours 8 --seed 20261216

``plan`` prints the fleet, the night's mix of shapes and clarities and the
first incidents' clusters, with no model call and no core.

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "CLI".
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

# Run as a script from anywhere: the repo root holds eval/ and sim/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.cases import signal_lead  # noqa: E402
from sim.fleet import DEFAULT_CLUSTERS, Cluster, build_fleet  # noqa: E402
from sim.recipes import CLARITIES, SHAPES, make_incident, night_mix  # noqa: E402
from sim.schedule import COOLDOWN_SECONDS, Scheduler  # noqa: E402

DEFAULT_SEED = 20261216
PLAN_PREVIEW = 10


class PreviewRow(NamedTuple):
    """One of the first incidents, run back to back."""
    n: int
    cluster: str
    shape: str
    clarity: str
    scored: str


@dataclass(frozen=True)
class Plan:
    """What ``plan`` prints, as data: the fleet, the ceiling, the exact mix
    and the first incidents' clusters."""
    fleet: list[Cluster]
    ceiling: int
    counts: dict[tuple[str, str], int]
    preview: list[PreviewRow]


def build_plan(seed: int, incidents: int, hours: float, clusters: int) -> Plan:
    fleet = build_fleet(seed, clusters)
    by_name = {c.name: c for c in fleet}
    scheduler = Scheduler(list(by_name))
    mix = night_mix(incidents, seed)
    # The first incidents back to back (zero duration): which cluster each takes.
    preview = []
    now = 0.0
    for n, (shape, clarity) in enumerate(mix[:PLAN_PREVIEW]):
        name = scheduler.next_cluster()
        incident = make_incident(n, seed, by_name[name], shape, clarity)
        now = scheduler.start_time(name, now, lead=signal_lead(incident.case))
        scheduler.record(name, now)
        preview.append(PreviewRow(n, name, shape, clarity,
                                  incident.case.answer_key["scored_service"]))
    return Plan(fleet=fleet, ceiling=scheduler.ceiling(hours), counts=dict(Counter(mix)),
                preview=preview)


def table_rows(plan: Plan) -> list[tuple[str, list[int]]]:
    """The mix table ``plan`` prints: per shape, its count per clarity."""
    return [(shape, [plan.counts.get((shape, c), 0) for c in CLARITIES]) for shape in SHAPES]


def _plan(args: argparse.Namespace) -> int:
    plan = build_plan(args.seed, args.incidents, args.hours, args.clusters)
    print(f"Night Shift plan: seed {args.seed}, {args.incidents} incidents, {args.hours:g} h")
    print(f"Fleet: {len(plan.fleet)} clusters, {sum(len(c.services) for c in plan.fleet)} services; "
          f"cooldown {COOLDOWN_SECONDS} s per cluster")
    fits = "fits" if args.incidents <= plan.ceiling else "does NOT fit; the run stops at --hours"
    print(f"Ceiling: {plan.ceiling} incidents in {args.hours:g} h ({fits})")
    print()
    print(f"{'shape':<20}" + "".join(f"{c:>11}" for c in CLARITIES) + f"{'total':>8}")
    for shape, row in table_rows(plan):
        print(f"{shape:<20}" + "".join(f"{n:>11}" for n in row) + f"{sum(row):>8}")
    print()
    for n, name, shape, clarity, scored in plan.preview:
        print(f"#{n:<4} {name:<12} {shape:<18} {clarity:<10} scored {scored}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="night_shift.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="print the schedule and mix; no calls, no core")
    plan.add_argument("--incidents", type=int, default=300)
    plan.add_argument("--hours", type=float, default=8.0)
    plan.add_argument("--seed", type=int, default=DEFAULT_SEED)
    plan.add_argument("--clusters", type=int, default=DEFAULT_CLUSTERS)
    args = parser.parse_args(argv)
    if args.command == "plan":
        if args.incidents < 1:
            parser.error("--incidents must be at least 1")
        if args.hours <= 0:
            parser.error("--hours must be positive")
        try:
            return _plan(args)
        except ValueError as exc:
            parser.error(str(exc))
    return 2


if __name__ == "__main__":
    sys.exit(main())
