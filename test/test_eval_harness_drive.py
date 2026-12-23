"""``eval.harness.drive`` with caller-owned modules on one core (opensrm-tmws).

Night Shift (docs/superpowers/specs/2026-12-16-night-shift-design.md) drives
many cases through one core and one long-lived correlate and respond. A case's
result must then be that case's own snapshot and incident, never an earlier
case's. Same CI and canned stub as ``test_eval_harness.py``.
"""
from __future__ import annotations

import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from nthlayer_core import server  # noqa: E402
from nthlayer_core.store import Store  # noqa: E402

import eval.harness as harness  # noqa: E402
from eval.cases import CASES_DIR, load_case  # noqa: E402
from eval.harness import (  # noqa: E402
    CORE_URL,
    RunConfig,
    RunResult,
    _InProcessClient,
    correlate_module,
    drive,
    post_signals,
    respond_module,
    snapshot_ids,
)

SAMPLE = CASES_DIR / "sample-01.yaml"
assert SAMPLE.is_file(), SAMPLE


@pytest.fixture
def core(monkeypatch, tmp_path):
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    case = load_case(SAMPLE)
    catalogue = harness._catalogue(case, tmp_path / "specs")
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    server.set_catalogue(catalogue)
    client = _InProcessClient(base_url=CORE_URL)
    yield case, client
    server.set_catalogue(None)
    server.set_store(None)
    store.close()


# Two cases on one cluster, spaced as a night's schedule spaces them: past
# correlate's change lookback and skew, plus a minute (the design's cooldown),
# so the first case's changes are out of the second's reach. Closer, and the
# first case's real changes are correctly candidates for the second.
COOLDOWN = timedelta(seconds=RunConfig(model="-").lookback_seconds
                     + RunConfig(model="-").skew_seconds + 60)
START = datetime.now(UTC) - 2 * COOLDOWN


async def _one(case, config, client, correlate, respond, rng, nth=0):
    result = RunResult(case_id=case.id, run_index=nth)
    known = await snapshot_ids(client)
    await post_signals(case, client, rng, result, now=START + nth * COOLDOWN)
    await drive(case, config, client, result, correlate=correlate, respond=respond,
                known_snapshot_ids=known)
    return result


async def test_second_case_on_shared_modules_gets_its_own_snapshot_and_incident(core):
    case, client = core
    config = RunConfig(model="stub-model")
    correlate, respond = correlate_module(config, client), respond_module(config, client)
    rng = random.Random(7)

    first = await _one(case, config, client, correlate, respond, rng)
    second = await _one(case, config, client, correlate, respond, rng, nth=1)

    for result in (first, second):
        assert result.stage_error is None, result.stage_error
    assert second.snapshot["id"] != first.snapshot["id"]
    # The second snapshot names the second case's changes, not the first's.
    candidates = {c["id"] for c in second.snapshot["data"]["change_candidates"]}
    assert candidates <= set(second.change_ids.values())
    assert second.incident["id"] != first.incident["id"]
    assert second.snapshot["id"] in second.incident["trigger_verdict_ids"]
    # The first case's incident is no longer "other" to the second case.
    assert first.incident["id"] not in {i["id"] for i in second.other_incidents}


async def test_earlier_snapshot_is_never_this_cases(core):
    """Every snapshot already in core is excluded: with none new, the case
    ends correlate_no_snapshot instead of taking an earlier one."""
    case, client = core
    config = RunConfig(model="stub-model")
    correlate, respond = correlate_module(config, client), respond_module(config, client)
    first = await _one(case, config, client, correlate, respond, random.Random(1))
    assert first.stage_error is None, first.stage_error

    again = RunResult(case_id=case.id, run_index=1)
    await drive(case, config, client, again, correlate=correlate, respond=respond,
                known_snapshot_ids=await snapshot_ids(client))
    assert again.stage_error == "correlate_no_snapshot"
    assert again.snapshot is None


@pytest.mark.parametrize("shared", ["correlate", "respond"])
async def test_shared_modules_without_known_snapshot_ids_are_refused(core, shared):
    """Without the IDs core held before, every snapshot on a shared core would
    count as this case's: refused, not guessed."""
    case, client = core
    config = RunConfig(model="stub-model")
    modules = {"correlate": correlate_module(config, client),
               "respond": respond_module(config, client)}
    with pytest.raises(ValueError, match="known_snapshot_ids"):
        await drive(case, config, client, RunResult(case_id=case.id, run_index=0),
                    **{shared: modules[shared]})


class _Page:
    def __init__(self, data):
        self.ok, self.data, self.status_code, self.error = True, data, 200, None


class _CappedClient:
    """Core's snapshot read, newest first, at most ``cap`` rows: the store
    already holds a full page of earlier cases' snapshots."""

    def __init__(self, snapshots, cap):
        self.snapshots, self.cap = snapshots, cap

    async def get_assessments(self, kind, limit):
        return _Page(list(reversed(self.snapshots))[:min(limit, self.cap)])


class _Correlate:
    """Emits one snapshot for ``service`` on each of its first ``emit`` cycles."""

    def __init__(self, client, service, emit):
        self.client, self.service, self.emit, self.cycles = client, service, emit, 0

    async def process_cycle(self):
        self.cycles += 1
        if self.cycles <= self.emit:
            self.client.snapshots.append(
                {"id": f"new-{self.cycles}", "data": {"domain": {"service": self.service}}})


class _Respond:
    """Respond's state: ``earlier`` already there, plus one settled incident
    for the newest snapshot from its first cycle on."""

    def __init__(self, client, earlier):
        self.client, self.state, self.cycles = client, dict(earlier), 0

    async def get_state(self):
        return {"incidents": dict(self.state)}

    async def process_cycle(self):
        self.cycles += 1
        newest = self.client.snapshots[-1]["id"]
        self.state["mine"] = {"state": harness.IncidentState.AWAITING_APPROVAL,
                              "trigger_verdict_ids": [newest]}


async def test_correlate_keeps_cycling_while_snapshots_arrive_past_a_full_page():
    """With a full page of earlier snapshots, the page length never changes;
    only the count of new snapshots shows correlate still emitting."""
    case = load_case(SAMPLE)
    scored = case.answer_key["scored_service"]
    earlier = [{"id": f"old-{n}", "data": {"domain": {"service": scored}}} for n in range(3)]
    client = _CappedClient(list(earlier), cap=3)
    correlate = _Correlate(client, scored, emit=3)
    result = RunResult(case_id=case.id, run_index=0)
    await drive(case, RunConfig(model="-"), client, result, correlate=correlate,
                respond=_Respond(client, {}), known_snapshot_ids={s["id"] for s in earlier})
    assert correlate.cycles == 4  # three that emitted, one that did not
    assert result.snapshot["id"] == "new-3"


async def test_respond_settles_on_this_cases_incidents_not_an_earlier_stuck_one():
    """An earlier case's incident that never settles must not hold this case
    for every respond cycle."""
    case = load_case(SAMPLE)
    scored = case.answer_key["scored_service"]
    client = _CappedClient([], cap=1000)
    stuck = {"earlier": {"state": harness.IncidentState.INVESTIGATING, "trigger_verdict_ids": []}}
    assert harness.IncidentState.INVESTIGATING not in harness._SETTLED
    respond = _Respond(client, stuck)
    result = RunResult(case_id=case.id, run_index=0)
    await drive(case, RunConfig(model="-"), client, result,
                correlate=_Correlate(client, scored, emit=1), respond=respond,
                known_snapshot_ids=set())
    assert respond.cycles == 1
    assert result.incident is not None and result.stage_error is None


def test_respond_module_forwards_the_root_cause_threshold():
    config = RunConfig(model="stub-model", root_cause_threshold=0.42)
    module = respond_module(config, _CappedClient([], cap=1))
    assert module.config.root_cause_threshold == 0.42
    assert module.config.model == "stub-model"
