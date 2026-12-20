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

What it holds each srm/v1 demo spec to: every SLO declares
``indicator.query``, and the loaded SLOs are exactly the file's, each with
that query unchanged. ``r5-gate.yaml`` is v2 (opensrm-qfdv): its one SLO is an
``outcomes`` judgment SLO, which declares no query (measure builds A1's
ratio for it), so it is held to its own shape below.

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
V1_SPECS = [
    "checkout-svc.yaml",
    "fraud-detect.yaml",
    "order-service.yaml",
    "payment-api.yaml",
]
V2_SPECS = ["r5-gate.yaml"]
DEMO_SPECS = sorted(V1_SPECS + V2_SPECS)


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


def test_each_spec_is_in_the_version_list_its_file_declares():
    for name in DEMO_SPECS:
        version = yaml.safe_load((DEMO_SPECS_DIR / name).read_text())["apiVersion"]
        assert (name in V2_SPECS) == (version == "opensrm.nthlayer.io/v2"), (name, version)
        assert (name in V1_SPECS) == (version == "srm/v1"), (name, version)


@pytest.mark.parametrize("spec_name", V1_SPECS)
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


def _r5_gate_judgment_items() -> list:
    doc = yaml.safe_load((DEMO_SPECS_DIR / "r5-gate.yaml").read_text())
    return doc["spec"]["judgment_slo"]


def test_r5_gate_outcomes_is_a_judgment_slo():
    """r5-gate's one SLO is the file's one ``judgment_slo`` item, an
    ``outcomes`` judgment SLO with no query of its own, so measure applies
    A1's contract ratio to it (opensrm-qfdv). v2 names an inline item
    ``{service}-{type}``; its target and window are the file's."""
    (item,) = _r5_gate_judgment_items()
    manifest = load_manifest(DEMO_SPECS_DIR / "r5-gate.yaml")
    (slo,) = manifest.slos

    assert manifest.name == "r5-gate"
    assert slo.name == "r5-gate-outcomes"
    assert slo.judgment_type == item["judgment_type"] == "outcomes"
    assert slo.indicator_query is None
    assert slo.target == item["target"]["desired_outcome_rate"] * 100
    assert slo.window == item["measurement"]["window"]


def test_r5_gate_outcome_window_is_what_the_adapter_reads():
    """The adapter waits the manifest's ``outcome_signal.window`` (ruling
    condition 3), which v2 requires on an outcomes SLO and AUTHORING §5
    wants comfortably shorter than the measurement window."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import reviewer_adapter as adapter

    (item,) = _r5_gate_judgment_items()
    window = adapter.outcome_window(DEMO_SPECS_DIR / "r5-gate.yaml")
    assert window == adapter.parse_duration(item["outcome_signal"]["window"])
    assert window < adapter.parse_duration(item["measurement"]["window"])
    assert adapter.DEFAULT_MANIFEST == DEMO_SPECS_DIR / "r5-gate.yaml"


def test_r5_gate_contract_ratio_reads_what_the_adapter_and_collector_write():
    """The ratio measure evaluates (nthlayer-common's judgment_ratio_query)
    must select the series test/reviewer_adapter.py's outcomes become: its
    service and A1 §4.3's values, under the metric and label names the
    collector exports (test_otel_collector.py pins those end to end)."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import reviewer_adapter as adapter
    from nthlayer_common.manifest.judgment_series import judgment_ratio_query
    from test_otel_collector import COUNTERS, EXPECTED_AFTER_1

    labels = {name for key in EXPECTED_AFTER_1["nthlayer_outcomes_total"] for name, _ in key}
    query = judgment_ratio_query("outcomes", adapter.SERVICE_NAME, "30d")
    assert "nthlayer_outcomes_total" in COUNTERS
    assert {"service", "outcome_value"} <= labels
    assert f'nthlayer_outcomes_total{{service="{adapter.SERVICE_NAME}",outcome_value="{adapter.INCORRECT}"}}' in query
    assert f'outcome_value=~"{adapter.CORRECT}|{adapter.INCORRECT}"' in query
    assert load_manifest(DEMO_SPECS_DIR / "r5-gate.yaml").name == adapter.SERVICE_NAME
