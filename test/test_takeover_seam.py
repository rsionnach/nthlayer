"""A worker that repeats another's unsaved work, against real nthlayer-core
(opensrm-vsgd). Two modules share core and no state, as a standby and the
worker it takes over from do.

Decision: docs/superpowers/decisions/workers-derived-record-ids.md.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_common.cloudevents import wrap_verdict
from nthlayer_common.verdicts import create, to_dict
from nthlayer_core import server
from nthlayer_core.catalogue import ManifestCatalogue
from nthlayer_core.store import Store
from nthlayer_workers.correlate.worker import CorrelateSessionModule
from nthlayer_workers.respond.config import RespondConfig
from nthlayer_workers.respond.types import AgentRole, IncidentState
from nthlayer_workers.respond.worker import RespondModule

SERVICE = "checkout"


class _InProcessClient(CoreAPIClient):
    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url)
        return self._client


@pytest.fixture
def core(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    monkeypatch.delenv("NTHLAYER_CORE_TOKENS_FILE", raising=False)
    specs = tmp_path / "specs"
    specs.mkdir()
    catalogue = ManifestCatalogue(specs)
    catalogue.load()
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    server.set_catalogue(catalogue)
    yield _InProcessClient(base_url="http://core-in-process")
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


async def _respond(client, answers) -> RespondModule:
    module = RespondModule(client=client, config=RespondConfig(model="stub-model"))
    module._agents = module._build_agents()
    for role, agent in module._agents.items():
        agent._call_model_structured = AsyncMock(return_value=json.dumps(answers[role]))
    for _ in range(3):
        await module.process_cycle()
    return module


async def _all_verdicts(client) -> dict:
    result = await client.get_verdicts(limit=100)
    assert result.ok
    return {v["id"]: v for v in result.data}


async def test_a_takeover_leaves_one_snapshot_one_case_and_one_verdict_a_step(core):
    breach = create(
        subject={"type": "agent_output", "ref": SERVICE, "summary": "breach", "service": SERVICE},
        judgment={"action": "flag", "confidence": 0.9, "reasoning": "over target"},
        producer={"system": "nthlayer-measure"},
        metadata={"custom": {"slo_name": "reversal_rate", "current_value": 0.2, "target": 0.05}})
    breach.verdict_type = "quality_breach"
    breach.service = SERVICE
    breach.timestamp = datetime.now(UTC) - timedelta(seconds=30)
    posted = await core.submit_verdict(wrap_verdict(to_dict(breach), component="measure"))
    assert posted.ok, posted

    for _ in range(2):
        correlate = CorrelateSessionModule(client=core, gap_seconds=0.0)
        for _ in range(3):
            await correlate.process_cycle()
    snapshots = (await core.get_assessments(kind="correlation_snapshot", limit=10)).data
    assert len(snapshots) == 1
    assert snapshots[0]["data"]["parent_ids"] == [breach.id]

    first = await _respond(core, _answers("first", "rollback", SERVICE))
    stored = await _all_verdicts(core)
    assert len(stored) == 5  # the breach and one for each agent
    second = await _respond(core, _answers("second", "scale_up", "other"))

    assert await _all_verdicts(core) == stored
    assert len((await core.get_cases(service=SERVICE)).data) == 1
    (one,), (two,) = first._incidents.values(), second._incidents.values()
    assert two.id == one.id
    assert two.verdict_chain == one.verdict_chain
    assert two.state == one.state == IncidentState.AWAITING_APPROVAL
    for role in AgentRole:
        assert getattr(two, role.value) == getattr(one, role.value), role
