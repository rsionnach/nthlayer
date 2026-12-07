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

Run: uv run --no-project --with pytest pytest -q test/test_reviewer_adapter.py
"""

from __future__ import annotations

import copy
import datetime
import json
import sys
import types
from pathlib import Path

import pytest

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
    assert summary["skipped"] == {"record:not_an_object": 1}
    assert summary["decisions"]["gate:pass"] == 2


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
    assert summary["skipped"] == {"record:unreadable": 1, "record:not_an_object": 1}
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
