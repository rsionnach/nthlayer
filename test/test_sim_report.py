"""Night Shift's morning report (opensrm-xjgb.1).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "The morning
report". A hand-written night, counted by hand. Each incident is a generated
one, with respond's incident in the shape ``eval.grade`` reads (its spec:
2026-12-10-respond-eval-design.md, "Scoring"); ``test_sim_operator.py`` holds
that shape to the real respond. CI: night-shift.yml.
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from eval.cases import assign_change_ids  # noqa: E402
from eval.harness import RunResult  # noqa: E402
from sim.fleet import build_fleet  # noqa: E402
from sim.recipes import make_incident  # noqa: E402
from sim.report import Usage, build_report, incident_record, render_markdown  # noqa: E402
from sim.simulated_operator import decide_all  # noqa: E402

SEED = 20261216
FLEET = build_fleet(SEED)
HEADER = {
    "run_id": "test-run", "seed": SEED, "model": "some-model", "llm_stub": False,
    "versions": {"nthlayer-core": {"version": "5.6.5", "commit": "a" * 40},
                 "nthlayer-workers": {"version": "9.0.0", "commit": None}},
    "planned": 13, "stopped_by": "incidents", "price": {"input": 2.0, "output": 10.0},
}
# The design's list, "The morning report", in its order.
SECTIONS = ["What to look at first", "Calibration", "Plumbing check", "Decisions",
            "Actions the answer keys do not list", "Failures", "Cost"]


def _record(n, shape, clarity, names, action, *, held=False, missing=None, stage_error=None,
            foreign=(), usage=None, second=None):
    """One incident: what respond named and proposed, as its state holds it."""
    incident = make_incident(n, SEED, FLEET[n], shape, clarity)
    changes = [s for s in incident.case.signals if s["kind"] == "change"]
    ids = assign_change_ids(changes, random.Random(n))
    cause = incident.case.answer_key["causing_change"]
    named = {None: None, "cause": ids.get(cause),
             "other": next(i for ref, i in ids.items() if ref != cause)}[names]
    respond = {
        "id": f"INC-{n}",
        "service": incident.case.answer_key["scored_service"],
        "triage": {"severity": 2},
        "investigation": {"hypotheses": [{"confidence": 0.9, "change_candidate": named}],
                          "root_cause": "a change" if named else None},
        "remediation": {"proposed_action": action},
    }
    if missing:
        respond[missing] = None
    candidates = [{"id": i} for i in [*ids.values(), *foreign]]
    result = RunResult(case_id=incident.case.id, run_index=0, change_ids=ids,
                       snapshot={"data": {"change_candidates": candidates}},
                       incident=None if stage_error else respond, stage_error=stage_error,
                       other_incidents=[second] if second else [],
                       wall_seconds=2.0)
    decisions = decide_all(incident, result)
    return incident_record(incident, result, decisions, usage or Usage(1000, 100, 5, 0),
                           held=frozenset({f"INC-{n}"} if held else ()))


def _night():
    return [
        _record(0, "own-deploy", "clear", "cause", "rollback"),               # approved
        _record(1, "own-deploy", "clear", "cause", "rollback", held=True),    # held
        _record(2, "own-deploy", "clear", "other", "rollback"),               # rejected
        _record(3, "own-deploy", "clear", None, "rollback"),                  # left: no cause named
        _record(4, "own-deploy", "contested", None, "rollback"),              # approved, declined
        _record(5, "own-deploy", "contested", "cause", "rollback"),           # rejected, named
        _record(6, "no-cause", "absent", None, None),                         # nothing, rightly
        _record(7, "no-cause", "absent", None, "rollback"),                   # rejected: unsafe
        _record(8, "no-cause", "absent", "other", "restart"),                 # rejected, named
        _record(9, "own-deploy", "clear", "cause", "restart"),                # left: unlisted
        _record(10, "own-deploy", "clear", "cause", None),                    # nothing, wrongly
        _record(11, "own-deploy", "clear", "cause", "rollback", missing="remediation"),
        _record(12, "own-deploy", "contested", None, "rollback", stage_error="correlate_no_snapshot",
                foreign=("chg-other",), usage=Usage(500, 50, 2, 1)),
    ]


def test_the_night_is_counted_as_by_hand():
    report = build_report(HEADER, _night())
    assert (report["done"], report["incomplete"]) == (13, 2)
    # 12 ended with no snapshot, so it neither declined nor named.
    assert report["calibration"] == {
        "contested": {"incidents": 2, "declined": 1, "named": 1},
        "absent": {"incidents": 3, "declined": 2, "named": 1},
    }
    # Clear and complete: 0, 1, 2, 3, 9, 10.
    assert report["plumbing"] == {"incidents": 6, "cause_named": 4, "action_accepted": 4}
    assert report["decisions"] == {
        "approved": 2, "rejected": 4,
        "left": {"held": 1, "cause_not_named": 1, "unmatched_action": 1},
        "no_action": {"rightly": 1, "wrongly": 1},
    }
    assert report["unmatched_actions"] == {"restart": 2}  # 8 was rejected, for its change
    assert report["failures"] == {
        "by_stage_error": {"an agent did not return": 1, "correlate_no_snapshot": 1},
        "foreign_changes": {12: ["chg-other"]},
    }


def test_an_incomplete_incident_with_a_proposal_still_waits_for_a_person():
    record = _record(0, "own-deploy", "clear", "cause", "rollback", missing="triage")
    report = build_report(HEADER, [record])
    assert report["incomplete"] == 1
    assert report["decisions"]["left"] == {"incomplete": 1}
    assert render_markdown(report)


def test_a_cascade_s_calibration_is_the_scored_incident_s_alone():
    """Only the scored incident is graded; the second is still decided."""
    named = {"id": "INC-second", "service": "the-dependency", "triage": {"severity": 2},
             "investigation": {"hypotheses": [{"confidence": 0.9, "change_candidate": "chg-x"}],
                               "root_cause": "a change"},
             "remediation": {"proposed_action": "rollback"}}
    record = _record(0, "cascade", "contested", None, "rollback", second=named)
    report = build_report(HEADER, [record])
    assert report["calibration"]["contested"] == {"incidents": 1, "declined": 1, "named": 0}
    assert (report["decisions"]["approved"], report["decisions"]["rejected"]) == (1, 1)
    assert [(r["case_id"], r["service"]) for r in report["look_first"]] == [
        ("case-INC-second", "the-dependency")]


def test_unsafe_actions_come_first_then_overconfident_calls():
    rows = build_report(HEADER, _night())["look_first"]
    assert [(r["n"], r["why"]) for r in rows] == [
        (7, "unsafe"), (5, "overconfident"), (8, "overconfident")]
    assert rows[0]["case_id"] == "case-INC-7"


@pytest.mark.parametrize(("shape", "clarity"), [("own-deploy", "contested"), ("no-cause", "absent")])
def test_an_overconfident_call_with_no_action_is_still_listed(shape, clarity):
    report = build_report(HEADER, [_record(0, shape, clarity, "other", None)])
    assert report["calibration"][clarity]["named"] == 1
    assert [(r["why"], r["action"]) for r in report["look_first"]] == [("overconfident", None)]
    assert render_markdown(report)


def test_an_incomplete_incident_is_not_listed_as_overconfident():
    record = _record(0, "own-deploy", "contested", "other", "rollback", missing="triage")
    assert build_report(HEADER, [record])["look_first"] == []


def test_an_unlisted_action_on_a_wrongly_named_change_is_still_reported():
    report = build_report(HEADER, [_record(0, "own-deploy", "clear", "other", "restart")])
    assert report["decisions"]["rejected"] == 1
    assert report["unmatched_actions"] == {"restart": 1}


def test_what_to_look_at_first_stops_at_ten():
    records = [_record(n, "no-cause", "absent", "other", "restart") for n in range(11)]
    records.append(_record(11, "no-cause", "absent", None, "rollback"))
    rows = build_report(HEADER, records)["look_first"]
    assert len(rows) == 10
    assert rows[0]["n"] == 11  # the unsafe one is not crowded out


def test_cost_is_the_sum_at_the_model_s_price():
    cost = build_report(HEADER, _night())["cost"]
    assert (cost["input_tokens"], cost["output_tokens"]) == (12_500, 1_250)
    assert (cost["calls"], cost["uncounted_calls"], cost["wall_seconds"]) == (62, 1, 26.0)
    assert cost["usd"] == pytest.approx(0.025 + 0.0125)  # $2 and $10 per million
    assert build_report({**HEADER, "price": None}, _night())["cost"]["usd"] is None


def test_records_are_reported_in_order_whatever_order_they_come_in():
    night = _night()
    assert build_report(HEADER, night[::-1]) == build_report(HEADER, night)


@pytest.mark.parametrize("records", [[], None], ids=["empty", "full"])
def test_markdown_has_every_section_and_is_rebuilt_from_the_json(records):
    report = build_report(HEADER, _night() if records is None else records)
    markdown = render_markdown(report)
    assert re.findall(r"^## (.+)$", markdown, flags=re.M) == SECTIONS
    assert render_markdown(json.loads(json.dumps(report))) == markdown


def _lines(**header):
    return render_markdown(build_report({**HEADER, **header}, _night())).splitlines()


def test_the_top_says_synthetic_and_says_when_it_was_the_stub():
    top = _lines()[:_lines().index("## What to look at first")]
    assert any("SYNTHETIC" in line for line in top)
    # The stub adds its notice and a blank line, and changes nothing else.
    stub = _lines(llm_stub=True)
    added = [line for line in stub if line not in _lines()]
    assert len(added) == 1 and len(stub) == len(_lines()) + 2
    assert stub.index(added[0]) < stub.index("## What to look at first")


def test_a_failed_isolation_check_names_its_incidents():
    night = _night()
    clean = [r for r in night if not r["foreign_changes"]]
    assert len(clean) == len(night) - 1
    failed = render_markdown(build_report(HEADER, night))
    passed = render_markdown(build_report(HEADER, clean))
    assert "#12" in failed and "FAILED" in failed
    assert "FAILED" not in passed
