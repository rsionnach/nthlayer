"""An infrastructure breach's late case, through real nthlayer-core and real
nthlayer-workers in one process (opensrm-jxp4, from opensrm-czlx).

An infrastructure SLO breach reaches core as an observe ``slo_status``
assessment, not a verdict. Correlate turns it into a correlation snapshot with
no ``parent_ids`` (only quality-score events set them), so respond has no
breach verdict to anchor the incident's case on. It opens the case late,
anchored on the first verdict it writes for the incident: triage's, or the
degraded escalation triage writes when its model call fails (decision
``docs/superpowers/decisions/eager-case-creation.md``, "Addendum 2026-12-16").

Workers' own tests of this (``tests/respond/test_late_case.py``) mock core.
Here the snapshot is correlate's, written to and read back from real core, and
the case and the lineage walk the Bench makes from it are core's answers:
``GET /cases/{id}`` is ok, ``GET /verdicts/{anchor}/ancestors`` is 200, and
``GET /verdicts/{anchor}/descendants`` holds the rest of respond's chain.

CI: ``.github/workflows/infra-case-seam.yml``, siblings at ``main``. By hand,
from the ecosystem root (``--frozen`` keeps core's uv.lock as it is):

    uv run --frozen --directory nthlayer-core --extra dev \\
        --with-editable ../nthlayer-workers python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_infra_case_seam.py
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_common.cloudevents import wrap_assessment
from nthlayer_core import server
from nthlayer_core.catalogue import ManifestCatalogue
from nthlayer_core.store import Store
from nthlayer_workers.correlate.worker import CorrelateSessionModule
from nthlayer_workers.respond.agents.triage import TriageAgent
from nthlayer_workers.respond.config import RespondConfig
from nthlayer_workers.respond.worker import RespondModule

CORE_URL = "http://core-in-process"
SERVICE = "checkout"
MAX_CYCLES = 10

# The breached service, a v2 ServiceManifest as the spec writes one
# (opensrm/spec/v2/examples/services/worker.yaml: owner group, service type).
CHECKOUT_MANIFEST = """\
apiVersion: opensrm.nthlayer.io/v2
kind: ServiceManifest
metadata:
  name: checkout
  namespace: default
  labels:
    tier: critical
spec:
  owner:
    group: "group:default/orders"
  service:
    name: checkout
    type: api
"""


class _InProcessClient(CoreAPIClient):
    """CoreAPIClient, with its HTTP client pointed at core's ASGI app."""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url,
            )
        return self._client


@pytest.fixture
def core(tmp_path: Path, monkeypatch):
    """A real core Store and manifest catalogue behind the real app. Every
    model call (the snapshot's summary, respond's agents) is the canned stub."""
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    # Core in its open mode: a token file in the shell would make it refuse
    # the in-process client, which sends no token.
    monkeypatch.delenv("NTHLAYER_CORE_TOKENS_FILE", raising=False)
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / f"{SERVICE}.yaml").write_text(CHECKOUT_MANIFEST)
    catalogue = ManifestCatalogue(specs)
    catalogue.load()
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    server.set_catalogue(catalogue)
    yield _InProcessClient(base_url=CORE_URL)
    server.set_catalogue(None)
    server.set_store(None)
    store.close()


async def _ok(result_coro):
    result = await result_coro
    assert result.ok, (result.status_code, result.error, result.detail)
    return result


async def _post_slo_breach(client: CoreAPIClient) -> None:
    """A breached ``slo_status`` assessment in observe's shape
    (nthlayer-workers observe/slo/collector.py, results_to_assessments)."""
    assessment = {
        "id": f"asm-{uuid.uuid4().hex[:12]}",
        "created_at": (datetime.now(UTC) - timedelta(seconds=30)).isoformat(),
        "kind": "slo_status", "service": SERVICE, "producer": "nthlayer-observe",
        # Every key results_to_assessments always writes, plus current_sli.
        "data": {"slo_name": f"{SERVICE}-availability", "objective": 99.9,
                 "window": "30d", "total_budget_minutes": 43.2,
                 "status": "EXHAUSTED", "current_sli": 97.0},
    }
    await _ok(client.submit_assessment(wrap_assessment(assessment, component="observe")))


async def _infra_snapshot(client: CoreAPIClient) -> dict:
    """Correlate's snapshot of the breach, as core returns it."""
    correlate = CorrelateSessionModule(client=client, gap_seconds=0.0)
    for _ in range(MAX_CYCLES):
        await correlate.process_cycle()
        result = await _ok(client.get_assessments(kind="correlation_snapshot", limit=10))
        if result.data:
            break
    assert len(result.data) == 1, result.data
    snapshot = result.data[0]
    # The precondition: an infrastructure breach leaves no breach verdict.
    assert snapshot["data"]["parent_ids"] == []
    return snapshot


async def _late_case(client: CoreAPIClient) -> tuple[dict, list[str]]:
    """Respond's case for the one incident, and the incident's verdict chain."""
    respond = RespondModule(client=client, config=RespondConfig(model="stub-model"))
    for _ in range(MAX_CYCLES):
        await respond.process_cycle()
        cases = await _ok(client.get_cases(service=SERVICE))
        if cases.data:
            break
    assert len(cases.data) == 1, cases.data
    # The chain's order is respond's own (core's case holds only its anchor),
    # so read it from the module's incident state, as its get_state saves it.
    incidents = list(respond._incidents.values())
    assert len(incidents) == 1
    return cases.data[0], list(incidents[0].verdict_chain)


async def _anchor_verdict_after_checking_lineage(client, case: dict, chain: list[str],
                                                 snapshot: dict) -> dict:
    """The case's anchor verdict as core returns it, once the case read and
    the lineage walk from it have been checked."""
    anchor = chain[0]
    assert case["underlying_verdict"] == anchor
    await _ok(client.get_case(case["id"]))
    verdict = (await _ok(client.get_verdict(anchor))).data
    # The anchor's parent is the snapshot, an assessment: the lineage join
    # leaves it out, so the walk up is a 200 with nothing above (opensrm-czlx).
    assert verdict["parent_ids"] == [snapshot["id"]]
    ancestors = await _ok(client.get_ancestors(anchor))
    assert ancestors.status_code == 200
    assert ancestors.data == []
    descendants = await _ok(client.get_descendants(anchor))
    assert {v["id"] for v in descendants.data} == set(chain[1:])
    return verdict


async def test_infra_breach_case_is_anchored_on_triage_s_verdict(core):
    await _post_slo_breach(core)
    snapshot = await _infra_snapshot(core)
    case, chain = await _late_case(core)
    assert len(chain) >= 2, chain  # triage, then at least one more step
    verdict = await _anchor_verdict_after_checking_lineage(core, case, chain, snapshot)
    assert verdict["subject"]["type"] == "triage"
    assert "degraded" not in (verdict["judgment"].get("tags") or [])
    # respond names the snapshot it opened the incident from as context.
    assert snapshot["id"] in verdict["lineage"]["context"]


async def test_a_failed_triage_still_opens_the_case_on_its_degraded_escalation(core, monkeypatch):
    # Triage's model call (AgentBase._call_model_structured, Instructor) fails;
    # the real execute then writes the degraded escalation in its place.
    async def timed_out(self, system_prompt, user_prompt, response_model, max_retries=3):
        raise TimeoutError("model timed out")

    monkeypatch.setattr(TriageAgent, "_call_model_structured", timed_out)
    await _post_slo_breach(core)
    snapshot = await _infra_snapshot(core)
    case, chain = await _late_case(core)
    verdict = await _anchor_verdict_after_checking_lineage(core, case, chain, snapshot)
    assert verdict["subject"]["type"] == "triage"
    assert verdict["judgment"]["action"] == "escalate"
    assert "degraded" in verdict["judgment"]["tags"]
