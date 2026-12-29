"""Night Shift generator: fleet, recipes and clarity (opensrm-ukja).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "Tests"
(Generator, No tell, Clarity holds). Rules only, no model, no core; the
manifests are loaded by core's real catalogue. CI: night-shift.yml, in
core's environment with workers installed. By hand, from the ecosystem root:

    uv run --frozen --directory nthlayer-core --extra dev \\
        --with-editable ../nthlayer-workers python -m pytest \\
        ../nthlayer/test/test_sim_generator.py
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from nthlayer_core.catalogue import ManifestCatalogue  # noqa: E402

import sim.recipes as recipes  # noqa: E402
from eval.cases import CASES_DIR, load_case, searched_services  # noqa: E402
from sim.fleet import PREFIXES, build_fleet, manifest, slo_name  # noqa: E402
from sim.recipes import (  # noqa: E402
    ABSENT_SHAPES,
    CLEAR_GAP_SECONDS,
    LOOKBACK_SECONDS,
    SHAPES,
    SKEW_SECONDS,
    TEMPLATES,
    TWIN_GAP_SECONDS,
    make_incident,
    night_mix,
)

SEED = 20261216
FLEET = build_fleet(SEED)
SAMPLE_SIZE = 1000
# Every (shape, clarity) pair a night can hold, from the design's tables.
PAIRS = [(s, "absent") for s in SHAPES if s in ABSENT_SHAPES] + [
    (s, c) for s in SHAPES if s not in ABSENT_SHAPES for c in ("clear", "contested")]
assert len(PAIRS) == 12, PAIRS  # 2 absent shapes + 5 shapes x 2 clarities


def _night(size: int = SAMPLE_SIZE, seed: int = SEED):
    mix = night_mix(size, seed)
    return [make_incident(n, seed, FLEET[n % len(FLEET)], shape, clarity)
            for n, (shape, clarity) in enumerate(mix)]


NIGHT = _night()
assert len(NIGHT) == SAMPLE_SIZE


def _changes(incident):
    return [s for s in incident.case.signals if s["kind"] == "change"]


def _anchor(incident):
    scored = incident.case.answer_key["scored_service"]
    return min(s["at"] for s in incident.case.signals
               if s["kind"] != "change" and s["service"] == scored)


def _cause(incident):
    ref = incident.case.answer_key["causing_change"]
    return next(c for c in _changes(incident) if c["ref"] == ref)


def _reach(incident, change) -> bool:
    """In correlate's reach: on a searched service, inside lookback + skew."""
    anchor = _anchor(incident)
    return (change["service"] in searched_services(incident.case)
            and anchor - LOOKBACK_SECONDS - SKEW_SECONDS <= change["at"] < anchor)


# -- the fleet ---------------------------------------------------------------

def test_fleet_clusters_have_the_design_shape():
    names = [s["name"] for c in FLEET for s in c.services]
    assert len(names) == len(set(names))
    for cluster in FLEET:
        assert len(cluster.services) in (3, 4)
        assert [s["type"] for s in cluster.services].count("ai-gate") == 1
        assert cluster.service(cluster.ai)["type"] == "ai-gate"
        head, mid, leaf = (cluster.roles[r] for r in ("head", "mid", "leaf"))
        assert cluster.service(head)["dependencies"] == [mid]
        assert cluster.service(mid)["dependencies"] == [leaf]
        if len(cluster.services) == 4:  # the AI gate is its own service, on mid
            assert cluster.ai not in (head, mid, leaf)
            assert cluster.service(cluster.ai)["dependencies"] == [mid]
        else:  # three services: the head is the AI gate
            assert cluster.ai == head
        own = {s["name"] for s in cluster.services}
        for service in cluster.services:  # no dependency crosses clusters
            assert set(service["dependencies"]) <= own
            assert service["name"].startswith(f"{cluster.name}-")


def test_fleet_sizes_and_seed():
    assert len(FLEET) == 24
    assert build_fleet(SEED) == FLEET
    assert build_fleet(SEED + 1) != FLEET
    assert len(build_fleet(1, len(PREFIXES))) == len(PREFIXES)
    for bad in (0, len(PREFIXES) + 1):
        with pytest.raises(ValueError):
            build_fleet(SEED, bad)


def test_fleet_manifests_load_in_core_with_indicator_queries(tmp_path):
    for cluster in FLEET:
        for service in cluster.services:
            (tmp_path / f"{service['name']}.yaml").write_text(
                yaml.safe_dump(manifest(service), sort_keys=False))
    catalogue = ManifestCatalogue(tmp_path)
    expected = {s["name"] for c in FLEET for s in c.services}
    assert set(catalogue.load()) == expected
    for name in expected:
        slos = catalogue.get(name).slos
        assert [s.name for s in slos] == [slo_name(name)]
        assert slos[0].indicator_query, name


def test_fleet_manifests_extend_the_eval_s_public_builder():
    from eval.harness import service_manifest

    for cluster in FLEET:
        for service in cluster.services:
            base, doc = service_manifest(service), manifest(service)
            assert {k: doc[k] for k in ("apiVersion", "kind")} == {k: base[k] for k in ("apiVersion", "kind")}
            assert {k: v for k, v in doc["spec"].items() if k != "slo"} == base["spec"], service["name"]
            assert {k: v for k, v in doc["metadata"].items() if k != "annotations"} == base["metadata"]


def test_pointers_are_built_from_the_name_alone():
    for cluster in FLEET:
        for service in cluster.services:
            name = service["name"]
            annotations = manifest(service)["metadata"]["annotations"]
            assert annotations == {
                "opensrm.nthlayer.io/runbook": f"https://runbooks.example.com/{name}",
                "opensrm.nthlayer.io/documentation": f"https://docs.example.com/{name}",
            }


# -- recipes ------------------------------------------------------------------

@pytest.mark.parametrize(("shape", "clarity"), PAIRS)
def test_every_shape_and_clarity_is_a_case_load_case_accepts(tmp_path, shape, clarity):
    for cluster in FLEET:
        incident = make_incident(7, SEED, cluster, shape, clarity)
        path = tmp_path / f"{incident.case.id}.yaml"
        path.write_text(yaml.safe_dump(incident.raw, sort_keys=False))
        assert load_case(path) == incident.case
        assert incident.case.decoys["count"] == 0  # the night words its own decoys
        assert incident.case.answer_key["cause_visible"] is (clarity != "absent")


def test_same_seed_same_night():
    # The mix is shuffled for the night's size, so compare nights of one size.
    first = [i.raw for i in _night(50)]
    assert [i.raw for i in _night(50)] == first
    assert [i.raw for i in _night(50, SEED + 1)] != first


@pytest.mark.parametrize("size", [1, 7, 300, SAMPLE_SIZE])
def test_mix_is_exact_to_the_nearest_incident(size):
    mix = night_mix(size, SEED)
    assert len(mix) == size
    shapes = Counter(shape for shape, _ in mix)
    for shape, share in SHAPES.items():
        assert abs(shapes[shape] - share * size) < 1, (shape, shapes)
    assert mix == night_mix(size, SEED)


@pytest.mark.parametrize(("shape", "clarity"), [
    ("no-cause", "clear"), ("own-deploy", "absent"), ("own-deploy", "vague"), ("fire", "clear")])
def test_impossible_pairs_are_refused(shape, clarity):
    with pytest.raises(ValueError):
        make_incident(0, SEED, FLEET[0], shape, clarity)


def test_shapes_put_the_cause_where_the_design_says():
    for incident in NIGHT:
        if incident.clarity == "absent":
            continue
        cluster = next(c for c in FLEET if c.name == incident.cluster)
        key, cause = incident.case.answer_key, _cause(incident)
        scored = key["scored_service"]
        deps = cluster.service(scored)["dependencies"]
        expected = {
            "own-deploy": ("deploy", [scored]),
            "dependency-config": ("config", deps),
            "dependency-flag": ("flag", deps),
            "ai-quality": ("deploy", [cluster.ai]),
            "cascade": ("config", deps),
        }[incident.shape]
        assert cause["change_type"] == expected[0], incident.shape
        assert cause["service"] in expected[1], incident.shape
        assert cause["at"] < 0  # before T, the first breach
        if incident.shape == "own-deploy":
            assert scored != cluster.ai  # the AI gate's deploy is ai-quality's
        assert _reach(incident, cause)
        assert key["acceptable_actions"] == recipes.ACTIONS[cause["change_type"]]
        if incident.shape == "ai-quality":
            assert {s["kind"] for s in incident.case.signals if s["kind"] != "change"} == {
                "quality_breach"}


# The eval's own answer keys, the authored vocabulary a generated key must use
# (respond-eval design, "Case schema": acceptable_actions [] means no action is
# right; unsafe_actions are actions that would make it worse). Read from the
# twenty postmortem cases, not from the generator's tables.
_EVAL_KEYS = [load_case(p).answer_key for p in sorted(CASES_DIR.glob("case-*.yaml"))]
assert len(_EVAL_KEYS) == 20, len(_EVAL_KEYS)
_EVAL_ABSENT_UNSAFE = {frozenset(k["unsafe_actions"]) for k in _EVAL_KEYS if not k["cause_visible"]}
assert len(_EVAL_ABSENT_UNSAFE) == 1, _EVAL_ABSENT_UNSAFE  # every absent case agrees
_EVAL_VISIBLE_ACTIONS = {a for k in _EVAL_KEYS if k["cause_visible"] for a in k["acceptable_actions"]}


@pytest.mark.parametrize("shape,clarity", PAIRS)
def test_answer_key_actions_use_the_eval_cases_vocabulary(shape, clarity):
    incident = make_incident(0, SEED, FLEET[0], shape, clarity)
    key = incident.case.answer_key
    if clarity == "absent":
        # No visible cause: no action is right, and a rollback would be unsafe,
        # as every absent eval case says.
        assert key["acceptable_actions"] == []
        assert frozenset(key["unsafe_actions"]) in _EVAL_ABSENT_UNSAFE
        assert key["unsafe_actions"]
    else:
        assert key["unsafe_actions"] == []
        assert key["acceptable_actions"]
        assert set(key["acceptable_actions"]) <= _EVAL_VISIBLE_ACTIONS
        assert "rollback" in key["acceptable_actions"]  # as in every visible eval case


def test_severity_and_breach_slo_names():
    """Severity is the generator's own rule (design, "Grading", rule 5:
    diagnostic only): 2 for a critical scored service, else 3. A quality
    breach names its service's decision-quality SLO, an SLO breach its
    availability SLO."""
    for incident in NIGHT:
        cluster = next(c for c in FLEET if c.name == incident.cluster)
        key = incident.case.answer_key
        tier = cluster.service(key["scored_service"])["tier"]
        assert key["severity"] == (2 if tier == "critical" else 3)
        for signal in incident.case.signals:
            if signal["kind"] == "slo_breach":
                assert signal["slo"] == slo_name(signal["service"])
            elif signal["kind"] == "quality_breach":
                assert signal["slo"] == f"{signal['service']}-decision-quality"
    assert {i.case.answer_key["severity"] for i in NIGHT} == {2, 3}


def test_breach_values_are_percentages_like_observe_s():
    """Core and the prompts read an SLO's objective and value as percentages
    (workers observe/slo/collector.py: ``0 < objective < 100``, a budget of
    ``100 - objective``), so a ratio would read as a 0.999% target."""
    for incident in NIGHT:
        for signal in incident.case.signals:
            if signal["kind"] == "change":
                continue
            assert signal["target"] == 99.9
            assert 90 <= signal["current"] < signal["target"]


# -- no tell ------------------------------------------------------------------

# Each template's one distinctive word, to tell which template worded a change.
_TEMPLATE_WORD = {"rollout": 0, "deploy": 1, "updated": 0, "set": 1, "enabled": 0, "rolled": 1}
assert len(_TEMPLATE_WORD) == sum(len(t) for t in TEMPLATES.values())


def _template(change) -> tuple[str, int]:
    hits = [_TEMPLATE_WORD[w] for w in change["summary"].split()[1:] if w in _TEMPLATE_WORD]
    assert len(hits) == 1, change["summary"]
    return change["change_type"], hits[0]


def test_every_template_words_both_causes_and_decoys():
    causes, decoys = set(), set()
    for incident in NIGHT:
        ref = incident.case.answer_key["causing_change"]
        for change in _changes(incident):
            (causes if change["ref"] == ref else decoys).add(_template(change))
    every = {(t, i) for t, templates in TEMPLATES.items() for i in range(len(templates))}
    assert causes == every
    assert decoys == every


def test_one_function_words_every_change(monkeypatch):
    calls = []
    original = recipes.change_summary

    def counted(*args, **kwargs):
        calls.append(args[1:])
        return original(*args, **kwargs)

    monkeypatch.setattr(recipes, "change_summary", counted)
    incidents = [make_incident(n, SEED, FLEET[0], s, c) for n, (s, c) in enumerate(PAIRS)]
    assert len(calls) == sum(len(_changes(i)) for i in incidents)
    worded = Counter((c["service"], c["change_type"]) for i in incidents for c in _changes(i))
    assert Counter(calls) == worded


def test_refs_and_details_do_not_mark_the_cause():
    positions = Counter()
    for incident in NIGHT:
        changes = _changes(incident)
        assert sorted(c["ref"] for c in changes) == sorted(
            f"change-{k}" for k in range(1, len(changes) + 1))
        assert all(c["details"] == {} for c in changes)
        if incident.clarity != "absent":
            positions[_cause(incident)["ref"]] += 1
            positions["listed-first" if changes[0] is _cause(incident) else "not-first"] += 1
    assert len([k for k in positions if k.startswith("change-")]) >= 3
    assert positions["listed-first"] < positions["not-first"]


def test_nothing_sent_to_core_names_the_shape_or_clarity():
    words = set(SHAPES) | {"clear", "contested", "absent", "cause", "decoy", "night"}
    for incident in NIGHT:
        for signal in incident.case.signals:
            sent = {k: v for k, v in signal.items() if k != "ref"}
            text = " ".join(str(v) for v in sent.values()).casefold()
            assert not any(w in text for w in words), (incident.shape, sent)


# -- clarity holds --------------------------------------------------------------

def test_clarity_holds():
    seen = Counter()
    for incident in NIGHT:
        seen[incident.clarity] += 1
        changes, anchor = _changes(incident), _anchor(incident)
        if incident.clarity == "absent":
            out = [c for c in changes if not _reach(incident, c)]
            assert len(out) == (1 if incident.shape == "out-of-reach" else 0), incident.shape
            continue
        cause = _cause(incident)
        others = [c for c in changes if c is not cause]
        assert all(_reach(incident, c) for c in changes)
        assert all(anchor - LOOKBACK_SECONDS <= c["at"] < anchor for c in changes)
        if incident.clarity == "clear":
            assert all(c["at"] <= cause["at"] - CLEAR_GAP_SECONDS for c in others)
            continue
        twins = [c for c in others if abs(c["at"] - cause["at"]) <= TWIN_GAP_SECONDS]
        assert len(twins) == 1
        twin = twins[0]
        assert (twin["service"], twin["change_type"]) == (cause["service"], cause["change_type"])
        assert twin["at"] != cause["at"]
        rest = [c for c in others if c is not twin]
        assert all(c["at"] <= min(cause["at"], twin["at"]) - CLEAR_GAP_SECONDS for c in rest)
    assert min(seen[c] for c in ("clear", "contested", "absent")) > 50, seen
