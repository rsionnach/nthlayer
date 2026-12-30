"""Tests for scripts/r5_record.py (opensrm-6kqs.4, R5-R48).

Two sources fix every input and expected value here, never the script:

- the round-record shape, from "Round record" in section 6 of
  docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md, and bead 4
  in section 3 ("each sequential lens iteration is one review or verify round
  with one lens in lenses, and each fix is a fix round");
- the audit events, as r5-supervise's SKILL.md tells the supervisor to append
  them (Step 1 state shape; Step 3 reviewer_dispatched; Step 4
  findings_received and reviewer_unavailable; Step 5 fixes_applied; Step 7
  commit_made; Step 8 pass_completed; advisory passes).

Round 0's shape (opensrm-6kqs.20) is cúramóir's, which owns it: section 6
v1.16 and cúramóir's gate/record.py and gate/rounds.py, quoted where the
round 0 tests start.

The field rules the script applies (opensrm-6kqs.4; the stall and refusal
rules are opensrm-6kqs.14's) are named where they set an expected value:
measured fields null when unmeasured, duration from timestamps; top-level
repo, base and head only for one repo; the lens key edge_cases; null for
parser lists a record never carried; no single commit, null; the top-level
head is where the gate ended; a fix round dispatches no lens.

Run: uv run --no-project --with pytest pytest -q test/test_r5_record.py
"""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "r5_record.py"
sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("r5_record", SCRIPT)
assert _spec and _spec.loader
r5_record = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(r5_record)

BASE, HEAD0, FIX1, FIX2 = "1111111", "2222222", "3333333", "4444444"
# Full SHAs for a verdict (section 6: tree_sha is `git rev-parse HEAD^{tree}`,
# which prints 40 hex digits); each head is the abbreviated one's commit.
TREE = "ab" * 20
HEAD0_FULL, FIX1_FULL = HEAD0 + "0" * 33, FIX1 + "0" * 33


def verdict_ev(ts: str = "10:30", state_: str = "CLEAN", tree: str = TREE,
               head: str = FIX1_FULL, pinned: dict | None = None) -> dict:
    """r5-supervise's Final step logs the verdict last (opensrm-6kqs.6); a
    gate-folder gate adds the inputs it read (opensrm-d7ky.2)."""
    extra = {} if pinned is None else {"pinned_inputs": pinned}
    return ev(ts, "verdict_recorded", state=state_, tree_sha=tree, head_sha=head, **extra)


def _gate_with(*events) -> dict:
    g = full_gate()
    g["audit_trail"] += list(events)
    return g


def ev(ts: str, event: str, **fields) -> dict:
    return {"ts": f"2026-11-13T10:{ts}+00:00", "event": event, **fields}


def finding(lens: str, severity: str = "IMPORTANT", claim: str = "the branch never fires") -> dict:
    """A parser finding in the section 6 Finding shape."""
    return {"lens": lens, "severity": severity, "path": "scripts/x.py", "start_line": 3,
            "end_line": 4, "claim": claim, "evidence": "line 3", "fingerprint": "a" * 16}


def received(ts: str, pass_: str, iteration: int, findings: list, **more) -> dict:
    """Step 4: findings_received carries the parser's output lists."""
    return ev(ts, "findings_received", **{
        "pass": pass_, "iteration": iteration, "counts": {}, "findings": findings,
        "open_set": findings, "unproven": [], "closures": [], "closure_rejected": [],
        "unaccounted": [], "downgrades_refused": [], "prose_unfiled": [], **more})


def state(trail: list, completed: list, diff_range: dict | None = None) -> dict:
    """Step 1's r5-state.json, with completed_passes as Step 8 writes them."""
    return {
        "supervisor": "r5-supervise", "version": 2, "target_bead": "opensrm-fx.1",
        "started_at": "2026-11-13T10:00:00+00:00",
        "passes": ["correctness", "edge-cases", "provenance"],
        "advisory_passes": ["clarity", "excellence"], "current_pass": None,
        "completed_passes": [{"name": n, "fix_iterations": k} for n, k in completed],
        "advisory_results": [], "audit_trail": trail, "status": "completed",
        "dry_run": False, "verification_floor": "script",
        "diff_range": diff_range if diff_range is not None else
        {"nthlayer": {"base": BASE, "head": HEAD0, "worktree": None}},
    }


def full_gate() -> dict:
    """A clean gate: correctness finds one IMPORTANT, a fix, a verify that
    closes it; edge-cases and provenance clean; two advisory reads."""
    f = finding("correctness")
    trail = [
        ev("00:00", "pass_started", **{"pass": "correctness"}),
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        received("02:40", "correctness", 1, [f], tokens_total=51234),
        ev("03:00", "fixes_applied", **{"pass": "correctness", "statuses": {f["fingerprint"]: "fixed"}}),
        ev("03:05", "tests_passed"),
        ev("03:06", "commit_made", sha=FIX1, repo="nthlayer"),
        ev("03:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 2, "mode": "verify"}),
        received("04:00", "correctness", 2, [], closures=[f["fingerprint"]]),
        ev("04:00", "pass_completed", **{"pass": "correctness", "fix_iterations": 1}),
        ev("04:05", "reviewer_dispatched", **{"pass": "edge-cases", "iteration": 1}),
        received("06:05", "edge-cases", 1, []),
        ev("06:10", "reviewer_dispatched", **{"pass": "provenance", "iteration": 1}),
        received("08:10", "provenance", 1, []),
        ev("08:20", "reviewer_dispatched", **{"pass": "clarity", "iteration": 1, "advisory": True}),
        ev("09:20", "advisory_pass_completed", **{"pass": "clarity", "counts": {},
                                                  "findings": [finding("clarity", "MINOR")],
                                                  "verdict": "PASS WITH FIXES"}),
        ev("09:30", "reviewer_dispatched", **{"pass": "excellence", "iteration": 1, "advisory": True}),
        ev("10:00", "advisory_pass_completed", **{"pass": "excellence", "counts": {},
                                                  "findings": [], "verdict": "SHIP IT"}),
    ]
    return state(trail, [("correctness", 1), ("edge-cases", 0), ("provenance", 0)])


# ------------------------------------------------------------------ build


def test_rounds_follow_the_sequential_gate():
    """Bead 4: each lens iteration is one review or verify round with one
    lens; each fix is a fix round. n counts from 1 in audit order."""
    out = r5_record.build(full_gate())
    kinds = [(r["n"], r["kind"], list(r["lenses"])) for r in out["rounds"]]
    assert kinds == [
        (1, "review", ["correctness"]),
        (2, "fix", []),  # a fix round dispatches no lens
        (3, "verify", ["correctness"]),
        (4, "review", ["edge_cases"]),  # the schema's lens key
        (5, "review", ["provenance"]),
        (6, "review", ["clarity"]),
        (7, "review", ["excellence"]),
    ]
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


def disputed_gate(actors, statuses=None, later=None):
    """full_gate with its one fix round disputing the finding instead of fixing
    it, the fixes_applied carrying ``actors`` as dispute_actors (left out when
    None), and optionally a ``later`` fixes_applied in the same round."""
    g = full_gate()
    fp = g["audit_trail"][2]["findings"][0]["fingerprint"]
    fx = g["audit_trail"][3]
    assert fx["event"] == "fixes_applied"
    fx["statuses"] = statuses if statuses is not None else {fp: "disputed"}
    if actors is not None:
        fx["dispute_actors"] = actors
    if later is not None:
        g["audit_trail"].insert(4, ev("03:01", "fixes_applied", **{"pass": "correctness", **later}))
    return g


def test_a_disputed_finding_records_who_ruled():
    """opensrm-ra58: the actor logged with a dispute reaches the fix round,
    beside the status, and the record validates."""
    fp = "a" * 16
    for actor in r5_record.DISPUTE_ACTORS:
        out = r5_record.build(disputed_gate({fp: actor}))
        assert out["rounds"][1]["fix"] == {"commit": FIX1, "statuses": {fp: "disputed"},
                                           "scope_breaches": [], "dispute_actors": {fp: actor}}
        assert r5_record.validate(out)["valid"]


def test_a_dispute_with_no_actor_is_a_record_from_before_v1_21():
    """The one archived disputed record names no actor: it builds and validates
    with no dispute_actors key, as it did before."""
    out = r5_record.build(disputed_gate(None))
    assert "dispute_actors" not in out["rounds"][1]["fix"]
    assert r5_record.validate(out)["valid"]


def test_no_dispute_leaves_the_fix_round_unchanged():
    out = r5_record.build(full_gate())
    assert all("dispute_actors" not in r["fix"] for r in out["rounds"] if "fix" in r)


def test_a_dispute_withdrawn_in_the_same_round_drops_its_actor():
    """Statuses are the round's last word on each finding; the actor follows."""
    fp = "a" * 16
    out = r5_record.build(disputed_gate({fp: "service"}, later={"statuses": {fp: "fixed"}}))
    assert out["rounds"][1]["fix"]["statuses"] == {fp: "fixed"}
    assert "dispute_actors" not in out["rounds"][1]["fix"]
    assert r5_record.validate(out)["valid"]


def test_a_re_dispute_after_a_withdrawal_does_not_inherit_the_old_actor():
    """Disputed by a human, withdrawn, then disputed again naming no one: the
    record names no actor rather than the withdrawn ruling's."""
    fp = "a" * 16
    g = disputed_gate({fp: "human"}, later={"statuses": {fp: "fixed"}})
    g["audit_trail"].insert(5, ev("03:02", "fixes_applied",
                                  **{"pass": "correctness", "statuses": {fp: "disputed"}}))
    out = r5_record.build(g)
    assert out["rounds"][1]["fix"]["statuses"] == {fp: "disputed"}
    assert "dispute_actors" not in out["rounds"][1]["fix"]
    assert r5_record.validate(out)["valid"]


def test_a_later_event_can_name_the_actor_of_an_earlier_dispute():
    """A ruling that comes after the dispute was logged (Rob answering the
    question) is its own fixes_applied in the same round, and it overrides."""
    fp = "a" * 16
    out = r5_record.build(disputed_gate({fp: "service"},
                                        later={"statuses": {fp: "disputed"},
                                               "dispute_actors": {fp: "human"}}))
    assert out["rounds"][1]["fix"]["dispute_actors"] == {fp: "human"}


def test_an_actor_for_an_undisputed_finding_is_not_carried():
    fp, other = "a" * 16, "b" * 16
    out = r5_record.build(disputed_gate({fp: "human", other: "human"},
                                        statuses={fp: "disputed", other: "fixed"}))
    assert out["rounds"][1]["fix"]["dispute_actors"] == {fp: "human"}


# An actor outside DISPUTE_ACTORS is refused at build, as a malformed event,
# not built into a record validate then rejects (edge-cases, opensrm-hc4o).
@pytest.mark.parametrize("actors", [["human"], "human", {"a" * 16: 1}, {"a" * 16: None},
                                    {"a" * 16: "Human"}, {"a" * 16: ""}, {"a" * 16: "rob"}])
def test_a_malformed_actor_map_is_refused(actors):
    with pytest.raises(r5_record.BuildRefused) as exc:
        r5_record.build(disputed_gate(actors))
    assert exc.value.reason == "bad_dispute_actors"


def test_heads_move_with_fix_commits():
    """Round head is the HEAD the round ran against: the range head until a
    fix commit, then that commit. The top level ends there too."""
    out = r5_record.build(full_gate())
    assert [r["head"] for r in out["rounds"]] == [HEAD0, FIX1, FIX1, FIX1, FIX1, FIX1, FIX1]
    assert out["rounds"][1]["fix"] == {"commit": FIX1, "statuses": {"a" * 16: "fixed"},
                                       "scope_breaches": []}
    assert (out["bead"], out["repo"], out["base"], out["head"]) == (
        "opensrm-fx.1", "nthlayer", BASE, FIX1)
    assert out["branch"] is None  # r5-state records no branch


def test_lens_entry_measures_and_nulls():
    """duration_s from dispatch and receipt timestamps (00:10 to 02:40 is
    150 s); tokens_total recorded when the event carries it; model, tier,
    tokens_in and tokens_out null when unmeasured, never 0."""
    entry = r5_record.build(full_gate())["rounds"][0]["lenses"]["correctness"]
    assert entry["duration_s"] == 150.0
    assert entry["tokens_total"] == 51234
    assert [entry[k] for k in ("model", "tier", "tokens_in", "tokens_out", "skip_rule")] == [None] * 5
    assert entry["mode"] == "review" and entry["status"] == "ok"
    assert entry["findings"] == [finding("correctness")]
    assert entry["closures"] == []


def test_verify_round_carries_closures():
    entry = r5_record.build(full_gate())["rounds"][2]["lenses"]["correctness"]
    assert entry["mode"] == "verify"
    assert entry["closures"] == ["a" * 16]
    assert entry["findings"] == []


def test_measured_fields_on_the_event_are_kept():
    """A supervisor that can measure model, tier and the token split logs
    them on the reviewer events; they pass through unchanged."""
    g = full_gate()
    g["audit_trail"][1].update(model="claude-opus-5-5", tier="deep")
    g["audit_trail"][2].update(tokens_in=40000, tokens_out=11234, duration_s=149.5)
    entry = r5_record.build(g)["rounds"][0]["lenses"]["correctness"]
    assert (entry["model"], entry["tier"], entry["tokens_in"], entry["tokens_out"]) == (
        "claude-opus-5-5", "deep", 40000, 11234)
    # The timestamps (150 s) come before a duration the event states.
    assert entry["duration_s"] == 150.0


def test_a_stated_duration_is_the_fallback_when_no_stamps_measure_one():
    """Timestamps first, then the event's own duration_s, then null."""
    g = full_gate()
    del g["audit_trail"][1]  # no dispatch stamp
    g["audit_trail"][1]["duration_s"] = 149.5
    assert r5_record.build(g)["rounds"][0]["lenses"]["correctness"]["duration_s"] == 149.5


def test_date_only_or_missing_timestamps_give_no_duration():
    """Duration only when both stamps carry a time of day."""
    g = full_gate()
    g["audit_trail"][1]["ts"] = "2026-11-13"
    entry = r5_record.build(g)["rounds"][0]["lenses"]["correctness"]
    assert entry["duration_s"] is None
    g = full_gate()
    del g["audit_trail"][1]  # no dispatch logged before the receipt
    rnd = r5_record.build(g)["rounds"][0]
    assert rnd["started"] is None and rnd["lenses"]["correctness"]["duration_s"] is None


def test_receipt_stamped_before_its_dispatch_gives_no_duration():
    """A duration that cannot be measured is null; a clock that runs
    backwards measures nothing, and validate rejects a negative duration."""
    g = full_gate()
    g["audit_trail"][1]["ts"] = "2026-11-13T10:05:00+00:00"  # after the 02:40 receipt
    assert r5_record.build(g)["rounds"][0]["lenses"]["correctness"]["duration_s"] is None


def test_z_suffix_timestamps_are_read():
    g = full_gate()
    g["audit_trail"][1]["ts"] = "2026-11-13T10:00:10Z"
    g["audit_trail"][2]["ts"] = "2026-11-13T10:02:40Z"
    assert r5_record.build(g)["rounds"][0]["lenses"]["correctness"]["duration_s"] == 150.0


def test_mode_without_a_stated_mode():
    """A lens's first reviewer is a review round, a later one a verify round
    (older Step 8 dispatches name no mode)."""
    g = full_gate()
    del g["audit_trail"][6]["mode"]
    assert r5_record.build(g)["rounds"][2]["kind"] == "verify"


def test_fix_in_passing_is_a_fix_round_with_no_verify():
    """Each fix is a fix round (bead 4). fix_iterations counts fix-then-
    re-review loops, so a MINOR fixed in passing leaves it at 0."""
    f = finding("edge_cases", "MINOR")
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "edge-cases", "iteration": 1}),
        received("01:10", "edge-cases", 1, [f]),
        ev("01:20", "fixes_applied", **{"pass": "edge-cases",
                                        "statuses": {f["fingerprint"]: "fixed_in_passing"}}),
        ev("01:30", "commit_made", sha=FIX1, repo="nthlayer"),
        ev("01:30", "pass_completed", **{"pass": "edge-cases", "fix_iterations": 0}),
    ]
    out = r5_record.build(state(trail, [("edge-cases", 0)]))
    assert [r["kind"] for r in out["rounds"]] == ["review", "fix"]
    assert r5_record.validate(out)["valid"]


def test_unavailable_report_is_its_own_round_and_the_retry_keeps_the_mode():
    """Step 4: exit 2 logs reviewer_unavailable and re-dispatches the same
    brief once. Section 6 lens status UNAVAILABLE; no parser output, so the
    lists are null. The retry is still the lens's first review."""
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        ev("01:10", "reviewer_unavailable", **{"pass": "correctness", "iteration": 1,
                                               "reason": "last line is not R5-FINDINGS"}),
        ev("01:20", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        received("02:20", "correctness", 1, []),
        ev("02:20", "pass_completed", **{"pass": "correctness", "fix_iterations": 0}),
    ]
    out = r5_record.build(state(trail, [("correctness", 0)]))
    first, retry = out["rounds"]
    assert first["kind"] == retry["kind"] == "review"
    assert first["lenses"]["correctness"]["status"] == "UNAVAILABLE"
    assert all(first["lenses"]["correctness"][k] is None for k in r5_record.PARSER_LISTS)
    assert first["lenses"]["correctness"]["duration_s"] == 60.0
    assert retry["lenses"]["correctness"]["status"] == "ok"
    assert r5_record.validate(out)["valid"]


def test_pre_parser_records_carry_null_lists():
    """A record from before the parser holds counts, not
    findings: null (not recorded), never [] (none found)."""
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness"}),
        ev("01:10", "findings_received", **{"pass": "correctness",
                                            "counts": {"critical": 1, "important": 0, "minor": 0}}),
        ev("01:10", "pass_completed", **{"pass": "correctness", "fix_iterations": 0}),
    ]
    entry = r5_record.build(state(trail, [("correctness", 0)]))["rounds"][0]["lenses"]["correctness"]
    assert all(entry[k] is None for k in r5_record.PARSER_LISTS)


def test_multi_repo_gate_leaves_top_level_and_multi_commit_fix_null():
    """repo, base and head only when diff_range names one repo. Section 6
    has one commit per fix round; two have no single one."""
    g = full_gate()
    g["diff_range"]["nthlayer-common"] = {"base": "5555555", "head": "6666666", "worktree": None}
    g["audit_trail"].insert(6, ev("03:07", "commit_made", sha=FIX2, repo="nthlayer-common"))
    out = r5_record.build(g)
    assert (out["repo"], out["base"], out["head"]) == (None, None, None)
    fix = out["rounds"][1]
    # No single commit. And no single tree: rounds over several repos carry
    # no head, as the top level has none.
    assert fix["fix"]["commit"] is None
    assert all(r["head"] is None for r in out["rounds"])
    report = r5_record.validate(out)
    assert report["valid"]
    assert any(n.startswith("multi_repo") for n in report["notes"])
    assert any("no single commit" in n for n in report["notes"])


def test_commit_after_a_review_with_no_fixes_applied_is_a_fix_round():
    """Each fix is a fix round (bead 4). Supervisors before 6kqs.3 logged
    findings_received -> commit_made -> reviewer_dispatched with no
    fixes_applied (opensrm-6kqs.1's record): the commit is that review's fix,
    and the gate's head moves to it."""
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        ev("01:10", "findings_received", **{"pass": "correctness", "iteration": 1,
                                            "counts": {"critical": 0, "important": 1, "minor": 0}}),
        ev("01:30", "commit_made", sha=FIX1, repo="nthlayer"),
        ev("01:40", "reviewer_dispatched", **{"pass": "correctness", "iteration": 2}),
        ev("02:40", "findings_received", **{"pass": "correctness", "iteration": 2, "counts": {}}),
        ev("02:40", "pass_completed", **{"pass": "correctness", "fix_iterations": 1}),
    ]
    out = r5_record.build(state(trail, [("correctness", 1)]))
    assert [r["kind"] for r in out["rounds"]] == ["review", "fix", "verify"]
    assert out["rounds"][1]["fix"] == {"commit": FIX1, "statuses": {}, "scope_breaches": []}
    assert [r["head"] for r in out["rounds"]] == [HEAD0, FIX1, FIX1]
    assert out["head"] == FIX1


def test_a_diff_range_head_moved_to_the_end_is_not_the_start():
    """Some supervisors moved diff_range's head to the last fix commit when the
    gate ended (3ntg, ln7w). A round before that commit did not run against
    it: its head is unknown, null, not a commit from the future."""
    g = full_gate()
    g["diff_range"]["nthlayer"]["head"] = FIX1  # the gate's own fix commit
    out = r5_record.build(g)
    assert out["rounds"][0]["head"] is None
    assert [r["head"] for r in out["rounds"][1:]] == [FIX1] * 6
    assert out["head"] == FIX1
    # Abbreviated either way round, as archives record them.
    g["diff_range"]["nthlayer"]["head"] = FIX1[:5]
    assert r5_record.build(g)["rounds"][0]["head"] is None


def test_a_diff_range_head_committed_before_the_first_review_is_the_start():
    """The implementation commit, logged before any review, is the range the
    first reviewer read: the start head, kept."""
    g = full_gate()
    g["diff_range"]["nthlayer"]["head"] = HEAD0
    g["audit_trail"].insert(0, ev("00:00", "commit_made", sha=HEAD0, repo="nthlayer"))
    assert r5_record.build(g)["rounds"][0]["head"] == HEAD0


def test_a_commit_before_any_review_is_not_a_round():
    """The implementation commit lands before the first reviewer; it is the
    range the gate reviews, not a fix."""
    trail = [
        ev("00:05", "commit_made", sha=FIX1, repo="nthlayer"),
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        received("01:10", "correctness", 1, []),
        ev("01:10", "pass_completed", **{"pass": "correctness", "fix_iterations": 0}),
    ]
    out = r5_record.build(state(trail, [("correctness", 0)]))
    assert [r["kind"] for r in out["rounds"]] == ["review"]


def test_single_repo_multi_commit_fix_ends_the_gate_at_its_last_commit():
    """The top-level head is where the gate ended, also when the last fix
    round has two commits (and so no single fix.commit)."""
    g = full_gate()
    g["audit_trail"].insert(6, ev("03:07", "commit_made", sha=FIX2, repo="nthlayer"))
    out = r5_record.build(g)
    assert out["rounds"][1]["fix"]["commit"] is None
    assert out["head"] == FIX2


def test_build_keeps_every_existing_field_and_does_not_touch_its_input():
    """Bead 4: existing fields are kept. Erratum E1: re-run safe,
    so the input is never edited."""
    g = full_gate()
    before = copy.deepcopy(g)
    out = r5_record.build(g)
    assert g == before
    for key, value in before.items():
        assert out[key] == value


def test_build_is_a_re_derivation():
    """Re-running over a built record, or one carrying stale derived keys,
    gives the same record: a rename in the shape is a re-derivation."""
    once = r5_record.build(full_gate())
    assert r5_record.build(once) == once
    stale = dict(full_gate(), rounds=[{"n": 9}], head="dead000", bead="other")
    assert r5_record.build(stale) == once


# --------------------------------------------------------------- refusals


def _refusal(record) -> str:
    with pytest.raises(r5_record.BuildRefused) as caught:
        r5_record.build(record)
    return caught.value.reason


REFUSAL_CASES = {
    "not_an_object": lambda: [],
    "no_audit_trail": lambda: {k: v for k, v in full_gate().items() if k != "audit_trail"},
    "bad_event": lambda: dict(full_gate(), audit_trail=[{"ts": "x"}]),
    "unknown_lens": lambda: state([ev("00:10", "reviewer_dispatched", **{"pass": "clarity+edge-cases"})], []),
    "receipt_without_pass": lambda: state([ev("00:10", "findings_received", counts={})], []),
    "bad_parser_field": lambda: state([received("00:10", "correctness", 1, [], closures="none")], []),
    "pass_without_review": lambda: state(
        [ev("00:10", "pass_completed", **{"pass": "correctness", "fix_iterations": 1})],
        [("correctness", 1)]),
    "verify_count_mismatch": lambda: dict(
        full_gate(), completed_passes=[{"name": "correctness", "fix_iterations": 2}]),
    # 6kqs.2 logged sha as a JSON number: unreadable, so the head is unknown.
    "bad_commit_event": lambda: _with_commit(sha=5859972),
    "bad_batch_event": lambda: grouped_gate(extra=[BATCH_EVENT]),
    "batch_fields_without_event": lambda: dict(full_gate(), members=["opensrm-fx.2"]),
    "bad_summary": lambda: dict(full_gate(), completed_passes=5),
    # opensrm-edix: a summary keyed "pass", as five archived gates wrote them.
    "summary_without_name": lambda: dict(full_gate(), completed_passes=[
        {"pass": "correctness", "fix_iterations": 1}]),
    # A reviewer dispatched and never answered: dropping it would record a
    # gate with one review fewer than it ran.
    "dispatch_unanswered": lambda: dict(full_gate(), audit_trail=full_gate()["audit_trail"] + [
        ev("11:00", "reviewer_dispatched", **{"pass": "provenance", "iteration": 2})]),
    # opensrm-6kqs.14: after the cutoff a supervisor_blocked re-send is ambiguous.
    "blocked_resend_ambiguous": lambda: _after_cutoff([PAUSE_AFTER_CUTOFF]),
    # opensrm-6kqs.14, with TABLE_FOR below: history only, and checked.
    "table_row_after_cutoff": lambda: _after_cutoff([]),
    "table_row_unmatched": lambda: full_gate(),
    # opensrm-6kqs.5: round 0's event, as r5_record's docstring defines it.
    "bad_preflight_event": lambda: _gate_after(round0(checks={"available": "yes"})),
    "preflight_not_first": lambda: dict(full_gate(), audit_trail=full_gate()["audit_trail"] + [
        round0("11:00")]),
    "preflight_verdict_mismatch": lambda: _gate_after(round0(verdict="PREFLIGHT_FAILED")),
    "round_after_preflight_failed": lambda: _gate_after(round0(suite_exit=1,
                                                               verdict="PREFLIGHT_FAILED")),
    # opensrm-ra58: a dispute's actor map that is not fingerprint -> string.
    "bad_dispute_actors": lambda: disputed_gate(["human"]),
    # opensrm-6kqs.6: the verdict_recorded event (spec section 6 verdict).
    "bad_verdict_event": lambda: _gate_with(verdict_ev(tree="AB" * 20)),
    "second_verdict": lambda: _gate_with(verdict_ev(), verdict_ev("10:40")),
    "verdict_on_multi_repo": lambda: state([verdict_ev()], [], diff_range={
        "nthlayer": {"base": BASE, "head": HEAD0}, "opensrm": {"base": BASE, "head": HEAD0}}),
    "verdict_state_mismatch": lambda: _gate_with(verdict_ev(state_="PREFLIGHT_FAILED")),
    "verdict_head_mismatch": lambda: _gate_with(verdict_ev(head=HEAD0_FULL)),
    "round_after_verdict": lambda: _gate_with(
        verdict_ev(), ev("10:40", "commit_made", sha=FIX2, repo="nthlayer")),
    # opensrm-d7ky.2: a gate-folder gate names the inputs it read.
    "verdict_without_pinned_inputs": lambda: _gate_after_pinned(round0(pinned_inputs=PINS),
                                                                verdict_ev()),
    "round0_without_pinned_inputs": lambda: _in_folder(_gate_after_pinned(
        round0(), verdict_ev(pinned=PINS))),
    "bad_repin": lambda: _repinned(REPIN | {"member": "nthlayer-core"}, RERUN),
    "repin_unverified": lambda: _repinned(REPIN),
    "verdict_inputs_mismatch": lambda: _repinned(REPIN, RERUN, verdict=_pinned_verdict(PINS)),
    "bad_gate_folder": lambda: dict(_gate_after_pinned(round0(), verdict_ev()), gate_folder=None),
}
# The KNOWN_REFUSED a case is built against, where it needs one.
TABLE_FOR = {
    "table_row_after_cutoff": {("opensrm-fx.1", "correctness", "2026-11-13T22:10:00+00:00"):
                               {"reason": "hook refused the launch", "evidence": "synthetic"}},
    "table_row_unmatched": {("opensrm-fx.1", "correctness", "2026-11-13T10:00:10+00:00"):
                            {"reason": "hook refused the launch", "evidence": "synthetic"}},
}


def _with_commit(**fields) -> dict:
    g = full_gate()
    g["audit_trail"][5] = ev("03:06", "commit_made", repo="nthlayer", **fields)
    return g


@pytest.mark.parametrize("fields", [
    {"sha": None, "shas": "3333333"},  # a string, not a list
    {"shas": [3333333]},  # a list holding a number
    {"shas": {"nthlayer": 3333333}},  # a map to a number
], ids=["shas-string", "shas-list-number", "shas-map-number"])
def test_unreadable_commit_shapes_are_refused(fields):
    assert _refusal(_with_commit(**fields)) == "bad_commit_event"


def test_a_per_repo_map_of_shas_names_its_commits_not_its_repos():
    """7zpz-pinrepos logs shas as {repo: sha}; the commits are the values."""
    out = r5_record.build(_with_commit(shas={"nthlayer": FIX1}))
    assert out["rounds"][1]["fix"]["commit"] == FIX1
    assert out["rounds"][2]["head"] == FIX1


# Collected at import, so guarded at import: an empty list would collect zero
# cases and pass (R5-R33, collection-time parametrise without a minimum).
REFUSAL_REASONS = sorted(REFUSAL_CASES)
assert len(REFUSAL_REASONS) >= 25


@pytest.mark.parametrize("reason", REFUSAL_REASONS)
def test_each_refusal(reason, monkeypatch):
    if reason in TABLE_FOR:
        monkeypatch.setattr(r5_record, "KNOWN_REFUSED", TABLE_FOR[reason])
    assert _refusal(REFUSAL_CASES[reason]()) == reason


def test_every_refusal_reason_has_a_case():
    # The parametrise list above must not shrink silently below the set.
    assert set(REFUSAL_CASES) == set(r5_record.REFUSALS)
    assert len(REFUSAL_CASES) >= 25


# --------------------------------------------------------------- validate


def _errors(mutate) -> list:
    out = r5_record.build(full_gate())
    mutate(out)
    return r5_record.validate(out)["errors"]


@pytest.mark.parametrize("name, mutate, needle", [
    ("two lenses in a review round",
     lambda o: o["rounds"][0]["lenses"].update(clarity=o["rounds"][0]["lenses"]["correctness"]),
     "has 2 lenses"),
    ("a fix round with a lens",
     lambda o: o["rounds"][1]["lenses"].update(correctness={}), "dispatches no lens"),
    ("unknown kind", lambda o: o["rounds"][0].update(kind="merge"), "kind"),
    ("n out of order", lambda o: o["rounds"][1].update(n=5), "expected 2"),
    ("mode differs from kind",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(mode="verify"), "does not match"),
    ("negative tokens",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(tokens_in=-1), "tokens_in"),
    ("bool is not a count",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(tokens_total=True), "tokens_total"),
    ("unknown lens status",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(status="FAILED"), "status"),
    ("missing parser list",
     lambda o: o["rounds"][0]["lenses"]["correctness"].pop("unaccounted"), "unaccounted: missing"),
    ("unknown fixer status",
     lambda o: o["rounds"][1]["fix"]["statuses"].update(x="maybe"), "statuses"),
    # opensrm-ra58 (spec section 6 v1.21): dispute_actors is optional, but when
    # present it names human or service for findings the round left disputed.
    ("unknown dispute actor",
     lambda o: o["rounds"][1]["fix"].update(statuses={"a" * 16: "disputed"},
                                            dispute_actors={"a" * 16: "robot"}), "dispute_actors"),
    ("empty dispute actors",
     lambda o: o["rounds"][1]["fix"].update(dispute_actors={}), "dispute_actors"),
    ("dispute actors not a map",
     lambda o: o["rounds"][1]["fix"].update(dispute_actors=["human"]), "dispute_actors"),
    ("actor for a finding that is not disputed",
     lambda o: o["rounds"][1]["fix"].update(dispute_actors={"a" * 16: "human"}),
     "not disputed"),
    ("fix object on a review round",
     lambda o: o["rounds"][0].update(fix={"commit": None}), "fix object"),
    ("ended before started",
     lambda o: o["rounds"][0].update(ended="2026-11-13T09:00:00+00:00"), "ended before"),
    ("schema lens spelling",
     lambda o: o["rounds"][3].update(lenses={"edge-cases": o["rounds"][3]["lenses"]["edge_cases"]}),
     "lens 'edge-cases'"),
    ("verdict state", lambda o: o.update(verdict={"state": "PASSED"}), "verdict.state"),
    ("rounds missing", lambda o: o.pop("rounds"), "rounds: missing"),
    ("repo set on a multi-repo gate",
     lambda o: o["diff_range"].update(other={"base": "a", "head": "b"}), "multi-repo"),
])
def test_validate_rejects(name, mutate, needle):
    errors = _errors(mutate)
    assert any(needle in e for e in errors), (name, errors)


def test_validate_accepts_zero_and_null_measurements():
    """0 is a measurement, null is none; both are valid."""
    def zero(o):
        o["rounds"][0]["lenses"]["correctness"].update(tokens_in=0, tokens_out=0, duration_s=0)
    assert _errors(zero) == []


def test_validate_accepts_a_section_6_verdict():
    """Section 6 verdict block (bead 6 writes it); its state is checked."""
    assert _errors(lambda o: o.update(verdict={"state": "CLEAN", "tree_sha": TREE,
                                               "head_sha": FIX1_FULL, "at": None})) == []
    assert _errors(lambda o: o.update(verdict={"state": "CLEAN", "tree_sha": "t"})) == [
        "verdict.tree_sha: not a full 40-hex lower-case SHA",
        "verdict.head_sha: not a full 40-hex lower-case SHA"]


# ------------------------------------------------------------------ sweep


def test_sweep_over_the_baseline_fixtures(tmp_path):
    """Each of r5_baseline's fixtures (one per archive pattern) builds into
    a valid record or refuses with a named reason; none is invalid."""
    out = r5_record.sweep(HERE / "fixtures" / "r5-baseline")
    assert out["ok"] and not out["invalid"] and not out["unreadable"]
    assert len(out["built"]) + len(out["refused"]) == 14
    assert set(out["refused"].values()) <= set(r5_record.REFUSALS)
    # v1 records logged pass summaries only, no reviewer events.
    assert out["refused"]["r5-state-fx-v1-totals-only-completed.json"] == "pass_without_review"
    # a combined pass is not one section 6 lens.
    assert out["refused"]["r5-state-fx-combined-pass-completed.json"] == "unknown_lens"
    assert "r5-state-fx-clarity-advisory-completed.json" in out["built"]


def test_sweep_reports_invalid_and_unreadable(tmp_path):
    (tmp_path / "r5-state-good-completed.json").write_text(json.dumps(full_gate()))
    (tmp_path / "r5-state-bad-completed.json").write_text("{not json")
    out = r5_record.sweep(tmp_path)
    assert out["built"] == ["r5-state-good-completed.json"]
    assert "r5-state-bad-completed.json" in out["unreadable"] and not out["ok"]


def test_sweep_reports_a_crash_and_carries_on(tmp_path, monkeypatch):
    """One archive that crashes build is reported invalid; the others are
    still swept, so a bad file cannot hide the rest of the archive."""
    for name in ("a", "b"):
        (tmp_path / f"r5-state-{name}-completed.json").write_text(json.dumps(full_gate()))
    real = r5_record.build

    def flaky(record):
        if record is not None and record.get("target_bead") == "boom":
            raise TypeError("boom")
        return real(record)

    (tmp_path / "r5-state-a-completed.json").write_text(json.dumps(dict(full_gate(), target_bead="boom")))
    monkeypatch.setattr(r5_record, "build", flaky)
    out = r5_record.sweep(tmp_path)
    assert out["built"] == ["r5-state-b-completed.json"]
    assert out["invalid"]["r5-state-a-completed.json"][0].startswith("build crashed: TypeError")
    assert out["ok"] is False


def test_revision_expressions_are_not_commits():
    """jmy.19's diff_range base is "65ba2bc^"; "HEAD" moves with the branch.
    Neither names a commit, so the record holds null, not the expression."""
    g = full_gate()
    g["diff_range"]["nthlayer"].update(base="65ba2bc^", head="HEAD")
    out = r5_record.build(g)
    assert out["base"] is None
    assert out["rounds"][0]["head"] is None  # the start head is not a commit
    assert out["head"] == FIX1  # the gate still ends at its fix commit


def test_sweep_of_an_empty_directory_is_not_ok(tmp_path):
    # No archive found must not read as a clean sweep.
    assert r5_record.sweep(tmp_path)["ok"] is False


# -------------------------------------------------------------------- CLI


def _cli(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "s.json"
    good.write_text(json.dumps(full_gate()))
    built = _cli("build", str(good))
    assert built.returncode == 0
    record = tmp_path / "r.json"
    record.write_text(built.stdout)
    assert _cli("validate", str(record)).returncode == 0
    assert json.loads(_cli("validate", str(record)).stdout)["valid"] is True

    refused = tmp_path / "x.json"
    refused.write_text(json.dumps([]))
    assert _cli("build", str(refused)).returncode == 2
    assert _cli("validate", str(good)).returncode == 2  # no rounds yet
    assert _cli("build").returncode == 1
    assert _cli("build", str(tmp_path / "missing.json")).returncode == 1
    assert _cli("sweep", str(good)).returncode == 1  # not a directory
    assert _cli("sweep", str(tmp_path / "empty-dir-missing")).returncode == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert _cli("sweep", str(empty)).returncode == 2


# ------------------------------------------------ provenance pass additions
# Each case below is a shape a real archive or a supervisor step writes, or a
# section 6 rule, named in its docstring; the provenance pass (6kqs.4 gate)
# found the code paths they cover untested.


def test_a_dispatch_head_is_the_round_head():
    """iiay, f751, wo62-4-22 and wo62-4-6 log the HEAD a reviewer read on
    reviewer_dispatched (iiay: head "baff067" after commit baff067...). That
    HEAD is the round's, not the running head."""
    g = full_gate()
    g["audit_trail"][9]["head"] = "abcdef1"  # the edge-cases dispatch
    rounds = r5_record.build(g)["rounds"]
    assert rounds[3]["head"] == "abcdef1"
    assert rounds[4]["head"] == FIX1  # the next round falls back to the running head


def test_fix_dispatched_opens_the_fix_round():
    """7zpz-core logs fix_dispatched (to the implementer) before
    fixes_applied: one fix round, started at the dispatch."""
    g = full_gate()
    g["audit_trail"].insert(3, ev("02:50", "fix_dispatched", **{"pass": "correctness", "to": "implementer"}))
    rounds = r5_record.build(g)["rounds"]
    assert [r["kind"] for r in rounds[:3]] == ["review", "fix", "verify"]
    assert rounds[1]["started"].endswith("10:02:50+00:00")


def test_a_fix_round_spans_its_events():
    """A fix round starts at fixes_applied (03:00) and ends at its last event,
    the commit (03:06)."""
    fix = r5_record.build(full_gate())["rounds"][1]
    assert (fix["started"], fix["ended"]) == ("2026-11-13T10:03:00+00:00", "2026-11-13T10:03:06+00:00")


def test_a_fix_round_with_no_commit_ends_at_its_last_fixes_applied():
    g = full_gate()
    del g["audit_trail"][5]  # no commit_made (a dry run logs none)
    g["audit_trail"].insert(4, ev("03:04", "fixes_applied", **{"pass": "correctness", "statuses": {}}))
    fix = r5_record.build(g)["rounds"][1]
    assert fix["ended"] == "2026-11-13T10:03:04+00:00" and fix["fix"]["commit"] is None


def test_an_unavailable_verify_is_not_a_verify():
    """Step 4: an UNAVAILABLE report is retried with the same brief, so an
    unavailable verify followed by its retry is one re-review against
    fix_iterations 1, not two."""
    g = full_gate()
    g["audit_trail"].insert(7, ev("03:40", "reviewer_unavailable", **{"pass": "correctness", "iteration": 2}))
    g["audit_trail"].insert(8, ev("03:45", "reviewer_dispatched", **{"pass": "correctness", "iteration": 2, "mode": "verify"}))
    out = r5_record.build(g)  # completed_passes says fix_iterations 1
    kinds = [(r["kind"], next(iter(r["lenses"].values()))["status"]) for r in out["rounds"][:4] if r["lenses"]]
    assert kinds == [("review", "ok"), ("verify", "UNAVAILABLE"), ("verify", "ok")]


def test_a_dispatch_mode_is_not_read():
    """Step 8 re-dispatches only in verify mode, and the archives that state a
    mode state "verify" (2 of 96): the kind comes from order, never from a
    field no step writes differently."""
    g = full_gate()
    g["audit_trail"][6]["mode"] = "review"
    assert r5_record.build(g)["rounds"][2]["kind"] == "verify"


@pytest.mark.parametrize("fields, key", [
    ({"duration_s": -5}, "duration_s"),
    ({"tokens_total": -1}, "tokens_total"),
    ({"tokens_in": True}, "tokens_in"),
    ({"tokens_out": 1.5}, "tokens_out"),
    ({"model": 42}, "model"),
], ids=["negative-duration", "negative-tokens", "bool-tokens", "float-tokens", "non-string-model"])
def test_unmeasurable_values_become_null(fields, key):
    """A value that is not a measurement is null, never kept or zeroed.
    (duration_s here has no dispatch stamp to come from first.)"""
    g = full_gate()
    del g["audit_trail"][1]
    g["audit_trail"][1].update(fields)
    assert r5_record.build(g)["rounds"][0]["lenses"]["correctness"][key] is None


def test_the_receipt_wins_over_the_dispatch_for_measurements():
    """The receipt is later than the dispatch, so its value stands."""
    g = full_gate()
    g["audit_trail"][1]["model"] = "dispatch-model"
    g["audit_trail"][2]["model"] = "receipt-model"
    assert r5_record.build(g)["rounds"][0]["lenses"]["correctness"]["model"] == "receipt-model"


def test_nothing_writes_a_status_skip_rule_or_branch():
    """No supervisor step writes status or skip_rule on an event, or a branch
    into r5-state (0 of 96 archives): the record carries the defaults."""
    g = full_gate()
    g["audit_trail"][2].update(status="skipped", skip_rule="docs-only")
    g["branch_name"] = "round-record"
    out = r5_record.build(g)
    entry = out["rounds"][0]["lenses"]["correctness"]
    assert (entry["status"], entry["skip_rule"], out["branch"]) == ("ok", None, None)


@pytest.mark.parametrize("value, kept", [
    ("abc", False), ("abcd", True), ("a" * 40, True), ("a" * 41, False),
], ids=["3-hex", "4-hex", "40-hex", "41-hex"])
def test_sha_length_bounds(value, kept):
    """git abbreviates to at least 4 hex digits; a full SHA-1 is 40."""
    g = full_gate()
    g["diff_range"]["nthlayer"]["base"] = value
    assert r5_record.build(g)["base"] == (value if kept else None)


@pytest.mark.parametrize("name, mutate, needle", [
    ("bead not a string", lambda o: o.update(bead=7), "bead: not a string"),
    ("round head not a string", lambda o: o["rounds"][0].update(head=7), "head: not a string"),
    ("round started not a string", lambda o: o["rounds"][0].update(started=7), "started: not a string"),
    ("fix commit not a string", lambda o: o["rounds"][1]["fix"].update(commit=7), "fix.commit"),
    ("scope_breaches not a list", lambda o: o["rounds"][1]["fix"].update(scope_breaches={}), "scope_breaches"),
    ("fix round without fix", lambda o: o["rounds"][1].pop("fix"), "fix: missing"),
    ("round not an object", lambda o: o["rounds"].__setitem__(0, "r"), "not an object"),
    ("lens entry not an object",
     lambda o: o["rounds"][0]["lenses"].update(correctness="x"), "correctness: not an object"),
    ("model not a string",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(model=1), "model: not a string"),
    ("negative duration",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(duration_s=-1), "duration_s"),
    ("parser list not a list",
     lambda o: o["rounds"][0]["lenses"]["correctness"].update(closures="x"), "closures: not a list"),
    ("measured field missing",
     lambda o: o["rounds"][0]["lenses"]["correctness"].pop("tokens_total"), "tokens_total: missing"),
])
def test_validate_rejects_each_shape_break(name, mutate, needle):
    """Section 6's round-record shape, one break per check."""
    errors = _errors(mutate)
    assert any(needle in e for e in errors), (name, errors)


def test_validate_rejects_a_record_that_is_not_an_object():
    assert r5_record.validate([]) == {"valid": False, "errors": ["not a JSON object"], "notes": []}


def test_sweep_does_not_count_an_invalid_record_as_built(tmp_path, monkeypatch):
    """A record that builds but fails validate is invalid, and the sweep is
    not ok: that is the archive-wide check a shape change relies on."""
    (tmp_path / "r5-state-x-completed.json").write_text(json.dumps(full_gate()))
    real = r5_record.build
    monkeypatch.setattr(r5_record, "build", lambda rec: dict(real(rec), rounds="broken"))
    out = r5_record.sweep(tmp_path)
    assert out["built"] == [] and "r5-state-x-completed.json" in out["invalid"]
    assert out["ok"] is False


# ------------------------------------------------------- re-sent dispatches
# A reviewer_dispatched for a lens whose last dispatch has no receipt is a
# re-send (opensrm-6kqs.14). The shapes: SKILL.md Step 3
# appends reviewer_dispatched right after the launch and, if the hook refuses
# it anyway, reviewer_dispatch_blocked {ts, event, pass, iteration, reason}
# (opensrm-ir5m and 6kqs.2 log it so); Step 4 appends the receipt. Archives
# 6kqs.2 (reviewer_stalled), bnal (reviewer_dispatch_failed) and t4rd
# (provenance_checks_skipped) re-send after a reviewer that ran and stalled.
# supervisor_blocked means the run paused for the user, not a refusal
# (opensrm-6kqs.14): wo62-4-2 logs one after a real stall that was then
# re-sent; 6kqs.4 and wo62-4-1 log one after a hook refusal, and those two
# are rows of the history-only KNOWN_REFUSED table instead.


def _resent(between: list, iteration: int = 1, fixed: bool = False) -> dict:
    trail = [ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1})]
    if fixed:
        trail += [received("01:00", "correctness", 1, [finding("correctness")]),
                  ev("01:30", "fixes_applied", **{"pass": "correctness"}),
                  ev("01:40", "commit_made", sha=FIX1, repo="nthlayer"),
                  ev("02:00", "reviewer_dispatched", **{"pass": "correctness", "iteration": 2})]
    trail += [*between,
              ev("12:00", "reviewer_dispatched", **{"pass": "correctness", "iteration": iteration}),
              received("14:00", "correctness", iteration, []),
              ev("14:00", "pass_completed", **{"pass": "correctness", "fix_iterations": int(fixed)})]
    return r5_record.build(state(trail, [("correctness", int(fixed))]))


def test_a_stalled_dispatch_re_sent_is_an_unavailable_round():
    """No block event between: the first reviewer ran and gave no answer. It
    is its own round, UNAVAILABLE with null lists, from the stalled dispatch
    to the re-send; duration_s is null (the wait is not the reviewer's
    measured time). It is not the first review, so the re-send is still a
    review, and fix_iterations 0 still matches."""
    out = _resent([ev("10:10", "reviewer_stalled", **{"pass": "correctness", "iteration": 1})])
    stall, answer = out["rounds"]
    assert (stall["kind"], answer["kind"]) == ("review", "review")
    entry = stall["lenses"]["correctness"]
    assert entry["status"] == "UNAVAILABLE"
    assert all(entry[k] is None for k in r5_record.PARSER_LISTS)
    assert entry["duration_s"] is None
    assert (stall["started"], stall["ended"]) == ("2026-11-13T10:00:10+00:00",
                                                  "2026-11-13T10:12:00+00:00")
    assert answer["lenses"]["correctness"]["status"] == "ok"
    assert answer["started"] == "2026-11-13T10:12:00+00:00"
    assert r5_record.lens_tally(out["rounds"])["correctness"] == {"review": 1, "verify": 0, "fix": 0}
    assert r5_record.validate(out)["valid"]


def test_a_stalled_verify_re_sent_is_an_unavailable_verify():
    out = _resent([], iteration=2, fixed=True)
    kinds = [(r["kind"], next(iter(r["lenses"].values()))["status"]) for r in out["rounds"] if r["lenses"]]
    assert kinds == [("review", "ok"), ("verify", "UNAVAILABLE"), ("verify", "ok")]


@pytest.mark.parametrize("block", [
    {"event": "reviewer_dispatch_blocked", "pass": "correctness", "iteration": 1,
     "reason": "parallel-block hook refused the launch"},
    {"event": "reviewer_dispatch_blocked", "reason": "lock held by another session"},
], ids=["for-the-pass", "no-pass"])
def test_a_hook_refused_dispatch_re_sent_is_replaced(block):
    """The event rule (opensrm-6kqs.14): a reviewer_dispatch_blocked for the
    pass (or naming none) between: no reviewer ran, so the re-send replaces
    the dispatch and the gate has one round."""
    out = _resent([ev("00:40", **block)])
    assert [(r["kind"], r["started"]) for r in out["rounds"]] == [
        ("review", "2026-11-13T10:12:00+00:00")]
    assert r5_record.refused_dispatches(out) == [
        ("correctness", "2026-11-13T10:00:10+00:00", "event")]


@pytest.mark.parametrize("paused", [
    {"pass": "correctness", "reason": "two consecutive reviewer stalls; escalated to the user"},
    {"reason": "two consecutive reviewer stalls; escalated to the user"},
], ids=["for-the-pass", "no-pass"])
def test_a_supervisor_blocked_re_send_before_the_cutoff_is_a_stall(paused):
    """opensrm-6kqs.14: before STEP3_CUTOFF, a supervisor_blocked between a
    dispatch and its re-send, with no reviewer_dispatch_blocked and no table
    row, leaves a stall (wo62-4-2: dispatched 01:41:08, supervisor_blocked
    03:53:55 for two consecutive reviewer stalls, escalated to the user, re-sent
    15:09:30)."""
    out = _resent([ev("05:00", "supervisor_blocked", **paused)])
    assert [r["lenses"]["correctness"]["status"] for r in out["rounds"]] == ["UNAVAILABLE", "ok"]
    assert out["rounds"][0]["started"] == "2026-11-13T10:00:10+00:00"
    assert r5_record.refused_dispatches(out) == []


def _after_cutoff(between: list) -> dict:
    """A gate started at STEP3_CUTOFF (the rule is 'at or after') whose
    correctness dispatch is re-sent with ``between`` in the gap."""
    trail = [{"ts": "2026-11-13T22:10:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             *between,
             {"ts": "2026-11-13T22:20:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             dict(received("00:00", "correctness", 1, []), ts="2026-11-13T22:25:00+00:00")]
    return dict(state(trail, [("correctness", 0)]), started_at=r5_record.STEP3_CUTOFF)


PAUSE_AFTER_CUTOFF = {"ts": "2026-11-13T22:15:00+00:00", "event": "supervisor_blocked",
                      "pass": "correctness", "reason": "reviewer stalled; escalated to the user"}


def test_a_supervisor_blocked_re_send_after_the_cutoff_is_refused():
    """opensrm-6kqs.14: from the cutoff on, Step 3 logs reviewer_dispatched
    after the launch, so a refusal leaves no dispatch; a supervisor_blocked
    between a dispatch and its re-send with no reviewer_dispatch_blocked is
    ambiguous, and build refuses rather than guess."""
    assert _refusal(_after_cutoff([PAUSE_AFTER_CUTOFF])) == "blocked_resend_ambiguous"


# opensrm-6kqs.14 and r5-supervise Step 3: from STEP3_CUTOFF on, Step 3
# logs reviewer_dispatched only after the launch returns, so a logged dispatch
# ran, and a reviewer_dispatch_blocked records a launch that never happened.
BLOCK_AFTER_CUTOFF = {"ts": "2026-11-13T22:15:01+00:00", "event": "reviewer_dispatch_blocked",
                      "pass": "correctness", "iteration": 1,
                      "reason": "parallel-block hook refused the launch"}


def _stall_then_ok(out: dict) -> None:
    assert [(r["kind"], r["lenses"]["correctness"]["status"]) for r in out["rounds"]] == [
        ("review", "UNAVAILABLE"), ("review", "ok")]
    assert out["rounds"][0]["started"] == "2026-11-13T22:10:00+00:00"
    assert r5_record.refused_dispatches(out) == []
    assert r5_record.validate(out)["valid"]


def test_after_the_cutoff_reviewer_dispatch_blocked_settles_it():
    """opensrm-6kqs.14: a reviewer_dispatch_blocked beside a supervisor_blocked
    settles the ambiguity (the refusal was logged as one, the pause is a real
    pause), and the logged dispatch ran either way: a stall, not a refusal."""
    _stall_then_ok(r5_record.build(_after_cutoff([PAUSE_AFTER_CUTOFF, BLOCK_AFTER_CUTOFF])))


def test_after_the_cutoff_a_blocked_re_send_of_a_stalled_reviewer_is_a_stall():
    """opensrm-6kqs.14 and SKILL.md Step 3: dispatch (logged after its launch,
    so it ran) -> reviewer_dispatch_blocked (the hook refused the re-send,
    since reviewer_dispatched was still the latest event) -> re-send ->
    findings. The block never refuses the logged dispatch: it is an
    UNAVAILABLE stall round, and no dispatch is refused."""
    _stall_then_ok(r5_record.build(_after_cutoff([BLOCK_AFTER_CUTOFF])))


def test_after_the_cutoff_reviewer_unavailable_stall_then_re_send():
    """SKILL.md Step 3, the protocol's normal shape: before re-sending a
    stalled reviewer the supervisor logs reviewer_unavailable (reason stall),
    closing the round as UNAVAILABLE; the re-send is then an ordinary review."""
    trail = [{"ts": "2026-11-13T22:10:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             {"ts": "2026-11-13T22:15:00+00:00", "event": "reviewer_unavailable",
              "pass": "correctness", "iteration": 1, "reason": "stall"},
             {"ts": "2026-11-13T22:20:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             dict(received("00:00", "correctness", 1, []), ts="2026-11-13T22:25:00+00:00")]
    out = r5_record.build(dict(state(trail, [("correctness", 0)]), started_at=r5_record.STEP3_CUTOFF))
    _stall_then_ok(out)
    assert out["rounds"][0]["ended"] == "2026-11-13T22:15:00+00:00"
    assert out["rounds"][1]["started"] == "2026-11-13T22:20:00+00:00"


def test_before_the_cutoff_reviewer_dispatch_blocked_still_refuses():
    """opensrm-6kqs.14: before STEP3_CUTOFF the event rule is unchanged (ir5m
    stays refused by event): the re-send replaces the blocked dispatch."""
    out = _resent([ev("00:40", "reviewer_dispatch_blocked", **{
        "pass": "correctness", "iteration": 1, "reason": "parallel-block hook refused the launch"})])
    assert len(out["rounds"]) == 1
    assert r5_record.refused_dispatches(out) == [
        ("correctness", "2026-11-13T10:00:10+00:00", "event")]


def test_a_not_converged_supervisor_blocked_after_a_returned_review_gives_no_stall():
    """opensrm-6kqs.14: the 'not converged after 3 fix iterations' escalation
    (6kqs.1, 6kqs.2-store, t4rd, wo62-4-19...) follows a findings_received:
    the reviewer returned, so the next dispatch is no re-send and no stall is
    inferred from the supervisor_blocked alone, before or after the cutoff."""
    for started_at in ("2026-11-13T10:00:00+00:00", r5_record.STEP3_CUTOFF):
        f = finding("correctness")
        trail = [ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
                 received("01:00", "correctness", 1, [f]),
                 ev("01:10", "supervisor_blocked", **{
                     "pass": "correctness", "reason": "not converged after 3 fix iterations"}),
                 ev("01:30", "fixes_applied", **{"pass": "correctness"}),
                 ev("01:40", "commit_made", sha=FIX1, repo="nthlayer"),
                 ev("02:00", "reviewer_dispatched", **{"pass": "correctness", "iteration": 2}),
                 received("03:00", "correctness", 2, [], closures=[f["fingerprint"]])]
        out = r5_record.build(dict(state(trail, [("correctness", 1)]), started_at=started_at))
        assert [r["kind"] for r in out["rounds"]] == ["review", "fix", "verify"]
        assert all(e["status"] == "ok" for r in out["rounds"] for e in r["lenses"].values())


# A synthetic KNOWN_REFUSED row, in the table's key shape (bead, pass, the
# dispatch ts exact string) with a reason and an evidence pointer.
ROW = ("opensrm-fx.1", "correctness", "2026-11-13T10:00:10+00:00")
ROW_TABLE = {ROW: {"reason": "hook refused the launch", "evidence": "synthetic"}}


def test_a_table_row_refuses_its_dispatch(monkeypatch):
    """The table rule (opensrm-6kqs.14): a dispatch listed in KNOWN_REFUSED is
    replaced by its re-send with no event between."""
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", ROW_TABLE)
    out = _resent([])
    assert [r["started"] for r in out["rounds"]] == ["2026-11-13T10:12:00+00:00"]
    assert r5_record.refused_dispatches(out) == [("correctness", ROW[2], "table")]


def test_a_table_row_matches_its_ts_exactly(monkeypatch):
    """The key is the dispatch ts as logged: the same instant spelt with Z
    is not the row, so it matches nothing and the record is refused."""
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {
        (ROW[0], ROW[1], "2026-11-13T10:00:10Z"): ROW_TABLE[ROW]})
    with pytest.raises(r5_record.BuildRefused) as caught:
        _resent([])
    assert caught.value.reason == "table_row_unmatched"


def test_a_table_row_in_a_record_after_the_cutoff_is_refused(monkeypatch):
    """opensrm-6kqs.14: the table is history only; a row in a record started
    at or after STEP3_CUTOFF is an error."""
    key = ("opensrm-fx.1", "correctness", "2026-11-13T22:10:00+00:00")
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {key: ROW_TABLE[ROW]})
    assert _refusal(_after_cutoff([])) == "table_row_after_cutoff"


def test_a_table_row_after_the_cutoff_is_refused_in_an_earlier_record(monkeypatch):
    """opensrm-6kqs.14: the table covers records up to the Step 3 change and
    takes no new rows after it, so a row whose own ts is at or after
    STEP3_CUTOFF is an error even when its record started before it."""
    key = ("opensrm-fx.1", "correctness", "2026-11-13T22:10:00+00:00")
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {key: ROW_TABLE[ROW]})
    record = dict(_after_cutoff([]), started_at="2026-11-13T22:00:00+00:00")
    assert r5_record._record_start(record, record["audit_trail"]) < r5_record._instant(
        r5_record.STEP3_CUTOFF) <= r5_record._instant(key[2])
    assert _refusal(record) == "table_row_after_cutoff"


def test_an_unmatched_table_row_is_refused(monkeypatch):
    """opensrm-6kqs.14: a row of this bead, inside this record's span, that
    matches no re-sent dispatch is detected: build refuses (sweep then lists
    the record under refused). Here the listed dispatch was answered."""
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", ROW_TABLE)
    assert full_gate()["audit_trail"][1]["ts"] == ROW[2]
    assert _refusal(full_gate()) == "table_row_unmatched"


def test_the_real_table_is_history_with_reasons():
    """opensrm-6kqs.14: each row carries a reason and an evidence pointer and
    predates STEP3_CUTOFF. Three rows since opensrm-6kqs.16 merged
    r5_baseline's BLOCKED_DISPATCHES (ir5m, wo62.4.1) into this table."""
    assert len(r5_record.KNOWN_REFUSED) == 3
    for (bead, lens, ts), row in r5_record.KNOWN_REFUSED.items():
        assert bead.startswith("opensrm-") and lens in r5_record.LENSES
        assert r5_record._instant(ts) < r5_record._instant(r5_record.STEP3_CUTOFF)
        assert row["reason"] and row["evidence"] and set(row) == {"reason", "evidence"}


def test_a_table_row_of_another_bead_or_outside_the_span_is_not_this_records(monkeypatch):
    """A bead gated at several checkpoints has one record each; a row is the
    record's whose audit trail spans its ts (r5_baseline's rule)."""
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {
        ("opensrm-other", *ROW[1:]): ROW_TABLE[ROW],
        (ROW[0], ROW[1], "2026-11-12T10:00:10+00:00"): ROW_TABLE[ROW]})
    assert r5_record.build(full_gate())["rounds"]


def test_validate_notes_name_the_rule(monkeypatch):
    """opensrm-6kqs.14: validate says which rule refused each replaced
    dispatch, re-derived from the kept audit_trail; no new record field."""
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", ROW_TABLE)
    by_table = _resent([])
    assert "refused dispatch correctness 2026-11-13T10:00:10+00:00: table" in \
        r5_record.validate(by_table)["notes"]
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {})
    by_event = _resent([ev("00:40", "reviewer_dispatch_blocked", **{"pass": "correctness"})])
    assert "refused dispatch correctness 2026-11-13T10:00:10+00:00: event" in \
        r5_record.validate(by_event)["notes"]
    assert set(by_event) == set(full_gate()) | set(r5_record.DERIVED_KEYS)


def test_a_block_for_another_pass_does_not_replace_a_stall():
    out = _resent([ev("00:40", "reviewer_dispatch_blocked", **{"pass": "provenance"})])
    assert [r["lenses"]["correctness"]["status"] for r in out["rounds"]] == ["UNAVAILABLE", "ok"]


def test_a_block_before_the_pending_dispatch_does_not_replace_a_stall():
    """The block refused the dispatch before it; the pending one ran."""
    trail = [
        ev("00:05", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        ev("00:06", "reviewer_dispatch_blocked", **{"pass": "correctness"}),
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        ev("12:00", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        received("14:00", "correctness", 1, []),
    ]
    out = r5_record.build(state(trail, [("correctness", 0)]))
    assert [(r["started"], r["lenses"]["correctness"]["status"]) for r in out["rounds"]] == [
        ("2026-11-13T10:00:10+00:00", "UNAVAILABLE"), ("2026-11-13T10:12:00+00:00", "ok")]


def test_a_stall_keeps_its_dispatch_measurements_but_never_a_duration():
    """Measured fields logged on the reviewer events pass through (as in
    test_measured_fields_on_the_event_are_kept), but a stall has no receipt:
    a duration_s on its dispatch would stand for a run nobody timed."""
    trail = [
        ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1,
                                              "model": "claude-opus-5-5", "duration_s": 30}),
        ev("12:00", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
        received("14:00", "correctness", 1, []),
    ]
    entry = r5_record.build(state(trail, [("correctness", 0)]))["rounds"][0]["lenses"]["correctness"]
    assert (entry["status"], entry["model"], entry["duration_s"]) == ("UNAVAILABLE", "claude-opus-5-5", None)


# ---------------------------------- provenance pass additions (6kqs.14 gate)
# Each case covers a branch the 6kqs.14 provenance pass mutated and found
# green; its source is named in the docstring.


@pytest.mark.parametrize("dispatch_head, expected", [
    ("ccccccc", "ccccccc"),
    (None, HEAD0),
], ids=["dispatch-head", "running-head"])
def test_a_stall_round_s_head_is_its_dispatch_s_else_the_running_head(dispatch_head, expected):
    """opensrm-6kqs.14 (stall = a dispatch with no result before its re-send) makes
    the stalled dispatch a round of its own, so its head follows the receipt
    round's rule (test_a_dispatch_head_is_the_round_head: iiay, f751 log the
    HEAD a reviewer read on reviewer_dispatched): the dispatch's head, else the
    running head (diff_range's head, HEAD0, before any fix commit)."""
    first = ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1})
    if dispatch_head is not None:
        first["head"] = dispatch_head
    trail = [first,
             ev("12:00", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1}),
             received("14:00", "correctness", 1, [])]
    stall, answer = r5_record.build(state(trail, [("correctness", 0)]))["rounds"]
    assert stall["lenses"]["correctness"]["status"] == "UNAVAILABLE"
    assert stall["head"] == expected
    assert answer["head"] == HEAD0


def test_after_the_cutoff_a_second_re_send_after_a_settled_pause_is_a_stall():
    """opensrm-6kqs.14: post-cutoff a logged dispatch always ran, and only a
    supervisor_blocked between a dispatch and ITS re-send is ambiguous. Here
    the pause (settled by reviewer_dispatch_blocked, SKILL.md Step 3's shape)
    lies before the first re-send only; the second re-send follows a dispatch
    with no pause after it, so both earlier dispatches are stalls."""
    trail = [{"ts": "2026-11-13T22:10:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             PAUSE_AFTER_CUTOFF, BLOCK_AFTER_CUTOFF,
             {"ts": "2026-11-13T22:20:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             {"ts": "2026-11-13T22:22:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             dict(received("00:00", "correctness", 1, []), ts="2026-11-13T22:25:00+00:00")]
    out = r5_record.build(dict(state(trail, [("correctness", 0)]), started_at=r5_record.STEP3_CUTOFF))
    assert [r["lenses"]["correctness"]["status"] for r in out["rounds"]] == [
        "UNAVAILABLE", "UNAVAILABLE", "ok"]
    assert [r["started"] for r in out["rounds"]] == [
        "2026-11-13T22:10:00+00:00", "2026-11-13T22:20:00+00:00", "2026-11-13T22:22:00+00:00"]
    assert r5_record.refused_dispatches(out) == []


def test_a_table_row_exactly_at_the_cutoff_is_refused(monkeypatch):
    """opensrm-6kqs.14: the table takes no rows at/after STEP3_CUTOFF, so a row
    whose ts IS the cutoff is late, even in a record started before it. The
    row otherwise matches a re-sent dispatch, so only the cutoff refuses it."""
    key = ("opensrm-fx.1", "correctness", r5_record.STEP3_CUTOFF)
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {key: ROW_TABLE[ROW]})
    trail = [{"ts": r5_record.STEP3_CUTOFF, "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             {"ts": "2026-11-13T22:20:00+00:00", "event": "reviewer_dispatched",
              "pass": "correctness", "iteration": 1},
             dict(received("00:00", "correctness", 1, []), ts="2026-11-13T22:25:00+00:00")]
    record = dict(state(trail, [("correctness", 0)]), started_at="2026-11-13T22:00:00+00:00")
    assert _refusal(record) == "table_row_after_cutoff"


def test_a_table_row_with_an_unparseable_ts_is_refused(monkeypatch):
    """KNOWN_REFUSED's docstring: a mistyped key must not pass silently. A ts
    that does not parse can match no logged dispatch, so the row is the
    record's (its bead) and unmatched: build refuses it."""
    monkeypatch.setattr(r5_record, "KNOWN_REFUSED", {
        (ROW[0], ROW[1], "2026-13-99Tbad"): ROW_TABLE[ROW]})
    assert _refusal(full_gate()) == "table_row_unmatched"


def test_a_record_with_no_started_at_is_dated_by_its_first_event():
    """SKILL.md's r5-state.json carries started_at, but an archive missing it is
    dated by its first audit event. A trail that starts after STEP3_CUTOFF is
    then post-cutoff, and opensrm-6kqs.14 refuses its ambiguous supervisor_blocked
    re-send (before the cutoff the same trail would be a stall)."""
    record = _after_cutoff([PAUSE_AFTER_CUTOFF])
    del record["started_at"]
    assert _refusal(record) == "blocked_resend_ambiguous"


def test_validate_checks_the_shape_of_a_record_whose_trail_no_longer_builds():
    """validate checks the section 6 shape; refused-dispatch notes
    (opensrm-6kqs.14) are informational, re-derived from audit_trail when it
    derives. A built record whose trail then gains an unanswered dispatch
    (dispatch_unanswered) is still shape-valid: validate returns it valid with
    no refused-dispatch notes rather than raising. Whether rounds[] matches its
    trail is r5_baseline._check_rounds's question, not the shape's."""
    record = r5_record.build(full_gate())
    record["audit_trail"].append(
        ev("11:00", "reviewer_dispatched", **{"pass": "provenance", "iteration": 2}))
    assert _refusal(record) == "dispatch_unanswered"
    report = r5_record.validate(record)
    assert report["valid"] and report["errors"] == []
    assert not any(n.startswith("refused dispatch") for n in report["notes"])


# ------------------------------------------------ round 0 (opensrm-6kqs.5)
#
# Bead 5 in section 3 of the spec, and R5-R1: before the first reviewer the
# supervisor runs lint, the type check, the full suite and the provenance
# mechanical checks; any failure ends the gate PREFLIGHT_FAILED with the tool
# output in the record, and a check hit is a blocking provenance finding
# that stops the gate before any model. Section 6 gives the round its kind,
# "preflight", and the record its verdict state, "PREFLIGHT_FAILED".
#
# The round's shape (opensrm-6kqs.20, Rob's ruling of 2026-11-30: adopt
# spec section 6 v1.16) comes from section 6's "Round record" paragraph and
# its JSON example, and from cúramóir, which owns it: gate/rounds.py writes
#   {"n", "kind": "preflight", "head", "started", "ended",
#    "lenses": {"provenance": {"model": None, "status": "ok"|"UNAVAILABLE",
#                              "findings": [...]}},
#    "preflight": {"steps": [...]}}
# and gate/record.py's _preflight checks each step: exactly PREFLIGHT_STEP_KEYS
# (name, argv, exit, duration_s, output_tail, output_bytes); name non-empty
# text; argv a non-empty list of strings; exit an int or None; duration_s a
# finite number >= 0; output_tail text of at most PREFLIGHT_TAIL_CHARS = 4000;
# output_bytes an int >= 0. The section 6 example step is
# {"name": "suite", "argv": ["pytest", "-q"], "exit": 1, "duration_s": 0,
#  "output_tail": "", "output_bytes": 0}.


def step(name: str, argv: list, exit_: int | None = 0, duration_s: float = 1.5,
         output_tail: str = "", output_bytes: int | None = None) -> dict:
    """One round 0 step, cúramóir's PREFLIGHT_STEP_KEYS."""
    return {"name": name, "argv": argv, "exit": exit_, "duration_s": duration_s,
            "output_tail": output_tail,
            "output_bytes": len(output_tail.encode()) if output_bytes is None else output_bytes}


def round0(ts: str = "00:05", verdict: str = "ok", findings: list | None = None,
           suite_exit: int | None = 0, available: bool = True, **more) -> dict:
    """The round0_completed event r5-supervise logs from opensrm-6kqs.20 on."""
    steps = [
        step("lint", ["uvx", "ruff@0.15.15", "check", "test/"], 0, 0.75, "All checks passed!\n"),
        step("suite", ["uv", "run", "pytest", "-q"], suite_exit, 12.25,
             "3 passed\n" if suite_exit == 0 else "1 failed, 2 passed\n"),
    ]
    fields = {"head": HEAD0, "steps": steps, "checks": {"available": available},
              "findings": findings or [], "verdict": verdict}
    fields.update(more)
    return ev(ts, "round0_completed", **fields)


def round0_v1(ts: str = "00:05", verdict: str = "ok", findings: list | None = None,
              suite_ok: bool = True, **more) -> dict:
    """The round0_completed event of the archives from opensrm-6kqs.5 to
    6kqs.20: results per tool, in r5_record's docstring of that time."""
    results = {
        "lint": {"ok": True, "command": "uvx ruff check src/ tests/", "output_tail": "All checks passed!"},
        "typecheck": {"ok": True, "command": None, "output_tail": None},
        "suite": {"ok": suite_ok, "command": "uv run pytest -q",
                  "output_tail": "3 passed" if suite_ok else "1 failed, 2 passed"},
        "provenance_checks": {"ok": not findings, "command": "r5_provenance_checks.py check",
                              "output_tail": "exit 2" if findings else "exit 0"},
    }
    fields = {"head": HEAD0, "results": results, "findings": findings or [], "verdict": verdict}
    fields.update(more)
    return ev(ts, "round0_completed", **fields)


def hit() -> dict:
    """An R5-R33 hit: a provenance Finding at verification level script."""
    return dict(finding("provenance", "CRITICAL", "pytestmark applies skipif to the whole module"),
                verification_level="script")


def _gate_after(event: dict) -> dict:
    """The full gate with round 0 logged before its first dispatch."""
    g = full_gate()
    g["audit_trail"].insert(0, event)
    return g


def _stopped(event: dict) -> dict:
    """A gate that stopped at round 0: no dispatch, no pass completed."""
    # Its verdict follows round 0's (opensrm-6kqs.6), on the head round 0 ran on.
    head = event.get("head") or HEAD0
    state_ = "PREFLIGHT_FAILED" if event.get("verdict") == "PREFLIGHT_FAILED" else "CLEAN"
    return state([ev("00:00", "supervisor_started"), event,
                  verdict_ev("00:06", state_, head=head + "0" * (40 - len(head)))], [])


def test_a_clean_round_0_is_round_1_in_cúramóir_s_shape_and_the_gate_follows():
    event = round0()
    out = r5_record.build(_gate_after(event))
    assert out["rounds"][0] == {
        "n": 1, "kind": "preflight", "head": HEAD0,
        "started": "2026-11-13T10:00:05+00:00", "ended": "2026-11-13T10:00:05+00:00",
        "lenses": {"provenance": {"model": None, "status": "ok", "findings": []}},
        "preflight": {"steps": event["steps"]},
    }
    # The review rounds keep their order, one later.
    assert [r["kind"] for r in out["rounds"][1:]] == [
        r["kind"] for r in r5_record.build(full_gate())["rounds"]]
    assert [r["n"] for r in out["rounds"]] == list(range(1, len(out["rounds"]) + 1))
    assert r5_record.validate(out)["valid"] is True


def test_round_0_s_started_defaults_to_its_event_and_takes_a_stated_start():
    out = r5_record.build(_gate_after(round0()))["rounds"][0]
    assert out["started"] == out["ended"] == "2026-11-13T10:00:05+00:00"
    out = r5_record.build(_gate_after(round0(started="2026-11-13T10:00:01+00:00")))["rounds"][0]
    assert out["started"] == "2026-11-13T10:00:01+00:00"


def test_a_failed_step_stops_the_gate_and_its_output_is_the_record():
    """R5-R1: the record of a gate that stopped is the tool output."""
    out = r5_record.build(_stopped(round0(suite_exit=1, verdict="PREFLIGHT_FAILED")))
    assert [r["kind"] for r in out["rounds"]] == ["preflight"]
    suite = out["rounds"][0]["preflight"]["steps"][1]
    assert (suite["name"], suite["exit"], suite["output_tail"]) == ("suite", 1, "1 failed, 2 passed\n")
    assert out["rounds"][0]["lenses"]["provenance"]["status"] == "ok"
    assert out["head"] == HEAD0
    assert out["verdict"]["state"] == "PREFLIGHT_FAILED"
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


def test_a_step_with_no_exit_is_a_failed_step():
    """cúramóir: exit is None when the step was killed or never started."""
    assert _refusal(_stopped(round0(suite_exit=None))) == "preflight_verdict_mismatch"
    out = r5_record.build(_stopped(round0(suite_exit=None, verdict="PREFLIGHT_FAILED")))
    assert out["rounds"][0]["preflight"]["steps"][1]["exit"] is None
    assert r5_record.validate(out)["valid"] is True


def test_a_check_hit_is_a_provenance_finding_with_no_model_and_stops_the_gate():
    """Section 6 v1.16: round 0's R5-R33 hits are findings under
    lenses.provenance with model null."""
    out = r5_record.build(_stopped(round0(findings=[hit()], verdict="PREFLIGHT_FAILED")))
    assert out["rounds"][0]["lenses"] == {
        "provenance": {"model": None, "status": "ok", "findings": [hit()]}}
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


def _checks_hit() -> dict:
    """A hit as r5_provenance_checks emits it (its to_finding): a section 6
    Finding plus the ``check`` that fired."""
    import r5_provenance_checks
    return r5_provenance_checks.to_finding({
        "check": "module_level_skip", "path": "tests/test_x.py", "start_line": 3,
        "end_line": 3, "claim": "pytestmark applies skipif to the whole module",
        "evidence": "line 3: pytestmark = pytest.mark.skipif(...)",
        "fix": "skip the test, not the module"}, 0)


def test_a_check_hit_keeps_section_6_s_finding_keys_in_the_round_and_all_in_the_trail():
    """cúramóir's record.py keeps only FINDING_KEYS of a finding; the event
    keeps what the checks logged."""
    raw = _checks_hit()
    assert raw["check"] == "module_level_skip"
    rec = _stopped(round0(findings=[raw], verdict="PREFLIGHT_FAILED"))
    out = r5_record.build(rec)
    kept = out["rounds"][0]["lenses"]["provenance"]["findings"]
    assert kept == [{k: v for k, v in raw.items() if k != "check"}]
    assert out["audit_trail"][1]["findings"] == [raw]
    assert r5_record.validate(out)["valid"] is True
    out["rounds"][0]["lenses"]["provenance"]["findings"] = [raw]
    assert any("keys outside section 6's Finding" in e for e in r5_record.validate(out)["errors"])


def test_checks_that_could_not_run_are_unavailable_and_stop_the_gate():
    """r5_provenance_checks exit 1: a check that cannot run is never passed;
    cúramóir's writer marks the provenance entry UNAVAILABLE."""
    out = r5_record.build(_stopped(round0(available=False, verdict="PREFLIGHT_FAILED")))
    assert out["rounds"][0]["lenses"]["provenance"] == {
        "model": None, "status": "UNAVAILABLE", "findings": []}
    assert all(s["exit"] == 0 for s in out["rounds"][0]["preflight"]["steps"])
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


@pytest.mark.parametrize("kwargs", [
    {"verdict": "PREFLIGHT_FAILED"},  # everything ok, yet failed
    {"suite_exit": 1},  # a step failed, yet ok
    {"suite_exit": None},  # a step with no exit, yet ok
    {"suite_exit": -9},  # killed by a signal, yet ok
    {"findings": [hit()]},  # a check hit, yet ok
    {"available": False},  # the checks could not run, yet ok
], ids=["failed-when-ok", "ok-when-a-step-failed", "ok-when-a-step-has-no-exit",
        "ok-when-a-step-was-killed", "ok-with-a-hit", "ok-when-checks-unavailable"])
def test_a_verdict_that_contradicts_its_steps_checks_or_findings_is_refused(kwargs):
    assert _refusal(_gate_after(round0(**kwargs))) == "preflight_verdict_mismatch"


# One case per rule of cúramóir's gate/record.py _preflight, each breaking the
# lint step of an otherwise valid event.
MALFORMED_STEPS = [
    ("missing-key", lambda s: s.pop("output_bytes")),
    ("extra-key", lambda s: s.update(command="uvx ruff check")),
    ("name-empty", lambda s: s.update(name="")),
    ("name-blank", lambda s: s.update(name="  ")),
    ("name-not-text", lambda s: s.update(name=3)),
    ("argv-empty", lambda s: s.update(argv=[])),
    ("argv-a-string", lambda s: s.update(argv="uvx ruff check")),
    ("argv-holds-a-number", lambda s: s.update(argv=["uvx", 3])),
    ("exit-a-string", lambda s: s.update(exit="0")),
    ("exit-a-float", lambda s: s.update(exit=0.0)),
    ("exit-a-bool", lambda s: s.update(exit=False)),
    ("duration-negative", lambda s: s.update(duration_s=-0.5)),
    ("duration-infinite", lambda s: s.update(duration_s=float("inf"))),
    ("duration-nan", lambda s: s.update(duration_s=float("nan"))),
    ("duration-a-string", lambda s: s.update(duration_s="1.5")),
    ("duration-a-bool", lambda s: s.update(duration_s=True)),
    ("duration-null", lambda s: s.update(duration_s=None)),
    ("tail-null", lambda s: s.update(output_tail=None)),
    ("tail-over-4000", lambda s: s.update(output_tail="x" * 4001)),
    ("bytes-negative", lambda s: s.update(output_bytes=-1)),
    ("bytes-a-float", lambda s: s.update(output_bytes=1.0)),
    ("bytes-a-bool", lambda s: s.update(output_bytes=True)),
]


# Guards on the computed parametrize list below, at import (R5-R33): 22
# cases, written out, each named once.
assert len(MALFORMED_STEPS) >= 22
assert len({name for name, _ in MALFORMED_STEPS}) == len(MALFORMED_STEPS)


@pytest.mark.parametrize("breaks", [b for _, b in MALFORMED_STEPS],
                         ids=[name for name, _ in MALFORMED_STEPS])
def test_a_malformed_step_is_refused(breaks):
    event = round0()
    breaks(event["steps"][0])
    assert _refusal(_gate_after(event)) == "bad_preflight_event"


def test_a_step_that_is_not_an_object_is_refused():
    event = round0()
    event["steps"][0] = ["lint"]
    assert _refusal(_gate_after(event)) == "bad_preflight_event"


def test_a_step_at_each_bound_builds():
    """The edges cúramóir accepts: duration 0 (the section 6 example), an
    integer duration, a 4000-character tail, zero bytes."""
    event = round0()
    event["steps"][0].update(duration_s=0, output_tail="x" * 4000, output_bytes=0)
    out = r5_record.build(_gate_after(event))
    assert out["rounds"][0]["preflight"]["steps"][0]["output_tail"] == "x" * 4000
    assert r5_record.validate(out)["valid"] is True


@pytest.mark.parametrize("more", [
    {"steps": []},
    {"steps": "lint"},
    {"checks": {"available": "yes"}},
    {"checks": {"available": True, "ran": 3}},
    {"checks": True},
    {"findings": "none"},
    {"findings": [finding("correctness", "CRITICAL")]},  # not a provenance finding
    {"findings": [dict(finding("provenance", "BLOCKER"), verification_level="script")]},
    {"verdict": "CLEAN"},
], ids=["no-steps", "steps-not-a-list", "available-not-a-bool", "checks-extra-key",
        "checks-not-an-object", "findings-not-a-list", "wrong-lens", "unknown-severity",
        "bad-verdict"])
def test_a_malformed_round_0_is_refused(more):
    assert _refusal(_gate_after(round0(**more))) == "bad_preflight_event"


def test_an_event_without_checks_is_refused():
    event = round0()
    del event["checks"]
    assert _refusal(_gate_after(event)) == "bad_preflight_event"


def test_an_event_with_both_shapes_or_neither_is_refused():
    both = round0()
    both["results"] = round0_v1()["results"]
    assert _refusal(_gate_after(both)) == "bad_preflight_event"
    neither = round0()
    del neither["steps"]
    assert _refusal(_gate_after(neither)) == "bad_preflight_event"


def test_round_0_after_a_dispatch_is_refused():
    g = full_gate()
    g["audit_trail"].insert(2, round0("00:15"))  # after the first dispatch
    assert _refusal(g) == "preflight_not_first"


def test_a_second_round_0_is_refused():
    g = _gate_after(round0())
    g["audit_trail"].insert(1, round0("00:06"))
    assert _refusal(g) == "preflight_not_first"


def test_a_gate_with_no_round_0_is_unchanged():
    """Archives before bead 5 log no round0_completed: no preflight round."""
    assert all(r["kind"] != "preflight" for r in r5_record.build(full_gate())["rounds"])


# ----------------- round 0 events logged before opensrm-6kqs.20 (results)
#
# Rob's ruling (2026-11-30): such an event derives the same lenses.provenance
# entry (UNAVAILABLE when results.provenance_checks exists, is not ok and the
# event has no finding, which is the script's exit 1; else ok; findings as logged) and NO preflight object: nothing unmeasured is
# invented. Its verdict is checked as before.


def test_a_results_event_derives_the_lens_entry_and_no_preflight_object():
    out = r5_record.build(_gate_after(round0_v1()))
    assert out["rounds"][0] == {
        "n": 1, "kind": "preflight", "head": HEAD0,
        "started": "2026-11-13T10:00:05+00:00", "ended": "2026-11-13T10:00:05+00:00",
        "lenses": {"provenance": {"model": None, "status": "ok", "findings": []}},
    }
    assert r5_record.validate(out)["valid"] is True


def test_a_results_event_whose_checks_hit_is_ok_with_its_findings():
    """provenance_checks is ok only on exit 0 (r5-supervise round 0), so a run
    that hit (exit 2) logs ok false WITH findings: the checks ran."""
    out = r5_record.build(_stopped(round0_v1(findings=[hit()], verdict="PREFLIGHT_FAILED")))
    assert out["rounds"][0]["lenses"] == {
        "provenance": {"model": None, "status": "ok", "findings": [hit()]}}
    assert "preflight" not in out["rounds"][0]
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


def test_a_results_event_whose_checks_could_not_run_is_unavailable():
    """Exit 1: ok false and no finding, the only case the old event marks as
    checks that did not run. The shape is r5_provenance_checks.py's exit-1
    contract (a check that cannot run emits no hit) as r5-supervise logged it;
    no archived event has it, since every not-ok one carried hits."""
    event = round0_v1(verdict="PREFLIGHT_FAILED")
    event["results"]["provenance_checks"]["ok"] = False
    out = r5_record.build(_stopped(event))
    assert out["rounds"][0]["lenses"] == {
        "provenance": {"model": None, "status": "UNAVAILABLE", "findings": []}}
    assert r5_record.round0_failed(out["rounds"][0]) is True
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


def test_a_results_event_without_a_checks_result_is_ok():
    event = round0_v1()
    del event["results"]["provenance_checks"]
    out = r5_record.build(_gate_after(event))
    assert out["rounds"][0]["lenses"]["provenance"]["status"] == "ok"


def test_a_results_event_whose_suite_failed_builds_a_round_that_shows_no_failure():
    """The failed suite is in the event's verdict, not the round: the round
    keeps no results, so the record's verdict carries it."""
    out = r5_record.build(_stopped(round0_v1(suite_ok=False, verdict="PREFLIGHT_FAILED")))
    assert out["rounds"][0]["lenses"]["provenance"] == {
        "model": None, "status": "ok", "findings": []}
    assert out["verdict"]["state"] == "PREFLIGHT_FAILED"
    assert r5_record.round0_failed(out["rounds"][0]) is None
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


@pytest.mark.parametrize("kwargs", [
    {"verdict": "PREFLIGHT_FAILED"},  # everything ok, yet failed
    {"suite_ok": False},  # a tool failed, yet ok
    {"findings": [hit()]},
], ids=["failed-when-ok", "ok-when-a-tool-failed", "ok-with-a-hit"])
def test_a_results_verdict_that_contradicts_its_results_is_refused(kwargs):
    assert _refusal(_gate_after(round0_v1(**kwargs))) == "preflight_verdict_mismatch"


@pytest.mark.parametrize("more", [
    {"results": {}},
    {"results": {"suite": {"ok": True, "command": 3, "output_tail": None}}},
    {"results": {"suite": {"ok": True, "command": None, "output_tail": 3}}},
    {"findings": "none"},
    {"findings": [finding("correctness", "CRITICAL")]},  # not a provenance finding
    {"verdict": "CLEAN"},
], ids=["no-results", "command-not-a-string", "tail-not-a-string", "findings-not-a-list",
        "wrong-lens", "bad-verdict"])
def test_a_malformed_results_event_is_refused(more):
    assert _refusal(_gate_after(round0_v1(**more))) == "bad_preflight_event"


def test_a_finding_with_every_result_ok_is_still_a_failed_round_0():
    """Spec v1.12: "verdict is PREFLIGHT_FAILED exactly when a result is not
    ok or a check hit". Every result here is ok, yet a check hit, so a
    verdict of ok contradicts the findings clause alone."""
    event = round0_v1(findings=[hit()])
    event["results"]["provenance_checks"]["ok"] = True
    assert all(r["ok"] for r in event["results"].values())
    assert _refusal(_stopped(event)) == "preflight_verdict_mismatch"
    event["verdict"] = "PREFLIGHT_FAILED"
    out = r5_record.build(_stopped(event))
    assert out["rounds"][0]["lenses"]["provenance"] == {
        "model": None, "status": "ok", "findings": [hit()]}


# ------------------------------- no round follows a failed round 0, either shape

FAILED_ROUND0 = [
    ("steps-suite", lambda: round0(suite_exit=1, verdict="PREFLIGHT_FAILED")),
    ("steps-unavailable", lambda: round0(available=False, verdict="PREFLIGHT_FAILED")),
    ("results-suite", lambda: round0_v1(suite_ok=False, verdict="PREFLIGHT_FAILED")),
    ("results-hit", lambda: round0_v1(findings=[hit()], verdict="PREFLIGHT_FAILED")),
]
AFTER_ROUND0 = [
    ("dispatch", lambda: ev("00:10", "reviewer_dispatched", **{"pass": "correctness", "iteration": 1})),
    ("fixes_applied", lambda: ev("00:10", "fixes_applied", **{"pass": "correctness", "statuses": {}})),
    ("fix_dispatched", lambda: ev("00:10", "fix_dispatched", **{"pass": "correctness"})),
    ("findings_received", lambda: received("00:10", "correctness", 1, [])),
    ("advisory_pass_completed", lambda: ev("00:10", "advisory_pass_completed", **{
        "pass": "clarity", "counts": {}, "findings": [], "verdict": "SHIP IT"})),
    ("reviewer_unavailable", lambda: ev("00:10", "reviewer_unavailable",
                                        **{"pass": "correctness", "iteration": 1})),
]


# Guards on the computed parametrize lists below, at import (R5-R33).
assert len(FAILED_ROUND0) >= 4
assert len(AFTER_ROUND0) >= 6


@pytest.mark.parametrize("make_round0", [m for _, m in FAILED_ROUND0],
                         ids=[n for n, _ in FAILED_ROUND0])
@pytest.mark.parametrize("make_after", [m for _, m in AFTER_ROUND0],
                         ids=[n for n, _ in AFTER_ROUND0])
def test_no_round_of_any_kind_follows_a_failed_round_0(make_round0, make_after):
    """r5_record's docstring: build refuses "any round after a failed round 0
    (round_after_preflight_failed)"; spec v1.12: "then no round follows it".
    A dispatch, a fix opener, a receipt and an unavailable reviewer each make
    a round, so each is refused, after a round 0 of either shape."""
    rec = _stopped(make_round0())
    rec["audit_trail"].insert(-1, make_after())  # before the verdict, which ends the trail
    assert _refusal(rec) == "round_after_preflight_failed"


def test_round_0_s_head_is_its_own_event_s_head():
    """r5_record's docstring: the event carries "head": "<sha>", the tree
    round 0 ran on; the round keeps it even where the range's head differs."""
    event = round0(head="5555555")
    out = r5_record.build(_stopped(event))
    assert HEAD0 != "5555555"
    assert out["rounds"][0]["head"] == "5555555"


# ------------------------------------------------- validate on round 0


def _round0_errors(record: dict) -> list[str]:
    return r5_record.validate(record)["errors"]


def test_validate_holds_round_0_to_round_1():
    out = r5_record.build(_gate_after(round0()))
    moved = copy.deepcopy(out)
    moved["rounds"][0], moved["rounds"][1] = moved["rounds"][1], moved["rounds"][0]
    moved["rounds"][0]["n"], moved["rounds"][1]["n"] = 1, 2
    assert any("round 1 or absent" in e for e in _round0_errors(moved))


@pytest.mark.parametrize("lenses", [
    {},
    {"provenance": {"model": None, "status": "ok", "findings": []},
     "correctness": {"model": None, "status": "ok", "findings": []}},
    {"provenance": {"model": "opus", "status": "ok", "findings": []}},
    {"provenance": {"model": None, "status": "skipped", "findings": []}},
    {"provenance": {"model": None, "status": "ok", "findings": None}},
    {"provenance": {"model": None, "status": "ok", "findings": [finding("correctness")]}},
    {"provenance": {"model": None, "status": "ok", "findings": [], "mode": "review"}},
    {"provenance": {"model": None, "status": "ok"}},
], ids=["no-lens", "a-second-lens", "a-model", "status-skipped", "findings-null",
        "findings-wrong-lens", "extra-key", "missing-findings"])
def test_validate_holds_round_0_s_lenses_to_one_provenance_entry(lenses):
    out = r5_record.build(_gate_after(round0()))
    out["rounds"][0]["lenses"] = lenses
    assert any(e.startswith("rounds[0].lenses") for e in _round0_errors(out))


@pytest.mark.parametrize("steps", [3, "lint", None, {"name": "lint"}],
                         ids=["int", "str", "null", "object"])
def test_validate_reports_preflight_steps_that_are_not_a_list_without_raising(steps):
    """A malformed preflight round is reported, never a crash: validate must
    not derive the round-0 failure flag from steps it could not read."""
    out = r5_record.build(_gate_after(round0()))
    out["rounds"][0]["preflight"]["steps"] = steps
    result = r5_record.validate(out)
    assert result["valid"] is False
    assert any("preflight" in e and "steps" in e for e in result["errors"]), result["errors"]


def test_validate_refuses_a_preflight_object_that_is_not_exactly_steps():
    out = r5_record.build(_gate_after(round0()))
    with_results = copy.deepcopy(out)
    with_results["rounds"][0]["preflight"]["results"] = round0_v1()["results"]
    assert any("preflight: not exactly {steps}" in e for e in _round0_errors(with_results))
    old_style = copy.deepcopy(out)
    old_style["rounds"][0]["preflight"] = {k: round0_v1()[k] for k in ("results", "findings", "verdict")}
    assert any("preflight: not exactly {steps}" in e for e in _round0_errors(old_style))
    long_tail = copy.deepcopy(out)
    long_tail["rounds"][0]["preflight"]["steps"][0]["output_tail"] = "x" * 4001
    assert any("preflight.steps[0].output_tail" in e for e in _round0_errors(long_tail))
    stray = copy.deepcopy(out)
    stray["rounds"][1]["preflight"] = out["rounds"][0]["preflight"]
    assert any("preflight object on a" in e for e in _round0_errors(stray))


@pytest.mark.parametrize("make_round0", [m for _, m in FAILED_ROUND0],
                         ids=[n for n, _ in FAILED_ROUND0])
def test_validate_refuses_rounds_after_a_failed_round_0(make_round0):
    """Either shape: a steps round shows its failure; a results round whose
    suite failed shows none, and its record's verdict says it failed."""
    out = r5_record.build(_stopped(make_round0()))
    assert r5_record.validate(out)["valid"] is True
    extra = copy.deepcopy(out)
    extra["rounds"].append(dict(r5_record.build(full_gate())["rounds"][0], n=2))
    assert any("follow a PREFLIGHT_FAILED" in e for e in _round0_errors(extra))


def test_validate_holds_the_verdict_to_a_round_0_that_shows_its_outcome():
    failed = r5_record.build(_stopped(round0(suite_exit=1, verdict="PREFLIGHT_FAILED")))
    failed["verdict"]["state"] = "CLEAN"
    assert any("after a PREFLIGHT_FAILED round 0" in e for e in _round0_errors(failed))
    passed = r5_record.build(_stopped(round0()))
    passed["verdict"]["state"] = "PREFLIGHT_FAILED"
    assert any("after a round 0 that passed" in e for e in _round0_errors(passed))
    # A results round that shows no failure does not decide: the verdict may
    # say the suite failed, or not.
    unknown = r5_record.build(_stopped(round0_v1(suite_ok=False, verdict="PREFLIGHT_FAILED")))
    unknown["verdict"]["state"] = "CLEAN"
    assert r5_record.validate(unknown)["valid"] is True


@pytest.mark.parametrize("rnd, flag", [
    ({"lenses": {"provenance": {"model": None, "status": "ok", "findings": []}},
      "preflight": {"steps": [step("lint", ["ruff"], 0)]}}, False),
    ({"lenses": {"provenance": {"model": None, "status": "ok", "findings": []}},
      "preflight": {"steps": [step("lint", ["ruff"], 0), step("suite", ["pytest"], 1)]}}, True),
    ({"lenses": {"provenance": {"model": None, "status": "ok", "findings": []}},
      "preflight": {"steps": [step("suite", ["pytest"], None)]}}, True),
    ({"lenses": {"provenance": {"model": None, "status": "ok", "findings": [hit()]}},
      "preflight": {"steps": [step("lint", ["ruff"], 0)]}}, True),
    ({"lenses": {"provenance": {"model": None, "status": "UNAVAILABLE", "findings": []}},
      "preflight": {"steps": [step("lint", ["ruff"], 0)]}}, True),
    ({"lenses": {"provenance": {"model": None, "status": "ok", "findings": []}}}, None),
    ({"lenses": {"provenance": {"model": None, "status": "ok", "findings": [hit()]}}}, True),
    ({"lenses": {"provenance": {"model": None, "status": "UNAVAILABLE", "findings": []}}}, True),
], ids=["steps-clean", "steps-a-failure", "steps-no-exit", "steps-a-hit", "steps-unavailable",
        "results-clean", "results-a-hit", "results-unavailable"])
def test_round0_failed_reads_the_round(rnd, flag):
    assert r5_record.round0_failed(dict(rnd, kind="preflight")) is flag


# ------------------------------------------- verdict check [opensrm-6kqs.6]
#
# Section 6, "Verdict check": a close, push or merge gate passes when
# verdict.state is CLEAN and `git rev-parse HEAD^{tree}` equals
# verdict.tree_sha; anything else refuses, naming the state or the mismatch.
# A squash, reorder or message edit that leaves the tree identical keeps its
# verdict. Bead 6 closes when a content-free rebase keeps a clean verdict and
# a one-line change after the gate refuses `bd close`. Each repo below is a
# real git repository, so every tree id is git's, never a literal.


def _git(repo: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "PATH": "/usr/bin:/bin:/usr/local/bin"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


def _commit(repo: Path, name: str, text: str, message: str) -> str:
    (repo / name).write_text(text)
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def gated(tmp_path):
    """A repo whose gate ran over two commits after a base, and its record:
    the r5-state.json r5-supervise archives, ending in verdict_recorded."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    base = _commit(repo, "a.py", "x = 1\n", "base")
    _commit(repo, "a.py", "x = 2\n", "fix one")
    head = _commit(repo, "b.py", "y = 1\n", "fix two")
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    record = state([verdict_ev("10:30", "CLEAN", tree=tree, head=head)], [],
                   diff_range={"repo": {"base": base, "head": head, "worktree": None}})
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record))
    return repo, base, head, tree, path


def _check(path: Path, *args: str) -> tuple[int, dict]:
    out = _cli("check", str(path), *args)
    return out.returncode, (json.loads(out.stdout) if out.stdout.strip() else {})


def test_the_verdict_holds_for_the_gated_tree(gated):
    repo, _, head, tree, path = gated
    rc, out = _check(path, "--repo", str(repo))
    assert (rc, out["ok"], out["reason"], out["tree_sha"], out["head_sha"]) == \
        (0, True, None, tree, head)


def test_a_message_edit_keeps_the_verdict(gated):
    repo, _, head, tree, path = gated
    _git(repo, "commit", "-q", "--amend", "-m", "fix two, reworded")
    assert _git(repo, "rev-parse", "HEAD") != head
    assert _check(path, "--repo", str(repo))[0] == 0


def test_a_content_free_rebase_keeps_the_verdict(gated):
    """Squashing the gate's two commits onto its base: new commits, same tree."""
    repo, base, head, tree, path = gated
    _git(repo, "reset", "-q", "--soft", base)
    _git(repo, "commit", "-q", "-m", "both fixes, squashed")
    assert _git(repo, "rev-parse", "HEAD") != head
    assert _git(repo, "rev-parse", "HEAD^{tree}") == tree
    assert _check(path, "--repo", str(repo))[0] == 0


def test_a_one_line_change_after_the_gate_refuses(gated):
    repo, _, _, tree, path = gated
    _commit(repo, "a.py", "x = 3\n", "one more line")
    rc, out = _check(path, "--repo", str(repo))
    now = _git(repo, "rev-parse", "HEAD^{tree}")
    assert (rc, out["ok"], out["reason"], out["tree"]) == (2, False, "tree_mismatch", now)
    # Naming the mismatch: both trees are in the detail.
    assert tree in out["detail"] and now in out["detail"]


def test_ref_picks_the_commit_checked(gated):
    repo, _, head, _, path = gated
    _commit(repo, "a.py", "x = 3\n", "one more line")
    assert _check(path, "--repo", str(repo), "--ref", head)[0] == 0
    assert _check(path, "--repo", str(repo), "--ref", "HEAD")[0] == 2


def test_tree_checks_a_given_tree(gated):
    """The merge check has the PR head's tree from GitHub, not a checkout."""
    _, _, _, tree, path = gated
    assert _check(path, "--tree", tree)[0] == 0
    assert _check(path, "--tree", tree.upper())[0] == 0
    assert _check(path, "--tree", "0" * 40)[1]["reason"] == "tree_mismatch"


@pytest.mark.parametrize("state_", ["ESCALATED", "BUDGET"])
def test_a_verdict_that_is_not_clean_refuses_naming_its_state(gated, state_):
    repo, _, head, tree, path = gated
    rec = json.loads(path.read_text())
    rec["audit_trail"] = [verdict_ev("10:30", state_, tree=tree, head=head)]
    path.write_text(json.dumps(rec))
    rc, out = _check(path, "--repo", str(repo))
    assert (rc, out["reason"], out["state"]) == (2, "not_clean", state_)
    assert state_ in out["detail"]


def test_a_failed_round_0_refuses_as_not_clean(tmp_path):
    rec = _stopped(round0(suite_exit=1, verdict="PREFLIGHT_FAILED"))
    out = r5_record.check(rec, TREE)
    assert (out["ok"], out["reason"], out["state"]) == (False, "not_clean", "PREFLIGHT_FAILED")


def test_a_record_with_no_verdict_refuses(gated):
    _, _, _, tree, _ = gated
    out = r5_record.check(full_gate(), tree)
    assert (out["ok"], out["reason"]) == (False, "no_verdict")


def test_a_multi_repo_record_refuses_by_name():
    """Ruling M1 (opensrm-6kqs.6): no one tree, so gate each repo on its own."""
    rec = state([], [], diff_range={"nthlayer": {"base": BASE, "head": HEAD0},
                                    "opensrm": {"base": BASE, "head": HEAD0}})
    out = r5_record.check(rec, TREE)
    assert (out["ok"], out["reason"]) == (False, "multi_repo")
    assert "nthlayer" in out["detail"] and "opensrm" in out["detail"]


def test_a_record_that_does_not_build_refuses_with_its_reason():
    out = r5_record.check(_gate_with(verdict_ev(), verdict_ev("10:40")), TREE)
    assert (out["ok"], out["reason"]) == (False, "record_refused")
    assert out["detail"].startswith("second_verdict")


def test_a_built_record_checks_like_its_state_file(gated):
    """The archive step builds record.json; either file can be checked."""
    repo, _, _, tree, path = gated
    built = r5_record.build(json.loads(path.read_text()))
    path.write_text(json.dumps(built))
    assert _check(path, "--repo", str(repo))[0] == 0


def test_a_bare_verdict_file_is_checked(gated, tmp_path):
    """Ruling M3: epic-executor writes <run-dir>/verdict.json."""
    repo, _, head, tree, _ = gated
    bare = tmp_path / "verdict.json"
    bare.write_text(json.dumps({"state": "CLEAN", "tree_sha": tree, "head_sha": head,
                                "at": "2026-11-14T10:00:00+00:00"}))
    assert _check(bare, "--repo", str(repo))[0] == 0
    _commit(repo, "a.py", "x = 3\n", "one more line")
    assert _check(bare, "--repo", str(repo))[1]["reason"] == "tree_mismatch"


@pytest.mark.parametrize("bare", [
    {"state": "CLEAN", "tree_sha": "abc", "head_sha": "0" * 40},
    {"state": "clean", "tree_sha": "0" * 40, "head_sha": "0" * 40},
    {"state": "CLEAN", "tree_sha": "0" * 40},
    ["CLEAN"],
    # `git rev-parse` prints lower-case hex; anything else is not its output.
    {"state": "CLEAN", "tree_sha": "AB" * 20, "head_sha": "0" * 40},
    {"state": "CLEAN", "tree_sha": "g" * 40, "head_sha": "0" * 40},
    {"state": "CLEAN", "tree_sha": "0" * 40, "head_sha": "0" * 40, "at": 5},
], ids=["short-tree", "lower-state", "no-head", "not-an-object", "upper-case-tree",
        "non-hex-tree", "at-not-a-string"])
def test_a_malformed_bare_verdict_refuses(bare):
    out = r5_record.check(bare, "0" * 40)
    assert (out["ok"], out["reason"]) == (False, "bad_verdict")


@pytest.mark.parametrize("args", [
    [], ["--repo", "x"], ["F"], ["F", "--repo"], ["F", "--tree", "0" * 40, "--repo", "."],
    ["F", "--ref", "HEAD"], ["F", "--tree", "0" * 40, "--ref", "HEAD"],
    ["F", "--repo", ".", "--repo", "."], ["F", "--other", "x"],
], ids=["none", "no-file", "no-target", "dangling", "both", "ref-alone", "tree-ref",
        "repeated", "unknown"])
def test_check_usage_errors_exit_1(gated, args):
    _, _, _, _, path = gated
    args = [str(path) if a == "F" else a for a in args]
    out = _cli("check", *args)
    assert (out.returncode, out.stdout) == (1, "")


def test_check_cannot_run_exits_1(gated, tmp_path):
    """A tree git cannot name, a short --tree, an unreadable file: not a pass
    and not a refusal."""
    repo, _, _, _, path = gated
    assert _cli("check", str(path), "--repo", str(repo), "--ref", "nosuchref").returncode == 1
    assert _cli("check", str(path), "--repo", str(tmp_path / "nowhere")).returncode == 1
    assert _cli("check", str(path), "--tree", "abc123").returncode == 1
    assert _cli("check", str(tmp_path / "missing.json"), "--tree", "0" * 40).returncode == 1


def test_validate_holds_the_verdict_to_its_shape():
    built = r5_record.build(_gate_with(verdict_ev()))
    assert r5_record.validate(built)["valid"]
    assert built["verdict"] == {"state": "CLEAN", "tree_sha": TREE, "head_sha": FIX1_FULL,
                                "at": "2026-11-13T10:10:30+00:00"}
    built["verdict"]["tree_sha"] = TREE[:12]
    assert r5_record.validate(built)["errors"] == [
        "verdict.tree_sha: not a full 40-hex lower-case SHA"]


def test_archives_before_bead_6_build_with_no_verdict():
    assert r5_record.build(full_gate())["verdict"] is None


@pytest.mark.parametrize("late", [
    lambda: ev("10:40", "reviewer_dispatched", **{"pass": "clarity", "iteration": 2}),
    lambda: ev("10:40", "fixes_applied", **{"pass": "correctness", "statuses": {}}),
    lambda: round0("10:40"),
    lambda: received("10:40", "correctness", 3, []),
    lambda: ev("10:40", "reviewer_unavailable", **{"pass": "correctness", "iteration": 3}),
    lambda: ev("10:40", "advisory_pass_completed", **{"pass": "clarity", "counts": {},
                                                      "findings": [], "verdict": "PASS"}),
], ids=["dispatch", "fix", "round0", "findings_received", "reviewer_unavailable",
        "advisory_pass_completed"])
def test_no_round_follows_the_verdict(late):
    assert _refusal(_gate_with(verdict_ev(), late())) == "round_after_verdict"


def test_informational_events_may_follow_the_verdict():
    """bead_closed and the lock release come after the verdict (Final step)."""
    g = _gate_with(verdict_ev(), ev("10:40", "bead_closed", reason="clean"))
    assert r5_record.build(g)["verdict"]["state"] == "CLEAN"


def test_validate_refuses_a_verdict_on_a_multi_repo_record():
    """Ruling M1: one tree per verdict; a hand-set one on several repos is an error."""
    rec = r5_record.build(state([], [], diff_range={
        "nthlayer": {"base": BASE, "head": HEAD0}, "opensrm": {"base": BASE, "head": HEAD0}}))
    rec["verdict"] = {"state": "CLEAN", "tree_sha": TREE, "head_sha": FIX1_FULL, "at": None}
    assert any("multi-repo gate" in e for e in r5_record.validate(rec)["errors"])


@pytest.mark.parametrize("tree", ["ab12", "g" * 40])
def test_short_and_non_hex_verdict_trees_are_refused_at_build(tree):
    assert _refusal(_gate_with(verdict_ev(tree=tree))) == "bad_verdict_event"


# r5-state spells the pass "edge-cases" (r5-supervise Step 1's passes, and
# Step 3 logs reviewer_dispatch_blocked {ts, event, pass, iteration, reason}
# with that pass); the module docstring rules on a block "for that pass", so
# a hyphenated pass must mark the dispatch of the schema lens edge_cases.
def _edge_cases_resent(between: list, started_at: str | None = None) -> dict:
    stamp = "2026-11-13T22:{}+00:00" if started_at else "2026-11-13T10:{}+00:00"
    trail = [{"ts": stamp.format("10:00"), "event": "reviewer_dispatched",
              "pass": "edge-cases", "iteration": 1},
             *[dict(e, ts=stamp.format("15:00")) for e in between],
             {"ts": stamp.format("20:00"), "event": "reviewer_dispatched",
              "pass": "edge-cases", "iteration": 1},
             dict(received("00:00", "edge-cases", 1, []), ts=stamp.format("25:00"))]
    record = state(trail, [("edge-cases", 0)])
    return dict(record, started_at=started_at) if started_at else record


def test_a_block_for_a_hyphenated_pass_refuses_its_dispatch():
    """Before STEP3_CUTOFF, the event rule: a reviewer_dispatch_blocked for
    pass edge-cases marks the pending edge_cases dispatch refused."""
    out = r5_record.build(_edge_cases_resent([{
        "event": "reviewer_dispatch_blocked", "pass": "edge-cases", "iteration": 1,
        "reason": "parallel-block hook refused the launch"}]))
    assert len(out["rounds"]) == 1
    assert r5_record.refused_dispatches(out) == [
        ("edge_cases", "2026-11-13T10:10:00+00:00", "event")]


def test_a_pause_for_a_hyphenated_pass_after_the_cutoff_is_ambiguous():
    """From STEP3_CUTOFF on, a supervisor_blocked for pass edge-cases between
    the edge_cases dispatch and its re-send is ambiguous: build refuses."""
    record = _edge_cases_resent([{
        "event": "supervisor_blocked", "pass": "edge-cases",
        "reason": "reviewer stalled; escalated to the user"}], started_at=r5_record.STEP3_CUTOFF)
    assert _refusal(record) == "blocked_resend_ambiguous"


# ------------------------------------------------- pass summaries (edix)
#
# opensrm-edix: five archives carried completed_passes entries keyed "pass",
# not the skill's schema "name" (r5-supervise, "Step 9": {"name": "<pass>",
# "findings_count_initial", "findings_count_final", "fix_iterations", ...}).
# build skipped every such entry, so their summaries were never checked
# against the rounds, and validate passed. The shapes below are the keys those
# archives held (.claude/r5-archive-backup-2026-12-01-pass-key/), with
# synthetic values.
EDIX_SHAPES = {
    "6kqs.13-taz2-x0r9": {"pass": "correctness", "final_counts": {"critical": 0},
                          "fix_iterations": 1},
    "he37-xt9b": {"pass": "correctness", "completed_at": "2026-11-30T12:00:00+00:00",
                  "findings": 1, "iterations": 1},
}


# Collected at import, so guarded at import (R5-R33): both archived shapes.
EDIX_SUMMARIES = list(EDIX_SHAPES.values())
assert len(EDIX_SUMMARIES) == 2, EDIX_SUMMARIES


@pytest.mark.parametrize("summary", EDIX_SUMMARIES, ids=list(EDIX_SHAPES))
def test_a_summary_keyed_pass_is_refused_not_skipped(summary):
    record = dict(full_gate(), completed_passes=[
        summary, {"name": "edge-cases", "fix_iterations": 0},
        {"name": "provenance", "fix_iterations": 0}])
    assert _refusal(record) == "summary_without_name"


@pytest.mark.parametrize("entry", ["correctness", None, ["correctness", 1]],
                         ids=["string", "null", "list"])
def test_a_summary_that_is_not_an_object_is_refused(entry):
    assert _refusal(dict(full_gate(), completed_passes=[entry])) == "bad_summary"


def test_a_summary_whose_name_is_not_a_string_is_refused():
    assert _refusal(dict(full_gate(), completed_passes=[
        {"name": 3, "fix_iterations": 1}])) == "summary_without_name"


# ---------------------------------------------------------- archive (edix)
#
# r5-supervise Final step 3a: target r5-state-<bead>-completed.json (<bead>
# without "opensrm-"), else r5-state-<bead>-<repo>-completed.json, else that
# name numbered from 2 (opensrm-m57x);
# build, validate, move without overwriting, and only then remove the state
# file. opensrm-edix makes that one command so it cannot be half-done.

def _finished(record: dict | None = None) -> dict:
    """Final step 3 sets status completed before 3a archives."""
    return dict(record or full_gate(), status="completed")


def _archive(tmp_path, record, *extra) -> tuple:
    root = tmp_path / "root"
    (root / ".claude").mkdir(parents=True, exist_ok=True)
    st = root / ".claude" / "r5-active-nthlayer.json"
    st.write_text(json.dumps(record))
    out = _cli("archive", str(st), "--root", str(root), *extra)
    return out, st, root / ".claude"


def test_archive_writes_the_built_record_and_removes_the_state(tmp_path):
    out, st, claude = _archive(tmp_path, _finished())
    assert out.returncode == 0, out.stderr
    target = claude / "r5-state-fx.1-completed.json"
    assert out.stdout.strip() == str(target)
    written = json.loads(target.read_text())
    assert written == r5_record.build(_finished())
    assert r5_record.validate(written)["valid"] is True
    assert not st.exists()


def test_archive_takes_the_repo_name_when_the_plain_one_exists(tmp_path):
    root = tmp_path / "root"
    (root / ".claude").mkdir(parents=True)
    first = root / ".claude" / "r5-state-fx.1-completed.json"
    first.write_text("{}")
    out, st, claude = _archive(tmp_path, _finished())
    assert out.returncode == 0, out.stderr
    assert first.read_text() == "{}"  # never overwritten
    assert (claude / "r5-state-fx.1-nthlayer-completed.json").is_file()
    assert not st.exists()


def _refused_archive(tmp_path, record) -> tuple:
    out, st, claude = _archive(tmp_path, record)
    archives = sorted(p.name for p in claude.glob("r5-state-*-completed.json"))
    return out, st, archives


# opensrm-m57x: a bead or batch gated a third time in one repo (z1ru: a
# failed round 0, a gate, a re-gate after merging main) numbers its archive
# rather than stopping for a name typed by hand.
TWO_TAKEN = ("r5-state-fx.1-completed.json", "r5-state-fx.1-nthlayer-completed.json")


def _taken(tmp_path, names) -> Path:
    claude = tmp_path / "root" / ".claude"
    claude.mkdir(parents=True, exist_ok=True)
    for name in names:
        (claude / name).write_text(json.dumps({"other": name}))
    return claude


def test_archive_numbers_the_repo_name_when_both_names_are_taken(tmp_path):
    claude = _taken(tmp_path, TWO_TAKEN)
    out, st, _ = _archive(tmp_path, _finished())
    assert out.returncode == 0, out.stderr
    target = claude / "r5-state-fx.1-nthlayer-2-completed.json"
    assert out.stdout.strip() == str(target)
    assert json.loads(target.read_text()) == r5_record.build(_finished())
    for name in TWO_TAKEN:  # never overwritten
        assert json.loads((claude / name).read_text()) == {"other": name}
    assert not st.exists()


def test_archive_takes_the_next_number_after_a_numbered_one(tmp_path):
    claude = _taken(tmp_path, (*TWO_TAKEN, "r5-state-fx.1-nthlayer-2-completed.json"))
    out, st, _ = _archive(tmp_path, _finished())
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == str(claude / "r5-state-fx.1-nthlayer-3-completed.json")
    assert json.loads((claude / "r5-state-fx.1-nthlayer-2-completed.json").read_text()) == {
        "other": "r5-state-fx.1-nthlayer-2-completed.json"}


def test_a_multi_repo_record_numbers_the_plain_name(tmp_path):
    """No single repo (build leaves repo null): the numbers follow the bead."""
    g = full_gate()
    g["diff_range"]["nthlayer-common"] = {"base": "5555555", "head": "6666666", "worktree": None}
    assert r5_record.build(g)["repo"] is None
    claude = _taken(tmp_path, ("r5-state-fx.1-completed.json",))
    out, st, _ = _archive(tmp_path, _finished(g))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == str(claude / "r5-state-fx.1-2-completed.json")


def test_a_rerun_finds_its_own_numbered_record(tmp_path):
    """Killed between the link and the state's removal: the re-run removes the
    state and writes nothing new, whatever number the first run took."""
    claude = _taken(tmp_path, TWO_TAKEN)
    own = claude / "r5-state-fx.1-nthlayer-2-completed.json"
    own.write_text(json.dumps(r5_record.build(_finished())))
    out, st, _ = _archive(tmp_path, _finished())
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == str(own)
    assert not (claude / "r5-state-fx.1-nthlayer-3-completed.json").exists()
    assert not st.exists()


def test_archive_names_are_the_two_3a_names_then_numbered():
    names = r5_record.archive_names("fx.1", "nthlayer")
    assert names[:4] == ["r5-state-fx.1-completed.json", "r5-state-fx.1-nthlayer-completed.json",
                         "r5-state-fx.1-nthlayer-2-completed.json",
                         "r5-state-fx.1-nthlayer-3-completed.json"]
    assert len(names) == 2 + r5_record.ARCHIVE_NUMBERED
    assert len(set(names)) == len(names)


def test_archive_refuses_when_every_name_is_taken(tmp_path, monkeypatch):
    """The search is finite: past ARCHIVE_NUMBERED it stops for a name."""
    monkeypatch.setattr(r5_record, "ARCHIVE_NUMBERED", 2)
    claude = _taken(tmp_path, r5_record.archive_names("fx.1", "nthlayer"))
    st = claude / "r5-active-nthlayer.json"
    st.write_text(json.dumps(_finished()))
    with pytest.raises(r5_record.ArchiveRefused) as exc:
        r5_record.archive(st, tmp_path / "root")
    assert exc.value.reason == "archive_exists"
    assert st.exists()
    assert sorted(p.name for p in claude.glob("r5-state-*-completed.json")) == sorted(
        r5_record.archive_names("fx.1", "nthlayer"))


@pytest.mark.parametrize("make,reason", [
    (lambda: _finished(dict(full_gate(), completed_passes=[EDIX_SHAPES["he37-xt9b"]])),
     "summary_without_name"),
    (lambda: _finished(state([], [])), "no_rounds"),
    (lambda: dict(_finished(), status="in_progress"), "not_finished"),
    (lambda: dict(_finished(), target_bead="fx.1"), "bad_bead"),
    (lambda: dict(_finished(), target_bead=None), "bad_bead"),
], ids=["pass-keyed-summary", "no-rounds", "in-progress",
        "bead-without-prefix", "no-bead"])
def test_archive_refuses_and_leaves_everything_in_place(tmp_path, make, reason):
    record = make()
    out, st, archives = _refused_archive(tmp_path, record)
    assert out.returncode == 2
    assert reason in out.stderr
    assert st.exists() and json.loads(st.read_text()) == record
    assert archives == []


def test_a_failed_gate_archives(tmp_path):
    """Round 0's failure path archives a status "failed" record (3a)."""
    out, st, claude = _archive(tmp_path, dict(_finished(), status="failed"))
    assert out.returncode == 0, out.stderr


@pytest.mark.parametrize("args", [
    ["archive"], ["archive", "s.json"], ["archive", "s.json", "--root"],
    ["archive", "s.json", "--rot", "x"],
])
def test_archive_usage_exits_1(args):
    assert _cli(*args).returncode == 1


def test_archive_of_a_missing_root_or_state_exits_1(tmp_path):
    st = tmp_path / "s.json"
    st.write_text(json.dumps(_finished()))
    assert _cli("archive", str(st), "--root", str(tmp_path / "nope")).returncode == 1
    (tmp_path / ".claude").mkdir()
    assert _cli("archive", str(tmp_path / "missing.json"), "--root", str(tmp_path)).returncode == 1


def test_a_state_that_cannot_be_removed_leaves_no_archive(tmp_path, monkeypatch):
    """Exit 1 keeps the state, so it must keep no archive either: a re-run
    would write the gate twice (edix correctness pass)."""
    root = tmp_path / "root"
    (root / ".claude").mkdir(parents=True)
    st = root / ".claude" / "r5-active-nthlayer.json"
    st.write_text(json.dumps(_finished()))
    real = Path.unlink

    def unlink(self, *a, **k):
        if self == st:
            raise PermissionError(13, "denied", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(PermissionError):
        r5_record.archive(st, root)
    assert st.exists()
    assert sorted(p.name for p in (root / ".claude").iterdir()) == [st.name]


def test_a_rerun_after_a_crash_finishes_instead_of_archiving_twice(tmp_path):
    """Killed after the link, before the state's removal: both files remain.
    The re-run recognises its own record (edix edge-cases pass)."""
    root = tmp_path / "root"
    (root / ".claude").mkdir(parents=True)
    plain = root / ".claude" / "r5-state-fx.1-completed.json"
    plain.write_text(json.dumps(r5_record.build(_finished())))
    out, st, claude = _archive(tmp_path, _finished())
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == str(plain)
    assert not st.exists()
    assert sorted(p.name for p in claude.glob("r5-state-*")) == [plain.name]


def test_a_failed_round_0_archives(tmp_path):
    """Round 0's failure path: only the preflight round and its verdict, status
    failed (r5-supervise Round 0, step 4; edix edge-cases pass)."""
    record = dict(_stopped(round0(suite_exit=1, verdict="PREFLIGHT_FAILED")), status="failed")
    built = r5_record.build(record)
    assert [r["kind"] for r in built["rounds"]] == ["preflight"]
    out, st, claude = _archive(tmp_path, record)
    assert out.returncode == 0, out.stderr
    assert not st.exists()


def test_a_record_that_fails_validate_is_not_archived(tmp_path, monkeypatch):
    """No real archive builds into an invalid record (the live sweep has none),
    so the branch is reached as test_sweep_does_not_count_an_invalid_record_as_built
    reaches sweep's: a build whose rounds are broken (edix provenance pass)."""
    root = tmp_path / "root"
    (root / ".claude").mkdir(parents=True)
    st = root / ".claude" / "r5-active-nthlayer.json"
    st.write_text(json.dumps(_finished()))
    real = r5_record.build
    monkeypatch.setattr(r5_record, "build", lambda rec: dict(real(rec), rounds=[{"n": "broken"}]))
    with pytest.raises(r5_record.ArchiveRefused) as caught:
        r5_record.archive(st, root)
    assert caught.value.reason == "invalid"
    assert st.exists()
    assert sorted(p.name for p in (root / ".claude").iterdir()) == [st.name]


# ---------------------------------------------------- step (6kqs.21 item 1)
#
# The supervisor measured each round-0 step by hand (r5-supervise Round 0,
# step 1: argv, integer exit or null, duration from a monotonic clock, the last
# 4,000 characters of combined output, the output's length in bytes). `step`
# runs one argv and prints exactly that object, PREFLIGHT_STEP_KEYS.

def _step(*args, cwd=None) -> tuple:
    out = _cli("step", *args) if cwd is None else _cli("step", *args[:1], "--cwd", str(cwd),
                                                       *args[1:])
    return out.returncode, (json.loads(out.stdout) if out.returncode == 0 else None), out


def test_step_measures_one_run_in_the_documented_shape():
    code = "import sys; print('hi'); print('err', file=sys.stderr); sys.exit(3)"
    rc, s, _ = _step("suite", "--", sys.executable, "-c", code)
    assert rc == 0
    assert list(s) == list(r5_record.PREFLIGHT_STEP_KEYS)
    assert (s["name"], s["argv"], s["exit"]) == ("suite", [sys.executable, "-c", code], 3)
    assert "hi" in s["output_tail"] and "err" in s["output_tail"]  # stderr kept
    assert s["output_bytes"] == len(s["output_tail"].encode())
    assert isinstance(s["duration_s"], float) and s["duration_s"] >= 0
    assert r5_record._step_problems([s]) == []


def test_step_keeps_the_last_4000_characters_and_counts_every_byte():
    code = "import sys; sys.stdout.write('a' * 5000 + 'é' * 10 + 'END')"
    rc, s, _ = _step("lint", "--", sys.executable, "-c", code)
    assert rc == 0 and s["exit"] == 0
    assert len(s["output_tail"]) == r5_record.PREFLIGHT_TAIL_CHARS == 4000
    assert s["output_tail"].endswith("é" * 10 + "END")
    assert s["output_bytes"] == 5000 + 20 + 3  # é is two bytes in UTF-8


def test_step_that_cannot_start_has_a_null_exit_and_still_validates(tmp_path):
    missing = str(tmp_path / "no-such-tool")
    rc, s, _ = _step("suite", "--", missing)
    assert rc == 0
    assert s["exit"] is None and s["output_bytes"] == 0 and s["output_tail"]
    assert r5_record._step_problems([s]) == []


def test_step_runs_in_the_cwd_it_is_given(tmp_path):
    rc, s, _ = _step("where", "--", sys.executable, "-c", "import os; print(os.getcwd())",
                     cwd=tmp_path)
    assert rc == 0 and s["output_tail"].strip() == str(tmp_path)


def test_steps_it_prints_build_into_a_round_0_that_validates():
    ok = _step("lint", "--", sys.executable, "-c", "print('ok')")[1]
    bad = _step("suite", "--", sys.executable, "-c", "raise SystemExit(1)")[1]
    event = round0(steps=[ok, bad], verdict="PREFLIGHT_FAILED")
    built = r5_record.build(_stopped(event))
    assert built["rounds"][0]["preflight"]["steps"] == [ok, bad]
    assert r5_record.validate(built)["valid"] is True


@pytest.mark.parametrize("args", [
    ["step"], ["step", "lint"], ["step", "lint", "--"], ["step", "", "--", "true"],
    ["step", "lint", "true"], ["step", "lint", "--cwd", "--", "true"],
    ["step", "lint", "--bogus", "x", "--", "true"],
])
def test_step_usage_exits_1(args):
    assert _cli(*args).returncode == 1


def test_step_with_a_cwd_that_does_not_exist_exits_1(tmp_path):
    assert _cli("step", "x", "--cwd", str(tmp_path / "nope"), "--", "true").returncode == 1


# ------------------------------------------- huge duration_s (6kqs.21 item 4)
#
# JSON has no integer limit, and cúramóir's validator accepts any non-negative
# integer duration_s; math.isfinite on one too large for a float raised
# OverflowError out of build and validate instead of answering.

def _with_duration(d) -> dict:
    event = round0()
    event["steps"][0]["duration_s"] = d
    return _stopped(event)


def test_an_integer_duration_too_large_for_a_float_builds_and_validates():
    built = r5_record.build(_with_duration(10 ** 400))
    assert built["rounds"][0]["preflight"]["steps"][0]["duration_s"] == 10 ** 400
    assert r5_record.validate(built)["valid"] is True


@pytest.mark.parametrize("d", [float("inf"), float("nan"), -1, True])
def test_a_duration_that_is_not_finite_seconds_is_still_refused(d):
    assert _refusal(_with_duration(d)) == "bad_preflight_event"


def test_step_gives_the_tool_no_stdin():
    """A tool that reads stdin gets EOF at once instead of hanging round 0.
    The CLI is handed a stdin with data in it: pytest already points fd 0 at
    /dev/null, so an inherited stdin would look empty too (6kqs.21 provenance)."""
    out = subprocess.run([sys.executable, str(SCRIPT), "step", "reads", "--", sys.executable,
                          "-c", "import sys; print(repr(sys.stdin.read()))"],
                         input="leak", capture_output=True, text=True)
    s = json.loads(out.stdout)
    assert out.returncode == 0 and s["exit"] == 0 and s["output_tail"].strip() == "''"


# ---------------------------------------------------------- grouped gate
# opensrm-thm6.3. Shapes from the spec, section 6 v1.20 ("a gate over several
# beads in one repository ... adds three optional top-level fields") and
# grouped-gate.md items 1, 5 and 7, never from r5_record.py: members are the
# member bead ids, batch_size is the spec's own example, dropped is
# [{bead, reason, reverted_shas}], and the batch bead's id stays the target.

BATCH = "opensrm-fx"
MEMBERS = ["opensrm-fx.1", "opensrm-fx.2", "opensrm-fx.3"]
SPEC_SIZE = {"members": 3, "changed_lines": 312, "excluded_paths": ["uv.lock"]}
BATCH_EVENT = ev("00:00", "batch_declared", members=MEMBERS, batch_size=SPEC_SIZE)
REVERT = "5" * 40


def dropped_ev(bead="opensrm-fx.3", reason="a CRITICAL its own scope cannot fix",
               shas=(REVERT,), ts="03:30") -> dict:
    return ev(ts, "member_dropped", bead=bead, reason=reason, reverted_shas=list(shas))


def grouped_gate(first=None, extra=(), diff_range=None) -> dict:
    """full_gate() as a grouped gate: the batch bead is the target and
    pre-flight's batch_declared comes first."""
    g = full_gate()
    g["target_bead"] = BATCH
    g["audit_trail"] = [first or BATCH_EVENT] + g["audit_trail"] + list(extra)
    if diff_range is not None:
        g["diff_range"] = diff_range
    return g


def test_a_grouped_gate_records_its_members_and_size():
    out = r5_record.build(grouped_gate())
    assert (out["bead"], out["members"], out["batch_size"], out["dropped"]) == (
        BATCH, MEMBERS, SPEC_SIZE, [])
    assert r5_record.validate(out) == {"valid": True, "errors": [], "notes": []}


def test_a_dropped_member_leaves_members_and_is_listed():
    g = grouped_gate()
    g["audit_trail"].insert(5, dropped_ev())
    out = r5_record.build(g)
    assert out["members"] == ["opensrm-fx.1", "opensrm-fx.2"]
    assert out["dropped"] == [{"bead": "opensrm-fx.3",
                               "reason": "a CRITICAL its own scope cannot fix",
                               "reverted_shas": [REVERT]}]
    assert out["batch_size"] == SPEC_SIZE  # as declared: three members
    assert r5_record.validate(out)["valid"]


def test_a_single_bead_gate_has_no_grouped_fields():
    out = r5_record.build(full_gate())
    assert not set(r5_record.GROUPED_KEYS) & set(out)
    assert r5_record.validate(out)["valid"]


def test_a_grouped_record_rebuilds_to_itself():
    """sweep re-derives archives: a built record is a valid build input."""
    g = grouped_gate()
    g["audit_trail"].insert(5, dropped_ev())
    once = r5_record.build(g)
    assert r5_record.build(once) == once


def test_hand_written_grouped_fields_are_replaced_by_the_events():
    g = dict(grouped_gate(), members=["opensrm-zz.9"], dropped="nonsense")
    out = r5_record.build(g)
    assert (out["members"], out["dropped"]) == (MEMBERS, [])


# Each is refused as bad_batch_event, and the detail names the rule that fired,
# so one rule cannot pass for another.
BAD_BATCHES = [
    ("second batch_declared", lambda: grouped_gate(extra=[BATCH_EVENT]), "second batch_declared"),
    ("declared after a dispatch",
     lambda: dict(full_gate(), target_bead=BATCH, audit_trail=_declared_after_dispatch()),
     "follows round 0 or a dispatch"),
    ("dropped before declared", lambda: _drop_before_declared(), "before any batch_declared"),
    ("dropped bead never declared", lambda: _with_drop(dropped_ev(bead="opensrm-zz.1")),
     "names no declared member"),
    ("every member dropped", lambda: _with_drop(*[dropped_ev(bead=m) for m in MEMBERS]),
     "every member was dropped"),
    ("the same bead dropped twice", lambda: _with_drop(dropped_ev(), dropped_ev()),
     "dropped twice"),
    ("duplicate member", lambda: _declared(MEMBERS + ["opensrm-fx.1"],
                                           dict(SPEC_SIZE, members=4)), "duplicate id"),
    ("the batch's own id", lambda: _declared(MEMBERS + [BATCH], dict(SPEC_SIZE, members=4)),
     "holds the batch's own id"),
    ("not a bead id", lambda: _declared(["fx.1", "opensrm-fx.2", "opensrm-fx.3"], SPEC_SIZE),
     "not all opensrm bead ids"),
    ("empty members", lambda: _declared([], dict(SPEC_SIZE, members=0)), "non-empty list"),
    ("members not a list", lambda: _declared("opensrm-fx.1", SPEC_SIZE), "not a list"),
    ("no batch_size", lambda: grouped_gate(first=ev("00:00", "batch_declared", members=MEMBERS)),
     "batch_size: not an object"),
    ("batch_size null", lambda: _declared(MEMBERS, None), "batch_size: not an object"),
    ("a duplicate that is then dropped",
     lambda: _with_drop(dropped_ev(bead="opensrm-fx.1"), gate=_declared(
         ["opensrm-fx.1", "opensrm-fx.1", "opensrm-fx.2"], dict(SPEC_SIZE, members=2))),
     "batch_declared.members: duplicate id"),
    ("several repos", lambda: grouped_gate(diff_range={
        "nthlayer": {"base": BASE, "head": HEAD0, "worktree": None},
        "nthlayer-common": {"base": BASE, "head": HEAD0, "worktree": None}}),
     "several repos"),
    ("size count is not the declared count", lambda: _declared(MEMBERS, dict(SPEC_SIZE, members=2)),
     "not the declared count"),
    ("size missing a key", lambda: _declared(MEMBERS, {"members": 3, "changed_lines": 312}),
     "batch_size: keys"),
    ("negative changed_lines", lambda: _declared(MEMBERS, dict(SPEC_SIZE, changed_lines=-1)),
     "changed_lines"),
    ("changed_lines null", lambda: _declared(MEMBERS, dict(SPEC_SIZE, changed_lines=None)),
     "changed_lines"),
    ("excluded_paths not paths", lambda: _declared(MEMBERS, dict(SPEC_SIZE, excluded_paths="uv.lock")),
     "excluded_paths"),
    ("no reason", lambda: _with_drop(dropped_ev(reason=" ")), "reason"),
    ("a revert that is no sha", lambda: _with_drop(dropped_ev(shas=["HEAD~1"])), "reverted_shas"),
    ("declared after round 0", lambda: _after_round0([round0("00:00"), BATCH_EVENT]),
     "follows round 0 or a dispatch"),
    ("an empty excluded path", lambda: _declared(MEMBERS, dict(SPEC_SIZE, excluded_paths=[""])),
     "excluded_paths"),
    ("changed_lines a bool", lambda: _declared(MEMBERS, dict(SPEC_SIZE, changed_lines=True)),
     "changed_lines"),
]
assert len(BAD_BATCHES) >= 25


def _declared(members, size) -> dict:
    return grouped_gate(first=ev("00:00", "batch_declared", members=members, batch_size=size))


def _with_drop(*drops, gate=None) -> dict:
    g = gate or grouped_gate()
    for i, d in enumerate(drops):
        g["audit_trail"].insert(5 + i, d)
    return g


def _drop_before_declared() -> dict:
    g = full_gate()
    g["target_bead"] = BATCH
    g["audit_trail"].insert(0, dropped_ev(ts="00:00"))
    return g


def _after_round0(head: list) -> dict:
    """A grouped gate whose trail opens with ``head`` and then full_gate's."""
    return dict(full_gate(), target_bead=BATCH, audit_trail=head + full_gate()["audit_trail"])


def test_batch_declared_before_round_0_builds():
    out = r5_record.build(_after_round0([BATCH_EVENT, round0("00:00")]))
    assert out["rounds"][0]["kind"] == "preflight" and out["members"] == MEMBERS


def _declared_after_dispatch() -> list:
    trail = full_gate()["audit_trail"]
    return trail[:2] + [BATCH_EVENT] + trail[2:]


@pytest.mark.parametrize("make, needle", [(m, n) for _, m, n in BAD_BATCHES],
                         ids=[name for name, _, _ in BAD_BATCHES])
def test_a_bad_batch_is_refused(make, needle):
    with pytest.raises(r5_record.BuildRefused) as caught:
        r5_record.build(make())
    assert caught.value.reason == "bad_batch_event"
    assert needle in str(caught.value)


@pytest.mark.parametrize("late", [BATCH_EVENT, dropped_ev(ts="10:40")],
                         ids=["batch_declared", "member_dropped"])
def test_a_batch_event_after_the_verdict_is_refused(late):
    g = grouped_gate(extra=[verdict_ev(), dict(late, ts="2026-11-13T10:40:00+00:00")])
    with pytest.raises(r5_record.BuildRefused) as caught:
        r5_record.build(g)
    assert caught.value.reason == "round_after_verdict"


def test_a_drop_before_the_verdict_is_kept():
    g = grouped_gate(extra=[dropped_ev(ts="10:20"), verdict_ev()])
    out = r5_record.build(g)
    assert [d["bead"] for d in out["dropped"]] == ["opensrm-fx.3"]
    assert out["verdict"]["state"] == "CLEAN"


# validate over a record, the shape cúramóir or a hand edit could hand it.
VALIDATE_CASES = [
    ("members empty", lambda o: o.update(members=[]), "members: not a non-empty list"),
    ("batch_size alone", lambda o: o.pop("members"), "members: missing"),
    ("the batch inside members", lambda o: o["members"].append(BATCH), "batch's own id"),
    ("a dropped bead still a member",
     lambda o: o.update(dropped=[{"bead": "opensrm-fx.1", "reason": "r", "reverted_shas": []}],
                        batch_size=dict(SPEC_SIZE, members=4)), "still a member"),
    ("dropped with an extra key",
     lambda o: o.update(dropped=[{"bead": "opensrm-fx.9", "reason": "r", "reverted_shas": [],
                                  "why": "x"}]), "dropped[0]: keys"),
    ("a duplicate member", lambda o: (o["members"].append("opensrm-fx.1"),
                                    o["batch_size"].update(members=4)), "duplicate id"),
    ("dropped not a list", lambda o: o.update(dropped="opensrm-fx.9"), "dropped: not a list"),
    ("a dropped bead that is no id",
     lambda o: o.update(dropped=[{"bead": "fx.9", "reason": "r", "reverted_shas": []}],
                        batch_size=dict(SPEC_SIZE, members=4)), "not an opensrm bead id"),
    ("the batch itself dropped",
     lambda o: o.update(dropped=[{"bead": BATCH, "reason": "r", "reverted_shas": []}],
                        batch_size=dict(SPEC_SIZE, members=4)), "or the batch itself"),
    ("members on several repos",
     lambda o: o["diff_range"].update({"nthlayer-common": {"base": BASE, "head": HEAD0}}),
     "several repos"),
]
assert len(VALIDATE_CASES) >= 10


@pytest.mark.parametrize("mutate, needle", [(m, n) for _, m, n in VALIDATE_CASES],
                         ids=[name for name, _, _ in VALIDATE_CASES])
def test_validate_holds_a_record_to_the_grouped_shape(mutate, needle):
    out = r5_record.build(grouped_gate())
    mutate(out)
    report = r5_record.validate(out)
    assert not report["valid"]
    assert any(needle in e for e in report["errors"]), report["errors"]


@pytest.mark.parametrize("members, lines, noted", [
    (5, 400, False),   # at the cap: grouped-gate.md item 6, "at most"
    (5, 401, True),
    (6, 400, True),
])
def test_the_soft_cap_is_a_note_never_an_error(members, lines, noted):
    ids = [f"opensrm-fx.{i}" for i in range(1, members + 1)]
    out = r5_record.build(_declared(ids, {"members": members, "changed_lines": lines,
                                          "excluded_paths": []}))
    report = r5_record.validate(out)
    assert report["valid"] and report["errors"] == []
    assert any("soft cap" in n for n in report["notes"]) is noted


def test_is_bead_id_follows_the_merge_check_s_form():
    import r5_merge_check
    for value in ("opensrm-thm6", "opensrm-thm6.3", "opensrm-6kqs.20", "opensrm-a.1.2"):
        assert r5_record.is_bead_id(value)
        assert r5_merge_check.BEAD.fullmatch(value)
    for value in ("opensrm-", "opensrm-THM6", "OPENSRM-thm6", "xopensrm-thm6", "opensrm-x.", "opensrm-x.a", "thm6.3",
                  "opensrm-x.1.", 7, None, "opensrm-x\u00b2"):
        assert not r5_record.is_bead_id(value)
        assert not (isinstance(value, str) and r5_merge_check.BEAD.fullmatch(value))


# --- pinned inputs (opensrm-d7ky.2) ------------------------------------------
# The map is the "inputs" object of a gate folder's inputs.json, as
# scripts/eco_gate.py's build writes it: member name -> the full commit SHA its
# detached worktree is at (git rev-parse prints 40 hex).
PINS = {"nthlayer-common": "c" * 40, "opensrm": "d" * 40, "nthlayer": "e" * 40}


def _gate_after_pinned(round0_event: dict, verdict_event: dict) -> dict:
    """The full gate, round 0 first and the verdict last."""
    g = _gate_after(round0_event)
    g["audit_trail"].append(verdict_event)
    return g


def _in_folder(record: dict) -> dict:
    record["gate_folder"] = "/eco/.gates/b1"
    return record


def _pinned_verdict(pins=None) -> dict:
    return verdict_ev(pinned=PINS if pins is None else pins)


def test_the_verdict_names_the_pinned_inputs_in_force():
    built = r5_record.build(_gate_after_pinned(round0(pinned_inputs=PINS), _pinned_verdict()))
    assert built["verdict"]["pinned_inputs"] == PINS
    assert r5_record.validate(built)["valid"], r5_record.validate(built)
    # round 0's map stays in its event: the preflight round's keys are cúramóir's
    assert "pinned_inputs" not in built["rounds"][0]
    assert built["audit_trail"][0]["pinned_inputs"] == PINS


def test_a_verdict_on_inputs_no_event_moved_refuses():
    repinned = dict(PINS, **{"nthlayer-common": "f" * 40})
    record = _gate_after_pinned(round0(pinned_inputs=PINS), _pinned_verdict(repinned))
    assert _refusal(record) == "verdict_inputs_mismatch"
    built = r5_record.build(_gate_after_pinned(round0(pinned_inputs=PINS), _pinned_verdict()))
    built["verdict"]["pinned_inputs"] = repinned
    assert [e for e in r5_record.validate(built)["errors"] if "nthlayer-common" in e]


def test_a_gate_outside_a_folder_needs_no_pinned_inputs():
    built = r5_record.build(_gate_after_pinned(round0(), verdict_ev()))
    assert "pinned_inputs" not in built["verdict"]
    assert r5_record.validate(built)["valid"]


def test_a_folder_gate_with_both_maps_builds():
    built = r5_record.build(_in_folder(_gate_after_pinned(round0(pinned_inputs=PINS),
                                                          _pinned_verdict())))
    assert r5_record.validate(built)["valid"]


def test_a_folder_gate_without_a_verdict_map_refuses():
    record = _in_folder(_gate_after_pinned(round0(pinned_inputs=PINS), verdict_ev()))
    assert _refusal(record) == "verdict_without_pinned_inputs"


@pytest.mark.parametrize("pins", [{}, {"nthlayer-common": "c" * 12},
                                  {"nthlayer-common": "C" * 40}, {"": "c" * 40}, ["c" * 40]],
                         ids=["empty", "short", "upper", "no-name", "list"])
def test_a_malformed_pinned_map_refuses(pins):
    assert _refusal(_gate_after_pinned(round0(pinned_inputs=pins), _pinned_verdict())) \
        == "bad_preflight_event"
    assert _refusal(_gate_after_pinned(round0(pinned_inputs=PINS), _pinned_verdict(pins))) \
        == "bad_verdict_event"


def test_validate_holds_a_folder_record_to_its_pinned_inputs():
    built = r5_record.build(_in_folder(_gate_after_pinned(round0(pinned_inputs=PINS),
                                                          _pinned_verdict())))
    del built["verdict"]["pinned_inputs"]
    assert r5_record.validate(built)["errors"] == [
        "verdict: no pinned_inputs in a gate-folder gate (opensrm-d7ky.2)"]
    built["verdict"]["pinned_inputs"] = {"opensrm": "d" * 39}
    assert r5_record.validate(built)["errors"] == [
        "verdict.pinned_inputs.opensrm: not a full 40-hex lower-case SHA"]


def test_validate_holds_a_record_whose_round_0_carries_the_map():
    # The folder flow is on from round 0's map alone, with no gate_folder in the
    # state (the only way it is on until the skill writes gate_folder, CP3).
    built = r5_record.build(_gate_after_pinned(round0(pinned_inputs=PINS), _pinned_verdict()))
    assert "gate_folder" not in built
    del built["verdict"]["pinned_inputs"]
    assert r5_record.validate(built)["errors"] == [
        "verdict: no pinned_inputs in a gate-folder gate (opensrm-d7ky.2)"]


@pytest.mark.parametrize("folder", [None, 123, ["/eco/.gates/b1"], {"path": "/eco"}, "", "  "],
                         ids=["null", "int", "list", "dict", "empty", "blank"])
def test_a_gate_folder_that_is_not_a_path_refuses(folder):
    # A wrong-typed gate_folder used to switch the folder flow off silently.
    record = dict(_gate_after_pinned(round0(), verdict_ev()), gate_folder=folder)
    assert _refusal(record) == "bad_gate_folder"
    built = r5_record.build(_gate_after_pinned(round0(), verdict_ev()))
    built["gate_folder"] = folder
    # Present, it still turns the folder flow on: a bad value fails closed.
    assert r5_record.validate(built)["errors"] == [
        "verdict: no pinned_inputs in a gate-folder gate (opensrm-d7ky.2)",
        f"gate_folder must be a non-empty string, got {folder!r}"]


# --- repins (opensrm-d7ky.12) ------------------------------------------------
# docs/superpowers/decisions/gate-folders.md "Recording a repin": the two events
# and the rules the trail is held to. ``from`` and ``to`` are what
# ``eco_gate.py repin`` writes in inputs.json's history; a re-run carries
# round 0's own fields.
MOVED = "f" * 40
REPINNED = dict(PINS, **{"nthlayer-common": MOVED})
REPIN = ev("08:30", "input_repinned",
           **{"member": "nthlayer-common", "from": PINS["nthlayer-common"], "to": MOVED})


def _rerun(ts: str = "08:40", pins=None, **changed) -> dict:
    fields = dict(round0(pinned_inputs=REPINNED if pins is None else pins),
                  head=FIX1_FULL, event="round0_rerun", started=ev(ts, "x")["ts"])
    return {**fields, "ts": ev(ts, "x")["ts"], **changed}


RERUN = _rerun()
RED_STEP = {"name": "suite", "argv": ["pytest", "-q"], "exit": 1, "duration_s": 1.0,
            "output_tail": "1 failed\n", "output_bytes": 9}
RED_RERUN = _rerun("08:35", steps=[RED_STEP], verdict="PREFLIGHT_FAILED")


def _repinned(*events, verdict=None, at: str = "advisory") -> dict:
    """The full folder gate with ``events`` after the blocking passes, before
    the first advisory dispatch (or, ``at`` "end", after the last review)."""
    record = _in_folder(_gate_after_pinned(round0(pinned_inputs=PINS),
                                           verdict or _pinned_verdict(REPINNED)))
    trail = record["audit_trail"]
    if at == "advisory":
        i = next(i for i, e in enumerate(trail)
                 if e["event"] == "reviewer_dispatched" and e["pass"] == "clarity")
    else:
        i = len(trail) - 1
    trail[i:i] = [copy.deepcopy(e) for e in events]
    return record


def _invalid(record: dict) -> list:
    return r5_record.validate(record)["errors"]


@pytest.mark.parametrize("at", ["advisory", "end"])
def test_a_repin_with_a_green_rerun_gives_the_verdict_its_inputs(at):
    record = _repinned(REPIN, RERUN, at=at)
    built = r5_record.build(record)
    assert built["verdict"]["pinned_inputs"] == REPINNED
    assert _invalid(built) == []
    # Neither event is a round: the rounds are those of the gate without them
    # (section 6 v1.19: one preflight round, round 1).
    plain = r5_record.build(_in_folder(_gate_after_pinned(round0(pinned_inputs=PINS),
                                                          _pinned_verdict())))
    assert built["rounds"] == plain["rounds"]
    assert [e["event"] for e in built["audit_trail"]].count("round0_rerun") == 1


def test_two_repins_share_a_rerun_and_the_second_moves_from_the_first():
    again = ev("08:32", "input_repinned",
               **{"member": "nthlayer-common", "from": MOVED, "to": "a" * 40})
    other = ev("08:33", "input_repinned",
               **{"member": "opensrm", "from": PINS["opensrm"], "to": "b" * 40})
    pins = dict(PINS, **{"nthlayer-common": "a" * 40, "opensrm": "b" * 40})
    built = r5_record.build(_repinned(REPIN, again, other, _rerun(pins=pins),
                                      verdict=_pinned_verdict(pins)))
    assert built["verdict"]["pinned_inputs"] == pins and _invalid(built) == []


def test_a_red_rerun_is_fixed_and_run_again():
    built = r5_record.build(_repinned(REPIN, RED_RERUN, RERUN))
    assert built["verdict"]["state"] == "CLEAN" and _invalid(built) == []


def test_a_gate_may_stop_on_a_red_rerun():
    built = r5_record.build(_repinned(
        REPIN, RED_RERUN, at="end",
        verdict=verdict_ev(state_="ESCALATED", pinned=REPINNED)))
    assert built["verdict"]["state"] == "ESCALATED" and _invalid(built) == []


@pytest.mark.parametrize("events,at", [
    ((REPIN,), "advisory"), ((REPIN, RED_RERUN), "advisory"),  # a reviewer is dispatched
    ((REPIN,), "end"), ((REPIN, RED_RERUN), "end"),            # a CLEAN verdict
    ((REPIN, RERUN, ev("08:45", "input_repinned", **{
        "member": "nthlayer-common", "from": MOVED, "to": PINS["nthlayer-common"]})), "advisory"),
])
def test_nothing_goes_on_until_a_rerun_is_green(events, at):
    assert _refusal(_repinned(*events, at=at)) == "repin_unverified"


@pytest.mark.parametrize("changed", [
    {"member": "nthlayer-core"}, {"member": None}, {"member": ["opensrm"]},
    {"from": "9" * 40}, {"from": None},
    {"to": PINS["nthlayer-common"]}, {"to": "f" * 39}, {"to": "F" * 40}, {"to": None},
])
def test_a_repin_that_contradicts_the_inputs_refuses(changed):
    # The re-run and the verdict name what the repin claims, so only the repin
    # itself is wrong.
    event = {**REPIN, **changed}
    member = event["member"] if isinstance(event["member"], str) else "nthlayer-common"
    pins = dict(PINS, **{member: event["to"]})
    assert _refusal(_repinned(event, _rerun(pins=pins), verdict=_pinned_verdict(pins))) \
        == "bad_repin"


@pytest.mark.parametrize("rerun", [
    _rerun(pins=PINS), _rerun(pinned_inputs=None), _rerun(head="3333333"), _rerun(head=None),
    _rerun(steps=[]), _rerun(steps=None), _rerun(steps=[RED_STEP]),  # red, called ok
    _rerun(verdict="PREFLIGHT_FAILED"), _rerun(checks={"available": False}),
    _rerun(findings=None),
    _rerun(pins={"nthlayer-common": MOVED}),        # leaves out inputs in force
    _rerun(pins=dict(REPINNED, extra="a" * 40)),
])
def test_a_malformed_rerun_refuses(rerun):
    assert _refusal(_repinned(REPIN, rerun)) == "bad_repin"


def test_a_rerun_with_no_repin_to_answer_refuses():
    assert _refusal(_repinned(_rerun(pins=PINS), verdict=_pinned_verdict())) == "bad_repin"
    assert _refusal(_repinned(REPIN, RERUN, RERUN)) == "bad_repin"


def test_an_input_does_not_move_under_a_reviewer():
    for events in ((REPIN,), (REPIN, RERUN)):
        record = _repinned(*events)
        trail = record["audit_trail"]
        i = next(i for i, e in enumerate(trail)
                 if e["event"] == "reviewer_dispatched" and e["pass"] == "clarity")
        dispatch = trail.pop(i)
        trail.insert(i - len(events), dispatch)
        assert _refusal(record) == "bad_repin"


def test_an_unavailable_reviewer_no_longer_holds_the_folder():
    # reviewer_unavailable closes a dispatch as a report does (Step 4.3).
    record = _repinned(REPIN, RERUN)
    trail = record["audit_trail"]
    i = trail.index(REPIN)
    clarity = next(e for e in trail if e["event"] == "reviewer_dispatched"
                   and e["pass"] == "clarity")
    trail[i:i] = [{**clarity, "ts": ev("08:21", "x")["ts"]},
                  ev("08:25", "reviewer_unavailable", **{"pass": "clarity", "reason": "stall"})]
    assert _invalid(r5_record.build(record)) == []


def test_a_rerun_does_not_happen_under_a_reviewer():
    # The re-run of an earlier repin, logged with a review in flight: the
    # dispatch itself is refused first, whichever pass it is.
    record = _repinned(REPIN, RERUN)
    trail = record["audit_trail"]
    i = trail.index(RERUN)
    trail[i], trail[i + 1] = trail[i + 1], trail[i]
    assert _refusal(record) == "repin_unverified"


@pytest.mark.parametrize("first", [round0(), None])
def test_a_repin_needs_a_round_0_that_pinned_something(first):
    record = _gate_with(REPIN, RERUN, verdict_ev(pinned=REPINNED))
    if first is not None:
        record["audit_trail"].insert(0, first)
    assert _refusal(record) == "bad_repin"


def test_a_repin_after_a_failed_round_0_refuses():
    failed = round0(pinned_inputs=PINS, steps=[RED_STEP], verdict="PREFLIGHT_FAILED")
    for events in ([REPIN], [RERUN]):
        assert _refusal(state([failed, *events], [])) == "round_after_preflight_failed"


@pytest.mark.parametrize("event", [REPIN, RERUN])
def test_a_repin_after_the_verdict_refuses(event):
    record = _repinned(REPIN, RERUN)
    record["audit_trail"].append(event)
    assert _refusal(record) == "round_after_verdict"


def test_a_repin_with_no_verdict_yet_is_still_checked():
    record = _repinned(REPIN | {"from": "9" * 40})
    record["audit_trail"].pop()
    assert _refusal(record) == "bad_repin"


def test_validate_holds_a_built_record_to_its_repins():
    built = r5_record.build(_repinned(REPIN, RERUN))
    named = copy.deepcopy(built)
    named["verdict"]["pinned_inputs"] = PINS
    assert _invalid(named) == [
        f"verdict.pinned_inputs: nthlayer-common: {PINS['nthlayer-common']} vs {MOVED} in force"]
    red = copy.deepcopy(built)
    red["audit_trail"][red["audit_trail"].index(RERUN)] = RED_RERUN
    assert any("repin_unverified" in e for e in _invalid(red)), _invalid(red)
    end = r5_record.build(_repinned(REPIN, RERUN, at="end"))
    end["audit_trail"].remove(RERUN)
    assert _invalid(end) == [f"verdict.state: CLEAN after the repin at {REPIN['ts']}, with no "
                            "green round0_rerun"]


def test_validate_reads_the_repins_of_a_record_with_no_verdict():
    record = _repinned(REPIN, RERUN)
    record["audit_trail"].pop()
    built = r5_record.build(record)
    assert built["verdict"] is None and _invalid(built) == []
    built["audit_trail"].remove(REPIN)
    assert [e for e in _invalid(built) if "bad_repin" in e]


def test_validate_leaves_a_damaged_trail_to_build():
    built = r5_record.build(_repinned(REPIN, RERUN))
    built["audit_trail"].insert(3, "not an event")
    assert isinstance(_invalid(built), list)
    assert _refusal(built) == "bad_event"


@pytest.mark.parametrize("change,want", [
    ({}, "ok"), ({"steps": [RED_STEP]}, "PREFLIGHT_FAILED"),
    ({"steps": [RED_STEP, RERUN["steps"][0]]}, "PREFLIGHT_FAILED"),
    ({"checks": {"available": False}}, "PREFLIGHT_FAILED"),
    ({"findings": [finding("provenance")]}, "PREFLIGHT_FAILED"),
    ({"steps": []}, "PREFLIGHT_FAILED"), ({"checks": None}, "PREFLIGHT_FAILED"),
])
def test_round0_verdict_is_what_the_event_check_accepts(change, want):
    event = {**_rerun(), **change}
    del event["verdict"]
    assert r5_record.round0_verdict(event) == want


# A repin's own commits (the skill: a floor bump is committed first; a red
# re-run is fixed, committed and run again). HEAD0 is the range's head.
def _before_the_first_review(*events, verdict=None) -> dict:
    """The folder gate, reviewed clean on FIX1, with ``events`` between round 0
    and its first dispatch."""
    trail = [round0(pinned_inputs=PINS), *events]
    if verdict is None:
        for i, name in enumerate(("correctness", "edge-cases", "provenance")):
            trail += [ev(f"1{i}:00", "reviewer_dispatched", **{"pass": name}),
                      received(f"1{i}:30", name, 1, [])]
    trail.append(verdict or _pinned_verdict(REPINNED))
    done = [] if verdict else [(n, 0) for n in ("correctness", "edge-cases", "provenance")]
    return _in_folder(state(trail, done))


def _repin_commit(ts: str, sha: str = FIX1) -> dict:
    return ev(ts, "commit_made", sha=sha, repo="nthlayer")


@pytest.mark.parametrize("events", [
    [_repin_commit("01:00"), REPIN, RERUN],  # a floor bump
    [REPIN, _rerun("08:35", head=HEAD0_FULL, steps=[RED_STEP], verdict="PREFLIGHT_FAILED"),
     _repin_commit("08:36"), RERUN],  # a fix for the red re-run
])
def test_a_repin_commit_before_the_first_review_moves_the_gate_s_head(events):
    built = r5_record.build(_before_the_first_review(*events))
    assert built["verdict"]["head_sha"] == FIX1_FULL and _invalid(built) == []
    assert [(r["kind"], r["head"]) for r in built["rounds"]] == [
        ("preflight", HEAD0), ("review", FIX1), ("review", FIX1), ("review", FIX1)]


def test_a_gate_that_stops_on_its_repin_ends_at_the_repin_s_repin_commit():
    stop = verdict_ev("09:00", "ESCALATED", pinned=REPINNED)
    built = r5_record.build(_before_the_first_review(_repin_commit("01:00"), REPIN, RED_RERUN,
                                                     verdict=stop))
    assert built["head"] == FIX1 and _invalid(built) == []


def test_without_a_repin_a_commit_before_the_first_review_moves_no_head():
    # As before opensrm-d7ky.12: such a commit is the implementation's.
    record = _before_the_first_review(_repin_commit("01:00"))
    record["audit_trail"][-1] = _pinned_verdict()
    assert _refusal(record) == "verdict_head_mismatch"


@pytest.mark.parametrize("events", [
    [REPIN, RERUN],                                        # its commit was never logged
    [_repin_commit("01:00"), REPIN, _rerun(head=HEAD0_FULL)],    # the head before the commit
    [_repin_commit("01:00"), REPIN, _rerun(head="9" * 40)],      # another repository's
])
def test_a_rerun_on_another_head_than_the_gate_s_refuses(events):
    assert _refusal(_before_the_first_review(*events)) == "bad_repin"


@pytest.mark.parametrize("head", [None, 5, ""])
def test_a_rerun_with_no_readable_head_refuses(head):
    assert _refusal(_before_the_first_review(REPIN, _rerun(head=head))) == "bad_repin"


def test_a_fix_after_a_repin_s_commit_ends_the_gate_on_the_fix():
    fix = "9" * 40
    found = finding("correctness")
    stop = verdict_ev("12:00", "ESCALATED", head=fix, pinned=REPINNED)
    built = r5_record.build(_before_the_first_review(
        _repin_commit("01:00"), REPIN, RERUN,
        ev("10:00", "reviewer_dispatched", **{"pass": "correctness"}),
        received("10:30", "correctness", 1, [found]),
        ev("10:40", "fixes_applied", **{"pass": "correctness",
                                        "statuses": {found["fingerprint"]: "fixed"}}),
        _repin_commit("10:50", fix), verdict=stop))
    assert built["head"] == fix and built["verdict"]["head_sha"] == fix


def test_a_commit_while_a_reviewer_is_out_moves_no_head():
    # The reviewer read the head before it, so a verdict on it is refused.
    record = _before_the_first_review(REPIN, _rerun(head=HEAD0_FULL))
    trail = record["audit_trail"]
    trail.insert(trail.index(next(e for e in trail if e["event"] == "findings_received")),
                 _repin_commit("10:10"))
    assert _refusal(record) == "verdict_head_mismatch"


def test_a_commit_event_that_names_no_commit_leaves_the_head():
    stop = verdict_ev("09:00", "ESCALATED", head=HEAD0_FULL, pinned=REPINNED)
    built = r5_record.build(_before_the_first_review(
        ev("01:00", "commit_made", repo="nthlayer"), REPIN, _rerun(head=HEAD0_FULL),
        verdict=stop))
    assert built["head"] == HEAD0


def test_a_rerun_in_a_gate_whose_range_names_no_commit_builds():
    # diff_range may hold "HEAD" (_sha_or_none), so there is no head to compare
    # the re-run's with; the gate then ends at round 0's.
    record = _before_the_first_review(REPIN, _rerun(head=HEAD0_FULL))
    (span,) = record["diff_range"].values()
    span["head"] = "HEAD"
    record["audit_trail"][-1] = verdict_ev(head=HEAD0_FULL, pinned=REPINNED)
    assert r5_record.build(record)["verdict"]["head_sha"] == HEAD0_FULL


@pytest.mark.parametrize("started", [
    ev("08:29", "x")["ts"],         # round 0's results, or any from before the move
    None, 5, "garbage", "2026-11-13", "2026-11-13T10:08:40",  # no aware timestamp
])
def test_a_rerun_that_did_not_start_after_the_repin_refuses(started):
    assert _refusal(_repinned(REPIN, dict(RERUN, started=started))) == "bad_repin"


def test_a_rerun_is_timed_against_the_repin_it_answers():
    other = ev("08:50", "input_repinned",
               **{"member": "opensrm", "from": PINS["opensrm"], "to": "a" * 40})
    pins = dict(REPINNED, opensrm="a" * 40)
    late = _rerun("08:55", pins=pins)
    events = (REPIN, RERUN, other)
    verdict = _pinned_verdict(pins)
    assert _invalid(r5_record.build(_repinned(*events, late, verdict=verdict))) == []
    stale = dict(late, started=RERUN["started"])
    assert _refusal(_repinned(*events, stale, verdict=verdict)) == "bad_repin"


def test_a_repin_with_no_readable_time_cannot_be_answered():
    assert _refusal(_repinned(dict(REPIN, ts="soon"), RERUN)) == "bad_repin"


@pytest.mark.parametrize("trail", [None, "x", 5])
def test_validate_leaves_a_trail_that_is_not_a_list_to_build(trail):
    # As before opensrm-d7ky.12: with no events there is no repin to check.
    built = dict(r5_record.build(_repinned(REPIN, RERUN)), audit_trail=trail)
    assert _invalid(built) == []
    assert _refusal(built) == "no_audit_trail"


@pytest.mark.parametrize("started,ok", [("08:31", False), ("08:32", True)])
def test_a_rerun_after_two_repins_in_a_row_answers_the_last(started, ok):
    second = ev("08:32", "input_repinned",
                **{"member": "opensrm", "from": PINS["opensrm"], "to": "a" * 40})
    pins = dict(REPINNED, opensrm="a" * 40)
    record = _repinned(REPIN, second, _rerun(pins=pins, started=ev(started, "x")["ts"]),
                       verdict=_pinned_verdict(pins))
    if ok:
        assert _invalid(r5_record.build(record)) == []
    else:
        assert _refusal(record) == "bad_repin"


@pytest.mark.parametrize("state_", ["CLEAN", "ESCALATED"])
@pytest.mark.parametrize("pins", [
    PINS, dict(REPINNED, opensrm="a" * 40),
    {"nthlayer-common": MOVED}, dict(REPINNED, extra="a" * 40),  # one left out, one added
])
def test_any_verdict_names_the_inputs_in_force(state_, pins):
    record = _repinned(REPIN, RERUN, verdict=verdict_ev(state_=state_, pinned=REPINNED))
    built = r5_record.build(record)
    assert _invalid(built) == []
    built["verdict"]["pinned_inputs"] = pins
    assert [e for e in _invalid(built) if "in force" in e]
    record["audit_trail"][-1] = verdict_ev(state_=state_, pinned=pins)
    assert _refusal(record) == "verdict_inputs_mismatch"


@pytest.mark.parametrize("answered,out", [("clarity", "excellence"), ("excellence", "clarity")])
def test_one_answer_does_not_free_the_folder_of_the_other_reviewer(answered, out):
    record = _repinned(REPIN, RERUN)
    trail = record["audit_trail"]
    i = trail.index(REPIN)
    trail[i:i] = [ev("08:21", "reviewer_dispatched", **{"pass": "clarity"}),
                  ev("08:22", "reviewer_dispatched", **{"pass": "excellence"}),
                  ev("08:25", "reviewer_unavailable", **{"pass": answered, "reason": "stall"})]
    with pytest.raises(r5_record.BuildRefused, match=f"in flight .{out}"):
        r5_record.build(record)


def test_a_rerun_after_reviews_is_on_the_gate_s_head_too():
    assert _refusal(_repinned(REPIN, _rerun(head=HEAD0_FULL))) == "bad_repin"


@pytest.mark.parametrize("commits", [
    [_repin_commit("01:00", "9" * 40), _repin_commit("01:10")],
    [ev("01:00", "commit_made", shas=["9" * 40, FIX1], repo="nthlayer")],
])
def test_the_last_commit_before_the_first_review_is_the_head(commits):
    stop = verdict_ev("09:00", "ESCALATED", pinned=REPINNED)
    built = r5_record.build(_before_the_first_review(*commits, REPIN, RERUN, verdict=stop))
    assert built["head"] == FIX1 and _invalid(built) == []
