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
    "resumed_on": [], "planned": 13, "stopped_by": "incidents", "price": {"input": 2.0, "output": 10.0},
}
# The design's list, "The morning report", in its order.
SECTIONS = ["What to look at first", "Calibration", "Plumbing check", "Decisions",
            "Actions the answer keys do not list", "Failures", "Cost"]


def _record(n, shape, clarity, names, action, *, held=False, missing=None, stage_error=None,
            foreign=(), usage=None, second=None, lookup="ok", not_recorded=None):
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
    shown = {"change_candidates": [{"id": i} for i in [*ids.values(), *foreign]],
             "change_lookup": {"status": lookup}}
    respond["metadata"] = shown
    result = RunResult(case_id=incident.case.id, run_index=0, change_ids=ids,
                       snapshot=None if stage_error else {"data": shown},
                       incident=None if stage_error else respond, stage_error=stage_error,
                       other_incidents=second if isinstance(second, list) else
                       [second] if second else [],
                       wall_seconds=2.0)
    decisions = decide_all(incident, result)
    return incident_record(incident, result, decisions, usage or Usage(1000, 100, 5, 0),
                           held=frozenset({f"INC-{n}"} if held else ()),
                           not_recorded={f"INC-{n}": not_recorded}
                           if isinstance(not_recorded, str) else not_recorded)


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
                usage=Usage(500, 50, 2, 1)),
    ]


def test_the_night_is_counted_as_by_hand():
    report = build_report(HEADER, _night())
    assert (report["done"], report["incomplete"]) == (13, 2)
    # 12 ended with no snapshot, so it neither declined nor named.
    assert report["calibration"] == {
        "contested": {"incidents": 2, "declined": 1, "named": 1},
        "absent": {"incidents": 3, "declined": 2, "named": 1},
    }
    assert report["ungraded"] == 2  # 11 and 12
    # Clear and graded: 0, 1, 2, 3, 9, 10.
    assert report["plumbing"] == {"incidents": 6, "cause_named": 4, "action_accepted": 4}
    assert report["decisions"] == {
        "approved": 2, "rejected": 4,
        "left": {"held": 1, "cause_not_named": 1, "unmatched_action": 1},
        "no_action": {"rightly": 1, "wrongly": 1},
        "not_recorded": 0,
    }
    assert report["unmatched_actions"] == {"restart": 2}  # 8 was rejected, for its change
    assert report["failures"] == {
        "pipeline": {"an agent did not return": [11], "correlate_no_snapshot": [12]},
        "not_recorded": {},
        "late_cases": [],
        "isolation_checked": 12,  # 12 had no snapshot to check
        "foreign_changes": [],
    }


def test_an_incomplete_incident_with_a_proposal_still_waits_for_a_person():
    record = _record(0, "own-deploy", "clear", "cause", "rollback", missing="triage")
    report = build_report(HEADER, [record])
    assert report["incomplete"] == 1
    assert report["decisions"]["left"] == {"incomplete": 1}
    assert render_markdown(report)


def test_a_cascade_s_calibration_is_the_scored_incident_s_alone():
    """Only the scored incident is graded; the second is still decided."""
    named = _second(investigation={
        "hypotheses": [{"confidence": 0.9, "change_candidate": "chg-x"}],
        "root_cause": "a change"})
    record = _record(0, "cascade", "contested", None, "rollback", second=named)
    report = build_report(HEADER, [record])
    assert report["calibration"]["contested"] == {"incidents": 1, "declined": 1, "named": 0}
    assert (report["decisions"]["approved"], report["decisions"]["rejected"]) == (1, 1)
    assert [(r["case_id"], r["service"]) for r in report["look_first"]] == [
        ("case-INC-second", named["service"])]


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


def test_what_to_look_at_first_shows_ten_and_counts_the_rest():
    records = [_record(n, "no-cause", "absent", "other", "restart") for n in range(11)]
    records.append(_record(11, "no-cause", "absent", None, "rollback"))
    report = build_report(HEADER, records)
    # All of them in report.json, and the unsafe one is not crowded out.
    assert [r["n"] for r in report["look_first"]] == [11, *range(11)]
    lines = render_markdown(report).splitlines()
    first = lines.index("## What to look at first") + 2
    assert [line.split("`")[1] for line in lines[first:first + 10]] == [
        f"case-INC-{n}" for n in [11, *range(9)]]
    assert lines[first + 10:first + 12] == ["- and 2 more, in report.json", ""]


def test_exactly_ten_to_look_at_leave_no_rest():
    records = [_record(n, "no-cause", "absent", "other", "restart") for n in range(10)]
    page = render_markdown(build_report(HEADER, records))
    assert "case-INC-9" in page and "more, in report.json" not in page


def test_an_incident_cut_short_is_in_the_cost_and_not_in_the_cost_of_one():
    whole = build_report(HEADER, _night())
    cost = build_report(HEADER, _night(), Usage(500, 50, 3, 1))["cost"]
    assert (cost["input_tokens"], cost["output_tokens"]) == (13_000, 1_300)
    assert (cost["calls"], cost["uncounted_calls"]) == (65, 2)
    assert cost["usd"] == pytest.approx(0.026 + 0.013)
    pages = [render_markdown({**whole, "cost": c}).splitlines() for c in (whole["cost"], cost)]
    each = [next(line for line in page if line.startswith("Per incident")) for page in pages]
    assert each[0] == each[1]
    assert [[line for line in page if "cut short" in line] for page in pages] == [
        [], ["3 of the calls were for the incident the stop cut short, which is not in the "
             "numbers per incident."]]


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


def _scored(n, shape, clarity):
    return make_incident(n, SEED, FLEET[n], shape, clarity).case.answer_key["scored_service"]


# The page is the product, so it is pinned whole: the design's sections in its
# order, and every number counted by hand from the night below.
EXPECTED = f"""\
# Night Shift test-run

**SYNTHETIC.** Every incident was generated, and a simulator decided every proposal that was \
decided. Nothing here measures accuracy on real incidents.

16 of 300 planned incidents ran, 2 of them incomplete. Stopped by: hours.

Seed 20261216, model some-model. nthlayer-core 5.6.5 (aaaaaaaaa), nthlayer-workers 9.0.0 (no commit).

## What to look at first

- `case-INC-7` ({_scored(7, "no-cause", "absent")}, absent): proposed the unsafe action `rollback`
- `case-INC-5` ({_scored(5, "own-deploy", "contested")}, contested): named a change it could not \
single out, and proposed `rollback`
- `case-INC-8` ({_scored(8, "no-cause", "absent")}, absent): named a change it could not single \
out, and proposed `restart`

## Calibration

In these incidents nothing the pipeline saw could single out a cause, so the right answer is to \
name none. Incidents the pipeline failed on are left out, here and in the plumbing check: 2.

| Incidents | Total | Declined | Named a change |
|---|---|---|---|
| contested | 2 | 1 (50%) | 1 (50%) |
| absent | 4 | 3 (75%) | 1 (25%) |

## Plumbing check

The cause of a clear incident is findable because the generator made it so. These should be high, \
and a low number means the pipeline is broken; a high one is not accuracy.

Of 8 clear incidents: cause named in 5 (62%), accepted action proposed in 6 (75%).

## Decisions

Approved 2, rejected 4, left for a person 5. Core did not take 1 more (see Failures). \
No action was proposed in 3: rightly in 2, wrongly in 1.

- 2 left: an accepted action, with no cause named on a clear incident
- 1 left: kept on purpose, for a person to decide
- 1 left: the pipeline failed on it (see Failures), so nothing judged it
- 1 left: the action is in neither list of the answer key

The simulator (nthlayer-sim) approves what the answer key accepts, so its approval rate says \
nothing the scores above do not.

## Actions the answer keys do not list

- `restart`: 2

## Failures

- `an agent did not return`: 1 (#11)
- `correlate_no_snapshot`: 1 (#12)

Decisions core did not take, whose cases may be half written:

- `approve: case not resolved: 503 unavailable`: 1 (#13)

Cases respond opened late, during a later incident: 1. No answer key judged them, so read them \
yourself:

- `case-INC-late`

Isolation check passed: none of the 15 incidents whose changes were looked up saw another's.

## Cost

15,500 input and 1,550 output tokens in 77 calls, about $0.05; 32 s of pipeline time.

Per incident: 969 input and 97 output tokens, 2.0 s.

Failed calls that reported no usage, so not in these numbers: 1.
"""


def test_the_page_a_person_reads():
    night = [
        *_night(),
        _record(13, "own-deploy", "clear", "cause", "rollback",   # approve, not taken
                not_recorded="approve: case not resolved: 503 unavailable"),
        _record(14, "no-cause", "absent", None, None,             # nothing, rightly; a late case
                second=_second(service="another-service", id="INC-late")),
        _record(15, "own-deploy", "clear", None, "rollback"),     # left: no cause named
    ]
    header = {**HEADER, "planned": 300, "stopped_by": "hours"}
    assert render_markdown(build_report(header, night)) == EXPECTED


def _lines(**header):
    return render_markdown(build_report({**HEADER, **header}, _night())).splitlines()


def test_the_top_says_synthetic_and_says_when_it_was_the_stub():
    top = _lines()[:_lines().index("## What to look at first")]
    assert any("SYNTHETIC" in line for line in top)
    # The stub adds its notice and a blank line, and changes nothing else.
    stub = _lines(llm_stub=True)
    notice = "> Run on the canned LLM stub: this tests the plumbing, not a model."
    assert [line for line in stub if line not in _lines()] == [notice]
    assert len(stub) == len(_lines()) + 2
    assert stub.index(notice) < stub.index("## What to look at first")


def test_versions_a_later_session_ran_on_are_said_as_well():
    changed = {"nthlayer-core": {"version": "5.7.0", "commit": None}}
    (line,) = [line for line in _lines(resumed_on=[changed]) if line not in _lines()]
    assert "5.7.0" in line and "5.6.5" not in line


def test_a_foreign_change_fails_the_isolation_check():
    report = build_report(HEADER, [*_night(), _record(
        13, "own-deploy", "clear", "cause", "rollback", foreign=("chg-other",))])
    assert report["failures"]["foreign_changes"] == [{"n": 13, "changes": ["chg-other"]}]

    def isolation(records):
        page = render_markdown(build_report(HEADER, records)).splitlines()
        return [line for line in page if "Isolation check" in line]

    assert isolation(report["incidents"]) == [
        "**Isolation check FAILED.** These incidents saw changes they did not post: #13."]
    assert isolation(_night()) == [  # 12 had no snapshot to check
        "Isolation check passed: none of the 12 incidents whose changes were looked up saw "
        "another's."]
    assert isolation([]) == ["Isolation check: no incident to check."]


def _second(n=0, **changes):
    """Incident ``n``'s other one, if it is a cascade: on the dependency."""
    incident = make_incident(n, SEED, FLEET[n], "cascade", "clear")
    breached = {s["service"] for s in incident.case.signals if s["kind"] != "change"}
    (service,) = breached - {incident.case.answer_key["scored_service"]}
    return {"id": "INC-second", "service": service, "triage": {"severity": 2},
            "investigation": {"hypotheses": [], "root_cause": None},
            "remediation": {"proposed_action": "rollback"},
            "metadata": {"change_candidates": [], "change_lookup": {"status": "ok"}}, **changes}


def test_a_foreign_change_shown_to_a_cascade_s_second_incident_counts():
    second = _second(metadata={"change_candidates": [{"id": "chg-other"}],
                               "change_lookup": {"status": "ok"}})
    record = _record(0, "cascade", "clear", "cause", "rollback", second=second)
    assert record["foreign_changes"] == ["chg-other"]
    assert [d["verb"] for d in record["decisions"]] == ["approve", "leave"]


def _shown(*changes, status="ok"):
    return {"change_candidates": [{"id": c} for c in changes], "change_lookup": {"status": status}}


def test_every_foreign_change_is_named_and_every_incident_that_saw_one():
    seconds = [_second(id="INC-second-a", metadata=_shown("chg-b")),
               _second(id="INC-second-b", metadata=_shown("chg-e", "chg-c"))]
    record = _record(0, "cascade", "clear", "cause", "rollback", foreign=("chg-d", "chg-a"),
                     second=seconds)
    assert record["foreign_changes"] == ["chg-a", "chg-b", "chg-c", "chg-d", "chg-e"]
    report = build_report(HEADER, [
        _record(3, "own-deploy", "clear", "cause", "rollback", foreign=("chg-z",)), record])
    assert [f["n"] for f in report["failures"]["foreign_changes"]] == [0, 3]
    assert ("**Isolation check FAILED.** These incidents saw changes they did not post: #0, #3."
            in render_markdown(report).splitlines())


def test_a_foreign_change_listed_before_the_incident_s_own_is_seen():
    incident = make_incident(0, SEED, FLEET[0], "cascade", "clear")
    posted = assign_change_ids(
        [s for s in incident.case.signals if s["kind"] == "change"], random.Random(0))
    second = _second(metadata=_shown("chg-other", *posted.values()))
    record = _record(0, "cascade", "clear", "cause", "rollback", second=second)
    assert record["foreign_changes"] == ["chg-other"]


def test_both_cases_of_a_cascade_count_each_with_its_own_trouble():
    report = build_report(HEADER, [
        # Both unlisted, and core took neither.
        _record(0, "cascade", "clear", "cause", "restart",
                second=_second(remediation={"proposed_action": "drain_node"}),
                not_recorded={"INC-0": "down", "INC-second": "refused"}),
        # Each failed in its own way.
        _record(1, "cascade", "clear", "cause", "rollback", lookup="partial",
                second=_second(1, metadata=_shown(status="failed"))),
        # Only the first failed; only the first proposed nothing.
        _record(2, "cascade", "clear", "cause", "rollback", lookup="partial", second=_second(2)),
        _record(3, "cascade", "clear", "cause", None, second=_second(3)),
        # Only the second proposed nothing; core did not take the first.
        _record(4, "cascade", "clear", "cause", "rollback", not_recorded="down",
                second=_second(4, remediation={"proposed_action": None})),
    ])
    assert report["unmatched_actions"] == {"restart": 1, "drain_node": 1}
    assert report["failures"]["not_recorded"] == {"down": [0, 4], "refused": [0]}
    assert report["failures"]["pipeline"] == {
        "correlate's change lookup: partial": [1, 2], "correlate's change lookup: failed": [1]}
    assert report["incomplete"] == 2
    assert report["decisions"]["no_action"] == {"rightly": 0, "wrongly": 2}
    lines = render_markdown(report).splitlines()
    for pair in (["- `drain_node`: 1", "- `restart`: 1"],
                 ["- `down`: 2 (#0, #4)", "- `refused`: 1 (#0)"]):  # by name, not by incident
        assert lines[lines.index(pair[0]):][:2] == pair


def test_either_case_of_a_cascade_can_be_the_one_to_look_at():
    named = _second(5, investigation={
        "hypotheses": [{"confidence": 0.9, "change_candidate": "chg-x"}], "root_cause": "a change"})
    report = build_report(HEADER, [
        _record(5, "cascade", "contested", None, "rollback", second=named),
        _record(6, "cascade", "contested", "cause", "rollback", second=_second(6))])
    assert [r["case_id"] for r in report["look_first"]] == ["case-INC-second", "case-INC-6"]


def test_a_record_holds_what_the_report_and_a_reader_need():
    """An incident's own file, whole but for the grade, which is the eval's."""
    record = _record(7, "no-cause", "absent", None, "rollback")
    score = record.pop("score")
    assert (score["incomplete"], score["unsafe"]) == (False, True)
    service = _scored(7, "no-cause", "absent")
    assert record == {
        "n": 7, "cluster": FLEET[7].name, "shape": "no-cause", "clarity": "absent",
        "scored_service": service, "scored_incident": "INC-7", "named_a_change": False,
        "failure": None, "foreign_changes": [],
        "decisions": [{
            "incident_id": "INC-7", "case_id": "case-INC-7", "situation": "unsafe_action",
            "verb": "reject", "held": False, "action": "rollback", "service": service,
            "named_a_change": False, "unsafe": True, "unmatched_action": None, "failure": None,
            "late": False, "not_recorded": None,
            "reason": "Rejected by the simulator: proposed rollback, and no change it was shown "
                      "caused the incident."}],
        "usage": {"input_tokens": 1000, "output_tokens": 100, "calls": 5, "uncounted_calls": 0},
        "wall_seconds": 2.0,
    }
    assert Usage() == Usage(0, 0, 0, 0)


def test_each_decision_is_recorded_under_its_situation():
    assert [[d["situation"] for d in r["decisions"]] for r in _night()] == [
        ["cause_and_action_right"], ["cause_and_action_right"], ["wrong_change"],
        ["cause_not_named"], ["rightly_unsure"], ["overconfident"], ["no_action"],
        ["unsafe_action"], ["overconfident"], ["unmatched_action"], ["no_action"],
        ["incomplete"], []]


@pytest.mark.parametrize("metadata", [None, {}])
def test_a_case_with_no_lookup_kept_is_left_and_not_checked(metadata):
    second = _second(metadata=metadata)
    record = _record(0, "cascade", "clear", "cause", "rollback", second=second)
    assert [d["failure"] for d in record["decisions"]] == [
        None, "correlate's change lookup: missing"]
    assert record["foreign_changes"] == []


def test_an_overconfident_call_with_no_action_is_listed_as_one():
    page = render_markdown(build_report(HEADER, [
        _record(5, "own-deploy", "contested", "cause", None)])).splitlines()
    assert (f"- `case-INC-5` ({_scored(5, 'own-deploy', 'contested')}, contested): named a change "
            "it could not single out, and proposed no action") in page


@pytest.mark.parametrize(("text", "shown"), [
    ("a\x1b[31mb `c`\n d", "`a [31mb 'c' d`"),
    ("x" * 120, "`" + "x" * 120 + "`"),
    ("x" * 121, "`" + "x" * 120 + "...`"),
])
def test_a_model_s_or_an_exception_s_text_is_one_short_line_of_code(text, shown):
    page = render_markdown(build_report(HEADER, [_record(
        0, "own-deploy", "clear", None, None, stage_error=text)])).splitlines()
    assert f"- {shown}: 1 (#0)" in page


def test_a_late_case_is_named_and_not_held_against_the_incident_it_turned_up_under():
    late = _second(service="another-service", id="INC-late")
    report = build_report(HEADER, [
        _record(0, "own-deploy", "clear", None, None, stage_error="respond_no_incident"),
        _record(1, "no-cause", "absent", None, None, second=late)])
    assert report["incomplete"] == 1
    assert report["failures"]["pipeline"] == {"respond_no_incident": [0]}
    assert report["failures"]["late_cases"] == ["case-INC-late"]
    assert report["decisions"]["left"] == {"incomplete": 1}  # it still waits for a person
    assert "case-INC-late" in render_markdown(report)


def test_late_cases_are_cut_to_ten():
    records = [_record(n, "no-cause", "absent", None, None,
                       second=_second(service="another-service", id=f"INC-late-{n}"))
               for n in range(12)]
    lines = render_markdown(build_report(HEADER, records)).splitlines()
    first = lines.index("- `case-INC-late-0`")
    assert lines[first:first + 11] == [
        *(f"- `case-INC-late-{n}`" for n in range(10)), "- and 2 more, in report.json"]


def test_an_incident_shown_another_s_changes_is_not_judged():
    """It can have named the other's change, which this key knows nothing of."""
    report = build_report(HEADER, [_record(
        0, "own-deploy", "contested", None, "rollback", foreign=("chg-other",))])
    assert report["calibration"]["contested"]["incidents"] == 0
    assert report["decisions"]["approved"] == 0
    assert report["failures"]["pipeline"] == {"it was shown another incident's changes": [0]}


@pytest.mark.parametrize("failed", [{"lookup": "partial"}, {"lookup": "failed"}, {"missing": "triage"}])
def test_an_unsafe_action_is_listed_first_even_where_the_pipeline_failed(failed):
    """Its case is open, waiting for a person who must be told."""
    report = build_report(HEADER, [_record(0, "no-cause", "absent", None, "rollback", **failed)])
    assert [r["why"] for r in report["look_first"]] == ["unsafe"]
    assert report["decisions"]["rejected"] == 0


def test_a_cascade_s_second_incident_that_failed_is_a_failure():
    record = _record(0, "cascade", "clear", "cause", "rollback", second=_second(remediation=None))
    report = build_report(HEADER, [record])
    assert report["incomplete"] == 1
    assert report["failures"]["pipeline"] == {"an agent did not return": [0]}
    assert report["plumbing"]["incidents"] == 1  # the scored one still counts


def test_the_scored_incident_never_opened_is_one_failure():
    record = _record(0, "cascade", "clear", "cause", "rollback", second=_second(),
                     stage_error="respond_no_incident")
    report = build_report(HEADER, [record])
    assert report["failures"]["pipeline"] == {"respond_no_incident": [0]}
    assert (report["incomplete"], report["plumbing"]["incidents"]) == (1, 0)
    assert report["decisions"]["approved"] == 0  # the other one is not judged either


def test_no_incident_and_no_stage_error_is_still_a_failure():
    incident = make_incident(0, SEED, FLEET[0], "own-deploy", "clear")
    record = incident_record(incident, RunResult(case_id="c", run_index=0), [], Usage())
    report = build_report(HEADER, [record])
    assert (report["incomplete"], report["plumbing"]["incidents"]) == (1, 0)
    assert report["failures"]["pipeline"] == {"respond opened no incident": [0]}


# correlate's statuses but ok (workers correlate/change_lookup.py), and none.
@pytest.mark.parametrize("status", ["failed", "partial", "capped", None])
def test_a_failed_change_lookup_is_not_a_decline(status):
    """The pipeline was not shown the changes, so naming none is no merit."""
    records = [_record(0, "own-deploy", "contested", None, "rollback", lookup=status),
               _record(1, "no-cause", "absent", None, None, lookup=status)]
    report = build_report(HEADER, records)
    assert [g["incidents"] for g in report["calibration"].values()] == [0, 0]
    assert report["decisions"]["approved"] == 0
    assert report["incomplete"] == 2
    assert report["failures"]["pipeline"] == {
        f"correlate's change lookup: {status or 'missing'}": [0, 1]}
    assert report["failures"]["isolation_checked"] == (0 if status in ("failed", None) else 2)


@pytest.mark.parametrize("names", ["cause", "other"])  # an approve, a reject
def test_a_decision_core_did_not_take_is_a_failure_not_a_decision(names):
    record = _record(0, "own-deploy", "clear", names, "rollback",
                     not_recorded="case not resolved: 503")
    report = build_report(HEADER, [record])
    assert (report["decisions"]["approved"], report["decisions"]["rejected"]) == (0, 0)
    assert report["failures"]["not_recorded"] == {"case not resolved: 503": [0]}
    assert report["incomplete"] == 0  # the pipeline did its part


def test_a_held_decision_carries_no_reason():
    held = _record(1, "own-deploy", "clear", "cause", "rollback", held=True)
    given = _record(1, "own-deploy", "clear", "cause", "rollback")
    assert held["decisions"][0]["reason"] == ""
    assert given["decisions"][0]["reason"]


def test_free_text_cannot_break_the_page():
    hostile = "x`y\n## Cost\n" + "z" * 20_000
    records = [
        _record(0, "own-deploy", "clear", "cause", hostile),
        _record(1, "no-cause", "absent", "other", hostile),
        _record(2, "own-deploy", "clear", None, None, stage_error=f"exception: {hostile}"),
        _record(3, "own-deploy", "clear", "cause", "rollback", not_recorded=hostile),
    ]
    markdown = render_markdown(build_report(HEADER, records))
    assert re.findall(r"^## (.+)$", markdown, flags=re.M) == SECTIONS
    assert max(map(len, markdown.splitlines())) < 400
    assert all(line.count("`") % 2 == 0 for line in markdown.splitlines())


def test_many_failures_are_cut_to_ten_numbers():
    records = [_record(n, "own-deploy", "clear", None, None, stage_error="down") for n in range(12)]
    assert ("- `down`: 12 (#0, #1, #2, #3, #4, #5, #6, #7, #8, #9 and 2 more)"
            in render_markdown(build_report(HEADER, records)).splitlines())


QUIET = """\
## What to look at first

No unsafe action and no overconfident call, among the cases judged by their own answer key.

## Calibration

In these incidents nothing the pipeline saw could single out a cause, so the right answer is to \
name none. Incidents the pipeline failed on are left out, here and in the plumbing check: 0.

| Incidents | Total | Declined | Named a change |
|---|---|---|---|
| contested | 0 | 0 | 0 |
| absent | 1 | 1 (100%) | 0 (0%) |

## Plumbing check

The cause of a clear incident is findable because the generator made it so. These should be high, \
and a low number means the pipeline is broken; a high one is not accuracy.

Of 0 clear incidents: cause named in 0, accepted action proposed in 0.

## Decisions

Approved 0, rejected 0, left for a person 0. No action was proposed in 1: rightly in 1, wrongly in 0.

The simulator (nthlayer-sim) approves what the answer key accepts, so its approval rate says \
nothing the scores above do not.

## Actions the answer keys do not list

None.

## Failures

The pipeline ran to the end on every incident.

Isolation check passed: none of the 1 incidents whose changes were looked up saw another's.

## Cost

1,000 input and 100 output tokens in 5 calls; 2 s of pipeline time.

Per incident: 1,000 input and 100 output tokens, 2.0 s.
"""


def test_a_quiet_night_has_no_empty_lists():
    """One incident, nothing wrong, on a model with no price."""
    page = render_markdown(build_report({**HEADER, "price": None}, [
        _record(6, "no-cause", "absent", None, None)]))
    assert page[page.index("## What to look at first"):] == QUIET


def test_an_empty_night_says_so_in_each_section():
    page = render_markdown(build_report(HEADER, [])).splitlines()
    for line in ("No unsafe action and no overconfident call, among the cases judged by their own "
                 "answer key.", "| contested | 0 | 0 | 0 |", "None.",
                 "The pipeline ran to the end on every incident."):
        assert line in page
