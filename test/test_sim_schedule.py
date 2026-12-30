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
        lead = rng.choice((0, 0, 60, 106, 180))  # a case's signal_lead
        name, start = scheduler.next_start(now, lead=lead)
        assert start >= now
        # Posting takes a moment; the cooldown counts from when it finished.
        done_posting = start + rng.uniform(0, 5)
        if name in posted:
            assert start >= posted[name] + COOLDOWN_SECONDS + lead
        scheduler.record(name, done_posting)
        posted[name] = done_posting
        starts.append((start, lead))
        now = done_posting + rng.uniform(0, 600)  # the incident's own duration
    # Each start clears the previous one by the new incident's lead plus a
    # second, so its first breach is after the previous incident's last.
    assert all(b - a >= lead + MIN_SPACING_SECONDS
               for (a, _), (b, lead) in zip(starts, starts[1:], strict=False))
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
    with pytest.raises(KeyError):
        Scheduler(["a"]).start_time("b", 0.0)
    with pytest.raises(ValueError):
        Scheduler(["a"]).start_time("a", 0.0, lead=-1)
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
    assert capsys.readouterr().out


def test_plan_counts_the_exact_mix_and_previews_distinct_clusters():
    from collections import Counter

    from sim.night_shift import PLAN_PREVIEW, build_plan, table_rows
    from sim.recipes import CLARITIES, SHAPES, make_incident, night_mix

    plan = build_plan(seed=3, incidents=40, hours=1, clusters=24)
    assert plan.counts == Counter(night_mix(40, 3))
    assert sum(plan.counts.values()) == 40
    assert len(plan.fleet) == 24
    assert plan.ceiling == Scheduler([c.name for c in plan.fleet]).ceiling(1)
    # Back to back, each incident takes the cluster idle longest: the first
    # ten, with 24 clusters free, are on ten different clusters.
    assert [n for n, *_ in plan.preview] == list(range(PLAN_PREVIEW))
    clusters = [name for _, name, *_ in plan.preview]
    assert len(set(clusters)) == PLAN_PREVIEW, clusters
    assert [(shape, clarity) for _, _, shape, clarity, _ in plan.preview] == night_mix(40, 3)[:PLAN_PREVIEW]
    by_name = {c.name: c for c in plan.fleet}
    for n, name, shape, clarity, scored in plan.preview:
        incident = make_incident(n, 3, by_name[name], shape, clarity)
        assert scored == incident.case.answer_key["scored_service"]
    # The printed table is these rows: every shape, a count per clarity.
    rows = table_rows(plan)
    assert [shape for shape, _ in rows] == list(SHAPES)
    for shape, row in rows:
        assert row == [plan.counts.get((shape, c), 0) for c in CLARITIES]
    assert sum(sum(row) for _, row in rows) == 40


@pytest.mark.parametrize("argv", [["plan", "--incidents", "0"], ["plan", "--hours", "0"],
                                  ["plan", "--clusters", "0"], ["plan", "--clusters", "99"]])
def test_plan_refuses_bad_arguments(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    assert argv[1].strip("-") in capsys.readouterr().err.splitlines()[-1]


def test_start_clears_the_previous_start_by_the_next_incidents_lead():
    scheduler = Scheduler(["a", "b"])
    scheduler.record("a", 100.0)
    assert scheduler.next_cluster() == "b"
    assert scheduler.start_time("b", 100.0, lead=106) == 100.0 + 106 + MIN_SPACING_SECONDS
    # Later than that already: now wins.
    assert scheduler.start_time("b", 500.0, lead=106) == 500.0
    # Recording an earlier time never moves a cluster's last change, nor the
    # last start, back.
    late = Scheduler(["x", "y"])
    late.record("x", 500.0)
    late.record("x", 100.0)
    assert late.start_time("x", 0.0) == 500.0 + COOLDOWN_SECONDS
    assert late.start_time("y", 0.0) == 500.0 + MIN_SPACING_SECONDS
    # On its own cluster the cooldown counts the lead too.
    assert scheduler.start_time("a", 100.0, lead=106) == 100.0 + COOLDOWN_SECONDS + 106
    # The first start of a night waits for nothing.
    assert Scheduler(["a"]).start_time("a", 7.0, lead=180) == 7.0


async def _run_night(incidents, fleet, tmp_path):
    """Drive ``incidents`` one after another as a night does: one core, one
    correlate and respond, each started where the scheduler says. Returns,
    per incident, its result and the snapshots new to it."""
    from datetime import UTC, datetime, timedelta

    import yaml
    from nthlayer_core import server
    from nthlayer_core.catalogue import ManifestCatalogue
    from nthlayer_core.store import Store

    import eval.harness as harness
    from eval.cases import signal_lead
    from eval.harness import CORE_URL, RunConfig, RunResult, _InProcessClient
    from sim.fleet import manifest as fleet_manifest

    specs = tmp_path / "specs"
    specs.mkdir()
    for incident in incidents:
        for service in incident.case.topology:
            (specs / f"{service['name']}.yaml").write_text(
                yaml.safe_dump(fleet_manifest(service), sort_keys=False))
    catalogue = ManifestCatalogue(specs)
    # Core skips a manifest it refuses, with a warning: every one must load.
    assert sorted(catalogue.load()) == sorted(
        {s["name"] for i in incidents for s in i.case.topology})
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    server.set_catalogue(catalogue)
    runs = []
    try:
        client = _InProcessClient(base_url=CORE_URL)
        config = RunConfig(model="stub-model")
        correlate = harness.correlate_module(config, client)
        respond = harness.respond_module(config, client)
        scheduler = Scheduler([c.name for c in fleet])
        base = datetime.now(UTC) - timedelta(hours=3)
        now = 0.0
        for n, incident in enumerate(incidents):
            assert scheduler.next_cluster() == incident.cluster
            now = scheduler.start_time(incident.cluster, now, lead=signal_lead(incident.case))
            result = RunResult(case_id=incident.case.id, run_index=n)
            known = await harness.snapshot_ids(client)
            await harness.post_signals(incident.case, client, random.Random(n), result,
                                       now=base + timedelta(seconds=now))
            await harness.drive(incident.case, config, client, result, correlate=correlate,
                                respond=respond, known_snapshot_ids=known)
            scheduler.record(incident.cluster, now)
            assert result.stage_error is None, result.stage_error
            new = [s for s in await harness._snapshots(client) if s["id"] not in known]
            runs.append((result, new))
    finally:
        server.set_catalogue(None)
        server.set_store(None)
        store.close()
    return runs


def _service(snapshot):
    return (snapshot.get("data") or {}).get("domain", {}).get("service")


# A cascade's first (dependency) breach is ``signal_lead`` seconds before its
# start. Spaced only a second after the previous incident, it fell at or before
# correlate's cursor, which the previous incident left at its last breach, and
# correlate skipped it: no dependency snapshot. The scheduler's spacing is what
# keeps it, on one core with one correlate and respond, as a night runs.
async def test_scheduled_cascade_after_another_incident_keeps_its_dependency_breach(
        monkeypatch, tmp_path):
    from eval.cases import signal_lead
    from sim.fleet import build_fleet
    from sim.recipes import make_incident

    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    fleet = build_fleet(1, 2)
    first = make_incident(0, 1, fleet[0], "own-deploy", "clear")
    cascade = make_incident(1, 1, fleet[1], "cascade", "clear")
    dependency, = [s["service"] for s in cascade.case.signals
                   if s["kind"] == "slo_breach" and s["at"] == 0]
    assert signal_lead(cascade.case) > MIN_SPACING_SECONDS  # the case the old rule lost

    runs = await _run_night([first, cascade], fleet, tmp_path)
    services = {_service(s) for s in runs[1][1]}
    assert dependency in services, services
    assert cascade.case.answer_key["scored_service"] in services


# The same lead reaches back on its own cluster: the dependency's window opens
# lookback before the dependency breach, ``lead`` seconds before the start. A
# contested incident leaves a change 30 s before its first breach, so a
# cascade with a lead of 150 s or more, started at the bare cooldown, would
# find that change. The cluster's cooldown counts the lead too.
async def test_cascade_on_the_same_cluster_never_sees_the_previous_incidents_changes(
        monkeypatch, tmp_path):
    from eval.cases import signal_lead
    from sim.fleet import build_fleet
    from sim.recipes import make_incident

    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    fleet = build_fleet(1, 1)
    first = make_incident(142, 1, fleet[0], "dependency-config", "contested")
    cascade = make_incident(2, 1, fleet[0], "cascade", "clear")
    # The shapes that make the overlap: a change 30 s before T, a long lead.
    assert max(s["at"] for s in first.case.signals if s["kind"] == "change") - signal_lead(first.case) >= -30
    assert signal_lead(cascade.case) >= 150

    runs = await _run_night([first, cascade], fleet, tmp_path)
    first_ids = set(runs[0][0].change_ids.values())
    assert not first_ids & set(runs[1][0].change_ids.values())  # no ID drawn twice
    seen = {c["id"] for s in runs[1][1]
            for c in (s.get("data") or {}).get("change_candidates") or []}
    assert seen, "the cascade's snapshots name no change at all"
    assert not seen & first_ids, seen & first_ids
