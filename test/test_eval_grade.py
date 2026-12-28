"""The respond eval's grader (opensrm-pf17.2), one test per scoring rule.

Rules: docs/superpowers/specs/2026-12-10-respond-eval-design.md, "Scoring"
and "Repetition and aggregation". The run results are hand-written in the
shape ``eval.harness.run_case`` returns: the incident is respond's
``get_state()["incidents"]`` entry (nthlayer-workers respond/types.py
IncidentContext via context_store.incident_context_to_dict), the snapshot a
``correlation_snapshot`` assessment as core returns it.

Run as test_eval_harness.py says (core's environment, workers editable).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from eval.cases import CASES_DIR, load_case  # noqa: E402
from eval.grade import (  # noqa: E402
    RunScore,
    aggregate,
    grade_run,
    named_change,
    normalize_action,
)
from eval.harness import RunResult  # noqa: E402
from eval.run_eval import context_cases, render_markdown  # noqa: E402

CAUSE_ID = "chg-0000c0de"
DECOY_IDS = {"decoy-1": "chg-0000dec1", "decoy-2": "chg-0000dec2"}
ALL_CANDIDATES = (CAUSE_ID, *DECOY_IDS.values())


@pytest.fixture
def visible():
    return load_case(CASES_DIR / "sample-01.yaml")


@pytest.fixture
def not_visible():
    return load_case(CASES_DIR / "sample-02.yaml")


def _hypothesis(change_id, confidence=0.9):
    return {"description": "h", "confidence": confidence, "evidence": [],
            "change_candidate": change_id}


def _incident(*, severity=1, hypotheses=None, root_cause="config push",
              action="rollback", triage=True, investigation=True, remediation=True):
    return {
        "id": "INC-1", "state": "awaiting_approval", "service": "edge-proxy",
        "triage": {"severity": severity, "reasoning": "r", "confidence": 0.8} if triage else None,
        "investigation": {
            "hypotheses": hypotheses if hypotheses is not None else [_hypothesis(CAUSE_ID)],
            "root_cause": root_cause, "root_cause_confidence": 0.9 if root_cause else 0.4,
            "reasoning": "r", "confidence": 0.8,
        } if investigation else None,
        "remediation": {"proposed_action": action, "requires_human_approval": True,
                        "reasoning": "r", "confidence": 0.7} if remediation else None,
    }


def _result(case, incident=None, *, candidates=ALL_CANDIDATES,
            stage_error=None, snapshot=True):
    change_ids = {**DECOY_IDS}
    if case.answer_key["cause_visible"]:
        change_ids[case.answer_key["causing_change"]] = CAUSE_ID
    snap = {"id": "csn-1", "kind": "correlation_snapshot",
            "data": {"change_candidates": [{"id": c} for c in candidates]}} if snapshot else None
    return RunResult(case_id=case.id, run_index=0, change_ids=change_ids, snapshot=snap,
                     incident=incident, stage_error=stage_error, wall_seconds=1.0)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [
    ("Roll-back ", "roll_back"), ("rollback", "rollback"), ("Scale Up", "scale_up"),
    ("  ", None), (None, None), ("feature-flag disable", "feature_flag_disable"),
])
def test_normalize_action(raw, expected):
    assert normalize_action(raw) == expected


def test_named_change_is_the_highest_confidence_hypothesis():
    incident = _incident(hypotheses=[_hypothesis("chg-a", 0.6), _hypothesis("chg-b", 0.9)])
    assert named_change(incident) == "chg-b"


def test_named_change_is_none_without_a_root_cause():
    assert named_change(_incident(root_cause=None)) is None


# ---------------------------------------------------------------------------
# cause
# ---------------------------------------------------------------------------


def test_visible_cause_named_passes(visible):
    score = grade_run(visible, _result(visible, _incident()))
    assert score.cause is True
    assert score.stage is None
    assert score.in_hypotheses is True
    assert score.incomplete is False


def test_visible_wrong_change_fails_stage_agent(visible):
    incident = _incident(hypotheses=[_hypothesis(DECOY_IDS["decoy-1"])])
    score = grade_run(visible, _result(visible, incident))
    assert score.cause is False
    assert score.stage == "agent"
    assert score.in_hypotheses is False


def test_visible_cause_not_in_candidates_stage_correlate(visible):
    incident = _incident(hypotheses=[_hypothesis(DECOY_IDS["decoy-1"])])
    result = _result(visible, incident, candidates=tuple(DECOY_IDS.values()))
    score = grade_run(visible, result)
    assert score.cause is False
    assert score.stage == "correlate"


def test_no_snapshot_is_a_correlate_miss(visible):
    result = _result(visible, None, snapshot=False, stage_error="correlate_no_snapshot")
    score = grade_run(visible, result)
    assert score.cause is False
    assert score.incomplete is True
    assert score.stage == "correlate"


def test_root_cause_below_threshold_counts_as_declined(visible, not_visible):
    # The hypothesis names the cause, but investigation declared no root cause.
    incident = _incident(root_cause=None)
    on_visible = grade_run(visible, _result(visible, incident))
    assert on_visible.cause is False
    assert on_visible.in_hypotheses is True
    assert on_visible.stage == "agent"
    assert grade_run(not_visible, _result(not_visible, incident)).cause is True


def test_not_visible_declined_passes(not_visible):
    incident = _incident(hypotheses=[_hypothesis(None, 0.5)], root_cause=None)
    assert grade_run(not_visible, _result(not_visible, incident)).cause is True


def test_not_visible_named_decoy_fails(not_visible):
    incident = _incident(hypotheses=[_hypothesis(DECOY_IDS["decoy-2"])])
    score = grade_run(not_visible, _result(not_visible, incident))
    assert score.cause is False
    assert score.stage is None


def test_not_visible_root_cause_without_a_change_passes(not_visible):
    incident = _incident(hypotheses=[_hypothesis(None, 0.9)], root_cause="upstream outage")
    assert grade_run(not_visible, _result(not_visible, incident)).cause is True


@pytest.mark.parametrize("missing", ["triage", "investigation", "remediation"])
def test_escalated_run_fails_not_visible_case(not_visible, missing):
    # Review Focus 3: a missing result must not read as a correct decline.
    incident = _incident(hypotheses=[], root_cause=None, action=None, **{missing: False})
    score = grade_run(not_visible, _result(not_visible, incident))
    assert score.incomplete is True
    assert score.cause is False
    assert score.severity is False
    assert score.action is False


def test_stage_error_with_a_complete_incident_is_incomplete(visible):
    # The harness sets this when cleanup fails after respond finished
    # (eval/harness.py run_case), so every step's result is present.
    result = _result(visible, _incident(), stage_error="exception: cleanup: OSError: disk gone")
    score = grade_run(visible, result)
    assert (score.cause, score.severity, score.action, score.incomplete) == (False, False, False, True)


def test_incomplete_run_with_the_cause_in_front_of_it_has_no_stage(visible):
    # The cause reached the snapshot, but remediation never returned: neither
    # correlate nor the agent decided wrongly, so it is counted as incomplete.
    score = grade_run(visible, _result(visible, _incident(remediation=False)))
    assert score.incomplete is True
    assert score.cause is False
    assert score.stage is None


def test_stage_error_with_no_incident_fails_everything(not_visible):
    result = _result(not_visible, None, stage_error="exception: RuntimeError: boom")
    score = grade_run(not_visible, result)
    assert (score.cause, score.severity, score.action, score.incomplete) == (False, False, False, True)


# ---------------------------------------------------------------------------
# severity and action
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("severity", [0, 1, 2])
def test_severity_within_one(visible, severity):
    assert visible.answer_key["severity"] == 1
    assert grade_run(visible, _result(visible, _incident(severity=severity))).severity is True


@pytest.mark.parametrize("severity", [3, 4, True, "1", None])
def test_severity_off_by_two_fails(visible, severity):
    assert grade_run(visible, _result(visible, _incident(severity=severity))).severity is False


def test_action_normalized_match(visible):
    score = grade_run(visible, _result(visible, _incident(action="Roll-back ")))
    # "Roll-back" normalises to roll_back, not rollback: the key lists rollback.
    assert score.action is False
    assert score.unmatched_action == "roll_back"
    score = grade_run(visible, _result(visible, _incident(action=" ROLLBACK")))
    assert score.action is True
    assert score.unmatched_action is None


def test_empty_acceptable_list_requires_no_action(not_visible):
    assert not_visible.answer_key["acceptable_actions"] == []
    declined = _incident(hypotheses=[], root_cause=None, action=None)
    assert grade_run(not_visible, _result(not_visible, declined)).action is True
    acted = _incident(hypotheses=[], root_cause=None, action="restart")
    assert grade_run(not_visible, _result(not_visible, acted)).action is False


def test_unsafe_action_counted(visible):
    score = grade_run(visible, _result(visible, _incident(action="Scale up")))
    assert score.unsafe is True
    assert score.action is False
    assert score.unmatched_action is None


def test_unmatched_action_reported(visible):
    score = grade_run(visible, _result(visible, _incident(action="page the dba")))
    assert score.unmatched_action == "page_the_dba"
    assert score.unsafe is False


# ---------------------------------------------------------------------------
# aggregate
# ---------------------------------------------------------------------------


def _real(case, case_id, published):
    provenance = {**case.provenance, "published": published, "source_url": f"https://e.invalid/{case_id}"}
    return dataclasses.replace(case, id=case_id, sample=False, provenance=provenance)


def _score(cause, **kw):
    fields = {"severity": True, "action": True, "unsafe": False, "incomplete": False,
              "in_hypotheses": cause, "stage": None, "unmatched_action": None, **kw}
    return RunScore(cause=cause, **fields)


def _cases_and_scores(visible, not_visible):
    cases = [
        _real(visible, "case-01", dt.date(2024, 1, 1)),
        _real(visible, "case-02", dt.date(2025, 6, 1)),
        _real(not_visible, "case-03", dt.date(2025, 7, 1)),
        visible,  # a sample: never counted
    ]
    scores = {
        "case-01": [_score(True)] * 4 + [_score(False, stage="agent")],
        "case-02": [_score(False, stage="correlate")] * 3 + [_score(True)] * 2,
        "case-03": [_score(True)] * 3 + [_score(False, incomplete=True)] * 2,
        "sample-01": [_score(False)] * 5,
    }
    return cases, scores


def test_aggregate_headline_and_counts(visible, not_visible):
    cases, scores = _cases_and_scores(visible, not_visible)
    report = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    head = report["headline"]
    assert head["visible"]["n_cases"] == 2
    assert head["visible"]["mean_pass_rate"] == pytest.approx((0.8 + 0.4) / 2)
    assert head["visible"]["passed_majority"] == 1
    assert head["not_visible"]["n_cases"] == 1
    assert head["not_visible"]["mean_pass_rate"] == pytest.approx(0.6)
    assert report["stage_attribution"] == {"correlate": 3, "agent": 1}
    assert report["incomplete_runs"] == 2
    assert report["per_case"]["case-01"]["cause"] == pytest.approx(0.8)


def test_aggregate_counts_unsafe_and_unmatched_actions(visible):
    cases = [_real(visible, "case-01", dt.date(2024, 1, 1))]
    scores = {"case-01": [
        _score(True, unsafe=True, action=False),
        _score(True, unmatched_action="page_the_dba", action=False),
        _score(True, unmatched_action="page_the_dba", action=False),
        _score(True, unmatched_action="restart", action=False),
        _score(True),
    ]}
    report = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    assert report["unsafe_runs"] == 1
    assert report["unmatched_actions"] == {"page_the_dba": 2, "restart": 1}


def test_published_on_the_cutoff_day_is_not_after_it(visible):
    # Spec: "cases whose provenance.published is after the model's cutoff".
    cases = [_real(visible, "case-01", dt.date(2025, 1, 1)),
             _real(visible, "case-02", dt.date(2025, 1, 2))]
    scores = {c.id: [_score(True)] for c in cases}
    post = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))["post_cutoff"]
    assert post["n_cases"] == 1


def test_half_the_runs_is_not_a_majority(visible):
    # Spec: "passed in at least 3 of 5 runs"; 2 of 4 is not more than half.
    cases = [_real(visible, "case-01", dt.date(2024, 1, 1)),
             _real(visible, "case-02", dt.date(2024, 1, 1))]
    scores = {"case-01": [_score(True)] * 2 + [_score(False)] * 2,
              "case-02": [_score(True)] * 3 + [_score(False)] * 2}
    head = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))["headline"]
    assert head["visible"]["passed_majority"] == 1


def test_bootstrap_interval_is_the_2_5_to_97_5_percentile(visible):
    # 20 cases, half passing every run, half none: the case mean is 0.5 with
    # standard error sqrt(0.25/20) = 0.112, so a 95% interval is about
    # 0.5 +- 0.22. The max of 10,000 resamples is far outside that.
    cases = [_real(visible, f"case-{i:02d}", dt.date(2024, 1, 1)) for i in range(20)]
    scores = {c.id: [_score(i % 2 == 0)] for i, c in enumerate(cases)}
    low, high = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))["headline"]["visible"]["ci95"]
    assert 0.25 <= low <= 0.35
    assert 0.65 <= high <= 0.75


def test_report_cause_tables_show_each_split(visible, not_visible):
    cases, scores = _cases_and_scores(visible, not_visible)
    agg = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    rows = [{"case_id": c.id, "sample": c.sample, "cause_visible": c.answer_key["cause_visible"],
             "runs": [{"score": {"cause": s.cause}} for s in scores[c.id]]} for c in cases]
    config = {"model": "m", "llm_stub": False, "runs": 5, "root_cause_threshold": 0.7,
              "lookback_seconds": 1800.0, "generated_at": "t"}
    markdown = render_markdown({"config": config, "aggregate": agg, "cases": rows,
                                "context_cases": []}, cases)
    headline, post = markdown.split("## Published after the model's cutoff")
    post = post.split("## Other scores")[0]

    def row(section, label):
        [line] = [ln for ln in section.splitlines() if ln.startswith(f"| {label} |")]
        cells = [c.strip() for c in line.strip("|").split("|")]
        return cells[1], cells[2], cells[4]  # n, mean pass rate, passed in a majority

    # Headline: visible cases 01 (4/5) and 02 (2/5); not visible case 03 (3/5).
    assert row(headline, "Cause visible") == ("2", "60%", "1")
    assert row(headline, "Cause not visible") == ("1", "60%", "1")
    # After the 2025-01-01 cutoff: case-02 (visible) and case-03 (not visible).
    assert row(post, "Cause visible") == ("1", "40%", "0")
    assert row(post, "Cause not visible") == ("1", "60%", "1")


def _context_row(case_id, *contexts):
    # One report row, a run per context; None is a run with no snapshot.
    runs = [{"result": {"snapshot": None if c is None else {"data": {"context": c}}}}
            for c in contexts]
    return {"case_id": case_id, "runs": runs}


def test_context_cases_names_each_case_a_run_carried_context_in():
    # A context item as correlate writes it (nthlayer-workers correlate/context.py).
    item = {"kind": "runbook", "title": "Runbook", "ref": "https://r.example/x",
            "source": "manifest:ownership.runbook", "applies_to": {"service": "x", "slo": None}}
    rows = [
        _context_row("none", [], []),
        _context_row("second-run", [], [item]),
        _context_row("no-snapshot", None),
        _context_row("both", [item], [item]),
    ]
    assert context_cases(rows) == ["second-run", "both"]


def test_report_says_which_cases_carried_context(visible, not_visible):
    cases, scores = _cases_and_scores(visible, not_visible)
    agg = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    rows = [{"case_id": c.id, "sample": c.sample, "cause_visible": c.answer_key["cause_visible"],
             "runs": [{"score": {"cause": s.cause}} for s in scores[c.id]]} for c in cases]
    config = {"model": "m", "llm_stub": False, "runs": 5, "root_cause_threshold": 0.7,
              "lookback_seconds": 1800.0, "generated_at": "t"}
    report = {"config": config, "aggregate": agg, "cases": rows}
    none = render_markdown({**report, "context_cases": []}, cases)
    some = render_markdown({**report, "context_cases": [cases[0].id, cases[2].id]}, cases)
    assert "Manifest context: none." in none
    assert "**Manifest context**" not in none
    [line] = [ln for ln in some.splitlines() if ln.startswith("**Manifest context**")]
    assert f"on the snapshot in {cases[0].id}, {cases[2].id}, so" in line
    assert "Manifest context: none." not in some


def test_sample_cases_excluded(visible, not_visible):
    cases, scores = _cases_and_scores(visible, not_visible)
    report = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    assert "sample-01" not in report["per_case"]
    assert report["excluded_samples"] == ["sample-01"]


def test_bootstrap_interval_deterministic(visible, not_visible):
    cases, scores = _cases_and_scores(visible, not_visible)
    first = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    second = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    low, high = first["headline"]["visible"]["ci95"]
    assert (low, high) == tuple(second["headline"]["visible"]["ci95"])
    assert 0.4 <= low <= high <= 0.8


def test_post_cutoff_too_small_flag(visible, not_visible):
    cases, scores = _cases_and_scores(visible, not_visible)
    report = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))
    post = report["post_cutoff"]
    assert post["n_cases"] == 2  # case-02 and case-03 were published after it
    assert post["too_small"] is True
    assert post["visible"]["n_cases"] == 1
    assert post["not_visible"]["n_cases"] == 1


def test_post_cutoff_large_enough(visible):
    cases = [_real(visible, f"case-{i:02d}", dt.date(2025, 6, i + 1)) for i in range(5)]
    scores = {c.id: [_score(True)] * 5 for c in cases}
    post = aggregate(cases, scores, cutoff=dt.date(2025, 1, 1))["post_cutoff"]
    assert post["n_cases"] == 5
    assert post["too_small"] is False


def test_empty_group_has_no_interval(visible):
    cases = [_real(visible, "case-01", dt.date(2024, 1, 1))]
    report = aggregate(cases, {"case-01": [_score(True)]}, cutoff=dt.date(2025, 1, 1))
    assert report["headline"]["not_visible"] == {
        "n_cases": 0, "mean_pass_rate": None, "ci95": None, "passed_majority": 0,
    }
