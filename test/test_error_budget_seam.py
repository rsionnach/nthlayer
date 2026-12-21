"""The error-budget seam between nthlayer-generate and nthlayer-workers (opensrm-h0at).

measure read ``slo:error_budget:ratio``, a series nothing wrote, so every
availability SLO evaluated as no data. Each side had a green suite; nothing
checked that the reader asks for what the writer writes. This does: for every
real manifest, the error-budget series generate writes and the error-budget
queries measure sends must be the same set, in both directions.

Since opensrm-zo0o (rulings Z1, D5; generate 4.1.0, workers 4.2.0) both sides
cover every request-ratio SLO (availability, latency, error_rate), so the
seam is per SLO of each of those kinds, not availability alone. Each kind is
pinned by a named witness that must be written and read. Where generate
deliberately writes no budget that measure still asks for, the SLO is listed in
EXPECTED_READ_NOT_WRITTEN with the bead whose fix would give it one; a budget
written but not read is never expected.

The manifests are the spec's v2 examples and generate's shipped examples, not
fixtures written for this test. Nothing drops out unseen: a missing checkout
fails rather than skipping (the opensrm-oh27 lesson), every file the loader
rejects must be listed in EXPECTED_REJECTED with its reason, every file that
loads and writes no budget must be listed in EXPECTED_NO_BUDGET, and every
file that writes one must carry its agreed budgets in EXPECTED_AGREED_BUDGETS.
A manifest that stops loading, or a fixed one that starts, turns this red.

Run from the ecosystem root with CI's command (.github/workflows/error-budget-seam.yml).
NTHLAYER_ECOSYSTEM_ROOT names the directory holding the opensrm and
nthlayer-generate checkouts; the test fails, naming it, when it is unset or
missing (opensrm-x7y2). --isolated --no-project matter: without them uv uses
the workspace's editable sibling checkouts, not the published packages.

    NTHLAYER_ECOSYSTEM_ROOT=$PWD uv run --isolated --no-project --python 3.11 \\
        --with nthlayer-generate --with nthlayer-workers --with pytest --with pyyaml \\
        pytest -q nthlayer/test/test_error_budget_seam.py
"""

from __future__ import annotations

import os
import shutil
import warnings
from pathlib import Path

import pytest
import yaml
from nthlayer_common.manifest import (
    ERROR_BUDGET_REMAINING,
    ManifestLoadError,
    ReliabilityManifest,
    load_manifest,
)
from nthlayer_generate.recording_rules import build_recording_rules_from_manifest
from nthlayer_workers.measure.adapters.prometheus import load_specs

# The ecosystem root, where opensrm and nthlayer-generate are siblings
# (locally, and as laid out by the front door's CI job). Named by
# configuration, never derived from this file's location (opensrm-x7y2).
_ROOT_VAR = "NTHLAYER_ECOSYSTEM_ROOT"


def _root() -> Path:
    value = os.environ.get(_ROOT_VAR)
    if not value:
        pytest.fail(f"{_ROOT_VAR} is not set: point it at the directory holding opensrm and nthlayer-generate")
    root = Path(value)
    if not root.is_dir():
        pytest.fail(f"{_ROOT_VAR}={value} is not a directory")
    return root


def _corpus_dirs(root: Path) -> tuple[Path, ...]:
    return (
        root / "opensrm" / "spec" / "v2" / "examples",
        root / "nthlayer-generate" / "examples" / "services",
        root / "nthlayer-generate" / "examples" / "opensrm",
    )

# Every budget both sides agree on, as corpus file -> {SLO name: kind}, where
# the kind is the SLO's parsed slo_type. Named, not counted: a total passes
# when an SLO changes kind, and a count per kind passes when two SLOs swap
# kinds (opensrm-q70i, opensrm-n2xc). Equal sets alone would also pass when a
# change drops a budget from generate and measure at once, since both classify
# SLOs from the same parsed slo_type. Each kind below was read from where it
# is declared, apart from this test: the corpus file, or the service-type
# template nthlayer-common ships (manifest/legacy_templates/) for the SLOs a
# legacy file takes from its template. The exception is the last group, which
# declares no kind and records the one nthlayer-common infers. Edit this pin
# when a corpus example gains, loses or retypes an SLO.
EXPECTED_AGREED_BUDGETS = {
    # srm/v1: the SLO's key is its kind.
    "nthlayer-generate/examples/opensrm/ai-gate.reliability.yaml": {"availability": "availability"},
    "nthlayer-generate/examples/opensrm/api-basic.reliability.yaml": {
        "availability": "availability",
    },
    "nthlayer-generate/examples/opensrm/api-critical.reliability.yaml": {
        "availability": "availability",
    },
    "nthlayer-generate/examples/opensrm/batch.reliability.yaml": {"availability": "availability"},
    "nthlayer-generate/examples/opensrm/stream.reliability.yaml": {"availability": "availability"},
    "nthlayer-generate/examples/opensrm/worker.reliability.yaml": {"availability": "availability"},
    # Legacy and nthlayer.dev/v1: the SLO's indicator type, declared in the file or, for an
    # SLO the file leaves to its service-type template, in that template.
    "nthlayer-generate/examples/services/admin-dashboard-api.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
    },
    "nthlayer-generate/examples/services/analytics-pipeline.yaml": {
        "success-rate": "availability",
        "freshness-p95": "latency",
        "data-quality": "availability",
    },
    "nthlayer-generate/examples/services/analytics-stream.yaml": {
        "processing-availability": "availability",
        "event-latency-p99": "latency",
    },
    "nthlayer-generate/examples/services/api-minimal.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
    },
    "nthlayer-generate/examples/services/auth-api.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
        "token-generation-latency": "latency",
    },
    "nthlayer-generate/examples/services/batch-reports.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
        "report-success-rate": "availability",
    },
    "nthlayer-generate/examples/services/checkout-service.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
        "latency-p99": "latency",
    },
    "nthlayer-generate/examples/services/email-worker.yaml": {"success-rate": "availability"},
    "nthlayer-generate/examples/services/identity-service.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
        "latency-p99": "latency",
    },
    "nthlayer-generate/examples/services/mobile-api.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
        "latency-p99": "latency",
        "auth-success-rate": "availability",
    },
    "nthlayer-generate/examples/services/notification-service.yaml": {
        "job-success-rate": "availability",
        "processing-time-p95": "latency",
    },
    "nthlayer-generate/examples/services/notification-worker.yaml": {
        "delivery-success": "availability",
        "processing-latency-p95": "latency",
    },
    "nthlayer-generate/examples/services/payment-api-pagerduty-demo.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
    },
    "nthlayer-generate/examples/services/payment-api-with-deps.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
    },
    "nthlayer-generate/examples/services/payment-api-with-envs.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
    },
    "nthlayer-generate/examples/services/payment-api.yaml": {
        "availability": "availability",
        "latency-p95": "latency",
        "latency-p99": "latency",
    },
    "nthlayer-generate/examples/services/search-api.yaml": {
        "search-availability": "availability",
        "search-latency-p95": "latency",
    },
    # OpenSLO v2 SLOs declare no type: these entries record the kind nthlayer-common infers
    # (from the SLO's name, or "duration" in its query). Recorded, not proven.
    "opensrm/spec/v2/examples/migration/api-full-v2.yaml": {
        "payment-api-availability": "availability",
        "payment-api-error-rate": "error_rate",
        # Its bound is the opensrm.nthlayer.io/latency-threshold annotation,
        # read since opensrm-8jpp (nthlayer-common 5.23.0, nthlayer-generate 5.0.4).
        "payment-api-latency": "latency",
    },
    # Load since opensrm-1qy1 (nthlayer-common 5.22.0), each with an SLO
    # $ref'd from a slos/ file beside it.
    "opensrm/spec/v2/examples/service-manifest-full.yaml": {
        "payment-availability": "availability",
        # The same annotation, on an inline OpenSLO SLO (opensrm-8jpp).
        "payment-latency-p99": "latency",
    },
    "opensrm/spec/v2/examples/services/api.yaml": {
        "checkout-availability": "availability",
        "checkout-latency-p99": "latency",
    },
    "opensrm/spec/v2/examples/services/worker.yaml": {
        "reconciliation-success-rate": "availability",
        "reconciliation-processing-time": "latency",
    },
}

# Budgets measure asks for and generate's guard deliberately does not write
# (generate recording_rules `_budget_skip_reason`: no budget is better than a
# wrong one, and measure reports each as NO DATA). Keyed (corpus file, SLO
# name), valued by the bead whose fix should give it a budget. Exact, as the
# other pins: fixing a bead turns this red, and the entry goes.
_T13C = "opensrm-t13c: srm/v1 keeps a latency bound or an error_rate maximum in target"
EXPECTED_READ_NOT_WRITTEN = {
    ("nthlayer-generate/examples/opensrm/ai-gate.reliability.yaml", "latency"): _T13C,
    ("nthlayer-generate/examples/opensrm/api-basic.reliability.yaml", "latency"): _T13C,
    ("nthlayer-generate/examples/opensrm/api-critical.reliability.yaml", "latency"): _T13C,
    ("nthlayer-generate/examples/opensrm/api-critical.reliability.yaml", "error_rate"): _T13C,
    ("nthlayer-generate/examples/opensrm/batch.reliability.yaml", "error_rate"): _T13C,
    ("nthlayer-generate/examples/opensrm/stream.reliability.yaml", "error_rate"): _T13C,
    ("nthlayer-generate/examples/opensrm/worker.reliability.yaml", "error_rate"): _T13C,
}

# One budget per request-ratio kind that both sides must agree on, named so
# the check needs neither side's kind classifier. Each witness's declared
# slo_type must still name its kind, or a retyped witness would pass as one. If a kind lost every budget
# (as latency and error_rate had none before zo0o), the set comparison alone
# would still pass.
KIND_WITNESSES = {
    "availability": ("nthlayer-generate/examples/opensrm/ai-gate.reliability.yaml", "availability"),
    "latency": ("nthlayer-generate/examples/services/admin-dashboard-api.yaml", "latency-p95"),
    "error_rate": ("opensrm/spec/v2/examples/migration/api-full-v2.yaml", "payment-api-error-rate"),
}

# Every corpus file that loads and writes no budget, with why. Named, not
# counted: with EXPECTED_REJECTED this accounts for every file outside
# EXPECTED_AGREED_BUDGETS, so a file that leaves the corpus cannot pass unseen
# (opensrm-r8cs). Only the file names are asserted; the reasons are notes.
_NO_SLOS = "declares no SLOs"
_THRESHOLDS_ONLY = "declares judgment thresholds only, no SLOs"
_NOT_A_RATIO = "its SLOs are threshold metrics, not request ratios: no error budget"
EXPECTED_NO_BUDGET = {
    "opensrm/spec/v2/examples/judgment-thresholds/all-five-types.yaml": _THRESHOLDS_ONLY,
    "opensrm/spec/v2/examples/judgment-thresholds/calibration-both-bounds.yaml": _THRESHOLDS_ONLY,
    "opensrm/spec/v2/examples/judgment-thresholds/feedback-latency-p50-only.yaml": _THRESHOLDS_ONLY,
    "opensrm/spec/v2/examples/judgment-thresholds/segments-two-dimensions.yaml": _THRESHOLDS_ONLY,
    "opensrm/spec/v2/examples/judgment-thresholds/single-bounds.yaml": _THRESHOLDS_ONLY,
    # The schema's floor and the x- type example: envelope, owner and service
    # only. Rejected until nthlayer-common 6.1.0 loaded v2 with no tier label:
    # opensrm-ely6 relaxed the parser, which resolved opensrm-ta0m.
    "opensrm/spec/v2/examples/minimal.yaml": _NO_SLOS,
    "opensrm/spec/v2/examples/x-service-type.yaml": _NO_SLOS,
    "opensrm/spec/v2/examples/services/ai-gate-without-judgment-slos.yaml": _NO_SLOS,
    "opensrm/spec/v2/examples/services/batch.yaml": _NO_SLOS,
    "opensrm/spec/v2/examples/services/database.yaml": _NO_SLOS,
    # Consumer lag and throughput. Rejected until nthlayer-common 5.13.1 could
    # type them (opensrm-47tt, opensrm-xfxx).
    "opensrm/spec/v2/examples/services/stream.yaml": _NOT_A_RATIO,
}

_TEMPLATE = "template or fragment, not a service manifest"
_REF_TARGET = "OpenSLO SLO $ref'd by a manifest, not a service manifest"
# Every corpus file the loader rejects, with why. Spec examples that should
# load carry the bead tracking the divergence.
EXPECTED_REJECTED = {
    "nthlayer-generate/examples/services/environments/dev.yaml": "environment overlay",
    "nthlayer-generate/examples/services/environments/prod.yaml": "environment overlay",
    "nthlayer-generate/examples/services/environments/staging.yaml": "environment overlay",
    "opensrm/spec/v2/examples/judgment-slo-template.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/judgment-slos/01-reversal-rate.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/judgment-slos/02-high-confidence-failure.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/judgment-slos/03-audit-sampling.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/judgment-slos/04-outcomes.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/judgment-slos/05-escalation.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/judgment-thresholds/ai-gate-template.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/service-manifest-template.yaml": _TEMPLATE,
    "opensrm/spec/v2/examples/template-extension.yaml": "opensrm-moq0",
    "opensrm/spec/v2/examples/slos/baseline-availability.yaml": _REF_TARGET,
    "opensrm/spec/v2/examples/slos/payment-availability.yaml": _REF_TARGET,
    "opensrm/spec/v2/examples/slos/payment-latency-p99.yaml": _REF_TARGET,
    "opensrm/spec/v2/examples/services/slos/checkout-latency-p99.yaml": _REF_TARGET,
    "opensrm/spec/v2/examples/services/ai-gate.yaml": "opensrm-moq0",
}


def _corpus(root: Path) -> list[Path]:
    dirs = _corpus_dirs(root)
    missing = [d for d in dirs if not d.is_dir()]
    if missing:
        pytest.fail(f"corpus checkout missing under {_ROOT_VAR}={root}: {missing}")
    return sorted(p for d in dirs for p in d.rglob("*") if p.suffix in (".yaml", ".yml"))


def _load(path: Path) -> ReliabilityManifest | None:
    """The manifest, or None if the loader rejects it (checked against
    EXPECTED_REJECTED by the caller). Any other exception propagates to the
    caller, which reports it against the file."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return load_manifest(path)
        except ManifestLoadError:
            return None


def _written(manifest: ReliabilityManifest) -> set[str]:
    """Each error-budget series generate writes, as the selector reading it."""
    return {
        ERROR_BUDGET_REMAINING.selector(service=r.labels["service"], slo=r.labels["slo"])
        for group in build_recording_rules_from_manifest(manifest)
        for r in group.rules
        if r.record == ERROR_BUDGET_REMAINING.metric
    }


def _selector(manifest: ReliabilityManifest, slo: str) -> str:
    return ERROR_BUDGET_REMAINING.selector(service=manifest.name, slo=slo)


# The only places a v2 manifest's $ref is resolved: items of spec.slo and
# spec.judgment_slo (nthlayer-common's parser/loader.py, ``ref_root``).
_REF_LISTS = ("slo", "judgment_slo")


def _external_refs(path: Path) -> list[str]:
    """Every external ``$ref`` the loader resolves for the manifest (a ``#``
    ref points inside the document), read from its YAML without the loader."""
    found: list[str] = []
    for document in yaml.safe_load_all(path.read_text()):
        spec = document.get("spec") if isinstance(document, dict) else None
        for key in _REF_LISTS:
            items = spec.get(key) if isinstance(spec, dict) else None
            for item in items if isinstance(items, list) else []:
                ref = item.get("$ref") if isinstance(item, dict) else None
                if isinstance(ref, str) and not ref.startswith("#"):
                    found.append(ref)
    return found


def _stage(path: Path, spec_dir: Path) -> None:
    """Copy the manifest into *spec_dir*, with every file it ``$ref``s at the
    same relative path.

    measure reads a directory of manifests: a deployment's spec directory
    holds what its manifests reference, and a manifest copied alone would
    fail measure's load on a ``$ref`` the loader accepted from the corpus
    (opensrm-l8qb)."""
    root = path.parent.resolve()
    spec_dir.mkdir()
    shutil.copy(path, spec_dir / path.name)
    for ref in _external_refs(path):
        source = (root / ref).resolve()
        if not source.is_relative_to(root):
            # Outside the manifest's directory, measure's load root; the
            # loader refuses it, so a manifest that loaded cannot name one.
            raise AssertionError(f"$ref {ref!r} leaves the manifest's directory")
        target = spec_dir / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target)


def _read(path: Path, spec_dir: Path) -> set[str]:
    """Each error-budget query measure sends for the manifest, loaded the way
    measure loads it: from a directory of its own (_stage)."""
    _stage(path, spec_dir)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        loaded = load_specs(spec_dir)
    # A manifest load_manifest accepted must not fail measure's load; one that
    # did would read as no SLOs, and with no budget written would pass unseen.
    assert loaded.parse_failures == 0, "measure failed to load it (its reason is in the captured log)"
    return {s.query for s in loaded.slos if s.query_kind == "error_budget"}


def _flatten(pin: dict[str, dict[str, str]]) -> dict[tuple[str, str], str]:
    """corpus file -> {SLO: kind}, as (file, SLO) -> kind: every difference then has a name."""
    return {(f, slo): kind for f, slos in pin.items() for slo, kind in slos.items()}


def test_measure_reads_exactly_the_error_budget_generate_writes(tmp_path):
    with_budget = []
    no_budget = set()
    rejected = set()
    read_not_written: set[tuple[str, str]] = set()
    agreed_kinds: set[str] = set()
    agreed_budgets: dict[str, dict[str, str]] = {}
    problems: dict[str, object] = {}
    root = _root()
    for i, path in enumerate(_corpus(root)):
        rel = str(path.relative_to(root))
        try:
            manifest = _load(path)
            if manifest is None:
                rejected.add(rel)
                continue
            # A directory per file: load_specs reads every manifest in its directory.
            written, read = _written(manifest), _read(path, tmp_path / str(i))
        except Exception as exc:  # name the file; a bare traceback does not
            # pytest.fail.Exception is what pytest.fail raises; raising it
            # directly lets the original exception chain as its cause.
            raise pytest.fail.Exception(f"{rel} raised {exc!r}") from exc
        names = [s.name for s in manifest.slos]
        if len(names) != len(set(names)):
            # Selectors are keyed by name: two SLOs sharing one would merge.
            problems[f"{rel} duplicate SLO names"] = sorted({n for n in names if names.count(n) > 1})
        unread, unwritten = written - read, read - written
        slo_types = {s.name: (s.slo_type or "").lower() for s in manifest.slos}
        selector_of = {name: _selector(manifest, name) for name in slo_types}
        agreed = written & read
        agreed_here = {
            name: kind for name, kind in slo_types.items() if selector_of[name] in agreed
        }
        if agreed_here:
            agreed_budgets[rel] = agreed_here
        ownerless = agreed - set(selector_of.values())
        if ownerless:
            problems[f"{rel} agreed budgets that no SLO of the file owns"] = sorted(ownerless)
        # This file's pins, as the selector each would be read with.
        pinned = {
            slo: _selector(manifest, slo) for (f, slo) in EXPECTED_READ_NOT_WRITTEN if f == rel
        }
        pinned_selectors = set(pinned.values())
        unpinned, resolved = unwritten - pinned_selectors, pinned_selectors - unwritten
        file_problems = {}
        if unread:
            file_problems["written_not_read"] = sorted(unread)
        if unpinned:
            file_problems["read_not_written, unpinned"] = sorted(unpinned)
        if resolved:
            file_problems["pinned, now written or not read"] = sorted(resolved)
        if file_problems:
            problems[rel] = file_problems
        read_not_written |= {(rel, slo) for slo, sel in pinned.items() if sel in unwritten}
        # Keyed by kind, not by (file, SLO): a witness shared by two kinds must
        # not satisfy the kind it does not declare.
        agreed_kinds |= {
            kind
            for kind, (f, slo) in KIND_WITNESSES.items()
            if f == rel
            and _selector(manifest, slo) in written & read
            and kind.split("_")[0] in slo_types.get(slo, "")
        }
        if written:
            with_budget.append(rel)
        else:
            no_budget.add(rel)

    # Collected, then asserted once, so one failure does not hide another. A
    # file that raises fails the test at once, above (opensrm-x7y2).
    if rejected != set(EXPECTED_REJECTED):
        problems["EXPECTED_REJECTED (add each new file with a reason or bead)"] = {
            "newly_rejected": sorted(rejected - set(EXPECTED_REJECTED)),
            "now_loads": sorted(set(EXPECTED_REJECTED) - rejected),
        }
    if no_budget != set(EXPECTED_NO_BUDGET):
        problems["EXPECTED_NO_BUDGET (files that load and write no budget)"] = {
            "newly_without_budget": sorted(no_budget - set(EXPECTED_NO_BUDGET)),
            "gone_or_now_with_budget_or_rejected": sorted(set(EXPECTED_NO_BUDGET) - no_budget),
        }
    # A pinned file that left the corpus or stopped loading must not pass.
    if read_not_written != set(EXPECTED_READ_NOT_WRITTEN):
        problems["EXPECTED_READ_NOT_WRITTEN entries not seen"] = sorted(
            set(EXPECTED_READ_NOT_WRITTEN) - read_not_written
        )
    missing_kinds = sorted(set(KIND_WITNESSES) - agreed_kinds)
    if missing_kinds:
        problems["request-ratio kinds whose witness is not written, read and of its kind"] = missing_kinds
    expected = _flatten(EXPECTED_AGREED_BUDGETS)
    got = _flatten(agreed_budgets)
    # One helper flattens both sides, so a broken one would break both alike and
    # still compare equal: the flattened pin must rebuild into the pin exactly.
    # Recorded with the rest, so a bad pin hides no corpus problem.
    rebuilt: dict[str, dict[str, str]] = {}
    for (f, slo), kind in expected.items():
        rebuilt.setdefault(f, {})[slo] = kind
    if not expected:
        problems["EXPECTED_AGREED_BUDGETS is empty or flattens to nothing"] = {
            "pinned files": sorted(EXPECTED_AGREED_BUDGETS),
        }
    elif rebuilt != EXPECTED_AGREED_BUDGETS:
        problems["EXPECTED_AGREED_BUDGETS does not flatten back into itself"] = {
            "files lost (an empty entry?)": sorted(set(EXPECTED_AGREED_BUDGETS) - set(rebuilt)),
            "entries flattened": len(expected),
        }
    if got != expected:
        problems["EXPECTED_AGREED_BUDGETS (budgets written and read, by file and SLO)"] = {
            "no_longer_agreed (file, SLO, kind)": sorted(
                (*key, expected[key]) for key in expected.keys() - got.keys()
            ),
            "newly_agreed (file, SLO, kind)": sorted(
                (*key, got[key]) for key in got.keys() - expected.keys()
            ),
            "kind_changed (file, SLO, expected, got)": sorted(
                (*key, expected[key], got[key])
                for key in expected.keys() & got.keys()
                if expected[key] != got[key]
            ),
        }
    # Every file that writes a budget is a file of the pin, and the reverse: a
    # file writing only budgets nobody reads has no agreed entry, and this names
    # it beside its written_not_read problem (opensrm-wmct; the count it
    # replaces repeated the pin's file list as a number).
    if set(with_budget) != set(EXPECTED_AGREED_BUDGETS):
        pinned_files = set(EXPECTED_AGREED_BUDGETS)
        problems["files writing a budget vs EXPECTED_AGREED_BUDGETS"] = {
            "writes a budget, no agreed entry": sorted(set(with_budget) - pinned_files),
            "agreed entry, writes none": sorted(pinned_files - set(with_budget)),
        }
    # Every manifest format the loader serves reaches the seam.
    names = {Path(p).name for p in with_budget}
    formats = {
        "opensrm v2": "api-full-v2.yaml" in names,
        "srm/v1": any(n.endswith(".reliability.yaml") for n in names),
        "legacy": "payment-api.yaml" in names,
    }
    missing = [f for f, present in formats.items() if not present]
    if missing:
        problems["formats with no budget-writing manifest"] = missing
    assert not problems, problems
