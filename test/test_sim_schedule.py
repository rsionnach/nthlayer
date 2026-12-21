"""Night Shift scheduler: isolation and the plan CLI (opensrm-ukja).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "Scheduling
and isolation" and "Tests" (Isolation). CI: night-shift.yml.
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from sim.night_shift import main  # noqa: E402
from sim.schedule import COOLDOWN_SECONDS, MIN_SPACING_SECONDS, Scheduler  # noqa: E402

CLUSTERS = [f"c{i:02d}" for i in range(24)]
PICKS = 1000


def test_cooldown_is_lookback_plus_skew_plus_a_minute():
    assert COOLDOWN_SECONDS == 1800 + 60 + 60


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4])
def test_no_two_incidents_on_a_cluster_inside_the_cooldown(seed):
    rng = random.Random(seed)
    clusters = CLUSTERS[: rng.randint(1, len(CLUSTERS))]
    scheduler = Scheduler(clusters)
    now, posted, starts = 0.0, {}, []
    for _ in range(PICKS):
        name, start = scheduler.next_start(now)
        assert start >= now
        # Posting takes a moment; the cooldown counts from when it finished.
        done_posting = start + rng.uniform(0, 5)
        if name in posted:
            assert start >= posted[name] + COOLDOWN_SECONDS
        scheduler.record(name, done_posting)
        posted[name] = done_posting
        starts.append(start)
        now = done_posting + rng.uniform(0, 600)  # the incident's own duration
    assert all(b - a >= MIN_SPACING_SECONDS for a, b in zip(starts, starts[1:], strict=False))
    assert len(posted) == len(clusters)  # every cluster got used


def test_idle_longest_goes_first():
    scheduler = Scheduler(["a", "b", "c"])
    order = []
    now = 0.0
    for _ in range(3):
        name, now = scheduler.next_start(now)
        scheduler.record(name, now)
        order.append(name)
    assert order == ["a", "b", "c"]  # never-used first, by name
    scheduler.record("b", 5000.0)  # b changed again later
    # a, idle longest and free since its cooldown, one second after b's start.
    assert scheduler.next_start(5000.0) == ("a", 5000.0 + MIN_SPACING_SECONDS)


def test_waits_for_the_first_cluster_to_free():
    scheduler = Scheduler(["a"])
    scheduler.record("a", 100.0)
    assert scheduler.next_start(200.0) == ("a", 100.0 + COOLDOWN_SECONDS)


def test_starts_are_a_second_apart_across_clusters():
    scheduler = Scheduler(["a", "b"])
    scheduler.record("a", 10.25)
    assert scheduler.next_start(10.5) == ("b", 10.25 + MIN_SPACING_SECONDS)


def test_bad_inputs_are_refused():
    with pytest.raises(ValueError):
        Scheduler([])
    with pytest.raises(ValueError):
        Scheduler(["a", "a"])
    with pytest.raises(KeyError):
        Scheduler(["a"]).record("b", 0.0)


def test_ceiling_is_clusters_times_cooldowns():
    assert Scheduler(CLUSTERS).ceiling(8) == 24 * (8 * 3600 // COOLDOWN_SECONDS + 1)
    assert Scheduler(CLUSTERS).ceiling(0) == 0


def test_plan_runs_without_core_or_model(capsys):
    assert main(["plan", "--incidents", "40", "--hours", "1", "--seed", "3"]) == 0


@pytest.mark.parametrize("argv", [["plan", "--incidents", "0"], ["plan", "--hours", "0"],
                                  ["plan", "--clusters", "0"], ["plan", "--clusters", "99"]])
def test_plan_refuses_bad_arguments(argv):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
