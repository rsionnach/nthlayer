"""The content options of three_tier_assertions.py's wait commands, against a
real nthlayer-core in one process (opensrm-yze8).

``integration-three-tier.sh`` and ``e2e-test.sh`` used to assert that a
breach verdict, a snapshot, a triage verdict and a case EXIST. They now
assert what those rows say. The full run is nightly and needs the whole
stack; this file checks the commands on every pull request that touches
them, and above all that each one refuses a row with the wrong content: a
content check nobody has seen fail is a presence check with more arguments.

The rows seeded here have the shapes nthlayer-workers writes, read from its
source at ``main`` on 2026-11-27, not from this helper:

- measure's SLO breach, ``measure/worker.py``: ``data`` = slo_name, slo_key,
  severity, judgment_type, target, current_value (percentages, opensrm-5fff.1).
  Every breach test runs twice (opensrm-ff9w): in that legacy shape, and in
  the shape opensrm-bdpr moves it to, built with nthlayer-common's own
  ``verdicts.create`` and ``to_dict``, with the values placed where Rob's
  2026-11-29 rulings on bdpr put them: the structured values in
  ``metadata.custom``, the human-readable line in ``subject.summary``, the
  evaluated assessment as an ``evidence`` relation, and no top-level ``data``.
- measure's threshold breach, ``measure/thresholds/phase.py``: ``data`` =
  threshold_key, threshold_type, severity (``THRESHOLD_BREACH_SEVERITY``,
  ``high``), outcome, breaching_bounds, summary; ``parent_ids`` = the
  evaluation's id. The evaluation's ``data`` is threshold_key and
  ``ThresholdOutcome.to_dict()``, built here with nthlayer-common's own
  classes. Assessments keep ``data`` under bdpr.
- correlate's snapshot, ``correlate/worker.py``: ``data.domain.service``,
  ``data.event_count``, ``data.parent_ids`` (the triggering breach ids).
- respond's case, ``respond/worker.py``: ``underlying_verdict`` is the
  breach id.

The severities expected of a breach are nthlayer-workers' documented
thresholds (its ``docs/architecture.md``, measure: under 200% of the error
budget consumed is low, 200% to under 500% high, 500% and over critical), worked by hand
in BUDGET_CASES below, not computed by the code under test.

The bench check is exercised with a stand-in for ``fetch_case_bench``: this
environment is core's and has no nthlayer-bench. The real bench call is
covered by the integration run.

CI: ``.github/workflows/retrospective-seam.yml``, siblings at ``main``. By
hand, from the ecosystem root:

    uv run --frozen --directory nthlayer-core --extra dev python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_three_tier_content.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import os
import shlex
import subprocess
import sys
import types
from pathlib import Path

import httpx
import pytest
import structlog
from httpx import ASGITransport
from nthlayer_common import verdicts
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_common.manifest.evaluation import BoundResult, ThresholdOutcome
from nthlayer_core import server
from nthlayer_core.store import Store

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "three_tier_assertions_content", HERE / "three_tier_assertions.py",
)
assert _spec and _spec.loader
tta = importlib.util.module_from_spec(_spec)
sys.modules["three_tier_assertions_content"] = tta
_spec.loader.exec_module(tta)

CORE_URL = "http://core-in-process"
BREACH = "vrd-breach-fraud-detect-reversal_rate-1a2b3c4d"
SNAPSHOT = "csn-fraud-detect-production-1a2b3c4d"


class _InProcessClient(CoreAPIClient):
    """CoreAPIClient, with its HTTP client pointed at core's ASGI app."""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url,
            )
        return self._client


@pytest.fixture(autouse=True)
def _core_logs_to_stderr():
    """Core's log lines go to stderr, away from the stdout these tests read.

    Core runs in this process, and structlog prints to stdout by default. In
    the real run core is another process, so nothing it logs can reach a
    command's KEY=value output (opensrm-hgve). test_three_tier_retrospective.py has the
    same fixture."""
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=sys.stderr))
    yield
    structlog.reset_defaults()


@pytest.fixture
def store(tmp_path):
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    return store


@pytest.fixture
def core(store, monkeypatch):
    """The real app over a real Store, and the commands' client rewired to it."""
    monkeypatch.setattr(tta, "CoreAPIClient", _InProcessClient)
    return _InProcessClient(base_url=CORE_URL)


def _args(**kwargs) -> argparse.Namespace:
    """A command's arguments. The poll is short: a row that does not match
    never will, so a refusal costs a fraction of a second."""
    defaults = {
        "core_url": CORE_URL, "timeout": 0.3, "interval": 0.05, "service": None,
        "where": None, "contains": None, "at_least": None, "severity_by_budget": False,
    }
    return argparse.Namespace(**{**defaults, **kwargs})


def _kv(capsys) -> dict[str, str]:
    return dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines() if line)


async def _post(result_coro) -> None:
    result = await result_coro
    assert result.ok, (result.status_code, result.error, result.detail)


SHAPES = ["legacy", "to_dict"]


@pytest.fixture(params=SHAPES)
def shape(request) -> str:
    assert len(SHAPES) == 2
    return request.param


def _measure_verdict(shape: str, *, verdict_id: str, service: str, created_at: str,
                     payload: dict, summary: str | None = None,
                     evidence: tuple[str, ...] = (),
                     relation: tuple[str, str] = ("evidence", "assessment")) -> dict:
    """A measure verdict as workers writes it: the legacy flat dict, or the
    Verdict.to_dict shape of opensrm-bdpr. ``relation`` is the (kind,
    target_kind) each ``evidence`` id is related by in the to_dict shape."""
    if shape == "legacy":
        data = dict(payload)
        if summary is not None:
            data["summary"] = summary
        return {"id": verdict_id, "type": "quality_breach", "service": service,
                "created_at": created_at, "parent_ids": list(evidence), "data": data}
    assert shape == "to_dict", shape
    v = verdicts.create(
        subject={"type": "custom", "ref": f"{service}:{payload.get('slo_name')}",
                 "summary": summary or f"quality breach on {service}", "service": service},
        judgment={"action": "flag", "confidence": 1.0},
        producer={"system": "nthlayer-measure"},
        metadata={"custom": dict(payload)},
    )
    v.id, v.verdict_type, v.service = verdict_id, "quality_breach", service
    kind, target_kind = relation
    v.relations = [verdicts.Relation(kind=kind, id=a, target_kind=target_kind)
                   for a in evidence]
    row = verdicts.to_dict(v)
    row["created_at"] = created_at
    # The rulings' "no top-level data mirror": a row with both would let a
    # reader that mixes the two places pass.
    assert "data" not in row and row["parent_ids"] == []
    return row


def _breach_data(**overrides) -> dict:
    """measure's breach data for the harness scenario: reversal_rate, target
    98.5, settled SLI 92.0, which is 433% of the budget: high."""
    data = {
        "slo_name": "reversal_rate", "slo_key": "fraud-detect:reversal_rate",
        "severity": "high", "judgment_type": "reversal_rate",
        "target": 98.5, "current_value": 92.0,
    }
    return {**data, **overrides}


async def _breach(core, shape: str, *, breach_id: str = BREACH, service: str = "fraud-detect",
                  minute: int = 0, **data) -> None:
    await _post(core.submit_verdict(_measure_verdict(
        shape, verdict_id=breach_id, service=service,
        created_at=f"2026-11-27T10:{minute:02d}:00+00:00", payload=_breach_data(**data),
    )))


BREACH_ARGS = {
    "verdict_type": "quality_breach", "service": "fraud-detect",
    "where": ["payload.slo_name=reversal_rate", "payload.judgment_type=reversal_rate",
              "payload.target=98.5"],
    "severity_by_budget": True,
}


# --- the severity table ------------------------------------------------------

# (target, current_value, severity). Consumption = (target - current) /
# (100 - target) * 100, worked by hand against the documented thresholds.
# The doc's "200-500% = high / >500% = critical" leaves exactly 500% to
# either side: it is critical (Rob's ruling, 2026-11-27, opensrm-yze8).
BUDGET_CASES = [
    (98.5, 98.0, "low"),        # 0.5 / 1.5 = 33%
    (98.5, 95.6, "low"),        # 2.9 / 1.5 = 193%
    (98.5, 95.5, "high"),       # 3.0 / 1.5 = 200%, the boundary is high
    (98.5, 92.0, "high"),       # 6.5 / 1.5 = 433%, the harness's settled SLI
    (98.5, 91.3, "high"),       # 7.2 / 1.5 = 480%
    (98.5, 91.0, "critical"),   # 7.5 / 1.5 = 500%: critical, by the ruling above
    (98.5, 60.0, "critical"),   # 38.5 / 1.5 = 2567%
    (99.0, 97.5, "low"),        # 1.5 / 1.0 = 150%
    (99.0, 96.0, "high"),       # 3.0 / 1.0 = 300%
    (100.0, 99.9, "critical"),  # no budget at all
]


@pytest.mark.parametrize(("target", "current", "severity"), BUDGET_CASES)
def test_budget_severity_follows_the_documented_thresholds(target, current, severity):
    assert len(BUDGET_CASES) == 10
    assert tta.budget_severity(target, current) == severity


# --- finding 1: the breach ---------------------------------------------------


async def test_a_consistent_breach_is_accepted(core, shape, capsys):
    await _breach(core, shape)

    await tta.cmd_wait_verdict_type(_args(**BREACH_ARGS))

    assert _kv(capsys) == {
        "VERDICT_ID": BREACH,
        "VERDICT_CREATED_AT": "2026-11-27T10:00:00+00:00",
        "VERDICT_SERVICE": "fraud-detect",
        "VERDICT_SEVERITY": "high",
    }


@pytest.mark.parametrize(("current", "severity"), [(98.0, "low"), (92.0, "high"), (60.0, "critical")])
async def test_each_severity_is_accepted_when_the_value_earns_it(core, shape, capsys, current, severity):
    """The first breach may fire anywhere between just under target and the
    settled SLI, so no one severity is expected, only the consistent one."""
    await _breach(core, shape, current_value=current, severity=severity)

    await tta.cmd_wait_verdict_type(_args(**BREACH_ARGS))

    assert _kv(capsys)["VERDICT_SEVERITY"] == severity


# What opensrm-pa2w shipped (critical for every breach), and the other ways a
# breach's content can be wrong while a breach still exists.
WRONG_BREACHES = [
    {"severity": "critical"},                               # pa2w: 433% is high
    {"severity": "low"},
    {"current_value": 98.0, "severity": "high"},            # 33% is low
    {"severity": None},
    {"target": 0.985, "current_value": 0.92},               # ratios, not percentages
    {"current_value": 0.92},                                # a ratio beside a percentage
    # The same ratio with the severity its arithmetic gives (6505%): what a
    # pa2w-shaped bug writes. Only the percentage floor refuses it.
    {"current_value": 0.92, "severity": "critical"},
    {"current_value": 99.0, "severity": "low"},             # not below target: no breach
    {"current_value": None},
    {"target": 99.0, "severity": "critical"},               # not the manifest's target
    {"slo_name": "availability"},
    {"judgment_type": None},
]


@pytest.mark.parametrize("wrong", WRONG_BREACHES)
async def test_a_breach_with_wrong_content_is_refused(core, shape, capsys, wrong):
    assert len(WRONG_BREACHES) == 12
    await _breach(core, shape, **wrong)
    # The same row passes the presence check this replaces.
    await tta.cmd_wait_verdict_type(_args(verdict_type="quality_breach", service="fraud-detect"))
    assert _kv(capsys)["VERDICT_ID"] == BREACH

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_verdict_type(_args(**BREACH_ARGS))

    assert capsys.readouterr().out == ""


# Breaches whose severity agrees with their own arithmetic, so only the
# percentage bounds refuse them. Checked with --severity-by-budget alone:
# BREACH_ARGS' payload.target=98.5 would refuse them first.
NOT_PERCENTAGES = [
    {"target": 100.5, "severity": "critical"},                    # over 100: no budget, "critical"
    {"target": 0.985, "current_value": 0.92, "severity": "low"},  # ratios: 0.07% of the budget
]


@pytest.mark.parametrize("wrong", NOT_PERCENTAGES)
async def test_a_self_consistent_breach_outside_the_percentage_range_is_refused(core, shape, capsys, wrong):
    assert len(NOT_PERCENTAGES) == 2
    await _breach(core, shape, **wrong)

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_verdict_type(_args(
            verdict_type="quality_breach", service="fraud-detect", severity_by_budget=True))

    assert capsys.readouterr().out == ""


async def test_a_value_of_another_type_does_not_match_its_spelling(core, shape, capsys):
    """--where compares a string with a string: JSON true is not "True"."""
    await _breach(core, shape, slo_name=True)

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_verdict_type(_args(
            verdict_type="quality_breach", service="fraud-detect", where=["payload.slo_name=True"]))

    assert capsys.readouterr().out == ""


async def test_a_number_matches_to_within_rounding(core, shape, capsys):
    """98.5 computed (98.50000000001) is still the target 98.5; 98.6 is not."""
    await _breach(core, shape, target=98.5 + 1e-11)

    await tta.cmd_wait_verdict_type(_args(
        verdict_type="quality_breach", service="fraud-detect", where=["payload.target=98.5"]))
    assert _kv(capsys)["VERDICT_ID"] == BREACH

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_verdict_type(_args(
            verdict_type="quality_breach", service="fraud-detect", where=["payload.target=98.6"]))


async def test_the_matching_breach_is_found_behind_a_newer_one_that_does_not_match(core, shape, capsys):
    """Core returns verdicts newest first. A second, newer row must not hide
    the one the harness is waiting for (the review's finding 8)."""
    await _breach(core, shape, minute=0)
    await _breach(core, shape, breach_id="vrd-breach-newer", minute=5, slo_name="availability")

    await tta.cmd_wait_verdict_type(_args(**BREACH_ARGS))

    assert _kv(capsys)["VERDICT_ID"] == BREACH


async def test_no_options_still_means_the_newest_row(core, shape, capsys):
    await _breach(core, shape, minute=0)
    await _breach(core, shape, breach_id="vrd-breach-newer", minute=5, slo_name="availability")

    await tta.cmd_wait_verdict_type(_args(verdict_type="quality_breach", service="fraud-detect"))

    assert _kv(capsys)["VERDICT_ID"] == "vrd-breach-newer"


# --- finding 2: the snapshot -------------------------------------------------


async def _snapshot(core, *, service: str = "fraud-detect", parent_ids=(BREACH,),
                    event_count: int = 3, snapshot_id: str = SNAPSHOT) -> None:
    await _post(core.submit_assessment({
        "id": snapshot_id, "kind": "correlation_snapshot", "service": service,
        "created_at": "2026-11-27T10:01:00+00:00",
        "data": {
            "domain": {"service": service, "environment": "production"},
            "event_count": event_count, "parent_ids": list(parent_ids),
        },
    }))


def _snapshot_args() -> argparse.Namespace:
    return _args(
        kind="correlation_snapshot", service="fraud-detect",
        where=["data.domain.service=fraud-detect"],
        contains=[f"data.parent_ids={BREACH}"], at_least=["data.event_count=1"],
    )


async def test_the_snapshot_that_names_the_breach_is_accepted(core, capsys):
    await _snapshot(core)

    await tta.cmd_wait_assessment_kind(_snapshot_args())

    assert _kv(capsys)["ASSESSMENT_ID"] == SNAPSHOT


WRONG_SNAPSHOTS = [
    {"parent_ids": ("vrd-breach-of-another-run",)},
    {"parent_ids": ()},
    {"event_count": 0},
    {"service": "payment-api"},
]


@pytest.mark.parametrize("wrong", WRONG_SNAPSHOTS)
async def test_a_snapshot_with_wrong_content_is_refused(core, shape, capsys, wrong):
    assert len(WRONG_SNAPSHOTS) == 4
    await _snapshot(core, **wrong)
    # Present, for the check this replaces (which named no service).
    await tta.cmd_wait_assessment_kind(_args(kind="correlation_snapshot"))
    assert _kv(capsys)["ASSESSMENT_ID"] == SNAPSHOT

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_assessment_kind(_snapshot_args())

    assert capsys.readouterr().out == ""


# --- finding 4: the case's anchor --------------------------------------------


async def _case(core, shape, *, underlying_verdict: str = BREACH) -> None:
    await _breach(core, shape)
    await _post(core.create_case({
        "id": "case-1", "kind": "incident", "created_at": "2026-11-27T10:02:00+00:00",
        "underlying_verdict": underlying_verdict, "service": "fraud-detect", "priority": "P1",
    }))


async def test_the_case_anchored_on_the_breach_is_accepted(core, shape, capsys):
    await _case(core, shape)

    await tta.cmd_wait_case(_args(service="fraud-detect", where=[f"underlying_verdict={BREACH}"]))

    assert _kv(capsys)["CASE_UNDERLYING_VERDICT"] == BREACH


async def test_a_case_anchored_on_another_verdict_is_refused(core, shape, capsys):
    await _breach(core, shape, breach_id="vrd-breach-of-another-run", minute=1)
    await _case(core, shape, underlying_verdict="vrd-breach-of-another-run")
    await tta.cmd_wait_case(_args(service="fraud-detect"))
    assert _kv(capsys)["CASE_ID"] == "case-1"

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_case(
            _args(service="fraud-detect", where=[f"underlying_verdict={BREACH}"]),
        )

    assert capsys.readouterr().out == ""


# --- one run's rows: --created-after (opensrm-gtdg) --------------------------
#
# demo.sh scenario run twice against one start read the first run's rows:
# core lists assessments and verdicts newest first and cases by priority,
# with nothing tying a row to the run that waits for it. Every wait after
# step 2 now takes --created-after, the run's start. The rows' created_at
# are zoned ISO 8601 times: core stores what the producer sent (store.py),
# and the producers stamp datetime.now(UTC) (nthlayer-common verdicts/core.py,
# workers correlate/worker.py).

RUN_STARTED = "2026-11-27T10:03:00+00:00"


def _after(**kwargs) -> argparse.Namespace:
    return _args(created_after=tta._aware_timestamp(RUN_STARTED), **kwargs)


async def test_a_breach_of_an_earlier_run_is_refused_and_this_runs_is_taken(core, shape, capsys):
    await _breach(core, shape, minute=0)
    with pytest.raises(TimeoutError):
        await tta.cmd_wait_verdict_type(_after(**BREACH_ARGS))
    assert capsys.readouterr().out == ""

    await _breach(core, shape, breach_id="vrd-breach-this-run", minute=5)
    await tta.cmd_wait_verdict_type(_after(**BREACH_ARGS))

    assert _kv(capsys)["VERDICT_ID"] == "vrd-breach-this-run"


async def test_a_row_created_at_the_run_start_is_this_runs(core, shape, capsys):
    await _breach(core, shape, minute=3)

    await tta.cmd_wait_verdict_type(_after(**BREACH_ARGS))

    assert _kv(capsys)["VERDICT_ID"] == BREACH


async def test_a_snapshot_of_an_earlier_run_is_refused_and_this_runs_is_taken(core, capsys):
    await _snapshot(core)  # 10:01, before the run
    with pytest.raises(TimeoutError):
        await tta.cmd_wait_assessment_kind(_after(kind="correlation_snapshot"))
    assert capsys.readouterr().out == ""

    await _post(core.submit_assessment({
        "id": "csn-this-run", "kind": "correlation_snapshot", "service": "fraud-detect",
        "created_at": "2026-11-27T10:04:00+00:00",
        "data": {"domain": {"service": "fraud-detect"}, "event_count": 1, "parent_ids": []},
    }))
    await tta.cmd_wait_assessment_kind(_after(kind="correlation_snapshot"))

    assert _kv(capsys)["ASSESSMENT_ID"] == "csn-this-run"


async def test_an_open_case_of_an_earlier_run_is_refused_and_this_runs_leased_case_is_taken(
        core, store, shape, capsys):
    """The 478h minors: core lists open cases oldest first, so an earlier
    run's pending case came first; and a case the presenter has claimed in
    Bench is leased, which state=pending missed."""
    await _case(core, shape)  # case-1, pending, 10:02
    with pytest.raises(TimeoutError):
        await tta.cmd_wait_case(_after(service="fraud-detect"))
    assert capsys.readouterr().out == ""

    await _post(core.create_case({
        "id": "case-this-run", "kind": "incident", "created_at": "2026-11-27T10:06:00+00:00",
        "underlying_verdict": BREACH, "service": "fraud-detect", "priority": "P1",
    }))
    assert store.acquire_lease("case-this-run", "presenter", "2999-01-01T00:00:00+00:00")
    await tta.cmd_wait_case(_after(service="fraud-detect"))

    assert _kv(capsys)["CASE_ID"] == "case-this-run"


async def test_this_runs_case_is_found_behind_more_than_a_page_of_earlier_cases(core, shape, capsys):
    """Core serves cases by priority, then oldest first (store.py), so with
    earlier runs' cases piling up this run's comes last: the wait must still
    reach it, past the 50 the case wait once asked for."""
    for i in range(60):
        await _post(core.create_case({
            "id": f"case-earlier-{i:02d}", "kind": "incident",
            "created_at": f"2026-11-27T09:{i:02d}:00+00:00",
            "underlying_verdict": BREACH, "service": "fraud-detect", "priority": "P1",
        }))
    await _post(core.create_case({
        "id": "case-this-run", "kind": "incident", "created_at": "2026-11-27T10:06:00+00:00",
        "underlying_verdict": BREACH, "service": "fraud-detect", "priority": "P1",
    }))

    await tta.cmd_wait_case(_after(service="fraud-detect"))

    assert _kv(capsys)["CASE_ID"] == "case-this-run"


CREATED_AT_NOT_SHOWN = [None, 42, "", "not a time", "2026-11-27T10:05:00"]


@pytest.mark.parametrize("created_at", CREATED_AT_NOT_SHOWN)
def test_a_row_whose_time_cannot_be_read_with_a_zone_is_refused(created_at):
    assert len(CREATED_AT_NOT_SHOWN) == 5
    row = {"id": "r"} if created_at is None else {"id": "r", "created_at": created_at}

    assert tta._created_before(row, tta._aware_timestamp(RUN_STARTED)) is not None


ARGS_REFUSED = ["2026-11-27T10:03:00", "yesterday", ""]


@pytest.mark.parametrize("value", ARGS_REFUSED)
@pytest.mark.parametrize("command", ["wait-verdict-type", "wait-assessment-kind", "wait-case"])
def test_a_run_start_without_a_zone_is_a_usage_error(command, value, capsys):
    assert len(ARGS_REFUSED) == 3
    positional = {"wait-verdict-type": ["triage"], "wait-assessment-kind": ["correlation_snapshot"],
                  "wait-case": []}[command]

    with pytest.raises(SystemExit) as exc:
        tta.main([command, *positional, "--created-after", value])

    assert exc.value.code == 2


RUN_START_ZONES = ["UTC", "Asia/Kolkata", "America/Los_Angeles"]


@pytest.mark.parametrize("zone", RUN_START_ZONES)
def test_the_demo_stamps_the_run_start_as_the_utc_time_it_is(zone):
    """The command demo.sh stamps RUN_STARTED with, read from demo.sh and run
    on a host in *zone*: the --created-after option reads it, and it is the
    real time, not local time labelled +00:00, which would bind the waits to
    the wrong window on any host off UTC."""
    assert len(RUN_START_ZONES) == 3
    lines = [line.strip() for line in (HERE.parent / "demo" / "demo.sh").read_text().splitlines()
             if line.strip().startswith("RUN_STARTED=$(date ")]
    assert len(lines) == 1, lines
    argv = shlex.split(lines[0][len("RUN_STARTED=$("):-1])
    stamp = subprocess.run(argv, check=True, capture_output=True, text=True,
                           env={**os.environ, "TZ": zone}).stdout.strip()

    started = tta._aware_timestamp(stamp)
    assert abs(started - dt.datetime.now(dt.UTC)) < dt.timedelta(minutes=2), (zone, stamp)


# --- finding 7: heartbeat health ---------------------------------------------


async def test_a_fresh_heartbeat_is_healthy(core, capsys):
    await _post(core.heartbeat("measure", "instance-1"))

    await tta.cmd_wait_heartbeat(_args(component=None, expect_health="healthy"))

    assert _kv(capsys) == {"HEARTBEAT_COMPONENT": "measure", "HEARTBEAT_HEALTH": "healthy"}


async def test_a_stale_heartbeat_is_refused_as_healthy(core, store, capsys):
    """Core calls a component degraded once its heartbeat is older than the
    threshold. The row still exists, which is all the old check asked."""
    await _post(core.heartbeat("measure", "instance-1"))
    conn = store._get_conn()
    conn.execute("UPDATE heartbeats SET last_seen = '2026-01-01T00:00:00+00:00'")
    conn.commit()
    await tta.cmd_wait_heartbeat(_args(component=None, expect_health=None))
    assert _kv(capsys)["HEARTBEAT_HEALTH"] == "degraded"

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_heartbeat(_args(component=None, expect_health="healthy"))

    assert capsys.readouterr().out == ""


# --- finding 6: bench returns THIS case --------------------------------------


@pytest.fixture
def bench(monkeypatch):
    """A stand-in for nthlayer_bench.sre.case_bench, which core's environment
    does not have: fetch_case_bench returns a view of the given case ids."""
    returned: list[str] = []

    async def fetch_case_bench(client, *, state, limit):
        flat = [types.SimpleNamespace(case_id=cid, priority="P1") for cid in returned]
        return types.SimpleNamespace(flat=flat)

    module = types.ModuleType("nthlayer_bench.sre.case_bench")
    module.fetch_case_bench = fetch_case_bench
    for name in ("nthlayer_bench", "nthlayer_bench.sre"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "nthlayer_bench.sre.case_bench", module)
    return returned


def _bench_args(expect_case_id: str | None) -> argparse.Namespace:
    return argparse.Namespace(core_url=CORE_URL, state="pending", limit=50,
                              expect_case_id=expect_case_id)


async def test_bench_returning_the_case_is_accepted(core, bench, capsys):
    bench.extend(["case-older", "case-1"])

    await tta.cmd_fetch_case_via_bench(_bench_args("case-1"))

    assert _kv(capsys)["BENCH_CASE_COUNT"] == "2"


async def test_bench_returning_only_other_cases_is_refused(core, bench, capsys):
    bench.append("case-older")
    await tta.cmd_fetch_case_via_bench(_bench_args(None))
    assert _kv(capsys)["BENCH_CASE_ID"] == "case-older"

    with pytest.raises(SystemExit) as exc_info:
        await tta.cmd_fetch_case_via_bench(_bench_args("case-1"))

    assert exc_info.value.code == 1
    assert capsys.readouterr().out == ""


# --- the shape decides where a measure verdict is read (opensrm-ff9w) ---------


async def test_a_to_dict_breach_is_not_read_from_a_stray_legacy_data(core, capsys):
    """A to_dict verdict is read only in metadata.custom: right values left in
    a top-level data beside an empty custom do not pass."""
    row = _measure_verdict("to_dict", verdict_id=BREACH, service="fraud-detect",
                           created_at="2026-11-27T10:00:00+00:00", payload={})
    row["data"] = _breach_data()
    await _post(core.submit_verdict(row))

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_verdict_type(_args(**BREACH_ARGS))

    assert capsys.readouterr().out == ""


def test_a_payload_path_on_a_row_with_no_payload_is_absent():
    assert tta._lookup({"id": "x"}, "payload.slo_name") is tta._MISSING
    assert tta._lookup({"id": "x", "data": [1]}, "payload.slo_name") is tta._MISSING
    assert tta._lookup({"id": "x", "data": {"slo_name": "a"}}, "payload.slo_name") == "a"


# --- the threshold breach (integration-thresholds.sh) -------------------------

TB_SERVICE = "calibration-breach-gate"
ECE = "maximum_expected_calibration_error"
BRIER = "maximum_brier_score"
TB_KEY = "calibration-breach-gate:calibration~a1b2c3d4"
TB_EVAL = "jte-calibration-breach-gate-calibration-1a2b3c4d"
TB_BREACH = "vrd-tbreach-calibration-breach-gate-calibration-1a2b3c4d"

# The scenario of integration-thresholds.sh: ECE 0.12 > 0.03 breaches, Brier
# 0.02 <= 0.05 is within.
TB_OUTCOME = ThresholdOutcome(type="calibration", status="breach", bounds=(
    BoundResult(bound=BRIER, status="within", measured=0.02, limit=0.05, reason=None),
    BoundResult(bound=ECE, status="breach", measured=0.12, limit=0.03, reason=None),
))
TB_WITHIN = ThresholdOutcome(type="calibration", status="within", bounds=(
    BoundResult(bound=BRIER, status="within", measured=0.02, limit=0.05, reason=None),
    BoundResult(bound=ECE, status="within", measured=0.01, limit=0.03, reason=None),
))


async def _evaluation(core, *, assessment_id: str = TB_EVAL, outcome=TB_OUTCOME,
                      threshold_key: str = TB_KEY) -> None:
    await _post(core.submit_assessment({
        "id": assessment_id, "kind": "judgment_threshold_evaluation", "service": TB_SERVICE,
        "created_at": "2026-11-27T10:00:00+00:00",
        "data": {"threshold_key": threshold_key, "outcome": outcome.to_dict()},
    }))


def _tb_payload(**overrides) -> dict:
    payload = {
        "threshold_key": TB_KEY, "threshold_type": "calibration", "severity": "high",
        "outcome": TB_OUTCOME.to_dict(),
        "breaching_bounds": [{"bound": ECE, "measured": 0.12, "limit": 0.03}],
    }
    return {**payload, **overrides}


async def _threshold_breach(core, shape: str, *, summary: str | None = None,
                            evidence: tuple[str, ...] = (TB_EVAL,), **payload) -> None:
    await _post(core.submit_verdict(_measure_verdict(
        shape, verdict_id=TB_BREACH, service=TB_SERVICE,
        created_at="2026-11-27T10:00:01+00:00", payload=_tb_payload(**payload),
        summary=(f"calibration threshold breach on {TB_SERVICE}: {ECE} 0.12 > 0.03"
                 if summary is None else summary),
        evidence=evidence,
    )))


def _tb_args() -> argparse.Namespace:
    return _args(service=TB_SERVICE, bound=ECE, measured=0.12, severity="high",
                 expect_breaching=[ECE], threshold_type="calibration")


async def test_the_threshold_breach_and_its_evaluation_are_accepted(core, shape, capsys):
    await _evaluation(core)
    await _threshold_breach(core, shape)

    await tta.cmd_wait_threshold_breach(_tb_args())

    assert _kv(capsys) == {
        "THRESHOLD_BREACH_ID": TB_BREACH, "THRESHOLD_BREACH_SEVERITY": "high",
        "THRESHOLD_BREACH_PARENT": TB_EVAL, "THRESHOLD_BREACH_LIMIT": "0.03",
    }


# Each is wrong in one respect the command checks after it has found the
# breach naming the bound, so each must end in _fail, not a timeout.
WRONG_THRESHOLD_BREACHES = [
    {"severity": "critical"},
    {"breaching_bounds": [{"bound": ECE, "measured": 0.12, "limit": 0.03},
                          {"bound": BRIER, "measured": 0.02, "limit": 0.05}]},
    {"summary": f"calibration threshold breach on {TB_SERVICE}"},  # names no bound
    {"evidence": ()},                                              # judged on nothing
    {"evidence": ("jte-not-on-core",)},
    {"threshold_key": "calibration-breach-gate:calibration~ffffffff"},
]


@pytest.mark.parametrize("wrong", WRONG_THRESHOLD_BREACHES)
async def test_a_threshold_breach_with_wrong_content_is_refused(core, shape, capsys, wrong):
    assert len(WRONG_THRESHOLD_BREACHES) == 6
    await _evaluation(core)
    await _threshold_breach(core, shape, **wrong)

    with pytest.raises(SystemExit) as exc_info:
        await tta.cmd_wait_threshold_breach(_tb_args())

    assert exc_info.value.code == 1
    assert capsys.readouterr().out == ""


async def test_a_threshold_breach_judged_on_a_within_evaluation_is_refused(core, shape, capsys):
    await _evaluation(core, outcome=TB_WITHIN)
    await _threshold_breach(core, shape)

    with pytest.raises(SystemExit):
        await tta.cmd_wait_threshold_breach(_tb_args())

    assert capsys.readouterr().out == ""


async def test_a_breach_without_the_threshold_type_is_not_a_threshold_breach(core, shape, capsys):
    """An SLO breach of the same service carries slo_name, not threshold_type."""
    await _evaluation(core)
    await _threshold_breach(core, shape, threshold_type=None)

    with pytest.raises(TimeoutError):
        await tta.cmd_wait_threshold_breach(_tb_args())

    assert capsys.readouterr().out == ""


async def test_a_to_dict_threshold_breach_is_not_judged_on_its_parent_ids(core, capsys):
    """In the to_dict shape the evaluation is an evidence relation; the same
    id in parent_ids, where the ruling forbids assessment ids, does not count."""
    await _evaluation(core)
    row = _measure_verdict(
        "to_dict", verdict_id=TB_BREACH, service=TB_SERVICE,
        created_at="2026-11-27T10:00:01+00:00", payload=_tb_payload(),
        summary=f"calibration threshold breach on {TB_SERVICE}: {ECE} 0.12 > 0.03",
    )
    row["parent_ids"] = [TB_EVAL]
    await _post(core.submit_verdict(row))

    with pytest.raises(SystemExit):
        await tta.cmd_wait_threshold_breach(_tb_args())



# Relations RELATION_RULES allows a to_dict verdict to carry that name the
# evaluation but are not the "evidence -> assessment" the threshold breach is
# judged on: a trigger of the assessment, or evidence that is a verdict.
OTHER_RELATIONS = [("trigger", "assessment"), ("evidence", "verdict")]


@pytest.mark.parametrize("relation", OTHER_RELATIONS)
async def test_a_to_dict_threshold_breach_related_otherwise_is_refused(core, capsys, relation):
    assert len(OTHER_RELATIONS) == 2
    kind, target_kind = relation
    assert target_kind in verdicts.RELATION_RULES[kind].target_kinds
    await _evaluation(core)
    await _post(core.submit_verdict(_measure_verdict(
        "to_dict", verdict_id=TB_BREACH, service=TB_SERVICE,
        created_at="2026-11-27T10:00:01+00:00", payload=_tb_payload(),
        summary=f"calibration threshold breach on {TB_SERVICE}: {ECE} 0.12 > 0.03",
        evidence=(TB_EVAL,), relation=relation,
    )))

    with pytest.raises(SystemExit) as exc_info:
        await tta.cmd_wait_threshold_breach(_tb_args())

    assert exc_info.value.code == 1
    assert capsys.readouterr().out == ""

# --- PATH=VALUE ---------------------------------------------------------------

# What a caller types -> what the row must hold. Only a finite number is read
# as a number; everything else, ids and JSON-looking words included, is the
# string it is.
SPLIT_CASES = [
    ("data.target=98.5", ("data.target", 98.5)),
    ("data.event_count=1", ("data.event_count", 1)),
    (f"underlying_verdict={BREACH}", ("underlying_verdict", BREACH)),
    ("data.label=true", ("data.label", "true")),
    ("data.label=null", ("data.label", "null")),
    ("data.label=NaN", ("data.label", "NaN")),
    ("data.label=Infinity", ("data.label", "Infinity")),
    ("data.note=a=b", ("data.note", "a=b")),
    ("data.note=", ("data.note", "")),
]


@pytest.mark.parametrize(("spec", "expected"), SPLIT_CASES)
def test_a_value_is_a_number_only_when_it_reads_as_a_finite_one(spec, expected):
    assert len(SPLIT_CASES) == 9
    path, value = tta._split(spec)
    assert (path, value, type(value)) == (*expected, type(expected[1]))


@pytest.mark.parametrize("spec", ["no-equals-sign", "=value"])
def test_a_spec_without_a_path_or_a_value_is_refused(spec):
    with pytest.raises(SystemExit) as exc_info:
        tta._split(spec)
    assert exc_info.value.code == 1


async def test_a_string_field_matches_a_word_that_is_also_json(core, shape, capsys):
    await _breach(core, shape, slo_name="true")

    await tta.cmd_wait_verdict_type(_args(
        verdict_type="quality_breach", service="fraud-detect", where=["payload.slo_name=true"],
    ))

    assert _kv(capsys)["VERDICT_ID"] == BREACH


# --- the option parser, as the scripts call it -------------------------------


async def test_the_scripts_argument_lists_parse_and_pass(core, shape, capsys):
    """The exact options integration-three-tier.sh passes, through main()."""
    await _case(core, shape)
    await _snapshot(core)
    common = ["--core-url", CORE_URL, "--timeout", "0.3", "--interval", "0.05"]

    codes = [
        await _main(["wait-verdict-type", "quality_breach", "--service", "fraud-detect",
                     "--where", "payload.slo_name=reversal_rate",
                     "--where", "payload.judgment_type=reversal_rate",
                     "--where", "payload.target=98.5", "--severity-by-budget", *common]),
        await _main(["wait-assessment-kind", "correlation_snapshot", "--service", "fraud-detect",
                     "--where", "data.domain.service=fraud-detect",
                     "--contains", f"data.parent_ids={BREACH}",
                     "--at-least", "data.event_count=1", *common]),
        await _main(["wait-case", "--service", "fraud-detect",
                     "--where", f"underlying_verdict={BREACH}", *common]),
    ]

    assert codes == [0, 0, 0]
    assert _kv(capsys)["CASE_UNDERLYING_VERDICT"] == BREACH


async def test_main_exits_one_when_the_content_never_matches(core, shape, capsys):
    await _breach(core, shape, severity="critical")

    code = await _main(["wait-verdict-type", "quality_breach", "--service", "fraud-detect",
                        "--severity-by-budget", "--core-url", CORE_URL,
                        "--timeout", "0.3", "--interval", "0.05"])

    assert code == 1
    assert capsys.readouterr().out == ""


async def _main(argv: list[str]) -> int:
    """main() calls asyncio.run, which cannot nest in the test's loop: run it
    in a worker thread."""
    import asyncio

    return await asyncio.to_thread(tta.main, argv)
