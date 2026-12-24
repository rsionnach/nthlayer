"""Run one eval case once through the real NthLayer pipeline (opensrm-pf17.2).

Real nthlayer-core (its Starlette app over ``ASGITransport``, a fresh
``Store`` and ``ManifestCatalogue``) and real nthlayer-workers modules
(``CorrelateSessionModule``, ``RespondModule``) in one process, as
``test/test_change_ingestion_seam.py`` sets them up, then on through respond's
whole agent pipeline. Spec: "One run".

The harness sends core only what the pipeline would see in production:
topology as manifests, changes, and breaches. A case's ``provenance`` and its
signals' ``ref`` handles never leave this process.

The model is the caller's choice: ``RunConfig.model`` goes to respond, and
correlate's summary reads ``NTHLAYER_MODEL`` at import, so ``run_eval.py``
sets that before importing this module.
"""
from __future__ import annotations

import json
import random
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_common.changes import ChangeEvent, change_to_dict
from nthlayer_common.cloudevents import wrap_assessment, wrap_change
from nthlayer_core import server
from nthlayer_core.catalogue import ManifestCatalogue
from nthlayer_core.store import Store
from nthlayer_workers.correlate.worker import CorrelateSessionModule
from nthlayer_workers.measure.verdict_shape import slo_breach_verdict
from nthlayer_workers.respond.config import RespondConfig
from nthlayer_workers.respond.types import TERMINAL_STATES, IncidentState
from nthlayer_workers.respond.worker import RespondModule

from eval.cases import DECOY_WINDOW_SECONDS, Case, assign_change_ids, build_decoys, signal_lead

CORE_URL = "http://core-in-process"
# The case's LATEST signal is this far in the past, as the seam test's breach
# is: correlate closes a window on a gap measured from its last event, so a
# signal in the future would hold the window open and no snapshot would come.
T_OFFSET_SECONDS = 5
MAX_CORRELATE_CYCLES = 5
MAX_RESPOND_CYCLES = 10
# Respond stops driving an incident here; worker mode forces approval on
# every proposed action, so this is where a finished pipeline rests.
_SETTLED = TERMINAL_STATES | {IncidentState.AWAITING_APPROVAL}


@dataclass
class RunConfig:
    model: str
    root_cause_threshold: float = 0.7
    # Decoys are drawn inside this window, so the two must stay one value.
    lookback_seconds: float = float(DECOY_WINDOW_SECONDS)
    skew_seconds: float = 60.0


@dataclass
class RunResult:
    case_id: str
    run_index: int
    change_ids: dict[str, str] = field(default_factory=dict)  # ref -> change id
    snapshot: dict | None = None
    incident: dict | None = None  # scored_service's incident, as get_state() holds it
    other_incidents: list[dict] = field(default_factory=list)
    stage_error: str | None = None
    wall_seconds: float = 0.0


class _InProcessClient(CoreAPIClient):
    """CoreAPIClient, with its HTTP client pointed at core's ASGI app."""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url,
            )
        return self._client


async def run_case(
    case: Case,
    run_index: int,
    config: RunConfig,
    workdir: Path,
    *,
    rng: random.Random | None = None,
) -> RunResult:
    """Run ``case`` once. Never raises: a failure is ``stage_error``.

    ``rng`` draws the change IDs; omitted, they are fresh from the OS.
    """
    started = time.monotonic()
    result = RunResult(case_id=case.id, run_index=run_index)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    store: Store | None = None
    client: _InProcessClient | None = None
    try:
        catalogue = _catalogue(case, workdir / "specs")
        store = Store(str(workdir / "core.db"))
        server.set_store(store)
        server.set_catalogue(catalogue)
        client = _InProcessClient(base_url=CORE_URL)
        await _drive(case, config, client, rng or random.Random(uuid.uuid4().int), result)
    except Exception as exc:  # noqa: BLE001 - one case failing never stops the eval
        result.stage_error = f"exception: {type(exc).__name__}: {exc}"
    finally:
        server.set_catalogue(None)
        server.set_store(None)
        for close in (client.close if client else None, store.close if store else None):
            if close is None:
                continue
            try:
                outcome = close()
                if hasattr(outcome, "__await__"):
                    await outcome
            except Exception as exc:  # noqa: BLE001 - run_case never raises
                result.stage_error = result.stage_error or (
                    f"exception: cleanup: {type(exc).__name__}: {exc}")
        result.wall_seconds = time.monotonic() - started
    return result


async def _drive(case: Case, config: RunConfig, client: CoreAPIClient,
                 rng: random.Random, result: RunResult) -> None:
    await post_signals(case, client, rng, result)
    await drive(case, config, client, result)


def correlate_module(config: RunConfig, client: CoreAPIClient) -> CorrelateSessionModule:
    """Correlate as the eval runs it: windows close at once (gap 0)."""
    return CorrelateSessionModule(
        client=client, gap_seconds=0.0,
        change_lookback_seconds=config.lookback_seconds,
        change_skew_seconds=config.skew_seconds,
    )


def respond_module(config: RunConfig, client: CoreAPIClient) -> RespondModule:
    return RespondModule(client=client, config=RespondConfig(
        model=config.model, root_cause_threshold=config.root_cause_threshold,
    ))


async def post_signals(case: Case, client: CoreAPIClient, rng: random.Random,
                       result: RunResult, *, now: datetime | None = None) -> None:
    """Post ``case``'s changes, decoys and breaches to core, timed against
    ``now`` (default: the clock), and record the change IDs drawn from
    ``rng`` in ``result``.

    Correlate reads breaches past a cursor it never moves back, skipping any
    at or before it, and T (the first breach) is ``signal_lead(case)`` seconds
    before ``now``. On one core, a later case's first breach must fall after
    the earlier case's last, so its ``now`` must be at least the earlier
    ``now`` plus its own lead plus one whole second
    (``sim.schedule.Scheduler`` spaces starts so).
    """
    # T is the first breach; a case may place signals after it (positive ``at``).
    latest = signal_lead(case)
    now = now or datetime.now(UTC)
    t = now.replace(microsecond=0) - timedelta(seconds=latest + T_OFFSET_SECONDS)

    changes = [s for s in case.signals if s["kind"] == "change"] + build_decoys(case)
    result.change_ids = assign_change_ids(changes, rng)
    for change in changes:
        await _post_change(client, change, result.change_ids[change["ref"]], t)
    for signal in case.signals:
        if signal["kind"] == "slo_breach":
            await _post_slo_breach(client, signal, t)
        elif signal["kind"] == "quality_breach":
            await _post_quality_breach(client, signal, t)


async def drive(case: Case, config: RunConfig, client: CoreAPIClient, result: RunResult, *,
                correlate: CorrelateSessionModule | None = None,
                respond: RespondModule | None = None,
                known_snapshot_ids: set[str] | None = None) -> None:
    """Drive the posted case through correlate and respond until settled.

    By default each call builds its own modules, as one eval run does. A
    caller that keeps modules for many cases on one core (Night Shift) passes
    them in, and ``known_snapshot_ids``: the snapshot IDs core held before this
    case's signals were posted. Only snapshots and incidents new to this call
    are this case's, so an earlier case's never stands in for it. On the
    eval's fresh store everything is new, so the eval's result is unchanged.
    """
    if (correlate is not None or respond is not None) and known_snapshot_ids is None:
        raise ValueError("shared modules need known_snapshot_ids: without them an "
                         "earlier case's snapshot would count as this case's")
    scored = case.answer_key["scored_service"]
    known = set(known_snapshot_ids or ())
    correlate = correlate or correlate_module(config, client)
    seen = 0
    for _ in range(MAX_CORRELATE_CYCLES):
        await correlate.process_cycle()
        # New snapshots only: core returns the newest first, at most a page,
        # so a count of the page stalls once the store holds more than that.
        count = len(await snapshot_ids(client) - known)
        if count == seen:
            break
        seen = count
    snapshots = [s for s in await _snapshots(client)
                 if s.get("id") not in known
                 and (s.get("data") or {}).get("domain", {}).get("service") == scored]
    if not snapshots:
        result.stage_error = "correlate_no_snapshot"
        return
    result.snapshot = snapshots[0]

    respond = respond or respond_module(config, client)
    earlier = set((await respond.get_state())["incidents"])
    incidents: dict[str, Any] = {}
    for _ in range(MAX_RESPOND_CYCLES):
        await respond.process_cycle()
        incidents = (await respond.get_state())["incidents"]
        # Settled means this case's incidents: an earlier one left unsettled
        # on shared modules must not hold every later case for all cycles.
        mine = [i for key, i in incidents.items() if key not in earlier]
        if mine and all(i["state"] in _SETTLED for i in mine):
            break
    plain = [_plain(i) for key, i in incidents.items() if key not in earlier]
    result.incident, result.other_incidents = scored_incident(plain, result.snapshot["id"])
    if result.incident is None:
        result.stage_error = "respond_no_incident"


async def snapshot_ids(client: CoreAPIClient) -> set[str]:
    """The IDs of the correlation snapshots core holds now."""
    return {s["id"] for s in await _snapshots(client) if s.get("id")}


def scored_incident(incidents: list[dict], snapshot_id: str) -> tuple[dict | None, list[dict]]:
    """The incident respond opened from the scored snapshot (its
    ``trigger_verdict_ids`` name it), and every other incident."""
    for incident in incidents:
        if snapshot_id in (incident.get("trigger_verdict_ids") or []):
            return incident, [i for i in incidents if i is not incident]
    return None, list(incidents)


def _catalogue(case: Case, specs: Path) -> ManifestCatalogue:
    """Core's catalogue, one v2 ServiceManifest per topology service.

    The catalogue skips a manifest it cannot load with only a warning, so a
    missing service is raised here: a run on a partial topology would score
    correlate for a fault in the case file.
    """
    specs.mkdir(parents=True, exist_ok=True)
    for service in case.topology:
        (specs / f"{service['name']}.yaml").write_text(yaml.safe_dump(service_manifest(service), sort_keys=False))
    catalogue = ManifestCatalogue(specs)
    loaded = set(catalogue.load())
    missing = sorted({s["name"] for s in case.topology} - loaded)
    if missing:
        raise RuntimeError(f"core did not load the manifests for {', '.join(missing)}")
    return catalogue


def service_manifest(service: dict) -> dict:
    """A v2 ServiceManifest, dependencies named as the spec does
    (``component:default/<name>``; opensrm/spec/v2/examples/services/worker.yaml)."""
    spec: dict[str, Any] = {
        "owner": {"group": "group:default/eval"},
        "service": {"name": service["name"], "type": service.get("type", "api")},
    }
    if service["dependencies"]:
        spec["dependencies"] = [{"service": f"component:default/{d}"} for d in service["dependencies"]]
    metadata: dict[str, Any] = {"name": service["name"], "namespace": "default"}
    if service.get("tier"):
        metadata["labels"] = {"tier": service["tier"]}
    return {"apiVersion": "opensrm.nthlayer.io/v2", "kind": "ServiceManifest",
            "metadata": metadata, "spec": spec}


async def _post_change(client: CoreAPIClient, change: dict, change_id: str, t: datetime) -> None:
    record = change_to_dict(ChangeEvent(
        id=change_id, service=change["service"], change_type=change["change_type"],
        occurred_at=t + timedelta(seconds=change["at"]),
        summary=change.get("summary"), details=change.get("details") or None,
    ))
    _require(await client.submit_change(wrap_change(record, component="eval")), "change")


async def _post_slo_breach(client: CoreAPIClient, signal: dict, t: datetime) -> None:
    """A breached ``slo_status`` assessment, in observe's shape
    (nthlayer-workers observe/slo/collector.py, results_to_assessments)."""
    data: dict[str, Any] = {"slo_name": signal["slo"], "objective": signal.get("target"),
                            "status": "EXHAUSTED"}
    if signal.get("current") is not None:
        data["current_sli"] = signal["current"]
    assessment = {
        "id": f"asm-{uuid.uuid4().hex[:12]}",
        "created_at": (t + timedelta(seconds=signal["at"])).isoformat(),
        "kind": "slo_status", "service": signal["service"],
        "producer": "nthlayer-observe", "data": data,
    }
    _require(await client.submit_assessment(wrap_assessment(assessment, component="observe")),
             "slo_breach")


async def _post_quality_breach(client: CoreAPIClient, signal: dict, t: datetime) -> None:
    """A ``quality_breach`` verdict from measure's own builder."""
    verdict = slo_breach_verdict(
        verdict_id=f"vrd-{uuid.uuid4().hex[:12]}", service=signal["service"],
        slo_name=signal["slo"], slo_key=signal["slo"], severity="high",
        judgment_type=None, target=signal.get("target"),
        current_value=signal.get("current"), evaluation_id=None,
    )
    verdict["created_at"] = (t + timedelta(seconds=signal["at"])).isoformat()
    _require(await client.submit_verdict(verdict), "quality_breach")


async def _snapshots(client: CoreAPIClient) -> list[dict]:
    result = await client.get_assessments(kind="correlation_snapshot", limit=1000)
    _require(result, "snapshot read")
    return list(result.data or [])


def _require(result, what: str) -> None:
    if not result.ok:
        raise RuntimeError(f"core refused the {what}: {result.status_code} {result.error}")


def _plain(incident: dict) -> dict:
    """Enums and datetimes as plain JSON values, so results serialise."""
    return json.loads(json.dumps(incident, default=str))
