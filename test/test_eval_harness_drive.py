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
