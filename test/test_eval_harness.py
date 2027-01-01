"""The respond eval harness (opensrm-pf17.2): case files, decoys, change IDs,
and one case run through real nthlayer-core and nthlayer-workers.

Spec: docs/superpowers/specs/2026-12-10-respond-eval-design.md. CI:
``.github/workflows/eval-harness.yml``, siblings at ``main``,
``NTHLAYER_LLM_STUB=canned``. By hand, from the ecosystem root:

    uv run --frozen --directory nthlayer-core --extra dev \\
        --with-editable ../nthlayer-workers python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_eval_harness.py
"""
from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

# The eval package sits at this repo's root, beside test/.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from eval.cases import (  # noqa: E402
    CASES_DIR,
    DECOY_WINDOW_SECONDS,
    CaseError,
    assign_change_ids,
    build_decoys,
    load_case,
    load_cases,
    searched_services,
)
from eval.harness import RunConfig, _catalogue, run_case, scored_incident  # noqa: E402

CASE_FILES = sorted(CASES_DIR.glob("*.yaml"))
# A glob that finds nothing would collect zero parametrised tests, silently.
assert len(CASE_FILES) >= 2, f"expected the two sample cases in {CASES_DIR}"


def _sample_raw() -> dict:
    return yaml.safe_load((CASES_DIR / "sample-01.yaml").read_text())


def _write(tmp_path: Path, raw: dict) -> Path:
    path = tmp_path / f"{raw['id']}.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    return path


def _changed(mutate) -> dict:
    raw = copy.deepcopy(_sample_raw())
    mutate(raw)
    return raw


# ---------------------------------------------------------------------------
# Case files
# ---------------------------------------------------------------------------


def test_case_files_are_found():
    # Guards the parametrised test below against collecting nothing.
    assert len(CASE_FILES) >= 2, CASE_FILES


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.stem)
def test_every_case_file_loads(path):
    case = load_case(path)
    assert case.id == path.stem
    assert case.answer_key["scored_service"] in {s["name"] for s in case.topology}


def test_sample_cases_are_marked_samples():
    cases = load_cases(CASES_DIR, ["sample-01", "sample-02"])
    assert [c.sample for c in cases] == [True, True]
    assert {c.answer_key["cause_visible"] for c in cases} == {True, False}


# Visible causes that correlate cannot reach, on purpose: each case's notes say
# why (case-01 two hops away; case-08 and case-15 older than the lookback;
# case-09 on a sibling service, and older). A correlate miss there is a true
# finding. Any other visible case whose cause falls outside correlate's search
# was moved by accident, and would quietly turn into a correlate miss.
CAUSES_OUT_OF_CORRELATE_REACH = {"case-01", "case-08", "case-09", "case-15"}


def _cause_in_correlate_reach(case) -> bool:
    """Whether correlate's change search, as the harness configures it, covers
    the causing change: a service it searches, inside
    [first scored breach - lookback, first scored breach + skew]."""
    config = RunConfig(model="unused")
    scored = case.answer_key["scored_service"]
    anchor = min(
        s["at"] for s in case.signals if s["kind"] != "change" and s["service"] == scored
    )
    [cause] = [s for s in case.signals if s.get("ref") == case.answer_key["causing_change"]]
    in_window = anchor - config.lookback_seconds <= cause["at"] <= anchor + config.skew_seconds
    return in_window and cause["service"] in searched_services(case)


def test_only_the_listed_visible_causes_are_out_of_correlate_reach():
    visible = [
        c for c in load_cases(CASES_DIR) if not c.sample and c.answer_key["cause_visible"]
    ]
    # A floor, so a case that stopped loading cannot shrink the check unnoticed.
    assert len(visible) >= 15, [c.id for c in visible]
    out_of_reach = {c.id for c in visible if not _cause_in_correlate_reach(c)}
    assert out_of_reach == CAUSES_OUT_OF_CORRELATE_REACH


def test_load_cases_rejects_an_unknown_id():
    with pytest.raises(CaseError, match="no-such-case"):
        load_cases(CASES_DIR, ["no-such-case"])


def test_visible_case_key_must_name_a_change_ref(tmp_path):
    def mutate(raw):
        raw["answer_key"]["causing_change"] = "not-a-ref"
    with pytest.raises(CaseError, match="causing_change"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_visible_case_key_cannot_name_a_breach_signal(tmp_path):
    def mutate(raw):
        raw["signals"][-1]["ref"] = "the-breach"
        raw["answer_key"]["causing_change"] = "the-breach"
    with pytest.raises(CaseError, match="causing_change"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_not_visible_case_key_must_be_null(tmp_path):
    def mutate(raw):
        raw["answer_key"]["cause_visible"] = False
    with pytest.raises(CaseError, match="causing_change"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_scored_service_must_be_in_topology(tmp_path):
    def mutate(raw):
        raw["answer_key"]["scored_service"] = "nowhere"
    with pytest.raises(CaseError, match="scored_service"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_published_must_be_a_date(tmp_path):
    def mutate(raw):
        raw["provenance"]["published"] = "last spring"
    with pytest.raises(CaseError, match="published"):
        load_case(_write(tmp_path, _changed(mutate)))


@pytest.mark.parametrize("at", ["-14", "1.5m", "-m", "10d", "", "--3s", "-１m"])
def test_bad_relative_time_is_rejected(tmp_path, at):
    def mutate(raw):
        raw["signals"][0]["at"] = at
    with pytest.raises(CaseError, match="at"):
        load_case(_write(tmp_path, _changed(mutate)))


def _second_change(raw):
    raw["signals"].insert(1, {**raw["signals"][0], "ref": "cause"})


def _drop_seed(raw):
    del raw["decoys"]["seed"]


# One negative fixture per case-file rule. Each rule is the spec's ("Case
# file", docs/superpowers/specs/2026-12-10-respond-eval-design.md): severity
# is NthLayer's 0-4 scale and rationale is required (lines 120-126);
# change_type is one of the decoy recipe's (deploy, config, flag; "Decoys");
# a breach's current/target are values, decoys need a seed; refs are the
# author's handles, so two changes cannot share one, and topology names are
# services.
@pytest.mark.parametrize(("field", "mutate"), [
    ("answer_key.severity", lambda r: r["answer_key"].update(severity=5)),
    ("answer_key.severity", lambda r: r["answer_key"].update(severity=-1)),
    ("answer_key.severity", lambda r: r["answer_key"].update(severity=True)),
    ("answer_key.rationale", lambda r: r["answer_key"].update(rationale="  ")),
    ("signals", _second_change),
    ("topology", lambda r: r["topology"].append(dict(r["topology"][1]))),
    ("signals[0].change_type", lambda r: r["signals"][0].update(change_type="reboot")),
    ("decoys.seed", _drop_seed),
    ("decoys.count", lambda r: r["decoys"].update(count=-1)),
    ("signals[1].current", lambda r: r["signals"][1].update(current="82%")),
    ("signals[1].target", lambda r: r["signals"][1].update(target=True)),
    ("provenance.incident_date", lambda r: r["provenance"].update(incident_date="last week")),
], ids=lambda v: v if isinstance(v, str) else "")
def test_case_rule_is_enforced(tmp_path, field, mutate):
    with pytest.raises(CaseError) as err:
        load_case(_write(tmp_path, _changed(mutate)))
    assert err.value.field == field, err.value


def test_hours_are_a_time_unit(tmp_path):
    raw = _changed(lambda r: r["signals"][0].update(at="-2h"))
    assert load_case(_write(tmp_path, raw)).signals[0]["at"] == -7200


def test_relative_times_become_seconds():
    case = load_case(CASES_DIR / "sample-01.yaml")
    raw = _sample_raw()
    for signal, raw_signal in zip(case.signals, raw["signals"], strict=True):
        text = str(raw_signal["at"])
        sign = -1 if text.startswith("-") else 1
        number, unit = int(text.lstrip("-")[:-1]), text[-1]
        assert signal["at"] == sign * number * {"s": 1, "m": 60, "h": 3600}[unit]


def test_decoy_ref_is_reserved(tmp_path):
    def mutate(raw):
        raw["signals"][0]["ref"] = "decoy-1"
        raw["answer_key"]["causing_change"] = "decoy-1"
    with pytest.raises(CaseError, match="decoy-"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_validation_leaves_the_raw_case_untouched():
    # _validate normalises into copies: a topology entry with no
    # dependencies gets [] in the Case, never in the YAML it was read from.
    from eval.cases import _validate

    raw = _sample_raw()
    del raw["topology"][1]["dependencies"]
    before = copy.deepcopy(raw)
    case = _validate("sample-01", raw)
    assert raw == before
    assert case.topology[1]["dependencies"] == []
    assert case.topology[1] is not raw["topology"][1]


def test_case_id_must_match_its_file_name(tmp_path):
    raw = _sample_raw()
    path = tmp_path / "other-name.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    with pytest.raises(CaseError, match="id"):
        load_case(path)


def test_case_rejects_organization_in_summary(tmp_path):
    # Review Focus 4: a real name pasted into what core receives.
    def mutate(raw):
        raw["provenance"]["organization"] = "Examplecorp"
        raw["signals"][0]["summary"] = "EXAMPLECORP rules-engine rollout"
    with pytest.raises(CaseError, match="organization"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_case_rejects_organization_in_details(tmp_path):
    def mutate(raw):
        raw["provenance"]["organization"] = "Examplecorp"
        raw["signals"][0]["details"] = {"repo": {"owner": "examplecorp-infra"}}
    with pytest.raises(CaseError, match="organization"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_case_rejects_organization_in_a_details_key(tmp_path):
    def mutate(raw):
        raw["provenance"]["organization"] = "Examplecorp"
        raw["signals"][0]["details"] = {"examplecorp_build": 7}
    with pytest.raises(CaseError, match="organization"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_organization_in_a_ref_is_allowed(tmp_path):
    # A ref is the author's handle and never reaches core.
    def mutate(raw):
        raw["provenance"]["organization"] = "Examplecorp"
        raw["signals"][0]["ref"] = "examplecorp-push"
        raw["answer_key"]["causing_change"] = "examplecorp-push"
    assert load_case(_write(tmp_path, _changed(mutate))).id == "sample-01"


def test_case_rejects_organization_in_topology(tmp_path):
    def mutate(raw):
        raw["provenance"]["organization"] = "Examplecorp"
        raw["topology"][0]["name"] = "examplecorp-edge"
        raw["answer_key"]["scored_service"] = "examplecorp-edge"
        for signal in raw["signals"]:
            if signal["service"] == "edge-proxy":
                signal["service"] = "examplecorp-edge"
    with pytest.raises(CaseError, match="organization"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_case_rejects_organization_only_in_topology(tmp_path):
    # The topology alone reaches core as manifests (spec "Case file": tier is
    # a topology field); no signal carries the name here.
    def mutate(raw):
        raw["provenance"]["organization"] = "Examplecorp"
        raw["topology"][1]["tier"] = "examplecorp-critical"
    with pytest.raises(CaseError, match="organization"):
        load_case(_write(tmp_path, _changed(mutate)))


# ---------------------------------------------------------------------------
# Decoys and change IDs
# ---------------------------------------------------------------------------


def test_searched_services_are_scored_service_and_its_dependencies():
    case = load_case(CASES_DIR / "sample-01.yaml")
    scored = case.answer_key["scored_service"]
    [entry] = [s for s in case.topology if s["name"] == scored]
    assert searched_services(case) == [scored, *entry["dependencies"]]


def test_scored_service_needs_a_breach(tmp_path):
    # Every breach on another service: no window would ever open for the
    # scored one, and each run would be charged to correlate.
    def mutate(raw):
        for s in raw["signals"]:
            if s["kind"] != "change":
                s["service"] = "rules-engine"
    with pytest.raises(CaseError, match="needs at least one breach"):
        load_case(_write(tmp_path, _changed(mutate)))


# v2 metadata.name: ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ (opensrm spec/v2).
@pytest.mark.parametrize("name", ["rules/engine", "Rules-engine", "-rules", "rules-", "rules_engine",
                                  "rules.engine", ""])
def test_topology_name_must_be_a_v2_name(tmp_path, name):
    def mutate(raw):
        raw["topology"][1]["name"] = name
        for s in raw["signals"]:
            if s["service"] == "rules-engine":
                s["service"] = name
    with pytest.raises(CaseError, match=r"topology\[1\]\.name"):
        load_case(_write(tmp_path, _changed(mutate)))


def test_decoys_precede_the_scored_service_first_breach():
    # A cascade: the dependency breaches at T, the scored service 20 min later.
    # Correlate looks back 30 min from the scored service's own first breach.
    case = load_case(CASES_DIR / "sample-01.yaml")
    signals = [
        {**s, "at": 1200} if s["kind"] == "slo_breach" else s for s in case.signals
    ] + [{"kind": "slo_breach", "service": "rules-engine", "slo": "availability",
          "at": 0, "current": 90.0, "target": 99.9}]
    case = dataclasses.replace(case, signals=signals,
                               decoys={**case.decoys, "count": 20})
    for decoy in build_decoys(case):
        assert 1200 - DECOY_WINDOW_SECONDS <= decoy["at"] <= 1199, decoy


def test_decoys_deterministic_and_in_window():
    case = load_case(CASES_DIR / "sample-01.yaml")
    first, second = build_decoys(case), build_decoys(case)
    assert first == second
    assert len(first) == case.decoys["count"]
    searched = set(searched_services(case))
    for n, decoy in enumerate(first, start=1):
        assert decoy["ref"] == f"decoy-{n}"
        assert decoy["kind"] == "change"
        assert -DECOY_WINDOW_SECONDS <= decoy["at"] <= -1
        assert decoy["service"] in searched
        assert decoy["change_type"] in {"deploy", "config", "flag"}
        assert decoy["service"] in decoy["summary"]


def test_decoys_spread_over_the_searched_services():
    case = load_case(CASES_DIR / "sample-01.yaml")
    case = dataclasses.replace(case, decoys={**case.decoys, "count": 20})
    assert {d["service"] for d in build_decoys(case)} == set(searched_services(case))


def test_decoys_change_with_the_seed():
    case = load_case(CASES_DIR / "sample-01.yaml")
    other = load_case(CASES_DIR / "sample-01.yaml")
    object.__setattr__(other, "decoys", {**other.decoys, "seed": other.decoys["seed"] + 1})
    assert build_decoys(case) != build_decoys(other)


def test_change_ids_differ_between_runs_decoys_do_not():
    # Review Focus 5: fresh IDs each run, the same decoys each run.
    case = load_case(CASES_DIR / "sample-01.yaml")
    changes = [s for s in case.signals if s["kind"] == "change"] + build_decoys(case)
    run1 = assign_change_ids(changes, random.Random(1))
    run2 = assign_change_ids(changes, random.Random(2))
    assert set(run1) == set(run2) == {c["ref"] for c in changes}
    assert all(run1[ref] != run2[ref] for ref in run1)
    assert build_decoys(case) == build_decoys(case)


def test_change_ids_are_opaque():
    case = load_case(CASES_DIR / "sample-01.yaml")
    changes = [s for s in case.signals if s["kind"] == "change"] + build_decoys(case)
    ids = assign_change_ids(changes, random.Random(0))
    assert len(set(ids.values())) == len(ids)
    for ref, change_id in ids.items():
        assert re.fullmatch(r"chg-[0-9a-f]{8}", change_id), change_id
        assert ref not in change_id


# ---------------------------------------------------------------------------
# One run through real core and workers (canned LLM stub)
# ---------------------------------------------------------------------------



@pytest.fixture
def stub(monkeypatch):
    # Every agent call and correlate's summary answer from the canned stub,
    # with no HTTP request (nthlayer_common.llm_stub).
    monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")


def _case(case_id: str):
    return load_case(CASES_DIR / f"{case_id}.yaml")


async def test_run_sample_case_produces_snapshot_and_incident(stub, tmp_path):
    case = _case("sample-01")
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)

    assert result.stage_error is None, result.stage_error
    assert result.case_id == "sample-01"
    assert result.run_index == 0
    assert set(result.change_ids) == {"cause", "decoy-1", "decoy-2"}
    candidates = result.snapshot["data"]["change_candidates"]
    assert candidates, result.snapshot["data"]
    assert {c["id"] for c in candidates} <= set(result.change_ids.values())
    assert result.change_ids["cause"] in {c["id"] for c in candidates}
    incident = result.incident
    assert incident["service"] == case.answer_key["scored_service"]
    for step in ("triage", "investigation", "remediation"):
        assert incident[step], step
    assert result.wall_seconds > 0


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.stem)
def test_no_case_manifest_gives_context(path, tmp_path):
    # The eval's prompts are unchanged by manifest context (opensrm-tko8.7;
    # design 2026-12-16-deterministic-context-design.md, "Effect on the
    # eval"): each service's manifest, as core serves it, gives correlate's
    # resolver nothing for a breach of any of the case's SLOs.
    from nthlayer_core.catalogue import manifest_to_dict
    from nthlayer_workers.correlate.context import resolve_context

    case = load_case(path)
    catalogue = _catalogue(case, tmp_path / "specs")
    slos = {s["slo"] for s in case.signals if s["kind"] == "slo_breach"}
    assert slos, case.id
    for service in case.topology:
        served = manifest_to_dict(catalogue.get(service["name"]))
        breaches = [{"service": service["name"], "slo": slo} for slo in sorted(slos)]
        assert resolve_context(served, breaches) == [], (case.id, served)


async def test_sample_run_prompts_carry_no_context(stub, tmp_path):
    # Through the whole pipeline: the snapshot's context is there and empty,
    # so the investigation prompt is the one a release without context builds.
    from nthlayer_common.verdicts import MemoryStore
    from nthlayer_workers.respond.agents.context_lines import CONTEXT_HEADING
    from nthlayer_workers.respond.agents.investigation import InvestigationAgent
    from nthlayer_workers.respond.config import RespondConfig
    from nthlayer_workers.respond.worker_helpers import open_from_snapshot

    result = await run_case(_case("sample-01"), 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error is None, result.stage_error
    assert result.snapshot["data"]["context"] == []
    context = open_from_snapshot(result.snapshot, RespondConfig())
    agent = InvestigationAgent(model="test-model", max_tokens=200, verdict_store=MemoryStore(),
                               config={"root_cause_threshold": 0.7})
    _system, user = agent.build_prompt(context)
    assert CONTEXT_HEADING not in user, user


async def test_breach_details_reach_triage_prompt(stub, tmp_path):
    case = _case("sample-01")
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    [breach] = [s for s in case.signals if s["kind"] == "slo_breach"]
    evaluation = result.incident["metadata"]["service_context"]["evaluation"]
    assert evaluation["slo_name"] == breach["slo"]
    assert evaluation["current_value"] == breach["current"]
    assert evaluation["target"] == breach["target"]


async def test_quality_breach_signal_opens_an_ai_gate_incident(stub, tmp_path):
    case = _case("sample-01")
    signals = [
        s if s["kind"] != "slo_breach" else {**s, "kind": "quality_breach"}
        for s in case.signals
    ]
    case = dataclasses.replace(case, signals=signals)
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error is None, result.stage_error
    context = result.incident["metadata"]["service_context"]
    assert context["is_ai_gate"] is True
    [breach] = [s for s in signals if s["kind"] == "quality_breach"]
    assert context["evaluation"]["slo_name"] == breach["slo"]
    assert context["evaluation"]["target"] == breach["target"]
    assert context["evaluation"]["current_value"] == breach["current"]


async def test_signals_after_t_still_produce_a_snapshot(stub, tmp_path):
    # T is the first breach, so a real case has later signals: a second
    # breach and a change after T. All must land in the past for correlate.
    case = _case("sample-01")
    [breach] = [s for s in case.signals if s["kind"] == "slo_breach"]
    signals = [*case.signals, {**breach, "at": 120, "slo": "latency"},
               {**case.signals[0], "ref": "late", "at": 60}]
    case = dataclasses.replace(case, signals=signals)
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error is None, result.stage_error
    assert result.change_ids["cause"] in {
        c["id"] for c in result.snapshot["data"]["change_candidates"]
    }


async def test_every_decoy_reaches_the_snapshot_in_a_cascade(stub, tmp_path):
    case = _case("sample-01")
    signals = [
        {**s, "at": 1200} if s["kind"] == "slo_breach" else {**s, "at": s["at"] + 1200}
        for s in case.signals
    ] + [{"kind": "slo_breach", "service": "rules-engine", "slo": "availability",
          "at": 0, "current": 90.0, "target": 99.9}]
    case = dataclasses.replace(case, signals=signals, decoys={**case.decoys, "count": 6})
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error is None, result.stage_error
    candidates = {c["id"] for c in result.snapshot["data"]["change_candidates"]}
    assert set(result.change_ids.values()) <= candidates
    # Both services breached, so respond opened two incidents; the graded one
    # is the scored service's, opened from the scored snapshot.
    assert result.snapshot["data"]["domain"]["service"] == "edge-proxy"
    assert result.incident["service"] == "edge-proxy"
    assert result.snapshot["id"] in result.incident["trigger_verdict_ids"]
    assert [i["service"] for i in result.other_incidents] == ["rules-engine"]


# Incidents as respond's get_state() holds them (workers respond/types.py
# IncidentContext.trigger_verdict_ids), in either order.
@pytest.mark.parametrize("scored_first", [True, False])
def test_scored_incident_is_the_one_opened_from_the_snapshot(scored_first):
    scored = {"id": "INC-A", "service": "edge-proxy", "trigger_verdict_ids": ["csn-1"]}
    other = {"id": "INC-B", "service": "rules-engine", "trigger_verdict_ids": ["csn-2"]}
    incidents = [scored, other] if scored_first else [other, scored]
    assert scored_incident(incidents, "csn-1") == (scored, [other])
    assert scored_incident(incidents, "csn-9") == (None, incidents)


async def test_no_incident_is_a_stage_error(stub, tmp_path, monkeypatch):
    from nthlayer_workers.respond.worker import RespondModule

    async def opens_nothing(self):
        return None
    monkeypatch.setattr(RespondModule, "process_cycle", opens_nothing)
    result = await run_case(_case("sample-01"), 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error == "respond_no_incident"
    assert result.snapshot is not None
    assert result.incident is None


async def test_cleanup_failure_is_captured_not_raised(stub, tmp_path, monkeypatch):
    from nthlayer_core.store import Store

    def broken_close(self):
        raise OSError("disk gone")
    monkeypatch.setattr(Store, "close", broken_close)
    result = await run_case(_case("sample-01"), 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error == "exception: cleanup: OSError: disk gone"


async def test_change_ids_are_fresh_each_run(stub, tmp_path):
    case = _case("sample-01")
    first = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path / "a")
    second = await run_case(case, 1, RunConfig(model="stub-model"), tmp_path / "b")
    assert all(first.change_ids[r] != second.change_ids[r] for r in first.change_ids)


async def test_provenance_never_reaches_core(stub, tmp_path):
    case = _case("sample-01")
    provenance = {
        **case.provenance,
        "organization": "Leakcheck Org",
        "source_url": "https://example.invalid/postmortem/leak-7731",
        "notes": "leak-marker-notes-5520",
        # Dates no run timestamp can share.
        "published": dt.date(1999, 3, 7),
        "incident_date": dt.date(1999, 3, 1),
    }
    case = dataclasses.replace(case, provenance=provenance)
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error is None, result.stage_error

    needles = [str(v) for v in provenance.values() if v is not None]
    assert len(needles) == 5, needles  # organization, url, notes, two dates
    rows = 0
    with sqlite3.connect(tmp_path / "core.db") as db:
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
        assert "changes" in tables and "verdicts" in tables, tables
        for table in tables:
            for row in db.execute(f'SELECT * FROM "{table}"'):
                rows += 1
                text = " ".join(str(col) for col in row)
                for needle in needles:
                    assert needle not in text, (table, needle)
    assert rows > 0


async def test_no_snapshot_for_the_scored_service_is_a_stage_error(stub, tmp_path):
    case = _case("sample-01")
    # The only breach is on the dependency, so no window opens for the
    # scored service.
    signals = [
        {**s, "service": "rules-engine"} if s["kind"] == "slo_breach" else s
        for s in case.signals
    ]
    case = dataclasses.replace(case, signals=signals)
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error == "correlate_no_snapshot"
    assert result.incident is None


async def test_exception_is_captured_not_raised(stub, tmp_path):
    case = _case("sample-01")
    # Core's catalogue refuses a service type OpenSRM v2 does not define.
    topology = [{**s, "type": "mainframe"} for s in case.topology]
    case = dataclasses.replace(case, topology=topology)
    result = await run_case(case, 0, RunConfig(model="stub-model"), tmp_path)
    assert result.stage_error.startswith("exception: "), result.stage_error
    assert result.incident is None


# ---------------------------------------------------------------------------
# run_eval.py: the CLI and its report
# ---------------------------------------------------------------------------

RUN_EVAL = REPO_ROOT / "eval" / "run_eval.py"
REPORT_KEYS = {"config", "versions", "cases", "aggregate", "context_cases", "tokens"}


def _run_eval(args, out, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k != "NTHLAYER_LLM_STUB"}
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(RUN_EVAL), "--out", str(out), *args],
        capture_output=True, text=True, env=env, timeout=600,
    )


def test_unknown_model_exits_before_any_run(tmp_path):
    out = tmp_path / "reports"
    proc = _run_eval(["--model", "no-such-model", "--runs", "1"], out)
    assert proc.returncode == 2, proc.stderr
    assert "no-such-model" in proc.stderr
    assert not out.exists() or not any(out.iterdir())


def test_a_retired_model_exits_before_any_run(tmp_path):
    # https://platform.claude.com/docs/en/about-claude/model-deprecations
    out = tmp_path / "reports"
    proc = _run_eval(["--model", "claude-sonnet-4-20250514", "--runs", "1"], out)
    assert proc.returncode == 2, proc.stderr
    assert "claude-sonnet-4-20250514" in proc.stderr
    assert not out.exists() or not any(out.iterdir())


def test_the_default_is_the_model_an_install_runs():
    # run_eval sets NTHLAYER_MODEL before it imports nthlayer-common, so it
    # names the model itself instead of importing it.
    from nthlayer_common.llm import BUILT_IN_MODEL

    from eval import run_eval

    assert f"anthropic/{run_eval.DEFAULT_MODEL}" == BUILT_IN_MODEL


def test_end_to_end_on_stub_writes_full_report(tmp_path):
    out = tmp_path / "reports"
    # Only the samples: the real cases are run by a paid eval, and a stub run
    # of all of them would make this test slow without testing more plumbing.
    proc = _run_eval(["--runs", "1", "--include-samples", "--cases", "sample-01,sample-02"],
                     out, {"NTHLAYER_LLM_STUB": "canned"})
    assert proc.returncode == 0, proc.stderr[-3000:]
    [json_path] = list(out.glob("*.json"))
    [md_path] = list(out.glob("*.md"))
    assert json_path.stem == md_path.stem
    report = json.loads(json_path.read_text())
    assert set(report) == REPORT_KEYS
    assert report["config"]["llm_stub"] is True
    assert report["config"]["runs"] == 1
    assert {c["case_id"] for c in report["cases"]} == {"sample-01", "sample-02"}
    for case in report["cases"]:
        [run] = case["runs"]
        assert run["result"]["stage_error"] is None, run["result"]["stage_error"]
        assert set(run["score"]) >= {"cause", "severity", "action", "unsafe", "incomplete"}
    for package in ("nthlayer-common", "nthlayer-core", "nthlayer-workers"):
        assert report["versions"][package]["version"], package
    assert report["aggregate"]["excluded_samples"] == ["sample-01", "sample-02"]
    assert report["context_cases"] == []
    markdown = md_path.read_text()
    assert "**Headline:**" in markdown
    assert "Manifest context: none." in markdown
    assert "sample-01" in markdown


def test_report_names_a_case_whose_snapshot_carried_context(stub, tmp_path, monkeypatch):
    # The report's wiring, through run_eval's own main: with the eval's
    # manifest given a runbook (the annotation as opensrm/spec/v2/AUTHORING.md
    # writes it), correlate puts it on the snapshot and the report names the
    # case in both forms (opensrm-tko8.7).
    from eval import harness, run_eval

    plain = harness.service_manifest

    def with_runbook(service):
        manifest = plain(service)
        manifest["metadata"]["annotations"] = {
            "opensrm.nthlayer.io/runbook": "https://wiki.example.com/payment-api-runbook"}
        return manifest

    monkeypatch.setattr(harness, "service_manifest", with_runbook)
    # main sets NTHLAYER_MODEL; this hands it back afterwards.
    monkeypatch.setenv("NTHLAYER_MODEL", os.environ.get("NTHLAYER_MODEL", ""))
    out = tmp_path / "reports"
    assert run_eval.main(["--runs", "1", "--include-samples", "--cases", "sample-01",
                          "--out", str(out)]) == 0
    [json_path] = list(out.glob("*.json"))
    report = json.loads(json_path.read_text())
    assert report["config"]["model"] == run_eval.DEFAULT_MODEL
    # Sonnet 5's training data ends in January 2026:
    # https://platform.claude.com/docs/en/models/sonnet-5/overview
    assert report["config"]["cutoff"] == "2026-01-31"
    assert report["context_cases"] == ["sample-01"]
    [line] = [ln for ln in json_path.with_suffix(".md").read_text().splitlines()
              if ln.startswith("**Manifest context**")]
    assert "on the snapshot in sample-01, so" in line


def test_repeated_case_id_is_refused(tmp_path):
    out = tmp_path / "reports"
    proc = _run_eval(["--runs", "1", "--include-samples", "--cases", "sample-01,sample-01"], out,
                     {"NTHLAYER_LLM_STUB": "canned"})
    assert proc.returncode == 2, proc.stderr
    assert "more than once" in proc.stderr
    assert not out.exists() or not any(out.iterdir())


def test_samples_are_skipped_without_the_flag(tmp_path):
    out = tmp_path / "reports"
    proc = _run_eval(["--runs", "1", "--cases", "sample-01"], out,
                     {"NTHLAYER_LLM_STUB": "canned"})
    assert proc.returncode == 2, proc.stderr
    assert "sample" in proc.stderr
    assert not out.exists() or not any(out.iterdir())
