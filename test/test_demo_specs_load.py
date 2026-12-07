"""The demo's manifests load through the published nthlayer-common (opensrm-gx3e).

nthlayer-common used to run this check against the live ``demo/specs`` of a
sibling front-door checkout. opensrm-t93o moved it to a snapshot inside
common, so common's suite no longer notices when a demo spec changes into
something the parser mishandles. The live check belongs where the specs
live, which is here.

Why it matters (opensrm-saun.1): the v1 parser once read a top-level
``query`` while every demo manifest wrote ``indicator.query``. Each SLO
loaded with no query, the worker collected NO_DATA for all of them, and
nothing failed until the three-tier integration run.

What it holds each demo spec to: every SLO declares ``indicator.query``, and
the loaded SLOs are exactly the file's, each with that query unchanged.

The manifests are the demo's own files, not fixtures written for this test,
and the expected values are read from the YAML without the parser. Nothing
drops out unseen: the files are listed (a glob that matched nothing would
collect no tests), and a test keeps the list equal to the directory.

Run with CI's command (.github/workflows/demo-specs.yml). --isolated
--no-project matter: without them uv uses the workspace's editable
nthlayer-common checkout, not the published package.

    uv run --isolated --no-project --python 3.11 \\
        --with nthlayer-common --with pytest --with pyyaml \\
        pytest -q test/test_demo_specs_load.py
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from nthlayer_common.manifest import load_manifest

DEMO_SPECS_DIR = Path(__file__).resolve().parents[1] / "demo" / "specs"

# Listed, not globbed. test_every_demo_spec_is_listed keeps it complete.
DEMO_SPECS = [
    "checkout-svc.yaml",
    "fraud-detect.yaml",
    "order-service.yaml",
    "payment-api.yaml",
    "r5-gate.yaml",
]


def _declared_queries(spec_path: Path) -> dict[str, str]:
    """SLO name -> the ``indicator.query`` the file declares, read from the
    YAML without the parser. srm/v1 writes ``spec.slos`` as a mapping.

    Every demo SLO must declare one. The worker collects an SLO by its
    query, so a demo SLO without ``indicator.query`` (a top-level ``query``,
    say, which is the opensrm-saun.1 shape) would read NO_DATA. Failing here
    keeps such an SLO from simply dropping out of the comparison."""
    slos = yaml.safe_load(spec_path.read_text())["spec"]["slos"]
    assert isinstance(slos, dict), f"{spec_path.name}: spec.slos is not a mapping"
    assert slos, f"{spec_path.name}: spec.slos is empty"
    declared = {}
    for name, slo in slos.items():
        indicator = slo.get("indicator") if isinstance(slo, dict) else None
        query = indicator.get("query") if isinstance(indicator, dict) else None
        assert isinstance(query, str) and query.strip(), (
            f"{spec_path.name}: SLO {name!r} declares no indicator.query"
        )
        declared[name] = query
    return declared


def test_every_demo_spec_is_listed():
    on_disk = sorted(
        p.name for p in DEMO_SPECS_DIR.iterdir() if p.suffix in (".yaml", ".yml")
    )
    assert on_disk == DEMO_SPECS


@pytest.mark.parametrize("spec_name", DEMO_SPECS)
def test_demo_spec_loads_with_its_indicator_queries(spec_name: str):
    """Every SLO in the file loads, carrying its declared
    ``indicator.query`` unchanged as ``indicator_query``."""
    spec_path = DEMO_SPECS_DIR / spec_name
    declared = _declared_queries(spec_path)

    manifest = load_manifest(spec_path)
    assert manifest.name == spec_path.stem
    parsed = {slo.name: slo.indicator_query for slo in manifest.slos}

    assert parsed == declared


def test_fraud_detect_reversal_rate_is_a_judgment_slo():
    """fraud-detect's ``reversal_rate`` is the SLO the demo's whole
    measure -> correlate -> respond -> learn chain starts from. It must load
    as a judgment SLO of type ``reversal_rate`` with the file's own query."""
    spec_path = DEMO_SPECS_DIR / "fraud-detect.yaml"
    declared_query = _declared_queries(spec_path)["reversal_rate"]

    manifest = load_manifest(spec_path)
    by_name = {slo.name: slo for slo in manifest.slos}
    reversal = by_name["reversal_rate"]

    assert reversal.judgment_type == "reversal_rate"
    assert reversal.indicator_query == declared_query


def test_r5_gate_outcomes_is_a_judgment_slo():
    """r5-gate's ``outcomes`` SLO, the reviewer's known escape rate of clean
    gates (opensrm-lw3j), is evaluated by measure only as a judgment SLO: in
    srm/v1 that means named for its type. It must load as type ``outcomes``
    with the file's own query."""
    spec_path = DEMO_SPECS_DIR / "r5-gate.yaml"
    declared_query = _declared_queries(spec_path)["outcomes"]

    manifest = load_manifest(spec_path)
    by_name = {slo.name: slo for slo in manifest.slos}
    escapes = by_name["outcomes"]

    assert escapes.judgment_type == "outcomes"
    assert escapes.indicator_query == declared_query


def test_r5_gate_query_reads_what_the_adapter_and_collector_write():
    """The escape-rate query must select the series test/reviewer_adapter.py's
    events become: its service and gate pass decisions, and A1 §4.3's
    ``incorrect`` outcomes, under the metric and label names the collector
    exports (test_otel_collector.py pins those end to end). A typo in any of
    them reads an empty numerator, so a healthy SLO forever."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import reviewer_adapter as adapter
    from test_otel_collector import COUNTERS, EXPECTED_AFTER_1

    def labels(metric: str) -> set:
        return {name for key in EXPECTED_AFTER_1[metric] for name, _ in key}

    query = _declared_queries(DEMO_SPECS_DIR / "r5-gate.yaml")["outcomes"]
    decisions = {"service": adapter.SERVICE_NAME, "decision_type": adapter.GATE,
                 "decision_value": adapter.PASS}
    outcomes = {"service": adapter.SERVICE_NAME, "outcome_value": "incorrect"}
    for metric, selector in (("nthlayer_decisions_total", decisions),
                             ("nthlayer_outcomes_total", outcomes)):
        assert metric in COUNTERS
        assert set(selector) <= labels(metric)
        matchers = ",".join(f'{k}="{v}"' for k, v in selector.items())
        assert f"{metric}{{{matchers}}}" in query

