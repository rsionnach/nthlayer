"""Night Shift's run loop (opensrm-xjgb.2), on the canned stub or a fake model
transport: no model is called.

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "One incident",
"CLI", "Safety rails" and "Tests" (No key leak, End to end on the stub). The
core is a real nthlayer-core process over HTTP, started by the code under test.
CI: night-shift.yml, in core's environment with workers and bench.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx  # for core's API
import httpx2  # for the Anthropic SDK, which since 1.0 refuses an httpx client
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import instructor  # noqa: E402
from anthropic import Anthropic  # noqa: E402
from nthlayer_bench.sre import decision_lease  # noqa: E402
from nthlayer_bench.sre.remediation_reject import (  # noqa: E402
    build_reject_override,
    load_reject_target,
    reject_once,
)
from nthlayer_bench.sre.track_record import Decision as Recorded  # noqa: E402
from nthlayer_bench.sre.track_record import fetch_track_record  # noqa: E402
from nthlayer_common import llm_structured  # noqa: E402
from nthlayer_common.api_client import CoreAPIClient  # noqa: E402
from nthlayer_common.llm_stub import is_stub_enabled  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from eval.cases import signal_lead  # noqa: E402
from sim import core_process, night_shift, run_loop, simulated_operator  # noqa: E402
from sim.core_process import Core, CoreError, core_url, launch, stop_left_over  # noqa: E402
from sim.meter import Meter  # noqa: E402
from sim.recipes import CLARITIES, SHAPES  # noqa: E402
from sim.report import Usage  # noqa: E402
from sim.schedule import COOLDOWN_SECONDS, Scheduler  # noqa: E402
from sim.simulated_operator import VERBS  # noqa: E402

SEED = 20261216
PRICE = {"input": 2.0, "output": 10.0}
VERSIONS = {"nthlayer-core": {"version": "0", "commit": None}}
# With the stub's answers (always rollback, never a change named) the decision
# table leaves the first, approves the second and rejects the third.
MIX = [("own-deploy", "clear"), ("own-deploy", "contested"), ("no-cause", "absent")]


def make_run(run_dir: Path, mix=MIX, **changed) -> Path:
    settings = run_loop.Settings(**{
        "incidents": len(mix), "hours": 1.0, "max_usd": 40.0, "max_tokens": None, "leave_open": 0,
        "seed": SEED, "clusters": 6, "model": night_shift.DEFAULT_MODEL, "stub": True, "price": PRICE,
        **changed})
    run_loop.create_run(run_dir, settings, VERSIONS)
    return run_dir


@asynccontextmanager
async def session(run_dir: Path, *, mix=MIX, client=CoreAPIClient):
    """A core on the run, and the night on it, as ``night_shift.py`` makes them."""
    core = launch(run_dir)
    try:
        core.wait_ready()
        async with client(base_url=core.url) as api:
            night = run_loop.Night(run_dir, api, core.alive, say=lambda line: None)
            night.mix = list(mix)
            night.core = core
            yield night
    finally:
        core.stop()


def rows(run_dir: Path, query: str) -> list[tuple]:
    """Read from core's store itself."""
    with sqlite3.connect(run_dir / "core.db") as db:
        return db.execute(query).fetchall()


def breaches(run_dir: Path) -> int:
    """The breaches core was sent. Each has a fresh ID, so one posted twice shows."""
    return rows(run_dir, "SELECT COUNT(*) FROM assessments WHERE kind = 'slo_status'")[0][0]


@pytest.fixture(autouse=True)
def _stub(monkeypatch):
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")


# -- one night --------------------------------------------------------------------

async def test_a_night_runs_decides_and_reports(tmp_path):
    run_dir = make_run(tmp_path / "run")
    async with session(run_dir) as night:
        assert await night.run() == run_loop.ALL_RAN
        track = await fetch_track_record(night.client)
        report = night.write_report(run_loop.ALL_RAN)
    assert [r["n"] for r in report["incidents"]] == [0, 1, 2]
    assert [d["verb"] for r in report["incidents"] for d in r["decisions"]] == [
        "leave", "approve", "reject"]
    assert Counter(p.decision for p in track.proposals) == {
        Recorded.WAITING: 1, Recorded.APPROVED: 1, Recorded.REJECTED: 1}
    assert report["failures"]["foreign_changes"] == []
    assert report["failures"]["isolation_checked"] == 3
    assert json.loads((run_dir / "report.json").read_text()) == report
    assert (run_dir / "report.md").stat().st_size
    saved = json.loads((run_dir / "incidents" / "1.json").read_text())
    assert {k: saved[k] for k in ("status", "n", "seed", "shape", "clarity")} == {
        "status": "done", "n": 1, "seed": SEED, "shape": "own-deploy", "clarity": "contested"}
    assert saved["result"]["case_id"] == saved["case"]["id"]
    assert {k: report["header"][k] for k in ("run_id", "seed", "model", "planned")} == {
        "run_id": "run", "seed": SEED, "model": night_shift.DEFAULT_MODEL, "planned": 3}


async def test_what_the_modules_remember_outlives_the_session(tmp_path):
    run_dir = make_run(tmp_path / "run")

    async def remembered(night):
        return {"correlate": await night.correlate.get_state(),
                "respond": await night.respond.get_state()}

    async with session(run_dir) as night:
        nothing = await remembered(night)
        await night.run()
        saved = await remembered(night)
    assert all(saved[module] != nothing[module] for module in saved)
    async with session(run_dir) as night:
        assert await remembered(night) == nothing
        await night.run()
        assert await remembered(night) == saved


async def test_leave_open_keeps_the_latest_decidable_ones(tmp_path):
    decidable = ("no-cause", "absent")
    mix = [decidable, decidable, ("own-deploy", "clear")]
    run_dir = make_run(tmp_path / "run", mix, leave_open=1)
    async with session(run_dir, mix=mix) as night:
        await night.run()
        report = night.write_report("x")
        waiting = {f"case-{p.incident_id}" for p in (await fetch_track_record(night.client)).proposals
                   if p.decision is Recorded.WAITING}
    decisions = [d for r in report["incidents"] for d in r["decisions"]]
    # Incident 2 is the operator's own leave: it takes nobody's place.
    assert [(d["verb"], d["held"]) for d in decisions] == [
        ("reject", False), ("leave", True), ("leave", False)]
    assert waiting == {decisions[1]["case_id"], decisions[2]["case_id"]}


async def test_what_a_person_decided_while_the_run_was_stopped_stands(tmp_path):
    """In the Bench, on the one held back, which a resume then goes on to."""
    decidable = ("own-deploy", "contested")
    mix = [decidable, decidable]
    run_dir = make_run(tmp_path / "run", mix, leave_open=1)
    async with session(run_dir, mix=mix) as night:
        await night._run_incident(night._incident(0, night.scheduler.next_cluster()))
        case_id = night.write_report("x")["incidents"][0]["decisions"][0]["case_id"]
        target = await load_reject_target(night.client, case_id)
        await reject_once(night.client, target, build_reject_override(
            target, "", now=datetime.now(UTC), reviewer="person"))
    async with session(run_dir, mix=mix) as night:
        assert await night.run() == run_loop.ALL_RAN
        report = night.write_report("x")
        track = await fetch_track_record(night.client)
    assert Counter((p.decision, p.reviewer) for p in track.proposals) == {
        (Recorded.REJECTED, "person"): 1, (Recorded.WAITING, None): 1}
    assert [(d["verb"], d["held"], d["not_recorded"]) for r in report["incidents"]
            for d in r["decisions"]] == [("leave", True, None)] * 2


async def test_a_person_s_decision_on_one_of_a_cascade_s_two_leaves_the_other(tmp_path):
    mix = [("cascade", "contested"), ("own-deploy", "contested")]
    run_dir = make_run(tmp_path / "run", mix, leave_open=1)
    async with session(run_dir, mix=mix) as night:
        await night._run_incident(night._incident(0, night.scheduler.next_cluster()))
        first, _ = night.write_report("x")["incidents"][0]["decisions"]
        target = await load_reject_target(night.client, first["case_id"])
        await reject_once(night.client, target, build_reject_override(
            target, "", now=datetime.now(UTC), reviewer="person"))
        assert await night.run() == run_loop.ALL_RAN
        cascade = night.write_report("x")["incidents"][0]
    assert [(d["verb"], d["held"]) for d in cascade["decisions"]] == [
        ("leave", True), ("approve", False)]


async def test_every_incident_a_cascade_opens_is_decided(tmp_path):
    """Respond opens one for the breach and one for the dependency's."""
    mix = [("cascade", "contested")]
    run_dir = make_run(tmp_path / "run", mix)
    async with session(run_dir, mix=mix) as night:
        await night.run()
        (incident,) = night.write_report("x")["incidents"]
        track = await fetch_track_record(night.client)
    assert [d["verb"] for d in incident["decisions"]] == ["approve", "approve"]
    assert [p.decision for p in track.proposals] == [Recorded.APPROVED] * 2


async def test_nothing_in_core_tells_what_was_injected(tmp_path):
    """The design's "No key leak", on a night where nothing is decided: a
    decision's reason names the fault, and comes after the pipeline is done."""
    mix = [("own-deploy", "clear"), ("dependency-config", "contested"), ("dependency-flag", "clear"),
           ("out-of-reach", "absent"), ("no-cause", "absent"), ("ai-quality", "contested")]
    run_dir = make_run(tmp_path / "run", mix, leave_open=99)
    async with session(run_dir, mix=mix) as night:
        await night.run()
    tables = [t for (t,) in rows(run_dir, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    stored = " ".join(str(row) for t in tables for row in rows(run_dir, f'SELECT * FROM "{t}"'))
    changes = [c for (c,) in rows(run_dir, "SELECT id FROM changes")]
    assert len(changes) > len(mix) and all(c in stored for c in changes)  # it was read
    refs = {s["ref"] for n in range(len(mix)) for s in
            json.loads((run_dir / "incidents" / f"{n}.json").read_text())["case"]["signals"]
            if "ref" in s}
    assert len(refs) >= 3
    words = [*refs, *SHAPES, *CLARITIES, "night-000", "nthlayer-sim", str(SEED), "Night Shift"]
    assert [w for w in words if re.search(rf"\b{re.escape(w)}\b", stored)] == []


# -- killed and resumed -----------------------------------------------------------

class Killed(BaseException):
    """Stands for SIGKILL: no ``except Exception`` sees it."""


class Killer:
    """Ends the night before its ``step``th write, to core or to disk, while
    incident 1 or 2 is run. Each kind of write is a place a kill can fall."""

    def __init__(self, step: int) -> None:
        self.step = step
        self.phase = None  # what the run had saved when it was killed
        self.night = None

    def write(self) -> None:
        if self.night is None or self.night.state["done"] == 0:
            return
        if self.step == 0:
            state = run_loop.read_state(self.night.run_dir)
            self.phase = (state["done"], (state["current"] or {}).get("phase"))
            raise Killed
        self.step -= 1


async def _killed_night(run_dir: Path, killers: dict, step: int, leave_open: int) -> Killer | None:
    """A night killed at ``step`` and resumed; None when it ended before that."""
    make_run(run_dir, leave_open=leave_open)
    killer = killers[run_dir] = Killer(step)

    class Client(CoreAPIClient):
        async def _request(self, method, path, **kwargs):
            if method != "GET":
                killer.write()
            return await super()._request(method, path, **kwargs)

    async with session(run_dir, client=Client) as night:
        killer.night = night
        try:
            await night.run()
            return None
        except Killed:
            pass
    del killers[run_dir]
    async with session(run_dir) as night:
        assert await night.run() == run_loop.ALL_RAN
        killer.track = await fetch_track_record(night.client)
        night.write_report("x")
    return killer


def _outcome(run_dir: Path) -> list[dict]:
    """What a night came to, without what differs from run to run."""
    records = json.loads((run_dir / "report.json").read_text())["incidents"]
    return [{**{k: r[k] for k in ("n", "cluster", "shape", "clarity", "scored_service", "score",
                                  "failure", "foreign_changes")},
             "decisions": [{k: d[k] for k in ("situation", "verb", "held", "action", "service",
                                              "not_recorded")} for d in r["decisions"]]}
            for r in records]


@pytest.mark.parametrize("leave_open", [0, 1])
async def test_a_night_killed_before_any_write_is_finished_by_a_resume(
        tmp_path, monkeypatch, leave_open):
    """Killed before each write of incidents 1 (approved) and 2 (rejected, or
    held back) in turn, the night comes to what one left alone does. The
    exception is an incident killed while its signals were posted: it is
    reported as failed, and takes no place among those held back."""
    make_run(tmp_path / "whole", leave_open=leave_open)
    async with session(tmp_path / "whole") as night:
        await night.run()
        night.write_report("x")
    whole = _outcome(tmp_path / "whole")
    last = {0: "reject", 1: "leave"}[leave_open]
    assert [d["verb"] for r in whole for d in r["decisions"]] == ["leave", "approve", last]

    killers = {}
    real_write = run_loop._write_json

    def write_json(path, value):
        for run_dir, killer in killers.items():
            if path.is_relative_to(run_dir):
                killer.write()
        real_write(path, value)

    monkeypatch.setattr(run_loop, "_write_json", write_json)
    phases, step, at_once = Counter(), 0, 8
    while True:
        dirs = [tmp_path / f"step-{step + i}" for i in range(at_once)]
        ran = await asyncio.gather(*(_killed_night(d, killers, step + i, leave_open) for i, d in enumerate(dirs)))
        for run_dir, killer in zip(dirs, ran, strict=True):
            if killer is None:
                continue
            phases[killer.phase] += 1
            got, (n, phase) = _outcome(run_dir), killer.phase
            decided = Counter(p.decision for p in killer.track.proposals)
            if phase == "started":
                assert got[n]["failure"], run_dir
                assert {d["verb"] for d in got[n]["decisions"]} <= {"leave"}, run_dir
                assert not got[n]["foreign_changes"], run_dir
                del got[n]
                others = whole[:n] + whole[n + 1:]
                if (n, leave_open) == (2, 1):  # so 1 is the latest, and stays held back
                    others[1] = {**whole[1], "decisions": [
                        {**d, "verb": "leave", "held": True} for d in whole[1]["decisions"]]}
                assert got == others, run_dir
                assert breaches(run_dir) in (2, 3), run_dir
            else:
                assert got == whole, run_dir
                assert decided == Counter({Recorded.WAITING: 1 + leave_open, Recorded.APPROVED: 1,
                                           Recorded.REJECTED: 1 - leave_open}), run_dir
                assert breaches(run_dir) == 3, run_dir
            assert len(json.loads((run_dir / "report.json").read_text())["incidents"]) == 3, run_dir
        if None in ran:
            break
        step += at_once
    assert set(phases) == {(0, "driven"), *(
        (n, phase) for n in (1, 2) for phase in (None, "started", "posted", "driven")), (3, None)}


@pytest.mark.parametrize(("n", "decided"), [(1, "approve"), (2, "reject")])
async def test_a_night_killed_holding_the_decision_lease_is_finished_by_a_resume(
        tmp_path, monkeypatch, n, decided):
    """Killed after the lease and before the write. The resume is another
    process, so another holder: it waits for the lease to end, and then decides."""
    run_dir = make_run(tmp_path / "run")
    killed = decision_lease.HOLDER

    class Dying(CoreAPIClient):
        dead = False

        async def _request(self, method, path, **kwargs):
            current = night.state["current"] or {}
            deciding = path == "/verdicts" or path.endswith("/override")
            if (current.get("n"), current.get("phase")) == (n, "driven") and method == "POST" and deciding:
                self.dead = True
            if self.dead:  # the lease is not given back either
                raise Killed
            return await super()._request(method, path, **kwargs)

    async with session(run_dir, client=Dying) as night:
        with pytest.raises(Killed):
            await night.run()

    monkeypatch.setattr(decision_lease, "HOLDER", "the-resume")
    monkeypatch.setattr(simulated_operator, "LOOK_AGAIN_SECONDS", 0.05)
    met = []

    class Resumed(CoreAPIClient):
        async def acquire_named_lease(self, name, holder, ttl_seconds):
            answer = await super().acquire_named_lease(name, holder, ttl_seconds)
            if answer.status_code == 409:
                met.append(answer.detail["holder"])
                if len(met) == 3:  # stands for the lease running out
                    assert (await self.release_named_lease(name, killed)).ok
            return answer

    said = []
    async with session(run_dir, client=Resumed) as night:
        night.say = said.append
        assert await night.run() == run_loop.ALL_RAN
        decisions = [d for r in night.write_report("x")["incidents"] for d in r["decisions"]]
    assert met == [killed] * 3
    assert [d["not_recorded"] for d in decisions] == [None] * 3
    assert decisions[n]["verb"] == decided
    assert sum(decisions[n]["case_id"] in line for line in said) == 1  # that it waits


@pytest.mark.parametrize(("phase", "method", "failures"), [
    (None, "GET", 0), ("started", "POST", 1), ("posted", "POST", 0), ("driven", "GET", 0)])
async def test_a_core_that_dies_ends_the_session_and_a_resume_finishes(
        tmp_path, phase, method, failures):
    """The modules log a core they cannot reach and carry on, so the night
    would go on, failing every incident. Core dies in each phase of incident 1."""
    run_dir = make_run(tmp_path / "run")

    class Client(CoreAPIClient):
        async def _request(self, asked, path, **kwargs):
            self.max_retries = 0  # not to wait out the backoff
            now = (night.state["done"], (night.state["current"] or {}).get("phase"))
            if now == (1, phase) and asked == method:
                night.core.process.kill()
                night.core.process.wait()
            return await super()._request(asked, path, **kwargs)

    async with session(run_dir, client=Client) as night:
        with pytest.raises(CoreError):
            await night.run()
        assert night.write_report("x")["done"] == 1
        assert (night.state["current"] or {}).get("phase") == phase
    async with session(run_dir) as night:
        assert await night.run() == run_loop.ALL_RAN
        report = night.write_report("x")
    assert [bool(r["failure"]) for r in report["incidents"]] == [False, bool(failures), False]
    assert [d["not_recorded"] for r in report["incidents"] for d in r["decisions"]
            if d["not_recorded"]] == []


@pytest.mark.parametrize(("phase", "path", "failed", "not_recorded"), [
    ("started", "/assessments", [1], []), ("posted", "/assessments", [1], []),
    ("driven", "/verdicts", [], [1])])
async def test_a_core_that_refuses_one_incident_s_writes_costs_that_one(
        tmp_path, phase, path, failed, not_recorded):
    run_dir = make_run(tmp_path / "run")

    class Client(CoreAPIClient):
        async def _request(self, method, asked, **kwargs):
            now = (night.state["done"], (night.state["current"] or {}).get("phase"))
            if now == (1, phase) and asked == path and (method == "POST" or phase == "posted"):
                raise httpx.ReadError("refused by the test")
            return await super()._request(method, asked, **kwargs)

    async with session(run_dir, client=Client) as night:
        assert await night.run() == run_loop.ALL_RAN
        incidents = night.write_report("x")["incidents"]
    assert [r["n"] for r in incidents if r["failure"]] == failed
    if phase == "started":  # not what came of it: respond had nothing to open an incident on
        assert "while posting: ReadError" in incidents[1]["failure"]
    assert [r["n"] for r in incidents if any(d["not_recorded"] for d in r["decisions"])] == not_recorded


async def test_a_refused_decision_leaves_the_cascade_s_other_one_to_be_made(tmp_path):
    mix = [("cascade", "contested")]
    run_dir = make_run(tmp_path / "run", mix)
    refused = []

    class Client(CoreAPIClient):
        async def _request(self, method, path, **kwargs):
            current = night.state["current"] or {}
            if (method, path, current.get("phase")) == ("POST", "/verdicts", "driven") and not refused:
                refused.append(path)
                raise httpx.ReadError("refused by the test")
            return await super()._request(method, path, **kwargs)

    async with session(run_dir, mix=mix, client=Client) as night:
        assert await night.run() == run_loop.ALL_RAN
        (incident,) = night.write_report("x")["incidents"]
        track = await fetch_track_record(night.client)
    assert [bool(d["not_recorded"]) for d in incident["decisions"]] == [True, False]
    assert Counter(p.decision for p in track.proposals) == {Recorded.WAITING: 1, Recorded.APPROVED: 1}


async def test_an_earlier_incident_s_snapshot_never_stands_in_for_a_missing_one(
        tmp_path, monkeypatch):
    """Both are on the one AI service of the only cluster, and core refuses
    the second's breach."""
    monkeypatch.setattr(run_loop, "Scheduler", lambda names: Scheduler(names, cooldown=0))
    mix = [("ai-quality", "contested")] * 2
    run_dir = make_run(tmp_path / "run", mix, clusters=1)

    class Client(CoreAPIClient):
        async def _request(self, method, path, **kwargs):
            if night.state["done"] == 1 and (method, path) == ("POST", "/assessments"):
                raise httpx.ReadError("refused by the test")
            return await super()._request(method, path, **kwargs)

    async with session(run_dir, mix=mix, client=Client) as night:
        assert await night.run() == run_loop.ALL_RAN
        first, second = night.write_report("x")["incidents"]
    assert first["scored_service"] == second["scored_service"]
    assert [bool(night._read_incident(n)["result"]["snapshot"]) for n in (0, 1)] == [True, False]
    assert not second["foreign_changes"]


def test_a_new_run_can_be_resumed_only_once_it_is_whole(tmp_path, monkeypatch):
    """Its state is what makes it a run, so that is written once, and last."""
    def files(run_dir):
        return {p.relative_to(run_dir): p.read_text() if p.is_file() else None
                for p in run_dir.rglob("*") if p.name != "state.json"}

    before_state = []
    monkeypatch.setattr(run_loop, "write_state", lambda run_dir, state: before_state.append(files(run_dir)))
    run_dir = make_run(tmp_path / "run")
    assert before_state == [files(run_dir)]
    assert {Path("manifests"), Path("incidents")} < set(before_state[0])
    with pytest.raises(night_shift.Refused):
        night_shift.find_run(tmp_path, "run")


def test_a_write_cut_short_leaves_the_state_as_it_was(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    before = run_loop.read_state(run_dir)
    real = Path.write_text

    def half(path, text, *args, **kwargs):
        real(path, text[:len(text) // 2], *args, **kwargs)
        raise Killed

    monkeypatch.setattr(Path, "write_text", half)
    with pytest.raises(Killed):
        run_loop.write_state(run_dir, {**before, "done": 2})
    assert run_loop.read_state(run_dir) == before


async def test_an_incident_that_breaks_the_pipeline_costs_that_one(tmp_path, monkeypatch):
    """Core did all it was asked, so only the exception says it broke."""
    run_dir = make_run(tmp_path / "run")
    real, took = run_loop.drive, []

    async def drive(case, *args, **kwargs):
        began = time.monotonic()
        await real(case, *args, **kwargs)
        took.append(time.monotonic() - began)
        if night.state["done"] == 1:
            raise RuntimeError("broken by the test")

    monkeypatch.setattr(run_loop, "drive", drive)
    async with session(run_dir) as night:
        assert await night.run() == run_loop.ALL_RAN
        incidents = night.write_report("x")["incidents"]
    assert [bool(r["failure"]) for r in incidents] == [False, True, False]
    assert "RuntimeError" in incidents[1]["failure"]
    assert all(r["wall_seconds"] >= t for r, t in zip(incidents, took, strict=True))


async def test_a_resume_keeps_what_first_went_wrong(tmp_path, monkeypatch):
    """And the time it took, of an incident that was run but not yet recorded."""
    run_dir = make_run(tmp_path / "run", MIX[:1])
    drives = []

    async def post_signals(*args):
        raise RuntimeError("first")

    async def drive(*args, **kwargs):
        drives.append(args)
        await asyncio.sleep(0.05)
        raise RuntimeError("second")

    async def killed(incident, result):
        raise Killed

    monkeypatch.setattr(run_loop, "post_signals", post_signals)
    monkeypatch.setattr(run_loop, "drive", drive)
    async with session(run_dir, mix=MIX[:1]) as night:
        monkeypatch.setattr(night, "_settle", killed)
        with pytest.raises(Killed):
            await night.run()
    async with session(run_dir, mix=MIX[:1]) as night:
        assert await night.run() == run_loop.ALL_RAN
        (incident,) = night.write_report("x")["incidents"]
    assert len(drives) == 1
    assert "first" in incident["failure"]
    assert incident["wall_seconds"] >= 0.05


@pytest.mark.parametrize("verbs", [("approve", "leave"), ("leave", "approve")], ids="-".join)
async def test_an_incident_with_one_decidable_proposal_is_held(tmp_path, monkeypatch, verbs):
    """A cascade opens two, and the operator may leave either."""
    mix = [("cascade", "contested")]
    run_dir = make_run(tmp_path / "run", mix, leave_open=1)
    real = run_loop.decide_all
    monkeypatch.setattr(run_loop, "decide_all", lambda incident, result: [
        replace(d, situation=next(s for s, verb in VERBS.items() if verb.value == v))
        for d, v in zip(real(incident, result), verbs, strict=True)])
    async with session(run_dir, mix=mix) as night:
        await night.run()
        assert night.state["held"] == [0]


async def test_a_core_that_answers_no_read_ends_the_session(tmp_path):
    run_dir = make_run(tmp_path / "run")

    class Client(CoreAPIClient):
        async def _request(self, method, path, **kwargs):
            raise httpx.ReadError("refused by the test")

    async with session(run_dir, client=Client) as night:
        with pytest.raises(CoreError):
            await night.run()
        assert (night.state["done"], night.state["current"]) == (0, None)


async def test_a_resume_refuses_an_incident_the_code_no_longer_generates(tmp_path):
    run_dir = make_run(tmp_path / "run", leave_open=3)
    async with session(run_dir) as night:
        await night.run()
        night.settings = night.settings.__class__(**{**night.settings.__dict__, "leave_open": 0})
        path = run_dir / "incidents" / "1.json"
        saved = json.loads(path.read_text())
        saved["case"]["answer_key"]["acceptable_actions"] = ["restart"]
        path.write_text(json.dumps(saved))
        with pytest.raises(run_loop.RunChanged, match="incident 1 "):
            await night._decide(1)
        assert (await fetch_track_record(night.client)).proposals[1].decision is Recorded.WAITING
        for phase in ("started", "posted", "driven"):
            night.state["current"] = {"n": 1, "cluster": saved["cluster"], "phase": phase,
                                      "known_snapshots": [], "change_ids": [], "failure": None,
                                      "result": saved["result"]}
            with pytest.raises(run_loop.RunChanged):
                await night.run()


async def test_bench_serves_a_run_whose_fleet_has_since_grown(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    real = run_loop.build_fleet
    monkeypatch.setattr(run_loop, "build_fleet", lambda seed, clusters: real(seed, clusters + 1))
    with night_shift.core_for(run_dir) as core:  # all that bench needs of the run
        assert core.alive()
    async with session(run_dir) as night:
        with pytest.raises(run_loop.RunChanged):
            await night.run()


async def test_a_resume_refuses_a_fleet_the_code_no_longer_generates(tmp_path, monkeypatch):
    """Core would hold no manifest for a service whose name changed. Nor does
    the new fleet hold the cluster of the incident that ran."""
    run_dir = make_run(tmp_path / "run")
    async with session(run_dir) as night:
        await night._run_incident(night._incident(0, night.scheduler.next_cluster()))
    real = run_loop.build_fleet
    monkeypatch.setattr(run_loop, "build_fleet", lambda seed, clusters: real(seed + 1, clusters))
    async with session(run_dir) as night:
        assert night.state["last_posted"].keys() - night.fleet.keys()
        with pytest.raises(run_loop.RunChanged):
            await night.run()
    assert breaches(run_dir) == 1


async def test_a_resume_refuses_a_manifest_that_changed_under_the_same_name(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    real = run_loop.manifest
    monkeypatch.setattr(run_loop, "manifest", lambda service: {**real(service), "kind": "Other"})
    async with session(run_dir) as night:
        with pytest.raises(run_loop.RunChanged):
            await night.run()
    assert breaches(run_dir) == 0


def test_the_command_reports_a_run_whose_fleet_changed(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    real = run_loop.manifest
    monkeypatch.setattr(run_loop, "manifest", lambda service: {**real(service), "kind": "Other"})
    with night_shift.core_for(run_dir) as core:
        assert night_shift._drive_night(run_dir, core) == 1
    report = json.loads((run_dir / "report.json").read_text())
    assert report["done"] == 0
    assert run_loop._START_COMMIT in report["header"]["stopped_by"]


# -- the caps ---------------------------------------------------------------------

# Anthropic's documentation, read 2026-12-29. A forced tool call is answered 400
# by these: https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools
NO_FORCED_TOOL = {"claude-fable-5-1", "claude-fable-5-2", "claude-opus-5-5", "claude-opus-5-6",
                  "claude-mythos-5-1", "claude-mythos-5-2", "claude-sonnet-5-5", "claude-sonnet-5-6"}
# and any call 404: https://platform.claude.com/docs/en/about-claude/model-deprecations
RETIRED = {"claude-sonnet-4-20250514"}


ANSWERS = {
    "SnapshotSummary": {"summary": "s", "notable_omissions": [], "confidence": 0.5},
    "TriageResponse": {"severity": 2, "blast_radius": [], "affected_slos": [], "assigned_team": "sre",
                       "reasoning": "r", "confidence": 0.8},
    "InvestigationResponse": {"hypotheses": [], "root_cause": None, "root_cause_confidence": 0.1,
                              "reasoning": "r", "confidence": 0.1},
    "CommunicationResponse": {"updates": [], "reasoning": "r", "confidence": 0.8},
    "RemediationResponse": {
        "proposed_action": "rollback", "target": "t", "risk_assessment": "low",
        "requires_human_approval": True,
        "autonomy_reduction": {"recommended": False, "target_agent": "", "reason": ""},
        "reasoning": "r", "confidence": 0.8},
}


@pytest.fixture
def model(monkeypatch):
    """Common's own Anthropic client over a fake transport: 1,000 tokens in and
    100 out per answer, or whatever ``model.answer`` is set to return. A model
    that would refuse the request refuses it here."""
    class Model:
        requests = 0

        def connect(self):
            """A client of its own, as each process makes one."""
            monkeypatch.setattr(llm_structured, "_anthropic_client", instructor.from_anthropic(Anthropic(
                api_key="not-a-key",
                http_client=httpx2.Client(transport=httpx2.MockTransport(self.handle)))))

        stop_reason = "tool_use"

        @staticmethod
        def answer(name):
            return ANSWERS[name]

        def handle(self, request):
            self.requests += 1
            asked = json.loads(request.content)
            name = asked["tools"][0]["name"]
            if asked["model"] in RETIRED:
                body = 404
            elif asked["model"] in NO_FORCED_TOOL and asked["tool_choice"]["type"] in ("any", "tool"):
                body = 400
            else:
                body = self.answer(name)
            if isinstance(body, Exception):
                raise body
            if isinstance(body, int):
                return httpx2.Response(body, json={"type": "error", "error": {
                    "type": {400: "invalid_request_error", 404: "not_found_error"}[body],
                    "message": "refused by the test"}})
            return httpx2.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": asked["model"],
                "content": [{"type": "tool_use", "id": "toolu_1", "name": name, "input": body}],
                "stop_reason": self.stop_reason, "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100}})

    fake = Model()
    monkeypatch.delenv("NTHLAYER_LLM_STUB")
    # The summary's, which the command sets before common is imported.
    monkeypatch.setattr(llm_structured, "DEFAULT_MODEL", night_shift.DEFAULT_MODEL)
    fake.connect()
    return fake


FIVE = [("no-cause", "absent")] * 5
PER_INCIDENT = 5  # calls: correlate's summary and respond's four agents


async def _capped(tmp_path, **settings):
    run_dir = make_run(tmp_path / "run", FIVE, stub=False, **settings)
    async with session(run_dir, mix=FIVE) as night:
        night.meter.install(llm_structured._get_anthropic_client())
        reason = await night.run()
        return reason, night.write_report(reason)


async def test_a_call_that_outlives_its_incident_is_in_the_report(tmp_path, model):
    """The pipeline can give up on a call whose request is still being retried."""
    run_dir = make_run(tmp_path / "run", FIVE[:1], stub=False)
    async with session(run_dir, mix=FIVE[:1]) as night:
        await night.run()
        assert night.write_report("x")["cost"]["uncounted_calls"] == 0
        night.meter._sent(None)
        assert night.write_report("x")["cost"]["uncounted_calls"] == 1


async def test_the_dollar_cap_stops_the_night_after_the_incident_that_passed_it(tmp_path, model):
    # A call is $0.003 (1,000 in at $2 and 100 out at $10 a million).
    reason, report = await _capped(tmp_path, max_usd=0.003 * (PER_INCIDENT + 1))
    assert (reason, report["done"]) == (run_loop.BY_USD, 2)
    assert model.requests == 2 * PER_INCIDENT
    assert report["incidents"][0]["usage"] == {
        "input_tokens": 5000, "output_tokens": 500, "calls": 5, "uncounted_calls": 0}
    assert report["cost"]["usd"] == pytest.approx(0.03)
    saved = json.loads((tmp_path / "run" / "incidents" / "0.json").read_text())
    assert saved["record"]["usage"] == report["incidents"][0]["usage"]


def test_the_command_counts_a_paid_night_s_calls(tmp_path, model):
    run_dir = make_run(tmp_path / "run", stub=False, incidents=9, max_usd=0.001)
    with night_shift.core_for(run_dir) as core:
        assert night_shift._drive_night(run_dir, core) == 0
    report = json.loads((run_dir / "report.json").read_text())
    assert (report["header"]["stopped_by"], report["done"]) == (run_loop.BY_USD, 1)
    assert report["cost"]["calls"] == model.requests > 0
    assert report["header"]["llm_stub"] is False


def test_a_resumed_paid_night_counts_its_calls_to_the_cap(tmp_path, model, monkeypatch):
    run_dir = make_run(tmp_path / "run", stub=False, incidents=3, max_usd=0.003 * (PER_INCIDENT + 1))

    def ctrl_c(line):
        if line.startswith("#0 "):
            raise KeyboardInterrupt

    ended = []
    for say in (ctrl_c, print):
        monkeypatch.setattr(night_shift, "_say", say)
        model.connect()
        with night_shift.core_for(run_dir) as core:
            code = night_shift._drive_night(run_dir, core)
        report = json.loads((run_dir / "report.json").read_text())
        assert report["cost"]["calls"] == model.requests
        ended.append((code, report["header"]["stopped_by"], report["done"]))
    assert ended == [(130, "an interrupt", 1), (0, run_loop.BY_USD, 2)]


def test_the_default_is_the_model_an_install_runs():
    from nthlayer_common.llm import BUILT_IN_MODEL

    assert f"anthropic/{night_shift.DEFAULT_MODEL}" == BUILT_IN_MODEL


@pytest.mark.parametrize("refusal_list", ["NO_FORCED_TOOL", "RETIRED"])
async def test_a_model_that_refuses_the_pipeline_s_calls_ends_the_night(
        tmp_path, model, monkeypatch, refusal_list):
    """So a default that did would fail the tests above. Each list is
    replaced by the default: a night on a listed model would depend on
    Instructor's version (1.18 forces no tool on Sonnet 5.5)."""
    monkeypatch.setattr(sys.modules[__name__], refusal_list, {night_shift.DEFAULT_MODEL})
    reason, report = await _capped(tmp_path)
    assert (reason, report["cost"]["calls"]) == (run_loop.NO_MODEL, 0)


async def test_the_token_cap_needs_no_price(tmp_path, model):
    reason, report = await _capped(tmp_path, price=None, max_tokens=1100 * PER_INCIDENT)
    assert (reason, report["done"]) == (run_loop.BY_TOKENS, 1)


async def test_a_night_no_model_answers_stops_early(tmp_path, model):
    model.answer = lambda name: 404  # as a retired model is
    reason, report = await _capped(tmp_path)
    assert (reason, report["done"]) == (run_loop.NO_MODEL, 3)
    assert report["cost"]["uncounted_calls"] == model.requests > 0


def test_the_command_fails_a_night_no_model_answers(tmp_path, model, capsys):
    """And says why, where to look and how to go on."""
    model.answer = lambda name: 404
    run_dir = make_run(tmp_path / "run", stub=False, incidents=9)
    with night_shift.core_for(run_dir) as core:
        assert night_shift._drive_night(run_dir, core) == 1
    assert run_loop.read_state(run_dir)["done"] == 3
    said = capsys.readouterr().out
    report = json.loads((run_dir / "report.json").read_text())
    progress = [line for line in said.splitlines() if line.startswith("#")]
    for line, record in zip(progress, report["incidents"], strict=True):
        assert record["failure"] and record["failure"] in line
    assert str(run_dir / "workers.log") in said
    assert night_shift._resume_options(run_dir) in said


def test_how_to_resume_names_a_directory_that_is_not_the_default(tmp_path):
    parse = night_shift._parser().parse_args
    for out, named in ((night_shift.DEFAULT_OUT, False), (tmp_path / "a b", True)):
        options = shlex.split(night_shift._resume_options(out / "night-x"))
        assert ("--out" in options) == named
        asked = parse(["run", *options])
        assert (asked.resume, asked.out) == ("night-x", out)


async def test_the_report_counts_the_calls_of_an_incident_cut_short(tmp_path, model, monkeypatch):
    run_dir = make_run(tmp_path / "run", FIVE, stub=False)
    real = run_loop.drive

    async def drive(*args, **kwargs):
        await real(*args, **kwargs)
        if night.state["done"] == 1:
            raise asyncio.CancelledError  # as a Ctrl-C reaches it

    monkeypatch.setattr(run_loop, "drive", drive)
    async with session(run_dir, mix=FIVE) as night:
        night.meter.install(llm_structured._get_anthropic_client())
        with pytest.raises(asyncio.CancelledError):
            await night.run()
        report = night.write_report("x")
    assert (report["done"], report["cost"]["calls"]) == (1, model.requests)
    assert report["cost"]["in_flight"]["calls"] == PER_INCIDENT


async def test_one_answered_call_starts_that_count_again(tmp_path, model):
    begun = []

    def answer(name):
        if name == "SnapshotSummary":
            begun.append(name)
        return ANSWERS[name] if name == "SnapshotSummary" and len(begun) == 2 else 404

    model.answer = answer
    reason, report = await _capped(tmp_path)
    assert (reason, report["done"]) == (run_loop.ALL_RAN, 5)


async def test_hours_end_a_night_that_would_wait_for_a_cluster(tmp_path):
    """One cluster, so the second incident waits out the cooldown (32 minutes)."""
    began = time.monotonic()
    run_dir = make_run(tmp_path / "run", clusters=1, hours=0.1)
    async with session(run_dir) as night:
        assert (await night.run(), night.state["done"]) == (run_loop.BY_HOURS, 1)
    assert time.monotonic() - began < 60


async def test_a_cascade_on_a_used_cluster_waits_its_lead_longer(tmp_path, monkeypatch):
    """Its first breach comes that long before its start."""
    mix = [("cascade", "contested")]
    run_dir = make_run(tmp_path / "run", mix, clusters=1)

    class Slept(Exception):
        pass

    async def sleep(seconds):
        raise Slept(seconds)

    async with session(run_dir, mix=mix) as night:
        cluster = night.scheduler.next_cluster()
        night.state["last_posted"] = {cluster: time.time()}
        lead = signal_lead(night._incident(0, cluster).case)
        assert lead >= 60
        monkeypatch.setattr(run_loop, "asyncio", SimpleNamespace(sleep=sleep))
        with pytest.raises(Slept) as slept:
            await night.run()
    assert slept.value.args[0] == pytest.approx(COOLDOWN_SECONDS + lead, abs=20)


async def test_time_spent_waiting_counts_when_a_night_is_stopped(tmp_path):
    run_dir = make_run(tmp_path / "run", clusters=1)
    elapsed = lambda: run_loop.read_state(run_dir)["elapsed_seconds"]  # noqa: E731
    async with session(run_dir) as night:
        running = asyncio.create_task(night.run())
        while night.state["done"] < 1:
            await asyncio.sleep(0.05)
        before = elapsed()
        await asyncio.sleep(1.5)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    assert 1.4 <= elapsed() - before < 30


async def test_hours_count_running_time_over_every_session(tmp_path):
    run_dir = make_run(tmp_path / "run", hours=1.0)
    run_loop.write_state(run_dir, {**run_loop.read_state(run_dir), "elapsed_seconds": 3600.0})
    async with session(run_dir) as night:
        assert (await night.run(), night.state["done"]) == (run_loop.BY_HOURS, 0)
    run_loop.write_state(run_dir, {**run_loop.read_state(run_dir), "elapsed_seconds": 1000.0})
    async with session(run_dir) as night:
        assert await night.run() == run_loop.ALL_RAN
    assert 1002 <= run_loop.read_state(run_dir)["elapsed_seconds"] < 1060


# -- the meter --------------------------------------------------------------------

class Answer(BaseModel):
    number: int


@pytest.mark.parametrize("call", [llm_structured.structured_call,
                                  llm_structured.structured_call_with_usage])
def test_the_meter_counts_each_request_of_a_retried_call(tmp_path, model, call):
    """Both of common's functions the pipeline calls go through the client the
    meter is installed on (a private one, so this pins it)."""
    answers = iter([{"number": "none"}, {"number": 4}])
    model.answer = lambda name: next(answers)
    meter = Meter(tmp_path / "calls.jsonl", PRICE)
    meter.install(llm_structured._get_anthropic_client())
    meter.incident = 7
    call("s", "u", Answer, model=night_shift.DEFAULT_MODEL)
    assert model.requests == 2
    assert meter.usage(7) == Usage(input_tokens=2000, output_tokens=200, calls=2)
    assert meter.usage(6) == Usage()


def test_the_meter_counts_what_the_sdk_sends_again(tmp_path, model):
    """The SDK retries a request itself, and tells Instructor of none of it."""
    answers = iter([httpx2.ReadTimeout("slow"), httpx2.ReadTimeout("slow"), {"number": 4}])
    model.answer = lambda name: next(answers)
    meter = Meter(tmp_path / "calls.jsonl", PRICE)
    meter.install(llm_structured._get_anthropic_client())
    llm_structured.structured_call("s", "u", Answer, model=night_shift.DEFAULT_MODEL)
    assert model.requests == 3
    assert meter.usage(-1) == Usage(1000, 100, calls=1, uncounted_calls=2)
    assert meter.tokens() == 3300


def test_an_answer_cut_off_is_counted_once(tmp_path, model):
    model.stop_reason = "max_tokens"
    model.answer = lambda name: {"number": 4}
    meter = Meter(tmp_path / "calls.jsonl", PRICE)
    meter.install(llm_structured._get_anthropic_client())
    with pytest.raises(Exception):  # noqa: B017 - Instructor's, whichever it is
        llm_structured.structured_call("s", "u", Answer, model=night_shift.DEFAULT_MODEL)
    n = model.requests
    assert meter.usage(-1) == Usage(1000 * n, 100 * n, calls=n) != Usage()


def test_an_answer_that_comes_late_counts_for_the_incident_that_asked(tmp_path, model):
    meter = Meter(tmp_path / "calls.jsonl", PRICE)

    def answer(name):
        meter.incident = 8  # the night went on
        return {"number": 4}

    model.answer = answer
    meter.install(llm_structured._get_anthropic_client())
    meter.incident = 7
    llm_structured.structured_call("s", "u", Answer, model=night_shift.DEFAULT_MODEL)
    assert (meter.usage(7).calls, meter.usage(8)) == (1, Usage())


def test_a_request_with_no_answer_counts_as_the_dearest_one_seen(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text('{"n": 0, "sent": true}\n{"n": 0, "input": 1000000, "output": 0}\n'
                    '{"n": 0, "sent": true}\n{"n": 0, "input": 0, "output": 1000000}\n'
                    '{"n": 1, "sent": true}\n')
    meter = Meter(path, PRICE)
    assert meter.usd() == pytest.approx(2 + 10 + 10)
    assert meter.tokens() == 3_000_000
    assert meter.usage(1) == Usage(uncounted_calls=1)
    assert Meter(path, None).usd() is None
    path.write_text('{"n": 1, "sent": true}\n')
    assert (Meter(path, PRICE).usd(), Meter(path, PRICE).tokens()) == (0, 0)


def test_a_call_cut_short_by_a_kill_does_not_spoil_the_next(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text('{"n": 0, "sent": true}\n{"n": 0, "input": 10, "output": 1}\n{"n": 0, "se')
    meter = Meter(path, PRICE)
    meter._sent(None)
    meter._sent(None)
    again = Meter(path, PRICE)
    assert again.usage(0) == Usage(input_tokens=10, output_tokens=1, calls=1)
    assert again.usage(-1) == Usage(uncounted_calls=2)


# -- the core ---------------------------------------------------------------------

def _not_permitted(pid, signum):
    raise PermissionError


def test_only_this_run_s_left_over_core_is_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # not for a core on loopback
    ours, other = make_run(tmp_path / "ours"), make_run(tmp_path / "other")
    core = launch(ours)
    try:
        core.wait_ready()
        assert stop_left_over(other, core.pid, core.port) is False
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        with pytest.raises(CoreError, match=str(core.port)):  # ours, under another process id
            stop_left_over(ours, gone.pid, core.port)
        with monkeypatch.context() as patched:  # that id is now another user's
            patched.setattr(core_process.os, "kill", _not_permitted)
            with pytest.raises(CoreError):
                stop_left_over(ours, core.pid, core.port)
        monkeypatch.setattr(core_process, "START_SECONDS", 0.5)
        with pytest.raises(CoreError):  # another run's core has our port
            Core(other, core.process, core.port).wait_ready()
        assert core.alive()
        assert stop_left_over(ours, core.pid, core.port) is True
        with pytest.raises(httpx.ConnectError):
            httpx.get(core.url, trust_env=False)
        core.process.wait(10)
        assert stop_left_over(ours, core.pid, core.port) is False
    finally:
        core.stop()


@pytest.mark.parametrize("answer", [b"", b"HTTP/1.0 200 OK\r\n\r\n{}",
                                    b'HTTP/1.0 200 OK\r\n\r\n{"checks": {"catalogue": {}}}',
                                    b"HTTP/1.0 200 OK\r\n\r\nnot JSON", b"HTTP/1.0 200 OK\r\n\r\n[]",
                                    b'HTTP/1.0 200 OK\r\n\r\n{"checks": {"catalogue": "ok"}}'], ids=len)
def test_another_program_on_the_port_is_left_alone(tmp_path, answer):
    run_dir = make_run(tmp_path / "run")
    with socket.create_server(("127.0.0.1", 0)) as server:
        def serve():
            with server.accept()[0] as conn:
                conn.recv(4096)
                conn.sendall(answer)

        threading.Thread(target=serve, daemon=True).start()
        # Our own process id: were it taken for the core, this test would be stopped.
        assert stop_left_over(run_dir, os.getpid(), server.getsockname()[1]) is False


def test_a_port_that_never_answers_is_not_called_free(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        with pytest.raises(CoreError, match=str(port)):
            stop_left_over(make_run(tmp_path / "run"), os.getpid(), port)


def test_a_left_over_core_that_does_not_stop_is_an_error(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    monkeypatch.setattr(core_process, "STOP_SECONDS", 0)
    with night_shift.core_for(run_dir) as core, pytest.raises(CoreError):
        stop_left_over(run_dir, core.pid, core.port)


def test_a_core_slow_to_answer_while_it_starts_is_waited_for(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    monkeypatch.setattr(core_process, "ANSWER_SECONDS", 0.2)
    manifests = run_dir / "manifests"
    body = json.dumps({"checks": {"catalogue": {
        "directory": str(manifests), "manifests": len(list(manifests.iterdir()))}}}).encode()
    with (socket.create_server(("127.0.0.1", 0)) as server,
          subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as process):
        def serve():
            with server.accept()[0], server.accept()[0] as second:  # the first gets no answer
                second.recv(4096)
                second.sendall(b"HTTP/1.0 200 OK\r\n\r\n" + body)

        threading.Thread(target=serve, daemon=True).start()
        Core(run_dir, process, server.getsockname()[1]).wait_ready()


def test_a_core_is_on_record_before_it_is_waited_for(tmp_path, monkeypatch):
    """A kill while it starts must leave it where a resume can find it."""
    run_dir = make_run(tmp_path / "run")
    seen = []

    def wait_ready(core):
        seen.append((run_loop.read_state(run_dir)["core"], {"pid": core.pid, "port": core.port}))
        raise Killed

    monkeypatch.setattr(Core, "wait_ready", wait_ready)
    with pytest.raises(Killed), night_shift.core_for(run_dir):
        pass
    ((recorded, started),) = seen
    assert recorded == started


def test_a_core_is_on_record_until_it_has_stopped(tmp_path, monkeypatch):
    """So is one that a kill during the stop leaves."""
    run_dir = make_run(tmp_path / "run")
    real, seen = Core.stop, []

    def stop(core):
        real(core)
        seen.append(run_loop.read_state(run_dir)["core"])

    monkeypatch.setattr(Core, "stop", stop)
    with night_shift.core_for(run_dir) as core:
        started = {"pid": core.pid, "port": core.port}
    assert seen == [started]
    assert run_loop.read_state(run_dir)["core"] is None


def test_a_core_that_cannot_be_put_on_record_is_stopped(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    real_launch, real_write, cores = core_process.launch, run_loop.write_state, []

    def launch(run_dir):
        cores.append(real_launch(run_dir))
        return cores[0]

    def write_state(run_dir, state):
        if state["core"]:
            raise OSError("no space left")
        real_write(run_dir, state)

    monkeypatch.setattr(core_process, "launch", launch)
    monkeypatch.setattr(run_loop, "write_state", write_state)
    try:
        with pytest.raises(OSError, match="no space"), night_shift.core_for(run_dir):
            pass
        assert not cores[0].alive()
    finally:
        cores[0].stop()


def test_no_core_is_started_beside_a_left_over_one(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    left = {"pid": os.getpid(), "port": 9}
    run_loop.write_state(run_dir, {**run_loop.read_state(run_dir), "core": left})

    def stop_left_over(run_dir, pid, port):
        raise CoreError("it did not stop")

    started = []
    monkeypatch.setattr(core_process, "stop_left_over", stop_left_over)
    monkeypatch.setattr(core_process, "launch", started.append)
    with pytest.raises(CoreError), night_shift.core_for(run_dir):
        pass
    assert started == []
    assert run_loop.read_state(run_dir)["core"] == left


def test_core_reads_nothing_and_logs_to_the_run(tmp_path, monkeypatch):
    """Not from or to the terminal, which shows a line per incident."""
    talker = tmp_path / "talker"
    talker.write_text(f"#!{sys.executable}\nimport sys\n"
                      "print('read', repr(sys.stdin.read()))\nprint('to stderr', file=sys.stderr)\n")
    talker.chmod(0o755)
    monkeypatch.setattr(core_process.sys, "executable", str(talker))
    typed, terminal = os.pipe()
    os.write(terminal, b"typed")
    os.close(terminal)
    kept = os.dup(0)
    os.dup2(typed, 0)
    try:
        assert launch(tmp_path).process.wait(30) == 0
    finally:
        os.dup2(kept, 0)
        os.close(kept)
        os.close(typed)
    assert sorted((tmp_path / "core.log").read_text().splitlines()) == ["read ''", "to stderr"]


def test_a_core_that_ignores_the_signal_is_killed(tmp_path, monkeypatch):
    deaf = subprocess.Popen([sys.executable, "-c", "import signal, time\n"
                             "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                             "print(flush=True)\ntime.sleep(60)"], stdout=subprocess.PIPE)
    deaf.stdout.readline()
    monkeypatch.setattr(core_process, "STOP_SECONDS", 0.5)
    Core(tmp_path, deaf, 0).stop()
    assert deaf.returncode == -signal.SIGKILL


def test_a_core_whose_port_was_taken_stops_at_once(tmp_path, monkeypatch):
    run_dir = make_run(tmp_path / "run")
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        monkeypatch.setattr(core_process, "_free_port", lambda: taken.getsockname()[1])
        began = time.monotonic()
        with pytest.raises(CoreError), night_shift.core_for(run_dir):
            pass
    assert time.monotonic() - began < core_process.START_SECONDS / 2


@pytest.mark.parametrize("argv", [["run", "--resume"], ["bench"]], ids=str)
def test_a_core_missing_a_manifest_is_refused(tmp_path, argv):
    run_dir = make_run(tmp_path / "run")
    next((run_dir / "manifests").iterdir()).write_text("kind: Nonsense\n")
    ran = subprocess.run(command(*argv, "run", "--out", tmp_path), capture_output=True, timeout=60)
    assert ran.returncode == 1
    assert b"night_shift: " in ran.stderr
    state = run_loop.read_state(run_dir)
    assert (state["core"], state["done"]) == (None, 0)


# -- what a run refuses -----------------------------------------------------------

PAID_ENV = {"ANTHROPIC_API_KEY": "not-a-key"}
STUB_ENV = {"NTHLAYER_LLM_STUB": "canned"}
OPTIONS = night_shift.RUN_DEFAULTS
MODELS = {night_shift.DEFAULT_MODEL: {"price": PRICE}, "claude-unpriced": {}}


def test_the_default_paid_night_is_accepted():
    """What each refusal below changes one thing of. The model is priced in
    the real models.yaml."""
    models = night_shift.yaml.safe_load(night_shift.MODELS_FILE.read_text())
    settings = night_shift.run_settings(OPTIONS, PAID_ENV, models)
    run_loop.Settings(**settings)
    assert settings["price"] and settings["stub"] is False
    night_shift.check_environment(PAID_ENV, False, settings["model"])
    night_shift.check_environment({**PAID_ENV, "RESPOND_APPROVED_ACTIONS": "off"}, False,
                                  settings["model"])
    night_shift.check_environment(STUB_ENV, True, settings["model"])


def test_the_smallest_night_is_accepted():
    least = {"incidents": 1, "hours": 0.5, "max_usd": 0.5, "max_tokens": 1, "leave_open": 0}
    price = {"input": 0.5, "output": 0.5}
    settings = night_shift.run_settings({**OPTIONS, **least}, PAID_ENV,
                                        {night_shift.DEFAULT_MODEL: {"price": price}})
    assert settings == {**OPTIONS, **least, "price": price, "stub": False}


def test_a_night_that_could_act_is_refused_before_it_makes_anything(tmp_path, monkeypatch):
    monkeypatch.setenv("RESPOND_APPROVED_ACTIONS", "on")
    with pytest.raises(SystemExit) as stopped:
        night_shift.main(["run", "--out", str(tmp_path / "out")])
    assert stopped.value.code == 2
    assert not (tmp_path / "out").exists()


def test_a_night_takes_no_channel_and_one_model(tmp_path, monkeypatch):
    """Correlate's summary uses the model common read at import: were that not
    the night's, its calls would be counted at the wrong price."""
    from nthlayer_common import llm

    monkeypatch.setattr(llm, "DEFAULT_MODEL", "claude-other")
    monkeypatch.setenv("NTHLAYER_MODEL", "claude-other")
    assert {n.split("_")[0] for n in night_shift.NOT_FOR_A_NIGHT} == {"SLACK", "NTFY", "NTHLAYER"}
    for name in night_shift.NOT_FOR_A_NIGHT:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("no_proxy", "example.test")
    monkeypatch.setenv("NO_PROXY", "not-read-beside-the-other.test")
    with pytest.raises(RuntimeError):
        night_shift.main(["run", "--out", str(tmp_path)])
    assert os.environ["no_proxy"] == os.environ["NO_PROXY"] == "example.test,127.0.0.1"
    assert not os.environ.keys() & set(night_shift.NOT_FOR_A_NIGHT)


@pytest.mark.parametrize("changed", [
    {"incidents": 0}, {"hours": 0.0}, {"hours": float("nan")}, {"max_usd": 0.0}, {"max_tokens": 0},
    {"leave_open": -1}, {"clusters": 0}, {"model": "claude-unknown"}, {"model": "claude-unpriced"}],
    ids=str)
def test_a_night_with_a_bad_option_is_refused(changed):
    with pytest.raises(night_shift.Refused):
        night_shift.run_settings({**OPTIONS, **changed}, PAID_ENV, MODELS)


@pytest.mark.parametrize("price", [{"input": 2.0}, {"input": 0, "output": 1}, 3, {"input": "2", "output": 1}],
                         ids=str)
def test_a_price_that_cannot_be_counted_with_is_refused(price):
    with pytest.raises(night_shift.Refused):
        night_shift.run_settings(OPTIONS, PAID_ENV, {night_shift.DEFAULT_MODEL: {"price": price}})


def test_an_unpriced_model_runs_with_a_token_cap_or_on_the_stub():
    unpriced = {**OPTIONS, "model": "claude-unpriced"}
    assert night_shift.run_settings({**unpriced, "max_tokens": 5}, PAID_ENV, MODELS)["price"] is None
    assert night_shift.run_settings(unpriced, STUB_ENV, MODELS)["stub"] is True


@pytest.mark.parametrize(("env", "stub", "model"), [
    ({**PAID_ENV, "RESPOND_APPROVED_ACTIONS": "1"}, False, "claude-x"),
    ({**PAID_ENV, "RESPOND_APPROVED_ACTIONS": "true"}, False, "claude-x"),
    ({**PAID_ENV, "RESPOND_APPROVED_ACTIONS": "yes"}, False, "claude-x"),
    ({**PAID_ENV, "RESPOND_APPROVED_ACTIONS": "ON "}, False, "claude-x"),
    ({**STUB_ENV, "RESPOND_APPROVED_ACTIONS": "on"}, True, "claude-x"),
    ({}, False, "claude-x"),
    (PAID_ENV, False, "gpt-x"),
    (PAID_ENV, True, "claude-x"),
    ({**PAID_ENV, **STUB_ENV}, False, "claude-x"),
], ids=str)
def test_an_environment_a_night_must_not_run_in_is_refused(env, stub, model):
    with pytest.raises(night_shift.Refused):
        night_shift.check_environment(env, stub, model)


@pytest.mark.parametrize(("value", "stub"), [
    ("canned", True), (" CANNED\n", True), ("", False), ("1", False), ("true", False), ("off", False)],
    ids=repr)
def test_the_stub_is_on_exactly_when_the_pipeline_s_is(monkeypatch, value, stub):
    """Else a night taken for a stub one would call a paid model, uncounted."""
    monkeypatch.setenv("NTHLAYER_LLM_STUB", value)
    assert night_shift.is_stub(os.environ) == is_stub_enabled() == stub


@pytest.mark.parametrize(("argv", "why"), [
    (["run", "--resume", "gone"], "gone"), (["bench", "gone"], "gone"),
    (["bench", "../out/run"], "../out/run"),
    (["run", "--resume", "run", "--incidents", "5"], "--resume"),
    (["run", "--model", "claude-unknown"], "claude-unknown"), (["run", "--clusters", "0"], "cluster")],
    ids=str)
def test_a_refused_command_says_why_and_makes_nothing(tmp_path, capsys, argv, why):
    make_run(tmp_path / "out" / "run")
    before = sorted(tmp_path.rglob("*"))
    with pytest.raises(SystemExit) as stopped:
        night_shift.main([*argv, "--out", str(tmp_path / "out")])
    assert stopped.value.code == 2
    assert why in capsys.readouterr().err.splitlines()[-1]
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize("argv", [["--model", "gpt-x"], ["--resume", "run"]], ids=str)
def test_the_command_refuses_a_model_whose_calls_it_cannot_count(tmp_path, monkeypatch, argv):
    """A new night, and one begun by code that allowed it."""
    from nthlayer_common import llm

    make_run(tmp_path / "run", model="gpt-x", stub=False)
    listed = tmp_path / "models.yaml"
    listed.write_text("gpt-x: {price: {input: 1, output: 1}}\n")
    monkeypatch.setattr(night_shift, "MODELS_FILE", listed)
    monkeypatch.setattr(llm, "DEFAULT_MODEL", "gpt-x")
    monkeypatch.delenv("NTHLAYER_LLM_STUB")
    for name in ("NTHLAYER_MODEL", "no_proxy", "NO_PROXY", *night_shift.NOT_FOR_A_NIGHT):
        monkeypatch.setenv(name, "")  # put back after: the command changes them
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    with pytest.raises(SystemExit) as stopped:
        night_shift.main(["run", *argv, "--out", str(tmp_path)])
    assert stopped.value.code == 2


# -- the command ------------------------------------------------------------------

def test_a_run_is_the_night_that_plan_shows(tmp_path):
    parse = night_shift._parser().parse_args
    shown = {k: v for k, v in vars(parse(["plan"])).items() if k != "command"}
    assert shown == {k: OPTIONS[k] for k in ("incidents", "hours", "seed", "clusters")}
    assert parse(["run"]).out == parse(["bench", "x"]).out == REPO_ROOT / "sim-output"
    asked = parse(["plan", "--incidents", "40", "--hours", "0.5", "--seed", "3", "--clusters", "6"])
    plan = night_shift.build_plan(asked.seed, asked.incidents, asked.hours, asked.clusters)
    run_dir = make_run(tmp_path / "run", incidents=40, hours=0.5, seed=3)
    night = run_loop.Night(run_dir, CoreAPIClient(base_url="http://127.0.0.1:9"), lambda: True)
    assert Counter(night.mix) == plan.counts
    assert night.mix[:len(plan.preview)] == [(row.shape, row.clarity) for row in plan.preview]


def test_the_workers_logs_go_to_the_run_as_they_come(tmp_path):
    """In a process of its own, ended as a kill ends one: nothing is flushed."""
    log = tmp_path / "workers.log"
    ran = subprocess.run([sys.executable, "-c", f"""
import logging, os, pathlib, sys, warnings
sys.path.insert(0, {str(REPO_ROOT)!r})
import structlog
from sim.night_shift import _log_to
_log_to(pathlib.Path({str(log)!r}))
structlog.get_logger().info("by-structlog")
try:
    kept_out = "a-local-" + "variable"
    raise ValueError("by-exception")
except ValueError:
    structlog.get_logger().exception("failed")
logging.getLogger("x").warning("by-logging")
logging.getLogger("x").info("too-quiet")
warnings.warn("by-warnings")
os._exit(0)
"""], capture_output=True, timeout=60)
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, b"", b"")
    said = log.read_text()
    assert [w in said for w in ("by-structlog", "by-exception", "by-logging", "by-warnings")] == [True] * 4
    # Nor what a terminal is sent: colors, and each frame's variables.
    assert [w in said for w in ("too-quiet", "\x1b", "a-local-variable")] == [False] * 3


def test_an_interrupt_before_the_night_began_is_not_an_error(monkeypatch):
    def interrupted(args):
        raise KeyboardInterrupt

    monkeypatch.setattr(night_shift, "_run", interrupted)
    assert night_shift.main(["run"]) == 130


def test_an_incident_that_saw_another_s_changes_fails_the_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_loop, "Scheduler", lambda names: Scheduler(names, cooldown=0))
    codes = {}
    for clusters in (1, 6):
        run_dir = make_run(tmp_path / str(clusters), clusters=clusters)
        with night_shift.core_for(run_dir) as core:
            codes[clusters] = night_shift._drive_night(run_dir, core)
        said = capsys.readouterr()
        assert str(run_dir / "report.md") in said.out
        assert run_loop.ALL_RAN in said.out
        assert ("isolation" in said.err) == (codes[clusters] == 1)
    assert codes == {1: 1, 6: 0}


def test_a_core_that_died_between_incidents_leaves_a_report(tmp_path, capsys):
    run_dir = make_run(tmp_path / "run")
    with night_shift.core_for(run_dir) as core:
        core.process.kill()
        core.process.wait()
        assert night_shift._drive_night(run_dir, core) == 1
    assert f"--resume {run_dir.name}" in capsys.readouterr().out
    report = json.loads((run_dir / "report.json").read_text())
    assert report["done"] == 0
    assert report["header"]["stopped_by"] not in (run_loop.ALL_RAN, "an interrupt")


def command(*argv) -> list[str]:
    return [sys.executable, str(REPO_ROOT / "sim" / "night_shift.py"), *map(str, argv)]


# A night takes none of these: its core is open, and this token could not be
# sent; that core is on loopback; and its model is the one its settings name.
HOSTILE = {"NTHLAYER_CORE_TOKENS_FILE": "/nowhere", "NTHLAYER_CORE_TOKEN": "not a token",
           "HTTP_PROXY": "http://127.0.0.1:9", "NTHLAYER_MODEL": "claude-other"}


def _until(condition, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := condition():
            return found
        time.sleep(0.05)
    raise AssertionError(f"nothing in {seconds} s")


def _state(out: Path) -> dict:
    return next((run_loop.read_state(d.parent) for d in out.glob("*/state.json")), None) or {}


def _answers(port: int) -> bool:
    try:
        return httpx.get(f"{core_url(port)}/ready").status_code == 200
    except httpx.HTTPError:
        return False


def _stop_core(core: dict | None) -> None:
    """The one a failed test left running."""
    if core and _answers(core["port"]):
        os.kill(core["pid"], signal.SIGKILL)


def test_a_killed_night_is_resumed_from_the_command_line(tmp_path):
    """The design's "End to end on the stub". Nine incidents, not five: five
    of a real mix hold no contested one, so nothing would be approved."""
    env = {**os.environ, **HOSTILE, "TZ": "TST-9"}  # nine hours ahead: a run is named in UTC
    began = datetime.now(UTC)
    night = subprocess.Popen(command("run", "--incidents", 9, "--leave-open", 1, "--out", tmp_path),
                             env=env, stdout=subprocess.DEVNULL)
    core = None
    try:
        _until(lambda: _state(tmp_path).get("done", 0) >= 3)
        (run_dir,) = tmp_path.iterdir()
        named = datetime.strptime(run_dir.name, "night-%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        assert 0 <= (named - began.replace(microsecond=0)).total_seconds() < 60
        again = command("run", "--resume", run_dir.name, "--out", tmp_path)
        bench = command("bench", run_dir.name, "--out", tmp_path)
        serving = run_loop.read_state(run_dir)["core"]
        for refused in (again, bench):  # the run is in use
            assert subprocess.run(refused, env=env, capture_output=True, timeout=60).returncode == 2
        assert _answers(serving["port"])
        night.send_signal(signal.SIGKILL)
        night.wait()
        core = _state(tmp_path)["core"]
        assert _answers(core["port"])  # the kill left it running
        # Without the stub, a resume would go on with a paid model.
        paid = {k: v for k, v in env.items() if k != "NTHLAYER_LLM_STUB"} | PAID_ENV | {
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}  # were it to, not from a test
        left = run_loop.read_state(run_dir)
        for versions in (left["versions"], [VERSIONS]):  # as they are now, and since changed
            left["versions"] = versions
            run_loop.write_state(run_dir, left)
            refused = subprocess.run(again, env=paid, capture_output=True)
            assert refused.returncode == 2
            assert b"NTHLAYER_LLM_STUB" in refused.stderr
            assert run_loop.read_state(run_dir) == left  # nor the versions it would have run on
        assert subprocess.run(again, env=env, timeout=120).returncode == 0
        assert not _answers(core["port"])
        # Resumed on the same versions, with nothing left to run.
        assert subprocess.run(again, env=env, timeout=120).returncode == 0
        assert (run_dir / "workers.log").stat().st_size
    finally:
        night.kill()
        _stop_core(core)

    assert run_loop.read_state(run_dir)["core"] is None
    report = json.loads((run_dir / "report.json").read_text())
    assert [r["n"] for r in report["incidents"]] == list(range(9))
    assert report["header"]["llm_stub"] is True
    assert report["header"]["versions"] == VERSIONS
    assert [set(v) for v in report["header"]["resumed_on"]] == [
        {"nthlayer-common", "nthlayer-core", "nthlayer-workers"}]
    assert report["header"]["stopped_by"] == run_loop.ALL_RAN
    # One case per incident, each once; none of this mix is a cascade.
    cases = [d["case_id"] for r in report["incidents"] for d in r["decisions"]]
    failed = [r["n"] for r in report["incidents"] if r["failure"]]
    assert len(failed) <= 1  # the one in flight, if it was being posted
    assert Counter(cases) == Counter(c for (c,) in rows(run_dir, "SELECT id FROM cases"))
    assert len(cases) >= 9 - len(failed)
    by_verb = Counter(d["verb"] for r in report["incidents"] for d in r["decisions"])
    assert by_verb["approve"] and by_verb["reject"]
    (approvals,), = rows(run_dir, "SELECT COUNT(*) FROM verdicts WHERE type = 'approval'")
    assert approvals == by_verb["approve"] == report["decisions"]["approved"]


@pytest.mark.parametrize(("told", "after", "unbuffered"), [
    (signal.SIGTERM, 0, ""), (signal.SIGHUP, 0, ""), (signal.SIGINT, 0, "1"),
    (signal.SIGTERM, 2, "1")], ids=str)
def test_a_night_told_to_stop_reports_and_stops_its_core(tmp_path, told, after, unbuffered):
    """With nobody left to read what it prints: a closed terminal, or a
    ``| tee`` that died of the same Ctrl-C, or ``after`` incidents before.
    ``unbuffered``, a line fails as it is printed; else at the next flush."""
    out = tmp_path / "new" / "out"
    night = subprocess.Popen(command("run", "--incidents", 9, "--out", "new/out"), cwd=tmp_path,
                             env={**os.environ, "PYTHONUNBUFFERED": unbuffered}, stdout=subprocess.PIPE)
    try:
        _until(lambda: _state(out).get("done", 0) >= 1)
        core = _state(out)["core"]
        port = core["port"]
        assert os.getsid(core["pid"]) != os.getsid(night.pid)  # a Ctrl-C is not core's too
        night.stdout.close()
        unread = _state(out)["done"]
        _until(lambda: _state(out)["done"] >= unread + after)
        night.send_signal(told)
        assert night.wait(60) == 130
        assert not _answers(port)
    finally:
        night.kill()
        _stop_core(_state(out).get("core"))
    (run_dir,) = out.iterdir()
    assert 1 <= json.loads((run_dir / "report.json").read_text())["done"] < 9


def test_a_resumed_night_told_to_stop_does_as_a_new_one(tmp_path):
    run_dir = make_run(tmp_path / "run", incidents=9)
    night = subprocess.Popen(command("run", "--resume", "run", "--out", tmp_path), stdout=subprocess.DEVNULL)
    core = None
    try:
        _until(lambda: _state(tmp_path)["done"] >= 1)
        core = _state(tmp_path)["core"]
        night.send_signal(signal.SIGTERM)
        assert night.wait(60) == 130
        assert not _answers(core["port"])
    finally:
        night.kill()
        _stop_core(core)
    assert 1 <= json.loads((run_dir / "report.json").read_text())["done"] < 9
    assert (run_dir / "workers.log").stat().st_size


def test_a_night_stopped_while_its_core_starts_stops_that_too(tmp_path):
    night = subprocess.Popen(command("run", "--incidents", 9, "--out", tmp_path), stdout=subprocess.DEVNULL)
    core = None
    try:
        core = _until(lambda: _state(tmp_path).get("core"))
        night.send_signal(signal.SIGTERM)
        assert night.wait(60) == 130
        assert _state(tmp_path)["core"] is None
        with pytest.raises(ProcessLookupError):
            os.kill(core["pid"], 0)
    finally:
        night.kill()
        if core and _state(tmp_path)["core"]:
            os.kill(core["pid"], signal.SIGKILL)


@pytest.fixture
def hangup():
    """This process's own SIGHUP, as a program started in a terminal has it."""
    kept = {s: signal.signal(s, signal.SIG_DFL) for s in (signal.SIGHUP, signal.SIGTERM)}
    yield signal.SIGHUP
    for s, handler in kept.items():
        signal.signal(s, handler)


@pytest.mark.parametrize("first", [signal.SIGTERM, signal.SIGHUP], ids=lambda s: s.name)
def test_a_stop_that_comes_twice_does_not_cut_itself_short(hangup, first):
    night_shift._stop_as_ctrl_c_does()
    with pytest.raises(KeyboardInterrupt):
        signal.raise_signal(first)
    signal.raise_signal(signal.SIGTERM)
    signal.raise_signal(signal.SIGHUP)


def test_a_night_under_nohup_outlives_its_terminal(hangup):
    signal.signal(hangup, signal.SIG_IGN)
    night_shift._stop_as_ctrl_c_does()
    signal.raise_signal(hangup)


@pytest.mark.parametrize(("stop", "told", "code"), [
    ("bench", signal.SIGTERM, 0), ("bench", signal.SIGHUP, 0), ("core", signal.SIGTERM, 1)])
def test_bench_serves_the_run_until_it_is_stopped(tmp_path, stop, told, code):
    run_dir = make_run(tmp_path / "run")
    asyncio.run(_one_night(run_dir))
    said = tmp_path / "said"
    with open(said, "w") as to:
        bench = subprocess.Popen(command("bench", "run", "--out", "."), stdout=to, cwd=tmp_path,
                                 env={**os.environ, **HOSTILE, "PYTHONUNBUFFERED": ""})
    try:
        port = _until(lambda: (_state(tmp_path)["core"] or {}).get("port"))
        _until(lambda: core_url(port) in said.read_text())  # as it serves, not when it ends
        assert _answers(port)
        assert len(httpx.get(f"{core_url(port)}/cases", params={"state": "resolved"}).json()) == 2
        with pytest.raises(subprocess.TimeoutExpired):
            bench.wait(1)
        os.kill({"bench": bench.pid, "core": _state(tmp_path)["core"]["pid"]}[stop], told)
        assert bench.wait(30) == code
        assert not _answers(port)
    finally:
        bench.kill()
        _stop_core(_state(tmp_path)["core"])


async def _one_night(run_dir: Path) -> None:
    async with session(run_dir) as night:
        await night.run()
