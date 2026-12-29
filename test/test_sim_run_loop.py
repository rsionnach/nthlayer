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
import signal
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import instructor  # noqa: E402
from anthropic import Anthropic  # noqa: E402
from nthlayer_bench.sre.track_record import Decision as Recorded  # noqa: E402
from nthlayer_bench.sre.track_record import fetch_track_record  # noqa: E402
from nthlayer_common import llm_structured  # noqa: E402
from nthlayer_common.api_client import CoreAPIClient  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from sim import night_shift, run_loop  # noqa: E402
from sim.core_process import CoreError, core_url, launch, stop_left_over  # noqa: E402
from sim.meter import Meter  # noqa: E402
from sim.recipes import CLARITIES, SHAPES  # noqa: E402
from sim.report import Usage  # noqa: E402
from sim.schedule import Scheduler  # noqa: E402

SEED = 20261216
PRICE = {"input": 2.0, "output": 10.0}
VERSIONS = {"nthlayer-core": {"version": "0", "commit": None}}
# With the stub's answers (always rollback, never a change named) the decision
# table leaves the first, approves the second and rejects the third.
MIX = [("own-deploy", "clear"), ("own-deploy", "contested"), ("no-cause", "absent")]


def make_run(run_dir: Path, mix=MIX, **changed) -> Path:
    settings = run_loop.Settings(**{
        "incidents": len(mix), "hours": 1.0, "max_usd": 40.0, "max_tokens": None, "leave_open": 0,
        "seed": SEED, "clusters": 6, "model": "claude-sonnet-5-5", "stub": True, "price": PRICE,
        **changed})
    run_loop.create_run(run_dir, settings, VERSIONS)
    return run_dir


@asynccontextmanager
async def session(run_dir: Path, *, mix=MIX, client=CoreAPIClient):
    """A core on the run, and the night on it, as ``night_shift.py`` makes them."""
    core = launch(run_dir)
    try:
        core.wait_ready(run_loop.service_count(run_loop.read_settings(run_loop.read_state(run_dir))))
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


async def test_leave_open_keeps_the_latest_decidable_ones(tmp_path):
    decidable = ("no-cause", "absent")
    mix = [decidable, decidable, ("own-deploy", "clear"), decidable]
    run_dir = make_run(tmp_path / "run", mix, leave_open=1)
    async with session(run_dir, mix=mix) as night:
        await night.run()
        report = night.write_report("x")
        waiting = {f"case-{p.incident_id}" for p in (await fetch_track_record(night.client)).proposals
                   if p.decision is Recorded.WAITING}
    decisions = [d for r in report["incidents"] for d in r["decisions"]]
    # Incident 2 is the operator's own leave: it holds nobody's place.
    assert [(d["verb"], d["held"]) for d in decisions] == [
        ("reject", False), ("reject", False), ("leave", False), ("leave", True)]
    assert waiting == {decisions[2]["case_id"], decisions[3]["case_id"]}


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


async def _killed_night(run_dir: Path, killers: dict, step: int) -> Killer | None:
    """A night killed at ``step`` and resumed; None when it ended before that."""
    make_run(run_dir)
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


async def test_a_night_killed_before_any_write_is_finished_by_a_resume(tmp_path, monkeypatch):
    """Killed before each write of incidents 1 (approved) and 2 (rejected) in
    turn, the night comes to what one left alone does. The exception is an
    incident killed while its signals were posted: it is reported as failed."""
    make_run(tmp_path / "whole")
    async with session(tmp_path / "whole") as night:
        await night.run()
        night.write_report("x")
    whole = _outcome(tmp_path / "whole")
    assert [d["verb"] for r in whole for d in r["decisions"]] == ["leave", "approve", "reject"]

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
        ran = await asyncio.gather(*(_killed_night(d, killers, step + i) for i, d in enumerate(dirs)))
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
                assert got == whole[:n] + whole[n + 1:], run_dir
                assert breaches(run_dir) in (2, 3), run_dir
            else:
                assert got == whole, run_dir
                assert decided == {Recorded.WAITING: 1, Recorded.APPROVED: 1,
                                   Recorded.REJECTED: 1}, run_dir
                assert breaches(run_dir) == 3, run_dir
            assert len(json.loads((run_dir / "report.json").read_text())["incidents"]) == 3, run_dir
        if None in ran:
            break
        step += at_once
    assert set(phases) == {(0, "driven"), *(
        (n, phase) for n in (1, 2) for phase in (None, "started", "posted", "driven"))}


async def test_a_core_that_dies_ends_the_session_and_a_resume_finishes(tmp_path):
    """The modules log a core they cannot reach and carry on, so the night
    would go on, failing every incident."""
    run_dir = make_run(tmp_path / "run")

    class Client(CoreAPIClient):
        async def _request(self, method, path, **kwargs):
            self.max_retries = 0  # not to wait out the backoff
            if path == "/verdicts" and method == "POST" and night.state["done"] == 1:
                night.core.process.kill()
                night.core.process.wait()
            return await super()._request(method, path, **kwargs)

    async with session(run_dir, client=Client) as night:
        with pytest.raises(CoreError):
            await night.run()
        assert night.write_report("x")["done"] == 1
    async with session(run_dir) as night:
        assert await night.run() == run_loop.ALL_RAN
        report = night.write_report("x")
    assert [r["failure"] for r in report["incidents"]] == [None] * 3


async def test_a_resume_refuses_an_incident_the_code_no_longer_generates(tmp_path):
    run_dir = make_run(tmp_path / "run", leave_open=3)
    async with session(run_dir) as night:
        await night.run()
        night.settings = night.settings.__class__(**{**night.settings.__dict__, "leave_open": 0})
        path = run_dir / "incidents" / "1.json"
        saved = json.loads(path.read_text())
        saved["case"]["answer_key"]["acceptable_actions"] = ["restart"]
        path.write_text(json.dumps(saved))
        with pytest.raises(run_loop.RunChanged):
            await night._decide(1)
        assert (await fetch_track_record(night.client)).proposals[1].decision is Recorded.WAITING


# -- the caps ---------------------------------------------------------------------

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
    100 out per answer, or whatever ``model.answer`` is set to return."""
    class Model:
        requests = 0

        @staticmethod
        def answer(name):
            return ANSWERS[name]

        def handle(self, request):
            self.requests += 1
            name = json.loads(request.content)["tools"][0]["name"]
            body = self.answer(name)
            if isinstance(body, int):
                return httpx.Response(body, json={"type": "error", "error": {
                    "type": "not_found_error", "message": "no such model"}})
            return httpx.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5",
                "content": [{"type": "tool_use", "id": "toolu_1", "name": name, "input": body}],
                "stop_reason": "tool_use", "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100}})

    fake = Model()
    monkeypatch.delenv("NTHLAYER_LLM_STUB")
    monkeypatch.setattr(llm_structured, "_anthropic_client", instructor.from_anthropic(Anthropic(
        api_key="not-a-key", max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(fake.handle)))))
    return fake


FIVE = [("no-cause", "absent")] * 5
PER_INCIDENT = 5  # calls: correlate's summary and respond's four agents


async def _capped(tmp_path, **settings):
    run_dir = make_run(tmp_path / "run", FIVE, stub=False, **settings)
    async with session(run_dir, mix=FIVE) as night:
        night.meter.install(llm_structured._get_anthropic_client())
        reason = await night.run()
        return reason, night.write_report(reason)


async def test_the_dollar_cap_stops_the_night_after_the_incident_that_passed_it(tmp_path, model):
    # A call is $0.003 (1,000 in at $2 and 100 out at $10 a million).
    reason, report = await _capped(tmp_path, max_usd=0.003 * (PER_INCIDENT + 1))
    assert (reason, report["done"]) == (run_loop.BY_USD, 2)
    assert model.requests == 2 * PER_INCIDENT
    assert report["incidents"][0]["usage"] == {
        "input_tokens": 5000, "output_tokens": 500, "calls": 5, "uncounted_calls": 0}
    assert report["cost"]["usd"] == pytest.approx(0.03)


async def test_the_token_cap_needs_no_price(tmp_path, model):
    reason, report = await _capped(tmp_path, price=None, max_tokens=1100 * PER_INCIDENT)
    assert (reason, report["done"]) == (run_loop.BY_TOKENS, 1)


async def test_a_night_no_model_answers_stops_early(tmp_path, model):
    model.answer = lambda name: 404  # as a retired model is
    reason, report = await _capped(tmp_path)
    assert (reason, report["done"]) == (run_loop.NO_MODEL, 3)
    assert report["cost"]["uncounted_calls"] == model.requests > 0


async def test_one_answered_incident_starts_that_count_again(tmp_path, model):
    begun = []

    def answer(name):
        if name == "SnapshotSummary":
            begun.append(name)
        return ANSWERS[name] if len(begun) == 3 else 404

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
    call("s", "u", Answer, model="claude-sonnet-5-5")
    assert model.requests == 2
    assert meter.usage(7) == Usage(input_tokens=2000, output_tokens=200, calls=2)
    assert meter.usage(6) == Usage()


def test_a_failed_call_counts_as_the_dearest_one_seen(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text('{"n": 0, "input": 1000000, "output": 0}\n'
                    '{"n": 0, "input": 0, "output": 1000000}\n'
                    '{"n": 1, "failed": "APITimeoutError"}\n')
    meter = Meter(path, PRICE)
    assert meter.usd() == pytest.approx(2 + 10 + 10)
    assert meter.tokens() == 3_000_000
    assert meter.usage(1) == Usage(uncounted_calls=1)
    assert Meter(path, None).usd() is None


def test_a_call_cut_short_by_a_kill_does_not_spoil_the_next(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text('{"n": 0, "input": 10, "output": 1}\n{"n": 0, "inp')
    Meter(path, PRICE)._failed(TimeoutError())
    again = Meter(path, PRICE)
    assert again.usage(0) == Usage(input_tokens=10, output_tokens=1, calls=1)
    assert again.usage(-1) == Usage(uncounted_calls=1)


# -- the core ---------------------------------------------------------------------

def test_only_this_run_s_left_over_core_is_stopped(tmp_path):
    ours, other = make_run(tmp_path / "ours"), make_run(tmp_path / "other")
    core = launch(ours)
    try:
        core.wait_ready(run_loop.service_count(run_loop.read_settings(run_loop.read_state(ours))))
        assert stop_left_over(other, core.pid, core.port) is False
        assert core.alive()
        assert stop_left_over(ours, core.pid, core.port) is True
        core.process.wait(10)
        assert stop_left_over(ours, core.pid, core.port) is False
    finally:
        core.stop()


def test_a_core_missing_a_manifest_is_not_ready(tmp_path):
    run_dir = make_run(tmp_path / "run")
    next((run_dir / "manifests").iterdir()).write_text("kind: Nonsense\n")
    core = launch(run_dir)
    try:
        with pytest.raises(CoreError):
            core.wait_ready(run_loop.service_count(run_loop.read_settings(run_loop.read_state(run_dir))))
    finally:
        core.stop()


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
    *(({**PAID_ENV, "RESPOND_APPROVED_ACTIONS": on}, False, "claude-x")
      for on in ("1", "true", "yes", "ON ")),
    ({**STUB_ENV, "RESPOND_APPROVED_ACTIONS": "on"}, True, "claude-x"),
    ({}, False, "claude-x"),
    (PAID_ENV, False, "gpt-x"),
    (PAID_ENV, True, "claude-x"),
    ({**PAID_ENV, **STUB_ENV}, False, "claude-x"),
], ids=str)
def test_an_environment_a_night_must_not_run_in_is_refused(env, stub, model):
    with pytest.raises(night_shift.Refused):
        night_shift.check_environment(env, stub, model)


@pytest.mark.parametrize("argv", [
    ["run", "--resume", "gone"], ["bench", "gone"], ["bench", "../run"],
    ["run", "--resume", "run", "--incidents", "5"], ["run", "--model", "claude-unknown"]], ids=str)
def test_a_refused_command_makes_nothing(tmp_path, argv):
    make_run(tmp_path / "out" / "run")
    before = sorted(tmp_path.rglob("*"))
    with pytest.raises(SystemExit) as stopped:
        night_shift.main([*argv, "--out", str(tmp_path / "out")])
    assert stopped.value.code == 2
    assert sorted(tmp_path.rglob("*")) == before


# -- the command ------------------------------------------------------------------

def test_an_incident_that_saw_another_s_changes_fails_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(run_loop, "Scheduler", lambda names: Scheduler(names, cooldown=0))
    codes = {}
    for clusters in (1, 6):
        run_dir = make_run(tmp_path / str(clusters), clusters=clusters)
        with night_shift.core_for(run_dir) as core:
            codes[clusters] = night_shift._drive_night(run_dir, core)
    assert codes == {1: 1, 6: 0}


def command(*argv) -> list[str]:
    return [sys.executable, str(REPO_ROOT / "sim" / "night_shift.py"), *map(str, argv)]


# A night takes neither: its core is open, and this token could not be sent.
HOSTILE = {"NTHLAYER_CORE_TOKENS_FILE": "/nowhere", "NTHLAYER_CORE_TOKEN": "not a token"}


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


def test_a_killed_night_is_resumed_from_the_command_line(tmp_path):
    """The design's "End to end on the stub". Nine incidents, not five: five
    of a real mix hold no contested one, so nothing would be approved."""
    env = {**os.environ, **HOSTILE}
    night = subprocess.Popen(command("run", "--incidents", 9, "--leave-open", 1, "--out", tmp_path),
                             env=env, stdout=subprocess.DEVNULL)
    core = None
    try:
        _until(lambda: _state(tmp_path).get("done", 0) >= 3)
        (run_dir,) = tmp_path.iterdir()
        again = command("run", "--resume", run_dir.name, "--out", tmp_path)
        assert subprocess.run(again, env=env, capture_output=True).returncode == 2  # in use
        night.send_signal(signal.SIGKILL)
        night.wait()
        core = _state(tmp_path)["core"]
        assert _answers(core["port"])  # the kill left it running
        # Without the stub, a resume would go on with a paid model.
        paid = {k: v for k, v in env.items() if k != "NTHLAYER_LLM_STUB"} | PAID_ENV
        assert subprocess.run(again, env=paid, capture_output=True).returncode == 2
        state = run_loop.read_state(run_dir)
        run_loop.write_state(run_dir, {**state, "versions": [VERSIONS]})
        assert subprocess.run(again, env=env, timeout=120).returncode == 0
        assert not _answers(core["port"])
    finally:
        night.kill()
        if core and _answers(core["port"]):
            os.kill(core["pid"], signal.SIGKILL)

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


def test_a_night_told_to_stop_reports_and_stops_its_core(tmp_path):
    night = subprocess.Popen(command("run", "--incidents", 9, "--out", tmp_path),
                             stdout=subprocess.DEVNULL)
    try:
        _until(lambda: _state(tmp_path).get("done", 0) >= 1)
        port = _state(tmp_path)["core"]["port"]
        night.terminate()
        assert night.wait(60) == 130
    finally:
        night.kill()
    assert not _answers(port)
    (run_dir,) = tmp_path.iterdir()
    assert 1 <= json.loads((run_dir / "report.json").read_text())["done"] < 9


def test_bench_serves_the_run_until_it_is_stopped(tmp_path):
    run_dir = make_run(tmp_path / "run")
    asyncio.run(_one_night(run_dir))
    bench = subprocess.Popen(command("bench", "run", "--out", tmp_path), env={**os.environ, **HOSTILE},
                             stdout=subprocess.DEVNULL)
    try:
        port = _until(lambda: (_state(tmp_path)["core"] or {}).get("port"))
        _until(lambda: _answers(port))
        assert len(httpx.get(f"{core_url(port)}/cases", params={"state": "resolved"}).json()) == 2
        bench.send_signal(signal.SIGINT)
        assert bench.wait(30) == 0
    finally:
        bench.kill()
    assert not _answers(port)


async def _one_night(run_dir: Path) -> None:
    async with session(run_dir) as night:
        await night.run()
