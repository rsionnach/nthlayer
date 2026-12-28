"""One nthlayer-workers process takes over from another, against the real
nthlayer-core app, all in one process (opensrm-hkcw).

- Repeated work: two workers that share core and no saved state leave one
  snapshot, one case and one verdict per agent step (opensrm-vsgd).
- The lease: two runners with correlate and respond. One runs them and the
  other stands by until core gives it the leases, once they expire if the
  first was killed, at once if it stopped cleanly (opensrm-6aww).

Workers' own lease tests run against a fake core, and core's lease tests
without a worker. Here core's clock and store decide who holds a lease.

Decisions, in docs/superpowers/decisions/: workers-derived-record-ids.md,
workers-module-leases.md.

CI: ``.github/workflows/takeover-seam.yml``, siblings at ``main``. By hand,
from the ecosystem root:

    uv run --frozen --isolated --directory nthlayer-core --extra dev \\
        --with-editable ../nthlayer-workers python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_takeover_seam.py
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_common.cloudevents import wrap_verdict
from nthlayer_core import server
from nthlayer_core.catalogue import ManifestCatalogue
from nthlayer_core.store import Store
from nthlayer_workers.correlate.worker import CorrelateSessionModule
from nthlayer_workers.leases import LeaseTimes
from nthlayer_workers.measure.verdict_shape import slo_breach_verdict
from nthlayer_workers.respond.config import RespondConfig
from nthlayer_workers.respond.types import AgentRole, IncidentState
from nthlayer_workers.respond.worker import RespondModule
from nthlayer_workers.runner import ModuleRunner

CORE_URL = "http://core-in-process"
SERVICE = "checkout"
MODULES = ("correlate", "respond")
# Workers' own times, shortened: three seconds is the wait after a kill, and an
# event loop held up for less than stop_after does not cost a process its lease.
TIMES = LeaseTimes(ttl=3, stop_after=2.5, renew_every=0.2, retry_every=0.1)
BOUND = 20.0


class _InProcessClient(CoreAPIClient):
    """CoreAPIClient, with its HTTP client pointed at core's ASGI app.
    ``cut_off`` makes every call fail, as from a process that is gone."""

    cut_off = False

    async def _get_client(self) -> httpx.AsyncClient:
        if self.cut_off:
            raise httpx.ConnectError("this process is gone")
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url)
        return self._client


@pytest.fixture
def core(tmp_path: Path, monkeypatch):
    """A client of the real core app, on a Store and an empty catalogue."""
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    # Core in its open mode: with a tokens file it refuses a client without one.
    monkeypatch.delenv("NTHLAYER_CORE_TOKENS_FILE", raising=False)
    specs = tmp_path / "specs"
    specs.mkdir()
    catalogue = ManifestCatalogue(specs)
    catalogue.load()
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    server.set_catalogue(catalogue)
    yield _InProcessClient(base_url=CORE_URL)
    server.set_catalogue(None)
    server.set_store(None)
    store.close()


def _answers(tag: str, action: str, target: str) -> dict:
    return {
        AgentRole.TRIAGE: {"severity": 1, "blast_radius": [tag], "affected_slos": [],
                           "assigned_team": tag, "reasoning": tag, "confidence": 0.9},
        AgentRole.INVESTIGATION: {
            "hypotheses": [{"description": tag, "confidence": 0.8, "evidence": [tag],
                            "change_candidate": None}],
            "root_cause": tag, "root_cause_confidence": 0.8, "reasoning": tag},
        AgentRole.COMMUNICATION: {
            "updates": [{"channel": "slack", "content": tag, "update_type": "initial"}],
            "reasoning": tag, "confidence": 0.7},
        AgentRole.REMEDIATION: {
            "proposed_action": action, "target": target, "risk_assessment": tag,
            "requires_human_approval": True, "reasoning": tag, "confidence": 0.8},
    }


def _respond_module(client, answers) -> RespondModule:
    module = RespondModule(client=client, config=RespondConfig(model="stub-model"))
    module._agents = module._build_agents()
    for role, agent in module._agents.items():
        agent._call_model_structured = AsyncMock(return_value=json.dumps(answers[role]))
    return module


async def _run_respond(client, answers) -> RespondModule:
    module = _respond_module(client, answers)
    for _ in range(3):
        await module.process_cycle()
    return module


async def _all_verdicts(client) -> dict:
    result = await client.get_verdicts(limit=100)
    assert result.ok
    return {v["id"]: v for v in result.data}


async def _post_breach(client) -> str:
    """The verdict measure writes when a judgment SLO starts to breach."""
    breach = slo_breach_verdict(
        verdict_id="vrd-breach-checkout-reversal_rate-0", service=SERVICE,
        slo_name="reversal_rate", slo_key=f"{SERVICE}:reversal_rate", severity="high",
        judgment_type="reversal_rate", target=98.5, current_value=92.0, evaluation_id=None)
    posted = await client.submit_verdict(wrap_verdict(breach, component="measure"))
    assert posted.ok, posted
    return breach["id"]


async def test_repeated_work_leaves_one_snapshot_one_case_and_one_verdict_a_step(core):
    breach_id = await _post_breach(core)

    for _ in range(2):
        correlate = CorrelateSessionModule(client=core, gap_seconds=0.0)
        for _ in range(3):
            await correlate.process_cycle()
    snapshots = (await core.get_assessments(kind="correlation_snapshot", limit=10)).data
    assert len(snapshots) == 1
    assert snapshots[0]["data"]["parent_ids"] == [breach_id]

    first = await _run_respond(core, _answers("first", "rollback", SERVICE))
    stored = await _all_verdicts(core)
    assert len(stored) == 5  # the breach and one for each agent
    second = await _run_respond(core, _answers("second", "scale_up", "other"))

    assert await _all_verdicts(core) == stored
    assert len((await core.get_cases(service=SERVICE)).data) == 1
    (one,), (two,) = first._incidents.values(), second._incidents.values()
    assert two.id == one.id
    assert two.verdict_chain == one.verdict_chain
    assert two.state == one.state == IncidentState.AWAITING_APPROVAL
    for role in AgentRole:
        assert getattr(two, role.value) == getattr(one, role.value), role


class _Process:
    """One workers process: a runner with correlate and respond, each on a
    client of its own, as ``nthlayer-workers serve`` builds them."""

    def __init__(self, name: str, answers: dict) -> None:
        self.name = name
        self.clients = [_InProcessClient(base_url=CORE_URL) for _ in range(3)]
        lease_client, correlate_client, respond_client = self.clients
        self.runner = ModuleRunner(client=lease_client, instance_id=name, tick_interval=0.02,
                                   heartbeat_interval=0.1, lease_times=TIMES)
        self.runner.register(
            CorrelateSessionModule(client=correlate_client, gap_seconds=0.0),
            interval_seconds=0.05, client=correlate_client)
        self.respond = _respond_module(respond_client, answers)
        self.runner.register(self.respond, interval_seconds=0.05, client=respond_client)
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.runner.run())

    async def stop(self) -> None:
        self.runner.request_shutdown()
        await asyncio.wait_for(self.task, BOUND)

    async def kill(self) -> None:
        """End it with nothing more reaching core, as SIGKILL does."""
        for client in self.clients:
            client.cut_off = True
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    @property
    def incident(self):
        (incident,) = self.respond._incidents.values()
        return incident

    def model_calls(self) -> dict[str, int]:
        return {role.value: agent._call_model_structured.await_count
                for role, agent in self.respond._agents.items()}


@pytest.fixture
async def start(core):
    """Start processes, and end those a failed test leaves running."""
    processes: list[_Process] = []

    def _start(name: str, answers: dict,
               remediation: Callable[..., Awaitable] | None = None) -> _Process:
        process = _Process(name, answers)
        processes.append(process)
        if remediation is not None:
            process.respond._agents[AgentRole.REMEDIATION]._call_model_structured = AsyncMock(
                side_effect=remediation)
        process.start()
        return process

    yield _start
    for process in processes:
        await process.kill()


async def _until(condition: Callable[[], Awaitable[object]], *running: _Process) -> None:
    """Wait for the condition. A process in ``running`` that ends fails the
    wait with its own error, not with a timeout."""
    async with asyncio.timeout(BOUND):
        while not await condition():
            for process in running:
                if process.task.done():
                    process.task.result()
                    pytest.fail(f"{process.name} stopped")
            await asyncio.sleep(0.02)


def _found(result) -> bool:
    """Whether core has it. Any failure but core's 404 fails the test."""
    assert result.ok or (result.status_code, result.error) == (404, "not_found"), result
    return result.ok


async def _leases(client) -> dict[str, dict]:
    """Core's row for each module's lease; a module without one is left out."""
    rows = {m: await client.get_named_lease(f"workers:{m}") for m in MODULES}
    return {m: r.data for m, r in rows.items() if _found(r)}


async def _saved_incidents(client) -> dict:
    """The incidents in respond's state in core. An idle cycle saves none."""
    result = await client.get_component_state("respond")
    return result.data["incidents"] if _found(result) else {}


async def _holds_all(client, process: _Process) -> bool:
    leases = await _leases(client)
    return [m for m, row in leases.items()
            if row["holder"].startswith(f"{process.name}/")] == list(MODULES)


async def _module_status(client, process: _Process) -> dict[str, dict]:
    """What the process last told core of its modules; {} before it has."""
    result = await client.get_heartbeats()
    assert result.ok, result
    beats = [b for b in result.data if b["instance_id"] == process.name]
    return beats[0]["state"]["module_status"] if beats else {}


async def _stands_by(client, process: _Process, leases: dict[str, dict]) -> bool:
    """Whether the process's heartbeat names, for every module, the holder
    core has on the lease."""
    status = await _module_status(client, process)
    return {m: s["lease_holder"] for m, s in status.items()} == {
        m: row["holder"] for m, row in leases.items()}


async def _one_snapshot_and_one_case(client) -> None:
    assert len((await client.get_assessments(kind="correlation_snapshot", limit=10)).data) == 1
    assert len((await client.get_cases(service=SERVICE)).data) == 1


def _at(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)


async def test_a_standby_finishes_a_killed_workers_incident_once_its_leases_expire(core, start):
    await _post_breach(core)

    async def hang(*_args, **_kwargs) -> None:
        await asyncio.Event().wait()

    first = start("first", _answers("first", "rollback", SERVICE), remediation=hang)

    async def in_remediation() -> bool:
        return first.model_calls()["remediation"] == 1

    await _until(in_remediation, first)
    done_by_first = await _all_verdicts(core)
    assert len(done_by_first) == 4  # the breach, triage, investigation, communication
    granted = await _leases(core)

    second = start("second", _answers("second", "scale_up", "other"))
    await _until(lambda: _stands_by(core, second, granted), first, second)

    # Past the expiry read above, core still has the first grant: renewed while
    # the cycle hangs, never let go and granted again.
    await asyncio.sleep(TIMES.ttl)
    held = await _leases(core)
    for module in MODULES:
        assert held[module]["holder"] == granted[module]["holder"]
        assert held[module]["acquired_at"] == granted[module]["acquired_at"]
    status = await _module_status(core, second)
    assert {m: (s["restored"], s["last_success"]) for m, s in status.items()} == dict.fromkeys(
        MODULES, (False, None))

    await first.kill()
    after_kill = await _leases(core)
    assert after_kill.keys() == granted.keys(), "a killed process gave its leases up"
    assert await _saved_incidents(core) == {}, "the incident was saved: nothing to work out again"

    await _until(lambda: _holds_all(core, second), second)
    taken = await _leases(core)
    for module in MODULES:
        assert _at(taken[module]["acquired_at"]) >= _at(after_kill[module]["expires_at"])

    await _until(lambda: _saved_incidents(core), second)
    stored = await _all_verdicts(core)
    assert len(stored) == 5
    assert {i: v for i, v in stored.items() if i in done_by_first} == done_by_first
    await _one_snapshot_and_one_case(core)
    assert second.incident.state == IncidentState.AWAITING_APPROVAL
    assert set(second.incident.verdict_chain) <= stored.keys()
    # The first's stored answers are kept, and only the missing step is new.
    assert second.incident.triage.reasoning == "first"
    assert second.incident.investigation.reasoning == "first"
    assert second.incident.remediation.proposed_action == "scale_up"


async def test_a_standby_goes_on_from_the_state_a_clean_stop_saved(core, start):
    await _post_breach(core)
    first = start("first", _answers("first", "rollback", SERVICE))

    async def proposed() -> bool:
        return len(await _all_verdicts(core)) == 5

    await _until(proposed, first)
    leases = await _leases(core)
    second = start("second", _answers("second", "scale_up", "other"))
    await _until(lambda: _stands_by(core, second, leases), first, second)

    await first.stop()
    # Given up, not left to expire: free, or the standby's already.
    assert [row["holder"] for row in (await _leases(core)).values()
            if row["holder"].startswith("first/")] == []
    stored = await _all_verdicts(core)
    after_stop = await _module_status(core, first)
    assert {m: s["lease_held"] for m, s in after_stop.items()} == dict.fromkeys(MODULES, False)
    await _until(lambda: _holds_all(core, second), second)

    async def ran() -> bool:
        return all(reg.last_success is not None for reg in second.runner._modules)

    await _until(ran, second)
    assert second.incident == first.incident
    assert second.incident.state == IncidentState.AWAITING_APPROVAL
    assert set(second.model_calls().values()) == {0}
    assert await _all_verdicts(core) == stored
    await _one_snapshot_and_one_case(core)
