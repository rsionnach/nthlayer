"""test/reviewer_adapter.py: the R5 gate records as nthlayer.decision events
(opensrm-lw3j).

Fixture provenance. Every gate record here is built from the two things that
define a real one, never from the adapter:

- the record's shape and events come from test_r5_record.py's builders
  (``state``, ``ev``, ``verdict_ev``), the fixtures scripts/r5_record.py is
  tested against, and each record must build through ``r5_record.build``;
- a reviewer's ``findings_received`` event carries what r5-supervise Step 4
  copies from the parser: ``scripts/r5_findings.py``'s ``parse_report`` over
  the report's ``R5-FINDINGS:`` line. Its ``counts`` are over the open set.
  (test_r5_record.py's own ``received`` leaves ``counts`` empty, which is
  enough for rounds but not for a decision value, so it is not used here.)

Pre-parser records, which hold ``counts`` and no findings, are r5-supervise's
v1 shape, as test_r5_record.py's ``test_pre_parser_records_carry_null_lists``
writes it.

Run: uv run --no-project --python 3.11 --with pytest --with pyyaml \
     --with 'nthlayer-common>=6.2.1,<7' pytest -q test/test_reviewer_adapter.py
"""

from __future__ import annotations

import copy
import datetime
import json
import sys
import types
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))

import r5_findings  # noqa: E402
import reviewer_adapter as A  # noqa: E402
from test_r5_record import FIX1, _stopped, ev, r5_record, round0, state, verdict_ev  # noqa: E402


def _report(lens: str, *findings: tuple[str, str], resolves: str | None = None) -> str:
    """A reviewer report's last line, one record per (severity, claim)."""
    records = [{"lens": r5_findings.schema_lens(lens), "severity": sev, "path": "src/x.py",
                "start_line": 1, "end_line": 1, "claim": claim, "evidence": "ran it",
                "fix": None, "verification_level": "script", "resolves": resolves,
                "regression": False} for sev, claim in findings]
    return "### report\n\nR5-FINDINGS: " + json.dumps(records)


def received(ts: str, lens: str, iteration: int, report: str, prior: list = ()) -> dict:
    """Step 4: findings_received carries parse_report's output."""
    parsed = r5_findings.parse_report(report, r5_findings.schema_lens(lens), prior_open=list(prior))
    return ev(ts, "findings_received", **{"pass": lens, "iteration": iteration, **parsed})


def gate(verdict: str | None = "CLEAN") -> dict:
    """Correctness blocks on one IMPORTANT, a fix, a re-review that closes
    it; edge-cases and provenance pass; one advisory clarity read; then the
    verdict, in that state (None: a record that does not show how the gate
    ended)."""
    first = received("02:40", "correctness", 1, _report("correctness", ("IMPORTANT", "wrong")))
    fp = first["open_set"][0]["fingerprint"]
    closing = _report("correctness", ("IMPORTANT", "fixed now"), resolves=fp)
    trail = [
        ev("00:00", "pass_started", **{"pass": "correctness"}),
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        first,
        ev("03:00", "fixes_applied", **{"pass": "correctness", "statuses": {fp: "fixed"}}),
        ev("03:06", "commit_made", sha=FIX1, repo="nthlayer"),
        ev("03:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 2}),
        received("04:00", "correctness", 2, closing, prior=first["open_set"]),
        ev("04:00", "pass_completed", **{"pass": "correctness", "fix_iterations": 1}),
        ev("04:05", "reviewer_dispatched", **{"pass": "edge-cases", "iteration": 1}),
        received("06:05", "edge-cases", 1, _report("edge-cases")),
        ev("06:10", "reviewer_dispatched", **{"pass": "provenance", "iteration": 1}),
        received("08:10", "provenance", 1, _report("provenance", ("MINOR", "nit"))),
        ev("08:20", "reviewer_dispatched", **{"pass": "clarity", "iteration": 1, "advisory": True}),
        ev("09:20", "advisory_pass_completed", **{"pass": "clarity", "counts": {"important": 1},
                                                  "findings": [], "verdict": "PASS WITH FIXES"}),
    ]
    if verdict is not None:
        trail.append(verdict_ev(state_=verdict))
    record = state(trail, [("correctness", 1), ("edge-cases", 0), ("provenance", 0)])
    r5_record.build(record)  # the fixture must be a record the parser accepts
    return record


def _decide(record: dict) -> tuple[list[A.Decision], A.Summary]:
    summary = A.Summary()
    return A.decisions_from_record(record, summary), summary


def _at(iso: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(iso)


def _pairs(decisions: list[A.Decision]) -> list[tuple[str, str]]:
    return [(d.type, d.value) for d in decisions]


# ------------------------------------------------------------ the decisions


def test_each_blocking_review_and_the_verdict_is_one_decision():
    decisions, summary = _decide(gate())
    assert _pairs(decisions) == [
        ("correctness", "block"),  # one IMPORTANT
        ("correctness", "pass"),  # the re-review closed it
        ("edge_cases", "pass"),
        ("provenance", "pass"),  # a MINOR does not block
        ("gate", "pass"),  # CLEAN
    ]
    assert summary.emitted_from == 1


def test_an_advisory_lens_is_not_a_decision():
    """clarity is advisory in this record (its passes list), so its review,
    even one reporting an IMPORTANT, is no decision."""
    record = gate()
    record["audit_trail"].insert(-1, received("09:25", "clarity", 1,
                                              _report("clarity", ("IMPORTANT", "unclear"))))
    r5_record.build(record)
    decisions, summary = _decide(record)
    assert "clarity" not in {d.type for d in decisions}
    assert summary.skipped == {"event:lens_not_blocking": 1}


def test_a_lens_that_was_blocking_then_is_a_decision():
    """Records before 2026-11-12 list clarity among the blocking passes."""
    record = gate()
    record["passes"] = ["correctness", "clarity", "edge-cases", "provenance"]
    record["audit_trail"].insert(-1, received("09:25", "clarity", 1,
                                              _report("clarity", ("IMPORTANT", "unclear"))))
    assert ("clarity", "block") in _pairs(_decide(record)[0])


# The verdict states a gate can end in after a review: section 6's, as
# r5_record holds them (docs/r5-gate.md, "A gate's record ends in a
# verdict"), less CLEAN and round 0's PREFLIGHT_FAILED. No archive holds one
# yet (2026-12-07: 109 CLEAN, 11 PREFLIGHT_FAILED), so the spec is the only
# source; the adapter must still count them as blocks when one is recorded.
REVIEWED_NON_CLEAN = [s for s in r5_record.VERDICT_STATES if s not in ("CLEAN", "PREFLIGHT_FAILED")]
assert REVIEWED_NON_CLEAN, "r5_record.VERDICT_STATES lost its non-CLEAN states"


@pytest.mark.parametrize("state_", REVIEWED_NON_CLEAN)
def test_any_verdict_but_clean_is_a_gate_block(state_):
    decisions, _ = _decide(gate(state_))
    assert _pairs(decisions)[-1] == ("gate", "block")


def test_no_gate_decision_without_a_recorded_verdict():
    """Rob, 2026-12-07: gate decisions only from records that show how the
    gate ended."""
    decisions, _ = _decide(gate(verdict=None))
    assert "gate" not in {d.type for d in decisions}
    assert len(decisions) == 4


def test_a_gate_that_ended_in_round_0_is_no_decision():
    """PREFLIGHT_FAILED in round 0 is the scripts' refusal before any review
    (test_r5_record.py's ``_stopped``): no reviewer decided anything."""
    record = _stopped(round0(verdict="PREFLIGHT_FAILED", suite_exit=1))
    r5_record.build(record)
    decisions, summary = _decide(record)
    assert decisions == []
    assert summary.skipped == {"event:verdict_without_review": 1}


def test_a_pre_parser_record_is_read_from_its_counts():
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness"}),
        ev("01:10", "findings_received", **{"pass": "correctness",
                                            "counts": {"critical": 1, "important": 0, "minor": 0}}),
        ev("01:10", "pass_completed", **{"pass": "correctness", "fix_iterations": 0}),
    ]
    decisions, _ = _decide(state(trail, [("correctness", 0)]))
    assert _pairs(decisions) == [("correctness", "block")]


@pytest.mark.parametrize("counts", [None, "3", {"important": -1}, {"critical": True}, {"important": 1.0}])
def test_a_review_without_readable_counts_is_skipped_not_passed(counts):
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness"}),
        ev("01:10", "findings_received", **{"pass": "correctness", "counts": counts}),
        ev("01:10", "pass_completed", **{"pass": "correctness", "fix_iterations": 0}),
    ]
    decisions, summary = _decide(state(trail, [("correctness", 0)]))
    assert decisions == []
    assert summary.skipped == {"event:no_counts": 1}


def test_a_record_without_its_bead_emits_nothing():
    record = gate()
    del record["target_bead"]
    r5_record.build(record)
    decisions, summary = _decide(record)
    assert decisions == [] and summary.skipped == {"record:no_bead_or_start": 1}


def test_a_review_without_a_timestamp_is_skipped():
    record = gate()
    record["audit_trail"][2]["ts"] = None
    r5_record.build(record)
    decisions, summary = _decide(record)
    assert ("correctness", "block") not in _pairs(decisions)
    assert summary.skipped == {"event:no_time": 1}


def test_a_verdict_with_a_naive_timestamp_is_skipped():
    record = gate()
    record["audit_trail"][-1]["ts"] = "2026-11-13T10:10:30"
    r5_record.build(record)
    decisions, summary = _decide(record)
    assert "gate" not in {d.type for d in decisions}
    assert summary.skipped == {"event:verdict_unreadable": 1}


def test_a_naive_timestamp_is_skipped():
    record = gate()
    record["audit_trail"][2]["ts"] = "2026-11-13T10:02:40"
    decisions, summary = _decide(record)
    assert ("correctness", "block") not in _pairs(decisions)
    assert summary.skipped["event:no_time"] == 1


def test_a_record_the_parser_refuses_emits_nothing():
    """verify_count_mismatch: provenance claims a fix loop it never ran."""
    record = gate()
    record["completed_passes"][2]["fix_iterations"] = 1
    with pytest.raises(r5_record.BuildRefused):
        r5_record.build(record)
    decisions, summary = _decide(record)
    assert decisions == []
    assert list(summary.skipped) == ["record:refused:verify_count_mismatch"]


def test_a_dry_run_record_emits_nothing():
    record = gate()
    record["dry_run"] = True
    decisions, summary = _decide(record)
    assert decisions == [] and summary.skipped == {"record:dry_run": 1}


# ----------------------------------------------------------- the event shape


def test_attributes_are_a1_4_1_with_no_confidence():
    decision = _decide(gate())[0][0]
    attrs = decision.attributes()
    assert set(attrs) == {"nthlayer.decision.id", "nthlayer.decision.type",
                          "nthlayer.decision.value", "nthlayer.decision.autonomous",
                          "nthlayer.decision.reversible"}
    assert attrs["nthlayer.decision.autonomous"] is True
    assert attrs["nthlayer.decision.reversible"] is True


def test_each_decision_carries_its_events_own_time():
    record = gate()
    decisions, _ = _decide(record)
    assert decisions[0].timestamp == _at("2026-11-13T10:02:40+00:00")
    assert decisions[-1].timestamp == _at("2026-11-13T10:10:30+00:00")


def test_ids_are_unique_and_the_same_on_a_second_read():
    first = [d.id for d in _decide(gate())[0]]
    again = [d.id for d in _decide(copy.deepcopy(gate()))[0]]
    assert first == again
    assert len(set(first)) == len(first)


def test_two_reviews_in_one_second_have_two_ids():
    """Real trails hold two reviews of one lens stamped in the same second."""
    record = gate()
    record["audit_trail"][6]["ts"] = record["audit_trail"][2]["ts"]  # both correctness reviews
    r5_record.build(record)
    decisions, _ = _decide(record)
    assert len({d.id for d in decisions}) == len(decisions) == 5


def test_a_bead_gated_twice_has_distinct_ids():
    again = gate()
    again["started_at"] = "2026-11-14T10:00:00+00:00"
    assert not {d.id for d in _decide(gate())[0]} & {d.id for d in _decide(again)[0]}


def test_two_beads_never_share_an_id():
    other = gate()
    other["target_bead"] = "opensrm-fx.2"
    assert not {d.id for d in _decide(gate())[0]} & {d.id for d in _decide(other)[0]}


# ------------------------------------------------------------------ the CLI


def _write(directory: Path, name: str, record: object) -> None:
    (directory / f"r5-state-{name}-completed.json").write_text(json.dumps(record))


EARLY_TIMES = ["2026-11-13T10:02:40+00:00", "2026-11-13T10:04:00+00:00",
               "2026-11-13T10:06:05+00:00", "2026-11-13T10:08:10+00:00",
               "2026-11-13T10:10:30+00:00"]


def test_dry_run_prints_every_decision_oldest_first(tmp_path, capsys):
    late = gate()
    for event in late["audit_trail"]:
        event["ts"] = event["ts"].replace("2026-11-13", "2026-11-14")
    late["target_bead"] = "opensrm-fx.2"
    _write(tmp_path, "a", late)  # read first, emitted last
    _write(tmp_path, "b", gate())
    _write(tmp_path, "c", "not a record")

    assert A.main(["--records", str(tmp_path), "--dry-run"]) == 0
    out, err = capsys.readouterr()
    lines = [json.loads(line) for line in out.splitlines()]
    assert [line["bead"] for line in lines] == ["opensrm-fx.1"] * 5 + ["opensrm-fx.2"] * 5
    assert [line["timestamp"] for line in lines] == (
        EARLY_TIMES + [t.replace("2026-11-13", "2026-11-14") for t in EARLY_TIMES])
    summary = json.loads(err)
    assert summary["records"] == 3
    assert summary["records_with_decisions"] == 2
    # Both gates are past the manifest's window with no escape on either,
    # and no escape is confirmed anywhere: neither gets its outcome.
    assert summary["skipped"] == {"record:not_an_object": 1, "outcome:no_confirmed_escape_yet": 2}
    assert summary["decisions"]["gate:pass"] == 2
    assert summary["outcomes"] == {}


def test_summary_goes_to_the_named_file_and_stderr_stays_free(tmp_path, capsys):
    """demo.sh reads the summary as JSON; uv writes its own lines to stderr."""
    _write(tmp_path, "a", gate())
    out_file = tmp_path / "summary.json"
    assert A.main(["--records", str(tmp_path), "--dry-run", "--summary", str(out_file)]) == 0
    assert capsys.readouterr().err == ""
    assert json.loads(out_file.read_text())["decisions"]["gate:pass"] == 1


def test_an_unreadable_record_is_skipped_and_the_rest_still_read(tmp_path, capsys):
    (tmp_path / "r5-state-x-completed.json").write_text("{not json")
    _write(tmp_path, "y", [gate()])
    _write(tmp_path, "z", gate())
    assert A.main(["--records", str(tmp_path), "--dry-run"]) == 0
    summary = json.loads(capsys.readouterr().err)
    assert summary["skipped"] == {"record:unreadable": 1, "record:not_an_object": 1,
                                  "outcome:no_confirmed_escape_yet": 1}
    assert summary["records_with_decisions"] == 1


def test_a_negative_rate_is_refused(tmp_path):
    _write(tmp_path, "a", gate())
    with pytest.raises(SystemExit) as exc:
        A.main(["--records", str(tmp_path), "--rate", "-1", "--dry-run"])
    assert exc.value.code == 2


def _fake_telemetry(monkeypatch, exporting: bool) -> list:
    """nthlayer_common.telemetry's emit_event / init_telemetry, recorded."""
    calls: list = []
    telemetry = types.ModuleType("nthlayer_common.telemetry")
    telemetry.init_telemetry = lambda name, endpoint=None: (
        calls.append(("init", name, endpoint))
        or types.SimpleNamespace(exporting=exporting, value="exporting" if exporting else "disabled"))
    telemetry.emit_event = lambda name, attrs, timestamp=None: calls.append((name, attrs, timestamp))
    package = types.ModuleType("nthlayer_common")
    package.telemetry = telemetry
    monkeypatch.setitem(sys.modules, "nthlayer_common", package)
    monkeypatch.setitem(sys.modules, "nthlayer_common.telemetry", telemetry)
    return calls


def test_each_event_is_emitted_at_its_own_time(tmp_path, monkeypatch):
    """A1 T1: the record's time, not the replay's, goes to emit_event."""
    calls = _fake_telemetry(monkeypatch, exporting=True)
    _write(tmp_path, "a", gate())
    assert A.main(["--records", str(tmp_path), "--rate", "0",
                   "--otlp-endpoint", "http://collector:4317"]) == 0
    assert calls[0] == ("init", "r5-gate", "http://collector:4317")
    emitted = calls[1:]
    assert [name for name, _, _ in emitted] == ["nthlayer.decision"] * 5
    assert [ts for _, _, ts in emitted] == [_at(t) for t in EARLY_TIMES]
    assert [a["nthlayer.decision.type"] for _, a, _ in emitted] == [
        "correctness", "correctness", "edge_cases", "provenance", "gate"]


def test_telemetry_that_is_not_exporting_is_an_error(tmp_path, monkeypatch):
    calls = _fake_telemetry(monkeypatch, exporting=False)
    _write(tmp_path, "a", gate())
    with pytest.raises(SystemExit) as exc:
        A.main(["--records", str(tmp_path), "--rate", "0"])
    assert "not exporting" in str(exc.value)
    assert [c for c in calls if c[0] != "init"] == []


def test_an_empty_directory_is_an_error(tmp_path):
    with pytest.raises(SystemExit) as exc:
        A.main(["--records", str(tmp_path), "--dry-run"])
    assert "no r5-state-*-completed.json" in str(exc.value)


def test_pacing_spaces_the_decisions(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(A.time, "sleep", slept.append)
    decisions, _ = _decide(gate())
    assert list(A.paced(decisions, 4.0)) == decisions
    assert slept == [0.25] * len(decisions)
    slept.clear()
    list(A.paced(decisions, 0))
    assert slept == []


# ------------------------------------------------------------ the outcomes
# opensrm-qfdv, Rob's rulings of 2026-12-18 and 2026-12-19 (the bead's
# description and notes). The escape entry has KNOWN_ESCAPES' own keys
# (scripts/r5_corpus.py) plus the ``determined`` time its comment defines;
# an outcome's attributes and time come from A1 §4.3 and its rule T1. The
# window is an OpenSRM v2 Duration (spec/v2/schema.json), as the manifest's
# outcome_signal.window is.

WINDOW = datetime.timedelta(days=14)
VERDICT_AT = _at("2026-11-13T10:10:30+00:00")  # verdict_ev's default time
DUE = VERDICT_AT + WINDOW
CONFIRMED = "2026-11-20T09:00:00+00:00"


def _escape(determined: str | None = CONFIRMED) -> dict:
    entry = {"lens": "provenance", "severity": "CRITICAL", "path": "src/x.py",
             "start_line": 1, "end_line": 2, "at_commit": "abc1234",
             "claim": "the predicate never fires for a real manifest"}
    if determined is not None:
        entry["determined"] = determined
    return entry


@pytest.fixture
def escapes(monkeypatch):
    """KNOWN_ESCAPES and PENDING_ESCAPE_CANDIDATES emptied, for a test to fill."""
    known: dict = {}
    pending: dict = {}
    monkeypatch.setattr(A.r5_corpus, "KNOWN_ESCAPES", known)
    monkeypatch.setattr(A, "PENDING_ESCAPE_CANDIDATES", pending)
    return types.SimpleNamespace(known=known, pending=pending)


def _outcomes(record: dict, now: datetime.datetime = DUE) -> tuple[list[A.Outcome], A.Summary]:
    summary = A.Summary()
    decisions = A.decisions_from_record(record, summary)
    return A.outcomes_from_record(record, decisions, WINDOW, now, summary), summary


def _gate_decision(record: dict) -> A.Decision:
    (d,) = [d for d in _decide(record)[0] if d.type == A.GATE]
    return d


def test_a_marked_escape_is_an_incorrect_outcome_at_its_confirmation(escapes):
    record = gate()
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    (o,), summary = _outcomes(record)
    assert (o.decision_id, o.value, o.source) == (
        _gate_decision(record).id, "incorrect", "marked_escape")
    assert o.timestamp == _at(CONFIRMED)
    assert o.attributes() == {
        "nthlayer.outcome.decision_id": _gate_decision(record).id,
        "nthlayer.outcome.value": "incorrect",
        "nthlayer.outcome.source": "marked_escape",
        "nthlayer.outcome.type": "defect",
    }
    assert summary.skipped == {}


def test_an_escape_counts_inside_the_window_too(escapes):
    """An escape is known when Rob confirms it, whether or not the wait is
    over; the window decides only silence."""
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    # Confirmed on day 7 of the 14: judged on day 8.
    (o,), _ = _outcomes(gate(), now=VERDICT_AT + datetime.timedelta(days=8))
    assert o.value == "incorrect"


def test_an_undated_escape_gives_no_outcome_and_never_a_correct(escapes):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape(determined=None)
    outcomes, summary = _outcomes(gate())
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_undated": 1}


@pytest.mark.parametrize("determined", ["2026-11-20T09:00:00", "20 Nov", 7])
def test_an_escape_with_an_unreadable_time_is_undated(escapes, determined):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape(determined=determined)
    outcomes, summary = _outcomes(gate())
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_undated": 1}


@pytest.mark.parametrize("determined", [
    "2026-11-13T10:10:29+00:00",  # a second before the gate's verdict
    "2026-11-27T10:10:31+00:00",  # a second after the time it is judged at (DUE)
])
def test_an_escape_confirmed_outside_its_gate_and_now_gives_no_outcome(escapes, determined):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape(determined=determined)
    outcomes, summary = _outcomes(gate())
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_time_out_of_range": 1}


@pytest.mark.parametrize("determined", ["2026-11-13T10:10:30+00:00", "2026-11-27T10:10:30+00:00"])
def test_an_escape_confirmed_at_either_bound_counts(escapes, determined):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape(determined=determined)
    (o,), _ = _outcomes(gate())
    assert o.timestamp == _at(determined)


def test_silence_past_the_window_is_a_correct_outcome_at_the_window_s_end(escapes):
    record = gate()
    (o,), summary = _outcomes(record, now=DUE)
    assert (o.decision_id, o.value, o.source, o.timestamp) == (
        _gate_decision(record).id, "correct", "escape_window_silence", DUE)
    assert o.attributes()["nthlayer.outcome.type"] == "none"
    assert summary.skipped == {}


def test_a_gate_still_inside_its_window_gets_no_outcome(escapes):
    outcomes, summary = _outcomes(gate(), now=DUE - datetime.timedelta(seconds=1))
    assert outcomes == []
    assert summary.skipped == {"outcome:within_window": 1}


def test_a_window_ending_after_the_candidate_sweep_gets_no_correct(escapes, monkeypatch):
    """A bug found after the sweep is in no table yet (ruling condition 2)."""
    monkeypatch.setattr(A, "CANDIDATES_SWEPT_THROUGH", DUE - datetime.timedelta(seconds=1))
    outcomes, summary = _outcomes(gate(), now=DUE + datetime.timedelta(days=90))
    assert outcomes == []
    assert summary.skipped == {"outcome:window_after_candidate_sweep": 1}


def test_a_window_ending_at_the_sweep_is_covered_by_it(escapes, monkeypatch):
    monkeypatch.setattr(A, "CANDIDATES_SWEPT_THROUGH", DUE)
    (o,), _ = _outcomes(gate(), now=DUE)
    assert o.value == "correct"


def test_the_sweep_does_not_hold_a_confirmed_escape(escapes, monkeypatch):
    monkeypatch.setattr(A, "CANDIDATES_SWEPT_THROUGH", VERDICT_AT)
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    (o,), _ = _outcomes(gate())
    assert o.value == "incorrect"


def test_a_pending_candidate_holds_the_gate_s_outcome(escapes):
    escapes.pending[("opensrm-fx.1", "nthlayer")] = ("opensrm-cand",)
    outcomes, summary = _outcomes(gate(), now=DUE + datetime.timedelta(days=90))
    assert outcomes == []
    assert summary.skipped == {"outcome:candidate_pending": 1}


def test_a_candidate_in_another_repo_does_not_hold_it(escapes):
    escapes.pending[("opensrm-fx.1", "nthlayer-generate")] = ("opensrm-cand",)
    (o,), _ = _outcomes(gate())
    assert o.value == "correct"


def _grouped(record: dict) -> dict:
    """gate() as an archived grouped gate: batch bead the target, its members
    top-level, as r5_record.archive writes them (spec section 6 v1.20)."""
    members = ["opensrm-fx.1", "opensrm-fx.2"]
    record["target_bead"] = "opensrm-fx"
    record["members"] = members
    record["audit_trail"].insert(0, ev("00:00", "batch_declared", members=members, batch_size={
        "members": 2, "changed_lines": 120, "excluded_paths": ["uv.lock"]}))
    r5_record.build(record)
    return record


def test_a_member_s_escape_is_the_batch_gate_s_outcome(escapes):
    escapes.known[("opensrm-fx.2", "nthlayer")] = _escape()
    (o,), _ = _outcomes(_grouped(gate()))
    assert o.value == "incorrect"


def test_a_member_s_pending_candidate_holds_the_batch_gate(escapes):
    escapes.pending[("opensrm-fx.2", "nthlayer")] = ("opensrm-cand",)
    outcomes, summary = _outcomes(_grouped(gate()))
    assert outcomes == []
    assert summary.skipped == {"outcome:candidate_pending": 1}


def test_two_escapes_for_one_grouped_gate_give_no_outcome(escapes):
    """r5_corpus refuses one gate matching two entries; so does this."""
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    escapes.known[("opensrm-fx", "nthlayer")] = _escape()
    outcomes, summary = _outcomes(_grouped(gate()))
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_ambiguous": 1}


@pytest.mark.parametrize("state_", REVIEWED_NON_CLEAN)
def test_a_block_gets_no_outcome_even_with_an_escape(escapes, state_):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    outcomes, summary = _outcomes(gate(state_))
    assert outcomes == []
    assert summary.skipped == {}


def test_lens_decisions_get_no_outcome(escapes):
    outcomes, _ = _outcomes(gate(verdict=None))
    assert outcomes == []


def test_a_record_without_a_repo_gets_no_outcome(escapes):
    record = gate()
    record["diff_range"] = {}
    outcomes, summary = _outcomes(record)
    assert outcomes == []
    assert summary.skipped == {"outcome:no_repo": 1}


# Condition 1 runs over the whole replay: load() is where it applies.

def _second_gate() -> dict:
    record = gate()
    record["target_bead"] = "opensrm-fx.2"
    return record


def test_no_correct_is_emitted_before_the_first_incorrect(tmp_path, escapes):
    _write(tmp_path, "a", gate())
    _write(tmp_path, "b", _second_gate())
    summary = A.Summary()
    _, outcomes = A.load(tmp_path, summary, WINDOW, DUE)
    assert outcomes == []
    assert summary.skipped == {"outcome:no_confirmed_escape_yet": 2}
    assert summary.outcomes == {}


def test_one_confirmed_escape_lets_the_corrects_through(tmp_path, escapes):
    escapes.known[("opensrm-fx.2", "nthlayer")] = _escape()
    _write(tmp_path, "a", gate())
    _write(tmp_path, "b", _second_gate())
    summary = A.Summary()
    _, outcomes = A.load(tmp_path, summary, WINDOW, DUE)
    assert [(o.bead, o.value, o.source) for o in outcomes] == [
        ("opensrm-fx.2", "incorrect", "marked_escape"),  # confirmed first
        ("opensrm-fx.1", "correct", "escape_window_silence"),
    ]
    assert summary.to_dict()["outcomes"] == {
        "correct:escape_window_silence": 1, "incorrect:marked_escape": 1}
    assert summary.skipped == {}


# A bead gated more than once (opensrm-ipem): an escape names the gate that
# missed it by gate_head, a prefix of that gate's verdict head_sha.

OTHER = "c0ffee1"


def _regated(head: str = OTHER, state_: str = "CLEAN") -> dict:
    """gate() run again on the same bead, ending on another commit."""
    record = copy.deepcopy(gate(state_))
    record["started_at"] = "2026-11-20T10:00:00+00:00"
    for event in record["audit_trail"]:
        if event.get("event") == "commit_made":
            event["sha"] = head
        if event.get("event") == "verdict_recorded":
            event["head_sha"] = head + "0" * 33
    r5_record.build(record)  # still a record the parser accepts
    return record


def _load(tmp_path: Path, now: datetime.datetime = DUE + datetime.timedelta(days=30)):
    _write(tmp_path, "a", gate())
    _write(tmp_path, "b", _regated())
    summary = A.Summary()
    return A.load(tmp_path, summary, WINDOW, now)[1], summary


def test_an_escape_without_gate_head_on_a_bead_passed_twice_gives_neither_an_outcome(
        tmp_path, escapes):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    outcomes, summary = _load(tmp_path)
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_ambiguous_record": 2}


@pytest.mark.parametrize(("gate_head", "missed"), [
    (FIX1, "first"), (FIX1 + "0" * 33, "first"), (OTHER, "second")])
def test_gate_head_marks_only_the_gate_that_passed_that_head(tmp_path, escapes, gate_head,
                                                            missed):
    escapes.known[("opensrm-fx.1", "nthlayer")] = {**_escape(), "gate_head": gate_head}
    outcomes, summary = _load(tmp_path)
    first, second = _gate_decision(gate()).id, _gate_decision(_regated()).id
    assert first != second
    wrong = first if missed == "first" else second
    right = second if missed == "first" else first
    assert sorted((o.decision_id, o.value) for o in outcomes) == sorted(
        [(wrong, "incorrect"), (right, "correct")])
    assert summary.skipped == {}


@pytest.mark.parametrize("gate_head", ["abc", "", 1234567, None, "ABCDEF1", FIX1 + "0" * 34,
                                       "fix1zzz"])
def test_an_unreadable_gate_head_gives_no_outcome(escapes, gate_head):
    """Present but unreadable (null included) is never read as absent."""
    escapes.known[("opensrm-fx.1", "nthlayer")] = {**_escape(), "gate_head": gate_head}
    outcomes, summary = _outcomes(gate())
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_gate_head_unreadable": 1}


def test_a_gate_head_naming_no_gate_of_the_bead_gives_no_outcome(tmp_path, escapes):
    escapes.known[("opensrm-fx.1", "nthlayer")] = {**_escape(), "gate_head": "deadbee"}
    outcomes, summary = _load(tmp_path)
    assert outcomes == []
    assert summary.skipped == {"outcome:escape_gate_head_unmatched": 2}


def test_a_member_gated_alone_then_in_a_batch_was_passed_twice(tmp_path, escapes):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    _write(tmp_path, "a", gate())
    _write(tmp_path, "b", _grouped(_regated()))
    summary = A.Summary()
    assert A.load(tmp_path, summary, WINDOW, DUE + datetime.timedelta(days=30))[1] == []
    assert summary.skipped == {"outcome:escape_ambiguous_record": 2}


@pytest.mark.parametrize("twin", ["dry_run", "refused"])
def test_a_record_that_gives_no_decision_does_not_make_the_escape_ambiguous(
        tmp_path, escapes, twin):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    other = _regated()
    if twin == "dry_run":
        other["dry_run"] = True
    else:
        other["completed_passes"][0].pop("name")  # summary_without_name
    _write(tmp_path, "a", gate())
    _write(tmp_path, "b", other)
    summary = A.Summary()
    outcomes = A.load(tmp_path, summary, WINDOW, DUE)[1]
    assert [(o.value, o.source) for o in outcomes] == [("incorrect", "marked_escape")]


def test_a_blocked_regate_does_not_make_the_escape_ambiguous(tmp_path, escapes):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    _write(tmp_path, "a", gate())
    _write(tmp_path, "b", _regated(state_=REVIEWED_NON_CLEAN[0]))
    summary = A.Summary()
    outcomes = A.load(tmp_path, summary, WINDOW, DUE)[1]
    assert [(o.value, o.source) for o in outcomes] == [("incorrect", "marked_escape")]


def test_the_2026_12_21_sweep_table_is_pinned():
    """The 2026-12-21 sweep (opensrm-tmlc): what it left pending, and when."""
    swept = datetime.datetime(2026, 12, 21, 20, 42, 19, tzinfo=datetime.UTC)
    assert swept == A.CANDIDATES_SWEPT_THROUGH
    assert A.PENDING_ESCAPE_CANDIDATES == {
        ("opensrm-b9m8", "nthlayer-generate"): ("opensrm-8vyl",),
        ("opensrm-tyid", "nthlayer-common"): ("opensrm-gqx0", "opensrm-y7u9"),
    }


def test_load_without_a_window_gives_no_outcomes(tmp_path, escapes):
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    _write(tmp_path, "a", gate())
    assert A.load(tmp_path, A.Summary())[1] == []


def test_load_refuses_a_window_without_a_time_to_judge_at(tmp_path):
    _write(tmp_path, "a", gate())
    with pytest.raises(ValueError):
        A.load(tmp_path, A.Summary(), WINDOW)


# ------------------------------------------------------------ the window

@pytest.mark.parametrize(("text", "seconds"), [
    ("500ms", 0.5), ("30s", 30), ("5m", 300), ("1h", 3600), ("14d", 14 * 86400), ("2w", 1209600),
])
def test_a_v2_duration_is_read(text, seconds):
    assert A.parse_duration(text) == datetime.timedelta(seconds=seconds)


@pytest.mark.parametrize("text", ["0d", "1h30m", "1.5h", "14", "d", " 14d", "14D", "", None, 14,
                                  "3000000d", "99999999999999d"])
def test_anything_the_duration_pattern_refuses_or_zero_is_refused(text):
    with pytest.raises(ValueError):
        A.parse_duration(text)


# Manifests the parser loads: demo/specs/r5-gate.yaml, the manifest the adapter
# reads, with its judgment_slo list replaced. The outcomes item is that file's own;
# the reversal_rate item is opensrm/spec/v2/examples/judgment-slo-template.yaml's.
REVERSAL_RATE_ITEM = {"judgment_type": "reversal_rate",
                      "measurement": {"window": "7d", "source": "lineage"},
                      "target": {"maximum_reversal_rate": 0.05}}


def _manifest(tmp_path: Path, items: list) -> Path:
    doc = yaml.safe_load(A.DEFAULT_MANIFEST.read_text())
    doc["spec"]["judgment_slo"] = items
    path = tmp_path / "m.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return path


def _outcomes_item(**signal) -> dict:
    return {"judgment_type": "outcomes", "outcome_signal": {"source": "escape-vetting", **signal},
            "target": {"desired_outcome_rate": 0.95}, "measurement": {"window": "30d"}}


def test_the_demo_manifest_s_window_is_read_through_the_parser():
    assert A.outcome_window(A.DEFAULT_MANIFEST) == datetime.timedelta(days=14)


def test_the_window_is_the_manifest_s_outcome_signal_window(tmp_path):
    path = _manifest(tmp_path, [REVERSAL_RATE_ITEM, _outcomes_item(window="3d")])
    assert A.outcome_window(path) == datetime.timedelta(days=3)


def test_a_manifest_the_parser_refuses_is_refused_naming_the_parser(tmp_path, monkeypatch):
    # The window is well formed; only the parser can refuse this manifest
    # (opensrm-j9wk: the adapter accepts exactly what NthLayer loads).
    path = _manifest(tmp_path, [_outcomes_item(window="3d")])
    doc = yaml.safe_load(path.read_text())
    del doc["spec"]["owner"]
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    with pytest.raises(SystemExit):
        A.outcome_window(path)


@pytest.mark.parametrize("items", [
    [],
    [_outcomes_item(window="3d"), _outcomes_item(window="4d")],
    [{"judgment_type": "outcomes", "target": {"desired_outcome_rate": 0.95}}],
    [_outcomes_item()],
    [_outcomes_item(window="3 days")],
])
def test_a_manifest_without_one_readable_window_is_refused(tmp_path, items):
    with pytest.raises(SystemExit):
        A.outcome_window(_manifest(tmp_path, items))


def test_a_zero_window_the_parser_accepts_is_refused_by_the_adapter(tmp_path):
    # The v2 parser keeps "0s" as declared (common's OutcomeSignal); an outcome
    # wait of zero would judge every gate at once, so the adapter refuses it.
    with pytest.raises(SystemExit):
        A.outcome_window(_manifest(tmp_path, [_outcomes_item(window="0s")]))


def test_a_common_without_outcome_signal_is_refused_not_a_traceback(tmp_path, monkeypatch):
    # nthlayer-common before 6.2.1 has no JudgmentMeasurement.outcome_signal.
    from nthlayer_common.manifest import models

    fields = {f: None for f in models.JudgmentMeasurement.__dataclass_fields__ if f != "outcome_signal"}
    old = types.SimpleNamespace(**fields)
    loaded = types.SimpleNamespace(slos=[types.SimpleNamespace(judgment_type="outcomes", measurement=old)])
    monkeypatch.setattr("nthlayer_common.manifest.load_manifest", lambda *a, **k: loaded)
    with pytest.raises(SystemExit):
        A.outcome_window(_manifest(tmp_path, [_outcomes_item(window="3d")]))


def test_a_missing_manifest_is_refused(tmp_path):
    with pytest.raises(SystemExit):
        A.outcome_window(tmp_path / "absent.yaml")


# ------------------------------------------------------------ emission

def _escaped_records(tmp_path: Path, escapes) -> Path:
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape()
    records = tmp_path / "records"
    records.mkdir()
    _write(records, "a", gate())
    return _manifest(tmp_path, [_outcomes_item(window="14d")])


def test_an_outcome_is_emitted_after_its_decision_at_its_own_time(tmp_path, monkeypatch, escapes):
    manifest = _escaped_records(tmp_path, escapes)
    calls = _fake_telemetry(monkeypatch, exporting=True)
    assert A.main(["--records", str(tmp_path / "records"), "--rate", "0",
                   "--manifest", str(manifest)]) == 0
    emitted = calls[1:]
    assert [name for name, _, _ in emitted] == ["nthlayer.decision"] * 5 + ["nthlayer.outcome"]
    _, attrs, ts = emitted[-1]
    assert ts == _at(CONFIRMED)
    assert attrs["nthlayer.outcome.decision_id"] == emitted[4][1]["nthlayer.decision.id"]
    assert attrs["nthlayer.outcome.value"] == "incorrect"


def test_dry_run_prints_the_outcome_in_time_order(tmp_path, capsys, escapes):
    manifest = _escaped_records(tmp_path, escapes)
    assert A.main(["--records", str(tmp_path / "records"), "--dry-run",
                   "--manifest", str(manifest)]) == 0
    out, err = capsys.readouterr()
    lines = [json.loads(line) for line in out.splitlines()]
    assert [line["timestamp"] for line in lines] == EARLY_TIMES + [CONFIRMED]
    assert lines[-1]["nthlayer.outcome.value"] == "incorrect"
    assert json.loads(err)["outcomes"] == {"incorrect:marked_escape": 1}


def test_the_outcome_id_is_stable_and_distinct_from_its_decision_s():
    d = _gate_decision(gate())
    a = A.Outcome(d.id, "correct", "escape_window_silence", DUE, d.bead)
    b = A.Outcome(d.id, "correct", "escape_window_silence", DUE, d.bead)
    assert a.id == b.id != d.id


def test_main_waits_the_manifest_s_window(tmp_path, capsys, escapes):
    """Ruling condition 3 at the entry point: a 1000-day window leaves a gate
    of 2026-11-13 waiting, where a 14-day one would have resolved it."""
    records = tmp_path / "records"
    records.mkdir()
    _write(records, "a", gate())
    manifest = _manifest(tmp_path, [_outcomes_item(window="1000d")])
    assert A.main(["--records", str(records), "--dry-run", "--manifest", str(manifest)]) == 0
    assert json.loads(capsys.readouterr().err)["skipped"] == {"outcome:within_window": 1}


def test_escapes_in_two_repos_of_one_gate_give_the_earlier_confirmation(escapes):
    """A gate over two repos (records before the per-repo gate hold such
    ranges, opensrm-ih0v's among them) with a dated escape in each: the
    outcome is determined when the first was confirmed."""
    record = gate()
    record["diff_range"] = {"nthlayer": record["diff_range"]["nthlayer"],
                            "nthlayer-common": record["diff_range"]["nthlayer"]}
    escapes.known[("opensrm-fx.1", "nthlayer")] = _escape(determined="2026-11-22T09:00:00+00:00")
    escapes.known[("opensrm-fx.1", "nthlayer-common")] = _escape(determined=CONFIRMED)
    summary = A.Summary()
    o = A.outcome_for_gate(record, _gate_decision(gate()), WINDOW, DUE, summary)
    assert (o.value, o.timestamp) == ("incorrect", _at(CONFIRMED))
    assert summary.skipped == {}
