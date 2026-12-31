"""Night Shift's run loop: one incident after another, resumable at any point
(opensrm-xjgb.2).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "One incident"
and "CLI". A run is a directory:

- ``state.json``: the settings, how far the night is, the incident in flight,
  and what correlate and respond remember. Written whole or not at all.
- ``incidents/<n>.json``: the incident, the pipeline's result and the report's
  record of it. Its ``status``, ``started`` or ``done``, is for whoever reads
  the file: the loop goes by the phase below.
- ``calls.jsonl`` (``sim.meter``), ``core.db``, ``manifests/``, the logs, and
  ``report.json`` and ``report.md``.

The incident in flight (``current``: its ``n``, ``cluster``, ``phase``,
``known_snapshots`` and ``change_ids``) has a phase, saved as it is reached:

- ``started``: its signals are being posted. Killed here, some may be missing,
  so it is driven to clear them out and reported as failed, never posted again.
- ``posted`` (adds ``failure``, of the posting): the pipeline is on it. Killed here, it is driven again from what
  the modules remembered before it. Their record IDs are derived from the
  incident, so core keeps the ones it has.
- ``driven`` (adds ``result``): its result and the modules' memory of it are saved together.
  Killed here, only the decisions are made again, which is safe because
  respond has not run in between (``simulated_operator.apply_decision``).
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml
from nthlayer_common.api_client import CoreAPIClient

from eval.cases import assign_change_ids, signal_lead
from eval.harness import (
    RunConfig,
    RunResult,
    correlate_module,
    drive,
    post_signals,
    respond_module,
    snapshot_ids,
)
from sim.core_process import CoreError
from sim.fleet import build_fleet, manifest
from sim.meter import Meter
from sim.recipes import Incident, make_incident, night_mix
from sim.report import build_report, incident_record, render_markdown
from sim.schedule import Scheduler
from sim.simulated_operator import (
    DecidedByAnother,
    DecisionNotRecorded,
    Verb,
    apply_decision,
    decide_all,
)

ALL_RAN = "every planned incident ran"
BY_HOURS = "--hours"
BY_USD = "--max-usd"
BY_TOKENS = "--max-tokens"
_NO_MODEL_INCIDENTS = 3
NO_MODEL = f"no model call was answered in {_NO_MODEL_INCIDENTS} incidents in a row"
_START_COMMIT = "check out the commit the run started on, or start a new run"


class RunChanged(RuntimeError):
    """The code no longer generates this run's fleet, or an incident it posted."""


@dataclass(frozen=True)
class Settings:
    """What a run was started with; ``--resume`` goes on with the same."""

    incidents: int
    hours: float
    max_usd: float
    max_tokens: int | None
    leave_open: int
    seed: int
    clusters: int
    model: str
    stub: bool
    price: dict | None  # US dollars per million "input" and "output" tokens


def create_run(run_dir: Path, settings: Settings, versions: dict) -> None:
    """A new run's directory, its fleet's manifests and its first state."""
    (run_dir / "manifests").mkdir(parents=True)
    (run_dir / "incidents").mkdir()
    for name, text in _manifests(settings).items():
        (run_dir / "manifests" / name).write_text(text)
    write_state(run_dir, {
        "settings": asdict(settings), "versions": [versions], "core": None,
        "done": 0, "elapsed_seconds": 0.0, "current": None, "held": [],
        "last_posted": {}, "modules": {}})


def _services(settings: Settings) -> list[dict]:
    return [s for c in build_fleet(settings.seed, settings.clusters) for s in c.services]


def _manifests(settings: Settings) -> dict[str, str]:
    return {f"{service['name']}.yaml": yaml.safe_dump(manifest(service), sort_keys=False)
            for service in _services(settings)}


def read_state(run_dir: Path) -> dict:
    return json.loads((run_dir / "state.json").read_text())


def read_settings(state: dict) -> Settings:
    return Settings(**state["settings"])


def write_state(run_dir: Path, state: dict) -> None:
    _write_json(run_dir / "state.json", state)


def _write_json(path: Path, value: Any) -> None:
    """Replaced in one step, so a kill leaves the old file or the new one."""
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(value, indent=1) + "\n")
    os.replace(partial, path)


class Night:
    """The run in ``run_dir``, from wherever it was left, on the core behind
    ``client``. ``core_alive`` tells a core that died from an incident that
    failed: the first ends the session with the incident still to finish."""

    def __init__(self, run_dir: Path, client: CoreAPIClient, core_alive: Callable[[], bool],
                 say: Callable[[str], None] = print) -> None:
        self.run_dir = run_dir
        self.client = client
        self.core_alive = core_alive
        self.say = say
        self.state = read_state(run_dir)
        self.settings = read_settings(self.state)
        self.fleet = {c.name: c for c in build_fleet(self.settings.seed, self.settings.clusters)}
        self.mix = night_mix(self.settings.incidents, self.settings.seed)
        self.scheduler = Scheduler(list(self.fleet))
        self.meter = Meter(run_dir / "calls.jsonl", self.settings.price)
        self.config = RunConfig(model=self.settings.model)
        self.correlate = correlate_module(self.config, client)
        self.respond = respond_module(self.config, client)
        self._began = time.time()
        self._elapsed_before = self.state["elapsed_seconds"]
        self._unanswered = 0  # incidents in a row, in this session

    async def run(self) -> str:
        """Run until a cap or the last incident. Returns which it was."""
        try:
            return await self._run()
        finally:
            self._save()  # the time since the last incident, for --hours

    async def _run(self) -> str:
        on_disk = {p.name: p.read_text() for p in (self.run_dir / "manifests").iterdir()}
        if on_disk != _manifests(self.settings):
            raise RunChanged("sim/ no longer generates the fleet this run began with: "
                             + _START_COMMIT)
        for cluster, at in self.state["last_posted"].items():
            self.scheduler.record(cluster, at)
        for name, module in (("correlate", self.correlate), ("respond", self.respond)):
            await module.restore_state(self.state["modules"].get(name))
        if self.state["current"]:
            await self._finish_in_flight()
        while (reason := self._reached()) is None:
            # The cluster first: it decides the incident, whose lead decides the start.
            incident = self._incident(self.state["done"], self.scheduler.next_cluster())
            start = self.scheduler.start_time(incident.cluster, time.time(),
                                              lead=signal_lead(incident.case))
            if start >= self._deadline():
                return BY_HOURS
            while (wait := start - time.time()) > 0:
                await asyncio.sleep(wait)
            await self._run_incident(incident)
        return reason

    def _reached(self) -> str | None:
        """The count or spending cap the night has reached, checked between
        incidents: one in flight is always finished, so a night can pass a cap
        by one. ``run`` holds the next start to ``--hours``."""
        if self.state["done"] >= self.settings.incidents:
            return ALL_RAN
        usd = self.meter.usd()
        if usd is not None and usd >= self.settings.max_usd:
            return BY_USD
        if self.settings.max_tokens is not None and self.meter.tokens() >= self.settings.max_tokens:
            return BY_TOKENS
        return NO_MODEL if self._unanswered >= _NO_MODEL_INCIDENTS else None

    def _deadline(self) -> float:
        """``--hours`` of running time: a night's time stopped is not counted."""
        return self._began + self.settings.hours * 3600 - self._elapsed_before

    # -- one incident -------------------------------------------------------------

    def _incident(self, n: int, cluster: str) -> Incident:
        shape, clarity = self.mix[n]
        return make_incident(n, self.settings.seed, self.fleet[cluster], shape, clarity)

    async def _run_incident(self, incident: Incident) -> None:
        try:
            known = await snapshot_ids(self.client)
        except Exception as exc:  # nothing is posted yet: end the session, and a resume runs it
            self._need_core()
            raise CoreError(f"core is running and did not answer: {exc}") from exc
        changes = [s for s in incident.case.signals if s["kind"] == "change"]
        self._write_incident(incident, "started")
        self._save(current={
            "n": incident.n, "cluster": incident.cluster, "phase": "started",
            "known_snapshots": sorted(known),
            # As ``post_signals`` will draw them, for a resume that cannot ask it.
            "change_ids": assign_change_ids(changes, self._change_rng(incident))})
        failure = None
        try:
            await post_signals(incident.case, self.client, self._change_rng(incident),
                               RunResult(case_id=incident.case.id, run_index=0))
        except Exception as exc:  # noqa: BLE001 - one incident failing never stops the night
            self._need_core()
            failure = f"exception while posting: {type(exc).__name__}: {exc}"
        self._posted(incident, failure)
        await self._drive(incident)

    def _change_rng(self, incident: Incident) -> random.Random:
        return random.Random(f"change-ids:{incident.seed}:{incident.n}")

    def _posted(self, incident: Incident, failure: str | None) -> None:
        now = time.time()
        self.scheduler.record(incident.cluster, now)
        self._save(current={**self.state["current"], "phase": "posted", "failure": failure},
                   last_posted={**self.state["last_posted"], incident.cluster: now})

    async def _drive(self, incident: Incident) -> None:
        current = self.state["current"]
        self.meter.incident = incident.n
        result = RunResult(case_id=incident.case.id, run_index=0, change_ids=current["change_ids"])
        started = time.monotonic()
        try:
            await drive(incident.case, self.config, self.client, result,
                        correlate=self.correlate, respond=self.respond,
                        known_snapshot_ids=set(current["known_snapshots"]))
        except Exception as exc:  # noqa: BLE001 - as above
            result.stage_error = f"exception: {type(exc).__name__}: {exc}"
        # The modules log a core they cannot reach and carry on.
        self._need_core()
        result.wall_seconds = time.monotonic() - started
        # What went wrong first: signals missing explain whatever came after.
        result.stage_error = current["failure"] or result.stage_error
        self._save(
            current={**current, "phase": "driven", "result": asdict(result)},
            modules={"correlate": await self.correlate.get_state(),
                     "respond": await self.respond.get_state()})
        await self._settle(incident, result)

    async def _finish_in_flight(self) -> None:
        current = self.state["current"]
        incident = self._incident(current["n"], current["cluster"])
        self._check_unchanged(incident)
        self.say(f"#{incident.n} was {current['phase']} when the run stopped; finishing it")
        if current["phase"] == "driven":
            await self._settle(incident, RunResult(**current["result"]))
            return
        if current["phase"] == "started":
            self._posted(incident, "the run was stopped while posting its signals")
        await self._drive(incident)

    async def _settle(self, incident: Incident, result: RunResult) -> None:
        """Record the incident and decide it, or hold it and decide the oldest
        one held: ``leave_open`` keeps the latest that could be decided."""
        n = incident.n
        decidable = {d.incident_id for d in decide_all(incident, result) if d.verb is not Verb.LEAVE}
        failure = self._write_done(incident, result, held=frozenset(decidable))
        held = [*self.state["held"], n] if decidable else list(self.state["held"])
        while len(held) > self.settings.leave_open:
            await self._decide(held.pop(0))
        usage = self.meter.usage(n)
        self._unanswered = self._unanswered + 1 if usage.uncounted_calls and not usage.calls else 0
        self._save(current=None, held=held, done=n + 1)
        self.say(f"#{n} {incident.cluster} {incident.shape} {incident.clarity}: "
                 f"{failure or 'ran'}, {result.wall_seconds:.0f} s, "
                 f"{usage.input_tokens + usage.output_tokens:,} tokens")

    async def _decide(self, n: int) -> None:
        saved = self._read_incident(n)
        incident = self._incident(n, saved["cluster"])
        self._check_unchanged(incident)
        result = RunResult(**saved["result"])
        not_recorded = {}
        left_to_person = set()
        for decision in decide_all(incident, result):
            try:
                await apply_decision(self.client, decision, say=self.say)
            except DecidedByAnother:  # in the Bench, while it was held: it stays theirs
                left_to_person.add(decision.incident_id)
            except DecisionNotRecorded as exc:
                self._need_core()
                not_recorded[decision.incident_id] = exc.why
        self._write_done(incident, result, held=frozenset(left_to_person), not_recorded=not_recorded)

    # -- the run's files ----------------------------------------------------------

    def _save(self, **changes: Any) -> None:
        self.state = {**self.state, **changes,
                      "elapsed_seconds": self._elapsed_before + time.time() - self._began}
        # The core's pid and port are the CLI's to write, before the night begins.
        write_state(self.run_dir, self.state)

    def _need_core(self) -> None:
        if not self.core_alive():
            raise CoreError(f"core stopped; see {self.run_dir / 'core.log'}")

    def _incident_path(self, n: int) -> Path:
        return self.run_dir / "incidents" / f"{n}.json"

    def _read_incident(self, n: int) -> dict:
        return json.loads(self._incident_path(n).read_text())

    def _write_incident(self, incident: Incident, status: str, **more: Any) -> None:
        _write_json(self._incident_path(incident.n), {
            "status": status, "n": incident.n, "seed": incident.seed, "cluster": incident.cluster,
            "shape": incident.shape, "clarity": incident.clarity, "case": _plain(incident.raw),
            **more})

    def _write_done(self, incident: Incident, result: RunResult, *,
                    held: frozenset[str] = frozenset(),
                    not_recorded: dict[str, str] | None = None) -> str | None:
        """Returns the record's ``failure``: why the report counts it as failed."""
        record = incident_record(incident, result, decide_all(incident, result),
                                 self.meter.usage(incident.n), held=held, not_recorded=not_recorded)
        self._write_incident(incident, "done", result=asdict(result), record=record)
        return record["failure"]

    def _check_unchanged(self, incident: Incident) -> None:
        """The key that judges an incident must be the one it was posted with."""
        if self._read_incident(incident.n)["case"] != _plain(incident.raw):
            raise RunChanged(f"sim/ no longer generates incident {incident.n} as this run posted "
                             "it: " + _START_COMMIT)

    def write_report(self, stopped_by: str) -> dict:
        """``report.json`` and ``report.md`` from the incidents done so far."""
        records = []
        for n in range(self.state["done"]):
            record = self._read_incident(n)["record"]
            # Counted again: a call the pipeline gave up waiting for can end later.
            records.append({**record, "usage": asdict(self.meter.usage(n))})
        current = self.state["current"]
        first, *later = self.state["versions"]
        report = build_report({
            "run_id": self.run_dir.name, "seed": self.settings.seed, "model": self.settings.model,
            "llm_stub": self.settings.stub, "versions": first, "resumed_on": later,
            "planned": self.settings.incidents, "stopped_by": stopped_by,
            "price": self.settings.price}, records,
            in_flight=self.meter.usage(current["n"]) if current else None)
        _write_json(self.run_dir / "report.json", report)
        (self.run_dir / "report.md").write_text(render_markdown(report))
        return report


def _plain(value: Any) -> Any:
    """As it reads back from its JSON file (a case holds dates)."""
    return json.loads(json.dumps(value, default=str))
