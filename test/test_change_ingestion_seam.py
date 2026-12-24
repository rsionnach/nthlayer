"""Change ingestion through real nthlayer-core and real nthlayer-workers, in one
process (opensrm-l6qh.4).

A deploy is posted to core's ``POST /changes``, a quality breach to
``POST /verdicts``. Workers' correlate module, polling that same core over its
real ``CoreAPIClient``, closes the breach's window and attaches the deploy to
the correlation snapshot it writes back. Respond opens an incident from that
snapshot as core returns it, and the investigation agent's prompt names the
deploy. Each repo's own suite mocks the other side of this seam (workers mocks
``CoreAPIClient``); this is the one place the two meet.

The breached service's manifest is a v2 ``ServiceManifest`` naming its
dependency the way the spec does, ``service: "component:default/db"``
(opensrm/spec/v2/examples/services/worker.yaml). Core serves that as a bare
``name`` and correlate reads the name, so a change on ``db`` is found as a
dependency of ``checkout``.

Four decoys are checked as well as the found change, so the test cannot pass
by attaching everything: an unrelated service's deploy in the window, a ``db``
deploy older than the lookback, one after the breach's skew allowance, and one
in another environment are all left out. Core's ``GET /changes`` and workers'
ranking both filter by service and window, so the decoys pin the two together;
each layer's own suite pins it alone.

The manifest also names a runbook and documentation in the two annotations a
v2 manifest keeps them in (``opensrm.nthlayer.io/runbook`` and
``/documentation``; common's v2 parser maps them to ``Ownership``,
opensrm-tko8.2). Core serves them (opensrm-tko8.3), correlate puts them on the
snapshot's ``context`` (opensrm-tko8.4) and respond renders them into the
investigation prompt (opensrm-tko8.5); the test checks each hop
(opensrm-tko8.7). The breached SLO is not in the manifest, so no ``slo_query``
item comes.

CI: ``.github/workflows/change-ingestion-seam.yml``, siblings at ``main``. By
hand, from the ecosystem root (``--frozen`` keeps core's uv.lock as it is):

    uv run --frozen --directory nthlayer-core --extra dev \\
        --with-editable ../nthlayer-workers python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_change_ingestion_seam.py
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient
from nthlayer_common.changes import ChangeEvent, change_to_dict
from nthlayer_common.cloudevents import wrap_change
from nthlayer_common.verdicts import MemoryStore
from nthlayer_core import server
from nthlayer_core.catalogue import ManifestCatalogue
from nthlayer_core.store import Store
from nthlayer_workers.correlate.worker import CorrelateSessionModule
from nthlayer_workers.respond.agents.context_lines import CONTEXT_HEADING
from nthlayer_workers.respond.agents.investigation import InvestigationAgent
from nthlayer_workers.respond.config import RespondConfig
from nthlayer_workers.respond.worker_helpers import open_from_snapshot

CORE_URL = "http://core-in-process"
# Correlate's change window, [breach - lookback, breach + skew]; the decoys
# sit just outside it.
LOOKBACK_SECONDS = 1800.0
SKEW_SECONDS = 60.0

RUNBOOK = "https://runbooks.example.com/checkout"
DOCUMENTATION = "https://docs.example.com/checkout"

# The breached service, its owner's pointers and its dependency, as a v2
# manifest writes them.
CHECKOUT_MANIFEST = f"""\
apiVersion: opensrm.nthlayer.io/v2
kind: ServiceManifest
metadata:
  name: checkout
  namespace: default
  annotations:
    opensrm.nthlayer.io/runbook: "{RUNBOOK}"
    opensrm.nthlayer.io/documentation: "{DOCUMENTATION}"
  labels:
    tier: critical
spec:
  owner:
    group: "group:default/orders"
  service:
    name: checkout
    type: api
  dependencies:
    - service: "component:default/db"
      expected_availability: 0.999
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
    """A real core Store and manifest catalogue behind the real app."""
    # The snapshot's NL summary goes through structured_call; the canned
    # stub answers it without any HTTP request.
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "checkout.yaml").write_text(CHECKOUT_MANIFEST)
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


def _change(change_id: str, service: str, occurred_at: datetime, **kw) -> dict:
    return change_to_dict(ChangeEvent(
        id=change_id, service=service, change_type="deploy",
        occurred_at=occurred_at, **kw,
    ))


async def test_breach_after_deploy_reaches_investigation_prompt(core):
    breach_at = datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=5)

    # The cause: a db deploy four minutes before the breach, sent as a
    # CloudEvent, as an ingester would.
    await _ok(core.submit_change(wrap_change(
        _change("chg-db-42", "db", breach_at - timedelta(minutes=4),
                summary="db v9.1 schema migration"),
        component="deploy-hook",
    )))
    # In the window, but on a service checkout does not depend on.
    await _ok(core.submit_change(
        _change("chg-search-7", "search", breach_at - timedelta(minutes=2))))
    # On the dependency, but older than the lookback.
    await _ok(core.submit_change(_change(
        "chg-db-old", "db", breach_at - timedelta(seconds=LOOKBACK_SECONDS + 60))))
    # On the dependency, but later than the breach plus the skew allowance.
    await _ok(core.submit_change(_change(
        "chg-db-after", "db", breach_at + timedelta(seconds=SKEW_SECONDS + 60))))
    # On the dependency and in the window, but in staging: the breach and the
    # other changes are in the default environment, production.
    await _ok(core.submit_change(_change(
        "chg-db-staging", "db", breach_at - timedelta(minutes=3),
        environment="staging")))

    # The breach's SLO fields sit in metadata.custom, where measure writes
    # them (nthlayer-workers measure/verdict_shape.py, slo_breach_verdict).
    await _ok(core.submit_verdict({
        "id": "vrd-checkout-breach", "type": "quality_breach", "service": "checkout",
        "created_at": breach_at.isoformat(), "parent_ids": [],
        "metadata": {"custom": {
            "slo_name": "checkout-decision-accuracy", "severity": "high",
            "target": 95.0, "current_value": 88.5,
        }},
    }))

    # The breach is a trigger, so its window closes in this one cycle; the
    # zero gap means nothing else holds it open either.
    correlate = CorrelateSessionModule(
        client=core, gap_seconds=0.0, change_lookback_seconds=LOOKBACK_SECONDS,
        change_skew_seconds=SKEW_SECONDS,
    )
    await correlate.process_cycle()

    snapshots = (await _ok(core.get_assessments(kind="correlation_snapshot"))).data
    assert len(snapshots) == 1, snapshots
    snapshot = snapshots[0]
    data = snapshot["data"]
    assert data["parent_ids"] == ["vrd-checkout-breach"]
    assert data["change_lookup"]["status"] == "ok", data["change_lookup"]
    candidates = data["change_candidates"]
    assert [c["id"] for c in candidates] == ["chg-db-42"], candidates
    found = candidates[0]
    assert found["service"] == "db"
    assert found["change_type"] == "deploy"
    assert found["dependency_of"] == "checkout"
    assert found["same_service"] is False
    assert found["seconds_before_anchor"] == 240.0
    # The manifest's pointers, by correlate's rules 1 and 2
    # (nthlayer-workers correlate/context.py), service-wide.
    assert data["context"] == [
        {"kind": "runbook", "title": "Runbook", "ref": RUNBOOK,
         "source": "manifest:ownership.runbook",
         "applies_to": {"service": "checkout", "slo": None}},
        {"kind": "documentation", "title": "Documentation", "ref": DOCUMENTATION,
         "source": "manifest:ownership.documentation",
         "applies_to": {"service": "checkout", "slo": None}},
    ], data.get("context")

    context = open_from_snapshot(snapshot, RespondConfig())
    agent = InvestigationAgent(
        model="test-model", max_tokens=200, verdict_store=MemoryStore(),
        config={"root_cause_threshold": 0.7},
    )
    _system, user = agent.build_prompt(context)
    lines = [line for line in user.splitlines() if "id=chg-db-42" in line]
    assert len(lines) == 1, user
    assert "service=db" in lines[0]
    assert "type=deploy" in lines[0]
    assert "4m before breach" in lines[0]
    assert "dependency of checkout" in lines[0]
    assert "db v9.1 schema migration" in lines[0]
    for absent in ("chg-search-7", "chg-db-old", "chg-db-after", "chg-db-staging"):
        assert absent not in user
    # The breached SLO reaches the prompt through the snapshot's breaches
    # (opensrm-pf17.1).
    assert "- Breached SLO: checkout-decision-accuracy" in user, user
    assert "- Current value: 88.5 (target: 95.0)" in user, user
    # The declared runbook reaches the prompt, under the context heading
    # (opensrm-tko8.5), each item on its own line.
    lines = user.splitlines()
    heading = lines.index(CONTEXT_HEADING)
    assert lines[heading + 1:heading + 3] == [
        f"- Runbook (checkout): {RUNBOOK}",
        f"- Documentation (checkout): {DOCUMENTATION}",
    ], user
