"""Every worker module's state survives a restart through a real nthlayer-core
(opensrm-gjf0, from opensrm-youu).

Core used to drop every key the workers persist in component_state, and no
test on either side saw it: the workers' tests round-trip ``get_state`` ->
``restore_state`` in memory or through mocks, and core's tests used core's
own keys. This file runs the seam itself, core and workers in one process:

1. ``nthlayer_workers.cli.main()`` builds the runner exactly as
   ``nthlayer-workers serve`` does, so the modules under test are the ones it
   registers, not a hand-written list. A module it registers that this file
   has no entry for fails the test, and so does an entry for a module it no
   longer registers.
2. Each stateful module is given non-trivial state (``SEEDS``), then the
   runner's own shutdown save (``_persist_all_state``) PUTs every module's
   ``get_state()`` to core's app over an ASGI transport, into a real Store.
3. A second ``main()`` builds fresh modules, and that runner's own restore
   (``_restore_module``, per module) GETs each state back from core and hands
   it to ``restore_state``. Each fresh module's ``get_state()`` must then equal
   what the first one saved.

Each seed is shaped from its module's ``get_state()`` in nthlayer-workers
(named per entry), not from what ``restore_state`` happens to accept; respond's
incident and waiting breach and measure's threshold entry are built with the
workers' own types and builders. Each seeded module must save exactly its seed
before the restart, so a ``restore_state`` that drops part of a seed fails here
rather than passing a round trip of what was left.

CI: ``.github/workflows/component-state-seam.yml``, siblings at ``main``. By
hand, from the ecosystem root:

    uv run --frozen --directory nthlayer-core --extra dev \\
        --with-editable ../nthlayer-workers python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_component_state_seam.py
"""
from __future__ import annotations

import sys

import httpx
import nthlayer_common.api_client as api_client
import pytest
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_core import server
from nthlayer_core.store import Store
from nthlayer_workers import cli
from nthlayer_workers.measure.thresholds.state import KeyState
from nthlayer_workers.measure.verdict_shape import slo_breach_verdict
from nthlayer_workers.measure.worker import THRESHOLD_STATE_VERSION
from nthlayer_workers.respond.context_store import incident_context_to_dict
from nthlayer_workers.respond.types import IncidentContext, IncidentState
from nthlayer_workers.runner import ModuleRunner

CORE_URL = "http://core-in-process"

# Modules whose get_state() is a constant {}: nothing to carry across a
# restart. Each is still saved and restored by the runner, and checked to
# save {}, so one that gains state fails here until it has a seed.
STATELESS = frozenset({
    "observe.collect",
    "observe.drift",
    "observe.topology",
    "correlate.topology",
    "correlate.contract",
})

_SLO = "fraud-detect:reversal_rate"
# measure/thresholds/phase.py keys an entry `{base}~{bounds_digest}` when two
# entries share a base (phase.py:180), else by the base, threshold_key's
# `service:type:hash`; the longer form is used here.
_THRESHOLD_BASE = "fraud-detect:segments:0a1b2c3d4e5f"
_THRESHOLD_DIGEST = "1a2b3c4d"
_THRESHOLD = f"{_THRESHOLD_BASE}~{_THRESHOLD_DIGEST}"
# What core adds to every record it returns: who sent it, here with no token. A
# verdict also gets ``derived``.
_FROM_CORE = {"recorded_by": "anonymous"}


def _feed(after: int, *record_types: str) -> dict:
    """ChangeFeed.state (change_feed.py): the last feed row read and, for each
    type a module reads, where its next list starts and the records read since,
    each as its created_at and feed row. One that only a list has returned has
    no row yet. ``n`` counts the types from 10, as a minute and as a row's
    distance from ``after``, so no two share a time or a row."""
    return {"after": after, "types": {
        record_type: {
            "list_from": f"2026-12-19T09:{n}:00+00:00",
            "read": {
                f"{record_type}-followed": [f"2026-12-19T09:{n}:20+00:00", after - n],
                f"{record_type}-listed": [f"2026-12-19T09:{n}:40.000001+00:00", None],
            },
        } for n, record_type in enumerate(record_types, start=10)
    }}


def _snapshot(minute: int = 0) -> dict:
    """The correlation_snapshot assessment correlate posts (_build_snapshot in
    correlate/worker.py), with a few of its data's keys."""
    return {
        "id": f"csn-fraud-detect-production-0a1b2c3d4e5f60{minute:02}",
        "created_at": f"2026-12-19T10:{minute:02}:00+00:00",
        "kind": "correlation_snapshot",
        "service": "fraud-detect",
        "data": {"event_count": 1, "parent_ids": ["vrd-breach-1"],
                 "nl_summary": {"summary": "Reversal rate breach on fraud-detect.",
                                "notable_omissions": [], "confidence": 0.8}},
    }


def _respond_seed() -> dict:
    """RespondModule.get_state (respond/worker.py): the feed's position, the
    breaches waiting for a snapshot (each the verdict measure sends, as core
    returns it), the triggers of pruned incidents (a key left out while there
    are none), cooldowns and active incidents, each incident through
    incident_context_to_dict."""
    breach = {
        **slo_breach_verdict(
            verdict_id="vrd-breach-2", service="fraud-detect", slo_name="reversal_rate",
            slo_key=_SLO, severity="critical", judgment_type="reversal_rate", target=5.0,
            current_value=7.5, evaluation_id="asm-slo-status-1"),
        **_FROM_CORE,
        "derived": {"reversed": False, "outcome_in_effect_id": None},  # Store._with_derived
    }
    incident = IncidentContext(
        id="INC-2026-0001",
        state=IncidentState.INVESTIGATING,
        created_at="2026-12-19T10:00:00+00:00",
        updated_at="2026-12-19T10:05:00+00:00",
        trigger_source="nthlayer-correlate",
        trigger_verdict_ids=["vrd-breach-1"],
        topology={"service": "fraud-detect", "upstream": ["payment-api"]},
        verdict_chain=["vrd-triage-1", "vrd-investigation-1"],
        last_completed_step_index=1,
        metadata={"case_id": "case-1"},
        service="fraud-detect",
    )
    return {
        "feed": _feed(400, "verdict:quality_breach", "assessment:correlation_snapshot"),
        "breaches_waiting": {breach["id"]: breach},
        "pruned_triggers": ["vrd-breach-0", "csn-fraud-detect-0"],  # oldest first
        "cooldowns": {"restart_service": {"fraud-detect": 1766138400.0}},
        "incidents": {incident.id: incident_context_to_dict(incident)},
    }


def _measure_seed() -> dict:
    """MeasureModule.get_state (measure/worker.py): every key it saves. The
    threshold entry is a KeyState plus the keys measure/thresholds/phase.py
    writes beside it (phase.py:318), and the ungoverned and governed keys name a breaching SLO and a stored
    threshold, the only ones restore_state keeps."""
    return {
        "slo_status": {_SLO: "breach"},
        "breach_decisions": {_SLO: {"decided": True,
                                    "decided_at": "2026-12-19T10:00:00+00:00",
                                    "autonomy_action": "reduced"}},
        "autonomy_levels": {"fraud-detect": "supervised"},
        "breach_severities": {_SLO: "critical"},
        "slo_ungoverned": [_SLO],
        "threshold_state": {_THRESHOLD: {
            **KeyState(last_evaluable="breach", armed=False).to_dict(),
            "service": "fraud-detect",
            "base": _THRESHOLD_BASE,
            "bounds_digest": _THRESHOLD_DIGEST,
            "last_signature": '{"bounds": [], "segments": [], "status": "breach", "type": "segments"}',
            "last_emitted_at": 1766138400.0,
        }},
        "threshold_last_run": 1766138400.0,
        "threshold_governed": [_THRESHOLD],
        "threshold_state_version": THRESHOLD_STATE_VERSION,
    }


SEEDS = {
    # CorrelateSessionModule.get_state (correlate/worker.py): the feed's
    # position, the snapshots core has not taken, oldest first, and
    # SessionManager.to_state's open windows (correlate/session.py). A restored
    # window holds no events, so event_count is 0 on both sides.
    "correlate": {
        "feed": _feed(300, "verdict:quality_breach", "verdict:autonomy_change",
                      "assessment:slo_status", "assessment:drift_signal"),
        "unsent": [_snapshot(0), _snapshot(1)],
        "windows": {"fraud-detect:production": {
            "opened_at": "2026-12-19T09:58:00+00:00",
            "last_event_at": "2026-12-19T10:00:00+00:00",
            "event_count": 0,
            "has_trigger": True,
        }},
    },
    # LearnOutcomeModule.get_state (learn/worker.py): both cursors, ISO 8601.
    "learn.outcome": {
        "cursor": "2026-12-19T10:00:00+00:00",
        "expiry_cursor": "2026-12-18T10:00:00+00:00",
    },
    # LearnRetrospectiveModule.get_state (learn/worker.py): the feed's position
    # and the snapshots still waiting out their quiet period, by snapshot id,
    # each as core returns it.
    "learn.retrospective": {
        "feed": _feed(200, "assessment:correlation_snapshot"),
        "pending": {_snapshot()["id"]: {**_snapshot(), **_FROM_CORE}},
    },
    "measure": _measure_seed(),
    "respond": _respond_seed(),
}


class _InProcessClient(CoreAPIClient):
    """CoreAPIClient, with its HTTP client pointed at core's ASGI app."""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url,
            )
        return self._client


class _NotRun(ModuleRunner):
    """The runner main() builds, with its loop not started: main() hands
    ``run()`` to asyncio.run, which here returns at once."""

    async def run(self) -> None:
        return None


def _serve_runner(monkeypatch) -> ModuleRunner:
    """The runner ``nthlayer-workers serve`` builds, with every module it
    registers, its client reaching core's app."""
    built: list[ModuleRunner] = []

    def record(*args, **kwargs) -> ModuleRunner:
        runner = _NotRun(*args, **kwargs)
        built.append(runner)
        return runner

    # main() imports CoreAPIClient inside its body, so it is looked up at its
    # source; ModuleRunner and init_telemetry are module-level names in cli.
    monkeypatch.setattr(api_client, "CoreAPIClient", _InProcessClient)
    monkeypatch.setattr(cli, "ModuleRunner", record)
    monkeypatch.setattr(cli, "init_telemetry", lambda *_a, **_k: None)
    monkeypatch.setattr(sys, "argv", ["nthlayer-workers", "serve", "--core-url", CORE_URL])
    cli.main()
    assert len(built) == 1, f"main() built {len(built)} runners, expected one"
    return built[0]


def _modules(runner: ModuleRunner) -> dict:
    modules = {reg.module.name: reg.module for reg in runner._modules}
    assert len(modules) == len(runner._modules), "two registered modules share a name"
    return modules


@pytest.fixture
def core(tmp_path):
    """A real core Store behind core's real app."""
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    return store


@pytest.fixture
def runners(core, monkeypatch):
    """Two runners as ``serve`` builds them: the one that saves before a
    restart and the one that restores after it. Built outside the event loop,
    since main() calls asyncio.run."""
    return _serve_runner(monkeypatch), _serve_runner(monkeypatch)


def test_every_registered_module_has_an_entry(runners):
    """The modules under test are exactly the ones serve registers."""
    registered = set(_modules(runners[0]))
    assert len(registered) >= 10, f"serve registered only {sorted(registered)}"
    covered = STATELESS | set(SEEDS)
    assert not STATELESS & set(SEEDS), "a module is both stateless and seeded"
    assert registered - covered == set(), "registered modules with no entry here"
    assert covered - registered == set(), "entries here for modules serve no longer registers"


async def test_state_survives_a_restart_through_core(runners):
    before, after = runners
    saving, restoring = _modules(before), _modules(after)

    fresh = {name: await module.get_state() for name, module in restoring.items()}
    for name, seed in SEEDS.items():
        await saving[name].restore_state(seed)
    saved = {name: await module.get_state() for name, module in saving.items()}
    for name, seed in SEEDS.items():
        assert saved[name] == seed, f"{name}: get_state() is not the seed it was given"
        assert saved[name] != fresh[name], f"{name}: a fresh module already saves this"
    for name in STATELESS:
        assert saved[name] == {}, f"{name}: no longer stateless; give it a seed"

    await before._persist_all_state()
    for name in saving:
        result = await before.client.get_component_state(name)
        assert result.ok, f"{name}: core holds no state after the save ({result.status_code})"

    for reg in after._modules:
        await after._restore_module(reg)
    unrestored = sorted(reg.module.name for reg in after._modules if not reg.restored)
    assert unrestored == [], f"the runner left these unrestored: {unrestored}"
    restored = {name: await module.get_state() for name, module in restoring.items()}
    for name in saving:
        assert restored[name] == saved[name], f"{name}: state changed across the restart"
