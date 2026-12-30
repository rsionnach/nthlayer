#!/usr/bin/env python3
"""Derive and validate the R5 round record [opensrm-6kqs.4, R5-R48].

The shape is "Round record" in section 6 of
docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md, which cúramóir
owns. ``r5-state.json`` keeps every existing top-level field; this adds
``bead``, ``repo``, ``branch``, ``base``, ``head`` and ``rounds[]``.

``rounds[]`` is DERIVED from ``audit_trail`` (opensrm-6kqs.4), never
written by hand: the supervisor appends events, this script turns them into
rounds, so the two cannot drift apart. ``build`` never edits its input, is
deterministic and replaces only the keys it derives, so a later rename in the
shape is a re-derivation over the whole archive, not a migration.

    r5_record.py build <state.json>       derived record on stdout
    r5_record.py validate <record.json>   report on stdout
    r5_record.py sweep <dir>              build + validate every archive in <dir>
    r5_record.py check <record|verdict.json> (--repo <path> [--ref <rev>] | --tree <sha>)
                                          the verdict check (opensrm-6kqs.6)
    r5_record.py archive <state.json> --root <ecosystem root>
                                          Final step 3a in one step (opensrm-edix)
    r5_record.py step <name> [--cwd <dir>] -- <argv...>
                                          run one round-0 tool, print its step
                                          (opensrm-6kqs.21)

Exit codes: 0 ok; 2 the record cannot be derived (``build``, with a named
reason) or does not match the shape (``validate``); 1 usage or unreadable file.
``sweep`` exits 0 when every ``r5-state-*-completed.json`` in the directory
either builds into a valid record or refuses with a reason in ``REFUSALS``,
and 2 when any built record fails ``validate`` or no archive is found: it is
the re-derivation over the whole archive a change in the shape needs.
``archive`` builds, refuses a state that is not finished or a record with no
rounds, validates, writes ``<root>/.claude/r5-state-<id>-completed.json``
(else ``-<repo>-``) without overwriting, then removes the state file and
prints the archive's path (a re-run that finds its own record there only
removes the state file): exit 0; 2 refused (nothing changed); 1 usage or
unreadable. A ``completed_passes`` entry with no string ``name`` is refused
(``summary_without_name``), not skipped: five archives keyed it ``pass`` and
passed every check (opensrm-edix).

Field rules (opensrm-6kqs.4):

- ``model``, ``tier``, ``tokens_in``, ``tokens_out`` and ``duration_s`` are
  null when unmeasured, never 0. ``duration_s`` comes from the dispatch and
  receipt timestamps when both carry a time of day. ``tokens_total`` (erratum
  E1, an addition to section 6) holds the Agent result's total.
- the top-level ``repo``, ``base`` and ``head`` are filled from
  ``diff_range`` only when it names one repo; otherwise they are null and
  ``diff_range`` stays the source.
- ``lenses`` keys use the schema's spelling (``edge_cases``).

Records written before the parser (6kqs.3) hold severity counts, not
findings. Their lens entries carry ``null`` for ``findings`` and the other
parser lists: not recorded, as opposed to ``[]``, none found.

Round kinds. A lens's first answered reviewer in the gate is a ``review``
round and each later one a ``verify`` round (r5-supervise Step 8 re-dispatches
only in verify mode; a ``mode`` on the dispatch is not read, since no step
writes one that differs). ``fixes_applied`` or ``fix_dispatched`` opens a ``fix`` round, and so
does a ``commit_made`` after a review with neither (older supervisors logged
only the commit); the ``commit_made`` events before the next dispatch are its
commits, and the round's head is the last of them. A ``reviewer_dispatched``
for a lens whose last dispatch is unanswered is a re-send (opensrm-6kqs.14).
The earlier dispatch was REFUSED by the hook, so no reviewer ran and the
re-send replaces it, when:

- ``event``: in a record started before ``STEP3_CUTOFF``, a
  ``reviewer_dispatch_blocked`` for that pass, or naming no pass, lies between
  the two (r5-supervise Step 3); or
- ``table``: the dispatch is a row of ``KNOWN_REFUSED``, history only.

From ``STEP3_CUTOFF`` on, ``reviewer_dispatch_blocked`` never marks an
already-logged dispatch refused (opensrm-6kqs.14): r5-supervise Step 3 logs
``reviewer_dispatched`` only after the launch returns, so a logged dispatch
ran, and the block records a launch that never happened, typically the
refused re-send of a stalled reviewer. A pending dispatch, then
``reviewer_dispatch_blocked``, then a re-send is therefore a STALL (the stall round below). Step 3 has the supervisor log
``reviewer_unavailable`` (reason ``stall``) before re-sending a stalled
reviewer, which closes the round as UNAVAILABLE and clears the hook's window.

``supervisor_blocked`` is not a refusal signal: it means the run paused for
the user, and wo62-4-2 logs one after a real stall ("two consecutive reviewer
stalls", escalated to the user) that was then re-sent. Before ``STEP3_CUTOFF``,
a re-sent dispatch that neither rule refuses is a stall. From the cutoff on, a
hook refusal leaves no ``reviewer_dispatched`` behind, so a
``supervisor_blocked`` between a dispatch and its re-send with no
``reviewer_dispatch_blocked`` is ambiguous and ``build`` refuses the record
(``blocked_resend_ambiguous``): it may stand in for a mislabelled hook refusal.
A ``reviewer_dispatch_blocked`` beside it settles that the pause was a real
pause and the refusal was logged as one; the logged dispatch ran either way,
so that gap is a stall. A stall is only ever a dispatch with no
receipt before its re-send, never inferred from ``supervisor_blocked``. The
earlier reviewer ran and stalled: it is a round of its own, lens status
``UNAVAILABLE`` with null parser lists, whose mode follows the order rule (it
is not the lens's first review), started at the stalled dispatch and ended at
the re-send. Its ``duration_s`` is null: the span to the re-send is how long
the supervisor waited, not a measurement of the reviewer, which may have
stopped long before (null when unmeasured, above). ``merge`` and
``mutations`` are Phase B's and bead 10's: this script writes neither.

Round 0 (opensrm-6kqs.5, R5-R1; shape opensrm-6kqs.20). Before the first
reviewer, r5-supervise runs its deterministic steps (lint, the type check, the
full suite) and ``scripts/r5_provenance_checks.py`` (R5-R33), and appends ONE
event:

    {"ts": "<iso8601>", "event": "round0_completed", "head": "<sha>",
     "started": "<iso8601, optional>",
     "steps": [{"name": "<str>", "argv": ["<str>", ...], "exit": <int>|null,
                "duration_s": <number >= 0>, "output_tail": "<str, last 4000 chars>",
                "output_bytes": <int >= 0>}, ...],
     "checks": {"available": true|false},
     "findings": [<section 6 Finding, lens provenance>, ...],
     "verdict": "ok" | "PREFLIGHT_FAILED"}

``steps`` is non-empty and each step is exactly cúramóir's
``PREFLIGHT_STEP_KEYS`` under its rules (``curamoir/gate/record.py``
``_preflight``): ``exit`` null when the step was killed or never started.
``checks.available`` is false when ``r5_provenance_checks.py`` exited 1 (a
check could not run). ``verdict`` is ``PREFLIGHT_FAILED`` exactly when a step's
exit is not 0 (null counts), there is a finding, or the checks were
unavailable.

It derives a ``preflight`` round, round 1, in the shape of spec section 6
v1.16 and cúramóir's own writer (``gate/rounds.py``), as Rob ruled on
2026-11-30:

    {"n": 1, "kind": "preflight", "head", "started", "ended",
     "lenses": {"provenance": {"model": null, "status": "ok" | "UNAVAILABLE",
                               "findings": [...]}},
     "preflight": {"steps": [...]}}

The R5-R33 hits sit under ``lenses.provenance`` with ``model`` null (no model
ran), its status UNAVAILABLE when the checks were. ``preflight`` carries only
``steps``. The round has no verdict field of its own. Each finding keeps
only section 6's Finding keys (``FINDING_KEYS``, cúramóir's list), as
cúramóir would store it; ``r5_provenance_checks`` adds ``check``, which the
event in ``audit_trail`` keeps.

Events written before opensrm-6kqs.20 (the archives since 6kqs.5) carry
``"results": {<name>: {"ok": bool, "command": str|null, "output_tail":
str|null}}`` in place of ``steps`` and ``checks``. They derive the same
``lenses.provenance`` entry and NO ``preflight`` object. Its status is
UNAVAILABLE when ``results.provenance_checks`` exists, is not ok and the
event has no finding, and ok otherwise. That result is ok only on exit 0, so
a not-ok result with no finding can only be exit 1 (checks that could not
run). A not-ok result with findings is usually exit 2 (hits), but exit 1
with some hits looks the same and is recorded ok: its findings fail round 0
regardless. The findings are kept as logged, cut to ``FINDING_KEYS``. An old
result has no argv, exit, duration or byte count, and nothing unmeasured is
invented. Their verdict is checked as before: ``PREFLIGHT_FAILED`` exactly
when a result is not ok or there is a finding. An event with both ``steps``
and ``results``, or neither, is malformed.

``build`` refuses an event whose verdict disagrees with its steps, checks and
findings (or results and findings) (``preflight_verdict_mismatch``), one that
is not the first round (``preflight_not_first``), a malformed one
(``bad_preflight_event``), and any round after a failed round 0
(``round_after_preflight_failed``). A failed round 0 is a complete record of a
gate that stopped: it builds and validates with that single round. Archives
written before bead 5 hold no such event, so their rounds are unchanged.

Whether round 0 failed. ``build`` takes it from the event's verdict, once that
verdict has been checked against the event. ``validate`` has only the round,
so ``round0_failed`` reads it from there: true when the provenance entry has a
finding or is UNAVAILABLE, or a step's exit is not 0; false when none of that
holds and the round carries ``preflight.steps``; and None (unknown) for an
old-shape round that shows no failure, since a failed lint or suite left no
trace in the round. For an unknown round the record's top-level verdict
decides: round 0 failed when it is ``PREFLIGHT_FAILED``. Where the round does
decide, a top-level verdict must agree with it (``PREFLIGHT_FAILED`` exactly
when round 0 failed); either way, no round may follow a failed round 0.

Verdict (opensrm-6kqs.6, R5-R49). The supervisor logs ONE event last, once
the gate's outcome is settled, with the tree of the commit the gate ended on:

    {"ts": "<iso8601>", "event": "verdict_recorded",
     "state": "CLEAN" | "ESCALATED" | "PREFLIGHT_FAILED" | "BUDGET",
     "tree_sha": "<git rev-parse <head>^{tree}, 40 hex>", "head_sha": "<40 hex>"}

``build`` turns it into the record's ``verdict``, ``{state, tree_sha,
head_sha, at}`` (``at`` is the event's ts), and the record's top-level
``verdict`` is null when no event was logged (every archive before bead 6).
It refuses a malformed event (``bad_verdict_event``), a second one
(``second_verdict``), one on a gate over several repos, which has no one tree
(``verdict_on_multi_repo``), a state that disagrees with round 0
(``verdict_state_mismatch``: PREFLIGHT_FAILED exactly when round 0 failed), a
``head_sha`` that is not the commit the gate ended on
(``verdict_head_mismatch``), and a round 0, dispatch, receipt, fix or commit
after it (``round_after_verdict``): a verdict holds for the tree it names, so
nothing that changes or reviews the tree may follow it.

Pinned inputs (opensrm-d7ky.2; decision ``gate-folders.md``). A gate run in a
gate folder (``scripts/eco_gate.py``) names the commit of every member it read:
``round0_completed`` and ``verdict_recorded`` may carry
``"pinned_inputs": {"<member>": "<40-hex commit>", ...}``, the ``inputs`` of
the folder's ``inputs.json`` when the event was logged. The verdict's becomes
the record's ``verdict.pinned_inputs``; round 0's stays in its event, since a
preflight round's keys are cúramóir's closed set. The two differ only after a
repin (below): the verdict names the inputs in force when it is recorded, and
one that names others refuses (``verdict_inputs_mismatch``). The folder flow is on when round 0 carries ``pinned_inputs`` or
the state names its ``gate_folder``; then a verdict without them refuses
(``verdict_without_pinned_inputs``), and so does a ``gate_folder`` state whose
round 0 lacks them (``round0_without_pinned_inputs``). A malformed map is
``bad_preflight_event`` or ``bad_verdict_event``. The name is not spec section
6's ``verdict.inputs`` (R5-R75), which maps names to digests, is optional and
never refuses: these are commits, and in the folder flow they are required.

Repins (opensrm-d7ky.12; decision ``gate-folders.md`` "Recording a repin"). A
mid-gate release of an input moves its worktree and runs round 0 again. Both
are audit events and neither is a round: a record has one preflight round,
round 1 (spec section 6 v1.19), so the re-run stays in ``audit_trail``, as the
merge queue's round 0 stays in ``merge_verified``.

    {"ts", "event": "input_repinned", "member": "<name>",
     "from": "<40-hex commit>", "to": "<40-hex commit>"}
    {"ts", "event": "round0_rerun", "head": "<40 hex>", "pinned_inputs": {...},
     "started", "steps", "checks", "findings", "verdict": as round0_completed's}

``from`` is the commit in force for that member. A re-run names every input in
force, ``started`` at or after the repin it answers, and its ``head`` is the
gate's, as the logged commits moved it. In a gate with a repin that includes a
commit before the first review (a floor bump made for the repin), which
otherwise is no part of the rounds. ``build`` and ``validate`` hold the trail
to three rules. No input moves, and round 0 does not re-run, while a reviewer
is in flight (it reads the folder). After a repin, no reviewer is dispatched until a re-run is
green (``repin_unverified``); a red one is fixed and run again, or the gate
stops. A CLEAN verdict needs the same; any other state may stop there. A
malformed or misplaced event is ``bad_repin``.

``check`` is section 6's verdict check, for ``bd close`` and the merge check
(``scripts/r5_merge_check.py``): it passes when the verdict is CLEAN and its
``tree_sha`` equals the tree given (``--tree``) or the tree of ``--ref``
(default HEAD) in ``--repo``. It reads a state file or built record (built
afresh, so the verdict is always derived) or a bare verdict object, which
epic-executor writes as ``verdict.json`` since it keeps no state file. Exit 0
passes; 2 refuses, with a reason from ``CHECK_REFUSALS`` naming the state or
both trees; 1 means it could not run (git cannot name the tree, an unreadable
file), which is never a pass.

A grouped gate (opensrm-thm6.3; spec section 6 v1.20, decision
``docs/superpowers/decisions/grouped-gate.md``) gates several beads in one
repository under a batch bead, whose id stays ``bead``. Its pre-flight logs one
``batch_declared`` event, ``{members, batch_size}``, before round 0, and a
member reverted out of the batch logs ``member_dropped``, ``{bead, reason,
reverted_shas}``, before the verdict. ``build`` derives three optional
top-level fields from them: ``members`` (the declared members less the dropped
ones), ``batch_size`` as declared, and ``dropped``. A record with no
``batch_declared`` is a single-bead gate and gets none of the three; one that
carries them with no event is refused (``batch_fields_without_event``), and a
malformed, misplaced or contradictory batch event is refused
(``bad_batch_event``). ``validate`` checks the same shape, and notes a batch over
the soft cap (``SOFT_CAP``), which never refuses.

Standard library only, Python 3.9 compatible, like the other gate scripts.
"""

from __future__ import annotations

import copy
import datetime
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r5_findings import LENSES, SEVERITIES, schema_lens  # noqa: E402  (sibling script)

KINDS = ("preflight", "review", "fix", "verify")
MODES = ("review", "verify")
LENS_STATUSES = ("ok", "UNAVAILABLE", "skipped")
# r5-supervise Step 5's fixer statuses, plus Phase B bead 3's superseded.
FIX_STATUSES = ("fixed", "fixed_in_passing", "superseded", "could_not_fix", "disputed")
# Who ruled on a disputed finding (opensrm-ra58; spec section 6 v1.21): a person
# (Rob answering a design question) or the supervisor itself, A1 section 4.2's
# actor values. Optional: a record before v1.21 names no one.
DISPUTE_ACTORS = ("human", "service")
VERDICT_STATES = ("CLEAN", "ESCALATED", "PREFLIGHT_FAILED", "BUDGET")
# The parser's lists on a lens entry (section 6), in the shape's order.
PARSER_LISTS = ("findings", "closures", "closure_rejected", "unaccounted",
                "downgrades_refused", "prose_unfiled")
MEASURED = ("model", "tier", "tokens_in", "tokens_out", "tokens_total", "duration_s")
DERIVED_KEYS = ("bead", "repo", "branch", "base", "head", "rounds", "verdict")

# The audit events that make rounds. Every other event (preflight drift,
# tests, decisions, notes...) is informational and ignored here.
DISPATCH = "reviewer_dispatched"
RECEIPTS = ("findings_received", "advisory_pass_completed")
# A report the parser refused (exit 2, R5-R9): a round whose lens status is
# UNAVAILABLE, with no parser output. r5-supervise re-dispatches the same
# brief once, so the retry keeps the refused round's mode.
UNAVAILABLE = "reviewer_unavailable"
# The parallel-block hook refused a launch (r5-supervise Step 3). Before
# STEP3_CUTOFF a dispatch was logged before its launch, so a re-send after one
# replaces the refused dispatch. From the cutoff on a refused launch logs no
# dispatch, so one after a logged dispatch never refuses it: that dispatch ran,
# and its re-send is a stall (opensrm-6kqs.14). A re-send after none follows a
# reviewer that ran and stalled, a round of its own (unless KNOWN_REFUSED lists it).
BLOCK = "reviewer_dispatch_blocked"
# The run paused for the user. Not a refusal signal (opensrm-6kqs.14): from
# STEP3_CUTOFF on, one between a dispatch and its re-send is ambiguous.
PAUSED = "supervisor_blocked"
# When r5-supervise Step 3 started requiring reviewer_dispatched to be logged
# after the launch, so that a hook refusal leaves no dispatch event behind.
STEP3_CUTOFF = "2026-11-13T22:06:05+00:00"
# Archived dispatches the hook refused, keyed by (bead, schema lens, the
# dispatch's ts exactly as logged). The one table of them: r5_baseline.py reads
# it too, by import (opensrm-6kqs.16; it was two tables, this one and
# r5_baseline's BLOCKED_DISPATCHES, which had drifted apart). HISTORY ONLY: no
# row for a record started at or after STEP3_CUTOFF, no row whose own ts is at
# or after it, and each row must match a re-sent dispatch in the record of its
# bead whose audit trail spans its ts; ``build`` refuses the record otherwise
# (table_row_after_cutoff, table_row_unmatched), and r5_baseline refuses a row
# that matches no reviewer_dispatched in that record, so a mistyped key cannot
# silently turn a stall into a refusal. Each row says why it was a hook refusal
# and where that is shown.
#
# Which consumer needs which row. ``build`` needs a row only where its event
# rule cannot see the refusal: the run logged supervisor_blocked, not
# reviewer_dispatch_blocked (6kqs.4, wo62.4.1). r5_baseline needs a row for a
# record with no rounds[], which it counts from audit_trail's
# reviewer_dispatched events and so cannot tell a refusal from a stall (ir5m,
# wo62.4.1); for a record with rounds[] (6kqs.4) it counts from the rounds,
# which ``build`` derived with this table. So ir5m's row is redundant for
# ``build``: its archive logs reviewer_dispatch_blocked at 21:33:50Z, between
# the dispatch and its re-send at 21:34:23Z, in a record started (21:12:26Z)
# before STEP3_CUTOFF, so the event rule already refuses it, and the row only
# confirms that (it matches; refused_dispatches still names the event rule,
# which takes precedence). And 6kqs.4's row is redundant for r5_baseline's
# counts, its archive carrying rounds[]. Sharing the table therefore changes
# r5_baseline's --json output in one field only: 6kqs.4's record now lists the
# row in ``table_hits``, because the audit-trail scan matches it (as it must:
# a row inside a record's span that the scan does not hit is refused as a
# typo). No count, step or severity changes; r5_record's sweep is unchanged.
KNOWN_REFUSED = {
    ("opensrm-ir5m", "correctness", "2026-10-02T21:32:57Z"): {
        "reason": "the supervisor's own bookkeeping (reviewer_dispatched logged before "
                  "launch) tripped the parallel-block hook; no reviewer ran",
        "evidence": "archive r5-state-ir5m-completed.json, reviewer_dispatch_blocked at "
                    "2026-10-02T21:33:50Z; iteration 2 re-dispatched at 21:34:23Z "
                    "(formerly r5_baseline.BLOCKED_DISPATCHES, opensrm-6kqs.1 R5 "
                    "correctness pass)",
    },
    ("opensrm-6kqs.4", "correctness", "2026-11-13T21:07:15+00:00"): {
        "reason": "reviewer_dispatched logged before launch; the parallel-block hook "
                  "refused the Agent call; no reviewer ran",
        "evidence": "archive r5-state-6kqs.4-completed.json, supervisor_blocked at "
                    "2026-11-13T21:07:46+00:00 (its reason states the refusal)",
    },
    ("opensrm-wo62.4.1", "correctness", "2026-10-27T17:10:18.968444+00:00"): {
        "reason": "dispatch event logged before launch tripped the parallel-block hook; "
                  "no reviewer ran",
        "evidence": "archive r5-state-wo62-4-1-completed.json, supervisor_blocked note at "
                    "17:10:30.618830; iteration 1 re-dispatched at 17:10:43.138316 "
                    "(found by the opensrm-6kqs.1 R5 correctness pass)",
    },
}
FIX_OPENERS = ("fixes_applied", "fix_dispatched")
ROUND0 = "round0_completed"
PREFLIGHT_VERDICTS = ("ok", "PREFLIGHT_FAILED")
# A round 0 step, as cúramóir's gate/record.py has it (PREFLIGHT_STEP_KEYS,
# PREFLIGHT_TAIL_CHARS; spec section 6 v1.16): every key required.
PREFLIGHT_STEP_KEYS = ("name", "argv", "exit", "duration_s", "output_tail", "output_bytes")
PREFLIGHT_TAIL_CHARS = 4000
# Round 0's one lens entry, as cúramóir's gate/rounds.py writes it: the R5-R33
# hits under lenses.provenance, model null.
PREFLIGHT_LENS = "provenance"
PREFLIGHT_LENS_KEYS = ("model", "status", "findings")
PREFLIGHT_LENS_STATUSES = ("ok", "UNAVAILABLE")
# The keys of a section 6 Finding, as cúramóir's gate/record.py FINDING_KEYS
# lists them. Round 0's findings keep only these in the derived round: cúramóir
# drops any other key when it stores a round, and r5_provenance_checks adds
# one (``check``), which stays in the audit_trail event as logged.
FINDING_KEYS = ("lens", "severity", "path", "start_line", "end_line", "claim", "evidence",
                "fix", "fingerprint", "verification_level", "resolves", "regression", "status")
COMMIT = "commit_made"
# The gate's verdict (opensrm-6kqs.6, R5-R49), logged once, last: the state and
# the tree it holds for. Nothing that changes the tree or reviews it may follow.
VERDICT = "verdict_recorded"
# The members a gate-folder gate read, at the commits it read them
# (opensrm-d7ky.2): on round0_completed and verdict_recorded.
PINNED = "pinned_inputs"
# A moved input and the round 0 run again on it (opensrm-d7ky.12).
REPIN = "input_repinned"
RERUN = "round0_rerun"
GATE_FOLDER = "gate_folder"
# Grouped gate (opensrm-thm6.3): logged by pre-flight, and when a member is
# reverted out of the batch.
BATCH_DECLARED = "batch_declared"
MEMBER_DROPPED = "member_dropped"
GROUPED_KEYS = ("members", "batch_size", "dropped")
BATCH_SIZE_KEYS = ("members", "changed_lines", "excluded_paths")
DROPPED_KEYS = ("bead", "reason", "reverted_shas")
# grouped-gate.md item 6: a soft cap, noted and never refused.
SOFT_CAP = {"members": 5, "changed_lines": 400}
AFTER_VERDICT = (ROUND0, REPIN, RERUN, DISPATCH, UNAVAILABLE, *RECEIPTS, *FIX_OPENERS,
                 COMMIT, BATCH_DECLARED, MEMBER_DROPPED)

# Why ``build`` refuses a record. A fixed set, so a test can hold the whole
# archive to it: each record builds, or refuses for one of these.
REFUSALS = {
    "not_an_object": "the record is not a JSON object",
    "no_audit_trail": "audit_trail is missing or not a list",
    "bad_event": "an audit_trail entry is not an object with a string event",
    "unknown_lens": "a pass name is not one of the section 6 lenses",
    "receipt_without_pass": "a findings event names no pass",
    "bad_parser_field": "a findings event carries a parser field that is not a list",
    "pass_without_review": "a completed pass has no reviewer receipt in audit_trail",
    "verify_count_mismatch": "a lens's derived verify rounds differ from its fix_iterations",
    "bad_commit_event": "a commit_made sha or shas is not a string, a list of strings or a map to strings",
    "bad_summary": "completed_passes is present but not a list of objects",
    "summary_without_name": "a completed_passes entry has no string name (Step 9's "
                            "shape; opensrm-edix found entries keyed pass)",
    "dispatch_unanswered": "a reviewer dispatch has no receipt by the end of audit_trail",
    "blocked_resend_ambiguous": "from STEP3_CUTOFF on, a supervisor_blocked lies between a "
                                "dispatch and its re-send with no reviewer_dispatch_blocked",
    "table_row_after_cutoff": "a KNOWN_REFUSED row falls in a record started at or after "
                              "STEP3_CUTOFF",
    "table_row_unmatched": "a KNOWN_REFUSED row matches no re-sent dispatch in the record "
                           "of its bead that spans its ts",
    "bad_preflight_event": "a round0_completed event is not the documented shape",
    "preflight_not_first": "a round0_completed event follows a round or a dispatch",
    "preflight_verdict_mismatch": "a round0_completed verdict disagrees with its steps, "
                                  "checks and findings (or, before opensrm-6kqs.20, its "
                                  "results and findings)",
    "round_after_preflight_failed": "a round follows a round 0 that ended PREFLIGHT_FAILED",
    "bad_dispute_actors": "a fix event's dispute_actors is not a map of fingerprints to "
                          "human or service",
    "bad_verdict_event": "a verdict_recorded event is not {state, tree_sha, head_sha} with "
                         "full SHAs and a section 6 state",
    "second_verdict": "audit_trail holds more than one verdict_recorded",
    "verdict_on_multi_repo": "a gate over several repos logs a verdict_recorded (one tree "
                             "per verdict: gate each repo on its own)",
    "verdict_state_mismatch": "a verdict's state disagrees with round 0 (PREFLIGHT_FAILED "
                              "exactly when round 0 failed)",
    "verdict_head_mismatch": "a verdict's head_sha is not the commit the gate ended on",
    "verdict_without_pinned_inputs": "a gate in a gate folder (round 0 carries "
                                     "pinned_inputs, or the state names gate_folder) "
                                     "logs a verdict without pinned_inputs (opensrm-d7ky.2)",
    "round0_without_pinned_inputs": "a state that names its gate_folder logs a round 0 "
                                    "without pinned_inputs (opensrm-d7ky.2)",
    "bad_repin": "an input_repinned or round0_rerun event is malformed, contradicts the "
                 "inputs in force, or has no place where it stands (opensrm-d7ky.12)",
    "repin_unverified": "a reviewer is dispatched, or a CLEAN verdict recorded, after a repin "
                        "that no green round0_rerun has followed (opensrm-d7ky.12)",
    "verdict_inputs_mismatch": "a verdict's pinned_inputs are not the inputs in force: round "
                               "0's, as every input_repinned moved them (opensrm-d7ky.12)",
    "bad_gate_folder": "a state's gate_folder is present but not a non-empty string, "
                       "which would leave the folder flow's rules unknown (opensrm-d7ky.2)",
    "round_after_verdict": "a round 0, dispatch, receipt, fix, commit or batch event "
                           "follows the verdict_recorded",
    "bad_batch_event": "a batch_declared or member_dropped event is malformed, out of "
                       "order or contradicts the batch (opensrm-thm6.3)",
    "batch_fields_without_event": "the record carries members, batch_size or dropped but "
                                  "audit_trail holds no batch_declared",
}


class BuildRefused(ValueError):
    """The record cannot be turned into rounds without guessing."""

    def __init__(self, reason: str, detail: str):
        assert reason in REFUSALS, reason
        super().__init__(f"{reason}: {detail}")
        self.reason = reason


def _instant(ts: Any) -> datetime.datetime | None:
    """An aware timestamp, or None. A date-only stamp parses to a naive
    midnight, so it is None too: it carries no time of day to measure."""
    if not isinstance(ts, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _duration(started: Any, ended: Any) -> float | None:
    a, b = _instant(started), _instant(ended)
    if a is None or b is None or b < a:
        return None
    return (b - a).total_seconds()


def _lens_of(event: dict) -> str:
    name = event.get("pass")
    if not isinstance(name, str):
        raise BuildRefused("receipt_without_pass", repr(event)[:120])
    lens = schema_lens(name)
    if lens not in LENSES:
        raise BuildRefused("unknown_lens", repr(name))
    return lens


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _lens_entry(dispatch: dict | None, receipt: dict, mode: str,
                unavailable: bool = False) -> dict:
    """One lens's entry in a review or verify round."""
    started = dispatch.get("ts") if dispatch else None
    measured = dict(dispatch or {})
    measured.update(receipt)  # the receipt is later, so it wins
    # From the audit timestamps first; a duration the event states is the
    # fallback (an event with no dispatch stamp); null when neither exists.
    duration = _duration(started, receipt.get("ts"))
    stated = measured.get("duration_s")
    if duration is None and isinstance(stated, (int, float)) and not isinstance(stated, bool) \
            and stated >= 0:
        duration = stated
    entry = {
        "model": measured.get("model") if isinstance(measured.get("model"), str) else None,
        "tier": measured.get("tier") if isinstance(measured.get("tier"), str) else None,
        "mode": mode,
        "tokens_in": _int_or_none(measured.get("tokens_in")),
        "tokens_out": _int_or_none(measured.get("tokens_out")),
        "tokens_total": _int_or_none(measured.get("tokens_total")),
        "duration_s": duration,
        # Only reviewer_unavailable sets a status: no supervisor step writes a
        # status or a skip rule on an event (skipped lenses are Phase B's).
        "status": "UNAVAILABLE" if unavailable else "ok",
        "skip_rule": None,
    }
    for key in PARSER_LISTS:
        value = None if unavailable else receipt.get(key)
        if value is not None and not isinstance(value, list):
            raise BuildRefused("bad_parser_field", f"{key} is {type(value).__name__}")
        entry[key] = copy.deepcopy(value)
    return entry


_HEX = frozenset("0123456789abcdef")


def _sha_or_none(value: Any) -> str | None:
    """A commit SHA (4 to 40 hex digits), else None: diff_range sometimes
    holds a revision expression ("65ba2bc^", "HEAD"), which names no commit
    once the branch moves."""
    if isinstance(value, str) and 4 <= len(value) <= 40 and set(value.lower()) <= _HEX:
        return value
    return None


def _single_repo(diff_range: Any) -> tuple[str | None, str | None, str | None]:
    """(repo, base, head) when diff_range names exactly one repo (opensrm-6kqs.4)."""
    if not (isinstance(diff_range, dict) and len(diff_range) == 1):
        return None, None, None
    (repo, span), = diff_range.items()
    if not isinstance(span, dict):
        return repo, None, None
    return repo, _sha_or_none(span.get("base")), _sha_or_none(span.get("head"))


def _commit_shas(event: dict) -> list[str]:
    """The commits a commit_made names: ``sha``, then ``shas`` as a list or as
    a per-repo map (7zpz-pinrepos logs one). Anything else is refused: a
    commit that cannot be read would leave the next round on a stale head."""
    sha, many = event.get("sha"), event.get("shas")
    if sha is not None and not isinstance(sha, str):
        raise BuildRefused("bad_commit_event", f"sha {sha!r}")
    out = [sha] if sha is not None else []
    if isinstance(many, dict):
        many = list(many.values())
    if many is not None and not (isinstance(many, list) and all(isinstance(s, str) for s in many)):
        raise BuildRefused("bad_commit_event", f"shas {many!r}"[:120])
    return out + list(many or [])


def _same_commit(a: str, b: str) -> bool:
    """Abbreviated SHAs of one commit: one is a prefix of the other."""
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def _start_head(trail: list, range_head: str | None) -> str | None:
    """The head the gate's first reviews ran against, or None if unknown.

    Some supervisors left diff_range's head where the gate started; others
    moved it to the last fix commit when the gate ended (the archives hold
    both). A head that is one of the gate's own commits after its first
    review is an end head, so the start is not recorded."""
    if range_head is None:
        return None
    seen_review = False
    for event in trail:
        if not isinstance(event, dict):
            continue
        if event.get("event") in RECEIPTS or event.get("event") == UNAVAILABLE:
            seen_review = True
        elif event.get("event") == COMMIT and seen_review and any(
                _same_commit(sha, range_head) for sha in _commit_shas(event)):
            return None
    return range_head


def _record_start(record: dict, trail: list) -> datetime.datetime | None:
    """When the gate started: started_at (Step 1), else its first event."""
    start = _instant(record.get("started_at"))
    if start is not None:
        return start
    moments = [m for e in trail if isinstance(e, dict) and (m := _instant(e.get("ts")))]
    return min(moments) if moments else None


def _table_rows(record: dict, trail: list) -> set[tuple]:
    """The KNOWN_REFUSED keys that belong to this record: its bead's rows
    whose ts lies within its audit trail's span (a bead gated at several
    checkpoints has one record each), as r5_baseline.unmatched_table_entries
    assigns its keys."""
    bead = record.get("target_bead")
    moments = [m for e in trail if isinstance(e, dict) and (m := _instant(e.get("ts")))]
    if not moments:
        return set()
    first, last = min(moments), max(moments)
    out = set()
    for key in KNOWN_REFUSED:
        moment = _instant(key[2])
        if key[0] == bead and (moment is None or first <= moment <= last):
            out.add(key)  # an unparseable ts is a typo: it can match nothing
    return out


def _findings_problems(findings: Any, where: str = "findings") -> list[str]:
    """What is wrong with round 0's findings: a list of provenance Findings."""
    if not isinstance(findings, list):
        return [f"{where}: not a list"]
    return [f"{where}[{i}]: not a provenance Finding" for i, f in enumerate(findings)
            if not (isinstance(f, dict) and f.get("lens") == PREFLIGHT_LENS
                    and f.get("severity") in SEVERITIES)]


def _step_problems(steps: Any) -> list[str]:
    """What is wrong with round 0's steps, under cúramóir's rules
    (gate/record.py ``_preflight``), and non-empty: a round 0 ran something."""
    if not isinstance(steps, list) or not steps:
        return ["steps: not a non-empty list"]
    errors = []
    for i, step in enumerate(steps):
        where = f"steps[{i}]"
        if not isinstance(step, dict) or set(step) != set(PREFLIGHT_STEP_KEYS):
            errors.append(f"{where}: keys are not exactly {PREFLIGHT_STEP_KEYS}")
            continue
        if not (isinstance(step["name"], str) and step["name"].strip()):
            errors.append(f"{where}.name: not non-empty text")
        argv = step["argv"]
        if not (isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)):
            errors.append(f"{where}.argv: not a non-empty list of strings")
        if step["exit"] is not None and type(step["exit"]) is not int:
            errors.append(f"{where}.exit: not an integer or null")
        d = step["duration_s"]
        # An int is always finite, and math.isfinite raises OverflowError on
        # one too large for a float (6kqs.21; cúramóir accepts it).
        if type(d) not in (int, float) or (type(d) is float and not math.isfinite(d)) or d < 0:
            errors.append(f"{where}.duration_s: not a finite number of seconds >= 0")
        tail = step["output_tail"]
        if not isinstance(tail, str) or len(tail) > PREFLIGHT_TAIL_CHARS:
            errors.append(f"{where}.output_tail: not text of at most {PREFLIGHT_TAIL_CHARS} "
                          "characters")
        if type(step["output_bytes"]) is not int or step["output_bytes"] < 0:
            errors.append(f"{where}.output_bytes: not a count of bytes")
    return errors


def _verdict_problems(verdict: Any, failed: bool | None, why: str = "",
                      why_not: str = "") -> list[str]:
    """A round 0 verdict outside PREFLIGHT_VERDICTS, or one that disagrees
    with ``failed`` (None: the event is malformed, so there is nothing to
    agree with)."""
    if verdict not in PREFLIGHT_VERDICTS:
        return [f"verdict: {verdict!r} not in {PREFLIGHT_VERDICTS}"]
    if failed is not None and failed != (verdict == "PREFLIGHT_FAILED"):
        return [f"verdict: {verdict} but " + (why if failed else why_not)]
    return []


def _steps_failed(event: dict) -> bool:
    """Whether a well-formed event of the steps shape shows a failed round 0."""
    return (any(s["exit"] != 0 for s in event["steps"]) or bool(event["findings"])
            or not event["checks"]["available"])


def round0_verdict(event: dict) -> str:
    """The verdict of a round 0 of the steps shape, for the tool that logs it.
    ``PREFLIGHT_FAILED`` for a malformed one, which the trail's check refuses."""
    malformed = [p for p in _step_event_problems(event) if not p.startswith("verdict: ")]
    return "PREFLIGHT_FAILED" if malformed or _steps_failed(event) else "ok"


def _step_event_problems(event: dict) -> list[str]:
    """What is wrong with a round0_completed event of the steps shape."""
    errors = _step_problems(event.get("steps"))
    checks = event.get("checks")
    if not (isinstance(checks, dict) and set(checks) == {"available"}
            and isinstance(checks["available"], bool)):
        errors.append("checks: not {available: bool}")
    errors += _findings_problems(event.get("findings"))
    if errors:
        return errors + _verdict_problems(event.get("verdict"), None)
    return _verdict_problems(event.get("verdict"), _steps_failed(event),
                             "a step failed, a check hit or the checks were unavailable",
                             "every step exited 0, no finding and the checks ran")


def _results_event_problems(event: dict) -> list[str]:
    """What is wrong with a round0_completed event of the results shape,
    logged before opensrm-6kqs.20."""
    errors = []
    results = event.get("results")
    if not isinstance(results, dict) or not results:
        errors.append("results: not a non-empty object")
        results = {}
    for name, res in results.items():
        if not (isinstance(res, dict) and isinstance(res.get("ok"), bool)
                and _is_str_or_none(res.get("command"))
                and _is_str_or_none(res.get("output_tail"))):
            errors.append(f"results.{name}: not {{ok: bool, command, output_tail}}")
    errors += _findings_problems(event.get("findings"))
    if errors:
        return errors + _verdict_problems(event.get("verdict"), None)
    failed = bool(event["findings"]) or not all(r["ok"] for r in results.values())
    return _verdict_problems(event.get("verdict"), failed, "a result failed or a check hit",
                             "every result ok and no finding")


def _preflight_round(event: dict, head: str | None) -> tuple[dict, bool]:
    """Round 0's round from its event, and whether it failed (the event's
    verdict, checked against the event)."""
    shapes = [k for k in ("steps", "results") if k in event]
    if len(shapes) != 1:
        raise BuildRefused("bad_preflight_event",
                           "carries both steps and results" if shapes else
                           "carries neither steps nor results")
    steps_shape = shapes == ["steps"]
    problems = _step_event_problems(event) if steps_shape else _results_event_problems(event)
    if PINNED in event:
        problems += pinned_problems(event[PINNED])
    if problems:
        reason = "preflight_verdict_mismatch" if all(
            p.startswith("verdict: ") and " but " in p for p in problems) else "bad_preflight_event"
        raise BuildRefused(reason, "; ".join(problems)[:200])
    if steps_shape:
        available = event["checks"]["available"]
    else:
        # The checks' result is ok only on exit 0 (r5-supervise round 0): a hit
        # (exit 2) is not ok but comes with findings, so only a not-ok result
        # with no finding is the exit 1 of checks that could not run.
        checks = event["results"].get("provenance_checks")
        available = checks is None or checks["ok"] or bool(event["findings"])
    entry = {"model": None, "status": "ok" if available else "UNAVAILABLE",
             "findings": [{k: copy.deepcopy(f[k]) for k in FINDING_KEYS if k in f}
                          for f in event["findings"]]}
    round_head = event.get("head") or head
    started = event.get("started") if isinstance(event.get("started"), str) else event.get("ts")
    rnd = {"kind": "preflight", "head": round_head if isinstance(round_head, str) else None,
           "started": started, "ended": event.get("ts"), "lenses": {PREFLIGHT_LENS: entry}}
    if steps_shape:
        rnd["preflight"] = {"steps": copy.deepcopy(event["steps"])}
    return rnd, event["verdict"] == "PREFLIGHT_FAILED"


def round0_failed(rnd: Any) -> bool | None:
    """Whether a preflight round shows its round 0 failed: True on a
    provenance finding, an UNAVAILABLE provenance entry or a step whose exit
    is not 0 (null included); False when none holds and the round carries
    ``preflight.steps``; None for a round logged before opensrm-6kqs.20 that
    shows no failure, whose lint and suite results the round does not keep."""
    lenses = rnd.get("lenses") if isinstance(rnd, dict) else None
    entry = lenses.get(PREFLIGHT_LENS) if isinstance(lenses, dict) else None
    if isinstance(entry, dict) and (entry.get("findings") or entry.get("status") == "UNAVAILABLE"):
        return True
    pre = rnd.get("preflight") if isinstance(rnd, dict) else None
    if pre is None:
        return None
    steps = pre.get("steps") if isinstance(pre, dict) else None
    # Any provenance finding fails round 0: r5_provenance_checks emits every
    # hit as CRITICAL (cúramóir's run_round0 fails on blocking ones only, the
    # same set here). Missing or empty steps count as a failure, through the
    # one-element sentinel, since a round 0 that ran nothing did not pass.
    return any(not isinstance(s, dict) or s.get("exit") != 0 for s in steps or [{}])


def _preflight_round_problems(rnd: dict) -> list[str]:
    """What is wrong with a preflight round's lenses and preflight object."""
    errors = []
    lenses = rnd.get("lenses")
    if not isinstance(lenses, dict) or set(lenses) != {PREFLIGHT_LENS}:
        errors.append(f"lenses: a preflight round's lenses are exactly {{{PREFLIGHT_LENS!r}}}")
    else:
        entry = lenses[PREFLIGHT_LENS]
        where = f"lenses.{PREFLIGHT_LENS}"
        if not isinstance(entry, dict) or set(entry) != set(PREFLIGHT_LENS_KEYS):
            errors.append(f"{where}: keys are not exactly {PREFLIGHT_LENS_KEYS}")
        else:
            if entry["model"] is not None:
                errors.append(f"{where}.model: not null (no model runs in round 0)")
            if entry["status"] not in PREFLIGHT_LENS_STATUSES:
                errors.append(f"{where}.status: {entry['status']!r} not in "
                              f"{PREFLIGHT_LENS_STATUSES}")
            errors += _findings_problems(entry["findings"], f"{where}.findings")
            if isinstance(entry["findings"], list):
                errors += [f"{where}.findings[{i}]: keys outside section 6's Finding"
                           for i, f in enumerate(entry["findings"])
                           if isinstance(f, dict) and not set(f) <= set(FINDING_KEYS)]
    if "preflight" in rnd:
        pre = rnd["preflight"]
        if not isinstance(pre, dict) or set(pre) != {"steps"}:
            errors.append("preflight: not exactly {steps}")
        else:
            errors += [f"preflight.{p}" for p in _step_problems(pre["steps"])]
    return errors


def _round0_outcome_problems(rnd: dict, verdict: Any, where: str, n_rounds: int) -> list[str]:
    """Problems with a well-formed round 0's outcome: a round after a failed
    round 0, or a verdict that disagrees with it. The outcome is
    ``round0_failed``'s when the round shows one; an old-shape round with no
    steps (``round0_failed`` None) takes it from ``verdict.state``."""
    v_state = verdict.get("state") if isinstance(verdict, dict) else None
    shown = round0_failed(rnd)
    failed = shown if shown is not None else v_state == "PREFLIGHT_FAILED"
    errors = []
    if failed and n_rounds > 1:
        errors.append(f"{where}: rounds follow a PREFLIGHT_FAILED round 0")
    if shown is True and isinstance(verdict, dict) and v_state != "PREFLIGHT_FAILED":
        errors.append(f"verdict.state: {v_state!r} after a PREFLIGHT_FAILED round 0")
    if shown is False and v_state == "PREFLIGHT_FAILED":
        errors.append("verdict.state: 'PREFLIGHT_FAILED' after a round 0 that passed")
    return errors


def _full_sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 40 and set(value) <= _HEX


def pinned_problems(pinned: Any) -> list[str]:
    """What is wrong with a ``pinned_inputs`` map: a non-empty object of member
    names to full 40-hex lower-case commit SHAs (opensrm-d7ky.2)."""
    if not isinstance(pinned, dict) or not pinned:
        return [f"{PINNED}: not a non-empty object"]
    return [f"{PINNED}.{name}: not a full 40-hex lower-case SHA"
            if isinstance(name, str) and name else f"{PINNED}: key {name!r} is not a member name"
            for name, sha in pinned.items()
            if not (isinstance(name, str) and name and _full_sha(sha))]


def verdict_problems(verdict: Any) -> list[str]:
    """What is wrong with a verdict object (section 6), as a bare verdict file
    or a record's ``verdict``: state, and full lower-case tree and head SHAs."""
    if not isinstance(verdict, dict):
        return ["not an object"]
    errors = []
    if verdict.get("state") not in VERDICT_STATES:
        errors.append(f"state: {verdict.get('state')!r} not in {VERDICT_STATES}")
    for key in ("tree_sha", "head_sha"):
        if not _full_sha(verdict.get(key)):
            errors.append(f"{key}: not a full 40-hex lower-case SHA")
    if not _is_str_or_none(verdict.get("at")):
        errors.append("at: not a string or null")
    if PINNED in verdict:
        errors += pinned_problems(verdict[PINNED])
    return errors


def _refuse_round_after_verdict(record: dict) -> None:
    """Checked before the rounds are derived, so that a round after the
    verdict is named as such rather than as whatever it leaves unfinished."""
    trail = record.get("audit_trail")
    if not isinstance(trail, list):
        return
    seen = False
    for e in trail:
        name = e.get("event") if isinstance(e, dict) else None
        if seen and name in AFTER_VERDICT:
            raise BuildRefused("round_after_verdict", f"{name} at {e.get('ts')}")
        seen = seen or name == VERDICT


def gate_folder_problem(record: dict) -> str | None:
    """Why the record's ``gate_folder`` is unusable, or None. Absent is fine (a
    gate outside a folder); present, it must be a non-empty string, so a null
    or a wrong type cannot quietly switch the folder flow off."""
    if GATE_FOLDER not in record:
        return None
    value = record[GATE_FOLDER]
    if isinstance(value, str) and value.strip():
        return None
    return f"gate_folder must be a non-empty string, got {value!r}"


def folder_flow_on(record: dict) -> bool:
    """Whether the gate ran in a gate folder (opensrm-d7ky.2): the state names
    its ``gate_folder``, or its round 0 carries ``pinned_inputs``. ``build`` and
    ``validate`` both ask this, so they cannot disagree on it."""
    if GATE_FOLDER in record:
        return True
    trail = record.get("audit_trail")
    return isinstance(trail, list) and any(
        isinstance(e, dict) and e.get("event") == ROUND0 and PINNED in e for e in trail)


def _inputs_diff(named: dict, inputs: dict) -> str:
    """Where a verdict's inputs differ from those in force, by member."""
    return ", ".join(f"{m}: {named.get(m)} vs {inputs.get(m)} in force"
                     for m in sorted({*named, *inputs}) if named.get(m) != inputs.get(m))


def _rerun_problems(event: dict, inputs: dict, repin: dict) -> list[str]:
    """What is wrong with a round0_rerun event, given the inputs in force and
    the repin it answers."""
    problems = _step_event_problems(event)
    started, moved = _instant(event.get("started")), _instant(repin.get("ts"))
    if started is None or moved is None or started < moved:
        problems.append(f"started {event.get('started')!r}: not a timestamp at or after "
                        f"the repin's, {repin.get('ts')!r}")
    if not _full_sha(event.get("head")):
        problems.append("head: not a full 40-hex lower-case SHA")
    if event.get(PINNED) != inputs:
        problems.append(f"{PINNED}: not the inputs in force")
    return problems


def inputs_in_force(record: dict) -> tuple[dict | None, dict | None]:
    """(the inputs in force at the end of the trail, the ``input_repinned``
    event no green ``round0_rerun`` has followed yet), each None when there is
    none. Refuses a trail that breaks the rules in the module docstring
    (opensrm-d7ky.12). A round 0 with no well-formed ``pinned_inputs`` pins
    nothing: the other checks name it."""
    inputs: dict | None = None
    owed: dict | None = None
    in_flight: set[Any] = set()

    def refuse(event: dict, why: str) -> None:
        raise BuildRefused("bad_repin", f"{event['event']} at {event.get('ts')}: {why}"[:300])

    for e in record["audit_trail"]:
        name = e.get("event")
        if name == ROUND0:
            if not pinned_problems(e.get(PINNED)):
                inputs = dict(e[PINNED])
        elif name == DISPATCH:
            if owed is not None:
                raise BuildRefused("repin_unverified",
                                   f"{name} at {e.get('ts')} after the repin at {owed.get('ts')}")
            in_flight.add(_lens_of(e))
        elif name in RECEIPTS or name == UNAVAILABLE:
            in_flight.discard(_lens_of(e))
        elif name in (REPIN, RERUN):
            if inputs is None:
                refuse(e, "no round 0 with pinned_inputs before it")
            if in_flight:
                refuse(e, f"a reviewer is in flight ({', '.join(sorted(in_flight))})")
            if name == REPIN:
                member, old, new = e.get("member"), e.get("from"), e.get("to")
                if not isinstance(member, str) or member not in inputs:
                    refuse(e, f"{member!r} is not a pinned input")
                if old != inputs[member]:
                    refuse(e, f"from {old!r}, but {member} is at {inputs[member]}")
                if not _full_sha(new) or new == old:
                    refuse(e, f"to {new!r}: not another full 40-hex lower-case SHA")
                inputs[member] = new
                owed = e
            else:
                if owed is None:
                    refuse(e, "no repin it answers")
                problems = _rerun_problems(e, inputs, owed)
                if problems:
                    refuse(e, "; ".join(problems))
                if e["verdict"] == "ok":
                    owed = None
    return inputs, owed


def derive_verdict(record: dict, head: str | None, preflight_failed: bool) -> dict | None:
    """The record's ``verdict`` from its one ``verdict_recorded`` event, or None
    for a gate that logged none (every archive before opensrm-6kqs.6).
    ``preflight_failed`` is the derivation's own reading of round 0, so the
    trail is not scanned a second time (opensrm-6kqs.21)."""
    trail = record["audit_trail"]
    problem = gate_folder_problem(record)
    if problem:
        raise BuildRefused("bad_gate_folder", problem)
    folder = GATE_FOLDER in record
    round0 = next((e for e in trail if e.get("event") == ROUND0), None)
    if folder and round0 is not None and PINNED not in round0:
        raise BuildRefused("round0_without_pinned_inputs",
                           f"{record[GATE_FOLDER]}: round 0 at {round0.get('ts')}")
    inputs, owed = inputs_in_force(record)
    at = [i for i, e in enumerate(trail) if e.get("event") == VERDICT]
    if not at:
        return None
    if len(at) > 1:
        raise BuildRefused("second_verdict", ", ".join(str(trail[i].get("ts")) for i in at))
    event = trail[at[0]]
    dr = record.get("diff_range")
    if isinstance(dr, dict) and len(dr) > 1:
        raise BuildRefused("verdict_on_multi_repo", f"{sorted(dr)}")
    verdict = {"state": event.get("state"), "tree_sha": event.get("tree_sha"),
               "head_sha": event.get("head_sha"),
               "at": event.get("ts") if isinstance(event.get("ts"), str) else None}
    if PINNED in event:
        verdict[PINNED] = copy.deepcopy(event[PINNED])
    elif folder_flow_on(record):
        raise BuildRefused("verdict_without_pinned_inputs", f"verdict at {verdict['at']}")
    problems = verdict_problems(verdict)
    if problems:
        raise BuildRefused("bad_verdict_event", "; ".join(problems))
    if inputs is not None and verdict[PINNED] != inputs:
        raise BuildRefused("verdict_inputs_mismatch", _inputs_diff(verdict[PINNED], inputs))
    if owed is not None and verdict["state"] == "CLEAN":
        raise BuildRefused("repin_unverified",
                           f"CLEAN at {verdict['at']} after the repin at {owed.get('ts')}")
    if preflight_failed != (verdict["state"] == "PREFLIGHT_FAILED"):
        raise BuildRefused("verdict_state_mismatch",
                           f"{verdict['state']} with round 0 "
                           + ("failed" if preflight_failed else "not failed"))
    if head is not None and not _same_commit(verdict["head_sha"], head):
        raise BuildRefused("verdict_head_mismatch", f"{verdict['head_sha']} vs head {head}")
    return verdict


def derive_rounds(record: dict) -> list[dict]:
    """The rounds of one gate, in audit-trail order."""
    return _derive(record).rounds


def refused_dispatches(record: dict) -> list[tuple[str, Any, str]]:
    """(lens, dispatch ts, rule) for each dispatch the hook refused, where
    rule is ``event`` or ``table``: re-derived from the kept audit_trail."""
    return _derive(record).refusals


class _Derived(NamedTuple):
    """What one reading of the audit trail gives."""

    rounds: list
    refusals: list  # the dispatches the hook refused
    preflight_failed: bool  # round 0 ran and failed
    moved_head: str | None  # the head a repin's commit left after the last round


def _derive(record: dict) -> _Derived:
    trail = record.get("audit_trail")
    if not isinstance(trail, list):
        raise BuildRefused("no_audit_trail", type(trail).__name__)
    _, _, range_head = _single_repo(record.get("diff_range"))
    range_head = _start_head(trail, range_head)
    # A gate over several repos has no one tree per round: one repo's commit
    # would name a review that read them all (the top-level rule, per round).
    dr = record.get("diff_range")
    multi_repo = isinstance(dr, dict) and len(dr) > 1
    start = _record_start(record, trail)
    after_cutoff = start is not None and start >= _instant(STEP3_CUTOFF)
    rows = _table_rows(record, trail)
    # The table takes no rows after Step 3 (opensrm-6kqs.14): a row is refused
    # when its record started at/after the cutoff, or when its own ts is.
    cutoff = _instant(STEP3_CUTOFF)
    late = rows if after_cutoff else {
        k for k in rows if (m := _instant(k[2])) is not None and m >= cutoff}
    if late:
        raise BuildRefused("table_row_after_cutoff", ", ".join(map(str, sorted(late))))
    bead = record.get("target_bead")
    matched: set[tuple] = set()
    refusals: list[tuple[str, Any, str]] = []
    rounds: list[dict] = []
    pending: dict[str, dict] = {}  # lens -> its unanswered dispatch event
    blocked: set[str] = set()  # pending lenses with a reviewer_dispatch_blocked since dispatch
    paused: set[str] = set()  # pending lenses with a supervisor_blocked since dispatch
    reviewed: set[str] = set()
    fix: dict | None = None  # the open fix round, until the next dispatch
    reviewed_since_dispatch = False  # a receipt came after the last dispatch
    head = range_head
    preflight_failed = False  # round 0 ran and failed: no round may follow
    has_repin = any(isinstance(e, dict) and e.get("event") == REPIN for e in trail)
    moved_head: str | None = None

    def open_fix(ts: Any) -> dict:
        rnd = {"kind": "fix", "head": None, "started": ts, "ended": ts, "lenses": {},
               "fix": {"commit": None, "statuses": {}, "scope_breaches": []}, "_commits": [],
               "_actors": {}}
        rounds.append(rnd)
        return rnd

    for event in trail:
        if not (isinstance(event, dict) and isinstance(event.get("event"), str)):
            raise BuildRefused("bad_event", repr(event)[:120])
        name = event["event"]
        if name == ROUND0:
            if rounds or pending:
                raise BuildRefused("preflight_not_first", str(event.get("ts")))
            rnd, preflight_failed = _preflight_round(event, head)
            rounds.append(rnd)
            continue
        if preflight_failed and name in (REPIN, RERUN, DISPATCH, UNAVAILABLE, *RECEIPTS,
                                         *FIX_OPENERS):
            raise BuildRefused("round_after_preflight_failed", f"{name} at {event.get('ts')}")
        if name == RERUN and head is not None:
            ran_on = event.get("head")
            if not (isinstance(ran_on, str) and _same_commit(ran_on, head)):
                raise BuildRefused("bad_repin", f"{name} at {event.get('ts')}: on head {ran_on!r}, "
                                                f"but the gate is at {head}: log its commit first")
        if name == DISPATCH:
            moved_head = None  # its round names the head
            lens = _lens_of(event)
            stalled = pending.get(lens)
            rule = None
            if stalled is not None:
                key = (bead, lens, stalled.get("ts"))
                if key in rows:
                    matched.add(key)
                # From the cutoff on a block never refuses a logged dispatch
                # (it ran); it only settles a supervisor_blocked's ambiguity.
                if lens in blocked and not after_cutoff:
                    rule = "event"
                elif key in rows:
                    rule = "table"
                elif lens in paused and lens not in blocked and after_cutoff:
                    raise BuildRefused("blocked_resend_ambiguous",
                                       f"{lens} dispatched {stalled.get('ts')}, re-sent {event.get('ts')}")
            if rule is not None:
                refusals.append((lens, stalled.get("ts"), rule))
            elif stalled is not None:
                # The earlier reviewer ran and gave no answer: its own round.
                mode = "verify" if lens in reviewed else "review"
                entry = _lens_entry(stalled, {}, mode, unavailable=True)
                entry["duration_s"] = None
                stalled_head = stalled.get("head") or head
                rounds.append({
                    "kind": mode,
                    "head": stalled_head if isinstance(stalled_head, str) else None,
                    "started": stalled.get("ts"), "ended": event.get("ts"),
                    "lenses": {lens: entry},
                })
            # A refused dispatch never ran: the re-send replaces it.
            pending[lens] = event
            blocked.discard(lens)
            paused.discard(lens)
            fix = None
            reviewed_since_dispatch = False
        elif name in RECEIPTS or name == UNAVAILABLE:
            lens = _lens_of(event)
            dispatch = pending.pop(lens, None)
            blocked.discard(lens)
            paused.discard(lens)
            mode = "verify" if lens in reviewed else "review"
            unavailable = name == UNAVAILABLE
            if not unavailable:
                reviewed.add(lens)
            round_head = (dispatch or {}).get("head") or event.get("head") or head
            started = dispatch.get("ts") if dispatch else None
            rounds.append({
                "kind": mode, "head": round_head if isinstance(round_head, str) else None,
                "started": started, "ended": event.get("ts"),
                "lenses": {lens: _lens_entry(dispatch, event, mode, unavailable)},
            })
            fix = None
            reviewed_since_dispatch = True
        elif name in (BLOCK, PAUSED):
            marks = blocked if name == BLOCK else paused
            target = event.get("pass")
            if not isinstance(target, str):
                marks.update(pending)
            elif schema_lens(target) in pending:
                marks.add(schema_lens(target))
        elif name in FIX_OPENERS:
            statuses = event.get("statuses")
            if fix is None:
                fix = open_fix(event.get("ts"))
            fix["ended"] = event.get("ts")
            if isinstance(statuses, dict):
                fix["fix"]["statuses"].update(copy.deepcopy(statuses))
                # A status other than disputed withdraws the dispute, and its
                # actor goes with it now, so a later re-dispute that names no
                # one does not inherit the withdrawn ruling's actor.
                for fp, status in statuses.items():
                    if status != "disputed":
                        fix["_actors"].pop(fp, None)
            actors = event.get("dispute_actors")
            if actors is not None:
                if not (isinstance(actors, dict) and all(
                        isinstance(k, str) and v in DISPUTE_ACTORS for k, v in actors.items())):
                    raise BuildRefused("bad_dispute_actors", repr(actors)[:120])
                fix["_actors"].update(actors)
        elif name == COMMIT and (fix is not None or reviewed_since_dispatch):
            # Supervisors before 6kqs.3 often logged findings_received ->
            # commit_made -> reviewer_dispatched with no fixes_applied: a
            # commit after a review is that review's fix. A commit before
            # any review (the implementation itself) is not a round.
            if fix is None:
                fix = open_fix(event.get("ts"))
            shas = _commit_shas(event)
            fix["_commits"].extend(shas)
            fix["ended"] = event.get("ts")
            if shas and not multi_repo:
                head = shas[-1]
        elif name == COMMIT and has_repin and not pending and not multi_repo:
            # No review yet, so no fix round: a commit a repin needed (a floor
            # bump, or a fix for its red round 0) still moves the head.
            shas = _commit_shas(event)
            if shas:
                head = moved_head = shas[-1]

    if pending:
        # A reviewer that never answered is not a round we can describe, and
        # dropping it would record a gate with one review fewer than it ran.
        raise BuildRefused("dispatch_unanswered", ", ".join(sorted(pending)))
    if rows - matched:
        raise BuildRefused("table_row_unmatched", ", ".join(map(str, sorted(rows - matched))))
    for n, rnd in enumerate(rounds, 1):
        rnd["n"] = n
        commits = rnd.pop("_commits", None)
        # A round's statuses are its last word on each finding, so its actors
        # are too: one for a finding the round left disputed, none for a
        # dispute it withdrew. Only a round with one carries the key, so a
        # record with no dispute is unchanged from before v1.21.
        actors = rnd.pop("_actors", None) or {}
        if rnd.get("fix") is not None:
            statuses = rnd["fix"]["statuses"]
            kept = {fp: a for fp, a in actors.items() if statuses.get(fp) == "disputed"}
            if kept:
                rnd["fix"]["dispute_actors"] = kept
        # One commit is the round's commit. Several have no single one: null
        # (the audit trail keeps them all; section 6 has one commit
        # per round). Either way a single-repo round ends at its last commit.
        if commits and not multi_repo:
            rnd["head"] = commits[-1]
            if len(commits) == 1:
                rnd["fix"]["commit"] = commits[0]
    return _Derived([_ordered(r) for r in rounds], refusals, preflight_failed, moved_head)


def _ordered(rnd: dict) -> dict:
    order = ("n", "kind", "head", "started", "ended", "lenses", "fix", "preflight")
    return {k: rnd[k] for k in order if k in rnd}


def lens_tally(rounds: list[dict]) -> dict[str, dict[str, int]]:
    """Per lens: answered review and verify rounds, and fix rounds. A fix
    round belongs to the lens of the review or verify round before it (the
    sequential gate fixes one lens's findings at a time). An UNAVAILABLE
    round is not counted: its retry is the same review."""
    tally: dict[str, dict[str, int]] = {}
    last = None
    for rnd in rounds:
        if rnd["kind"] in MODES:
            last, entry = next(iter(rnd["lenses"].items()))
            if entry["status"] == "UNAVAILABLE":
                continue
            tally.setdefault(last, {"review": 0, "verify": 0, "fix": 0})[rnd["kind"]] += 1
        elif rnd["kind"] == "fix" and last is not None:
            tally.setdefault(last, {"review": 0, "verify": 0, "fix": 0})["fix"] += 1
    return tally


def check_against_summary(record: dict, rounds: list[dict]) -> None:
    """Refuse rounds that contradict the record's own pass summaries.

    ``completed_passes`` is what the supervisor said happened; rounds derived
    from other events than that would be a plausible wrong record (a pass
    with no reviewer, or more or fewer re-reviews than it ran), so ``build``
    refuses instead of writing one.

    ``fix_iterations`` counts fix-then-re-review loops, so it is compared
    with verify rounds, not fix rounds: a MINOR fixed in passing is a fix
    round (section 6: each fix is one) with no re-review after it
    (opensrm-6kqs.11's correctness pass)."""
    tally = lens_tally(rounds)
    summaries = record.get("completed_passes")
    if summaries is not None and not isinstance(summaries, list):
        raise BuildRefused("bad_summary", type(summaries).__name__)
    for summary in summaries or []:
        # Skipping an entry it cannot read would leave that pass unchecked
        # and the record valid (opensrm-edix: five archives keyed it "pass").
        if not isinstance(summary, dict):
            raise BuildRefused("bad_summary", repr(summary)[:120])
        if not isinstance(summary.get("name"), str):
            raise BuildRefused("summary_without_name", repr(summary)[:120])
        lens = _lens_of({"pass": summary["name"]})
        got = tally.get(lens)
        if got is None:
            raise BuildRefused("pass_without_review", summary["name"])
        want = summary.get("fix_iterations")
        if isinstance(want, int) and not isinstance(want, bool) and want != got["verify"]:
            raise BuildRefused("verify_count_mismatch",
                               f"{summary['name']}: fix_iterations {want}, verify rounds {got['verify']}")


def is_bead_id(value: Any) -> bool:
    """``opensrm-<id>`` with optional ``.<n>`` children, the form the merge
    check reads from commit subjects."""
    if not (isinstance(value, str) and value.startswith("opensrm-")):
        return False
    head, *children = value[len("opensrm-"):].split(".")
    return (bool(head) and all(c in _ALNUM for c in head)
            and all(c and c.isascii() and c.isdigit() for c in children))


_ALNUM = frozenset("0123456789abcdefghijklmnopqrstuvwxyz")


def _count(v: Any) -> bool:
    """A non-negative int, never None or a bool."""
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def grouped_problems(bead: Any, members: Any, batch_size: Any, dropped: Any,
                     diff_range: Any) -> list[str]:
    """What is wrong with a grouped gate's fields; None is an absent field.
    The one rule set for ``build`` (over the events) and ``validate`` (over
    the record)."""
    problems: list[str] = []
    if members is None:
        if batch_size is not None or dropped is not None:
            problems.append("members: missing, with batch_size or dropped present")
        return problems
    if not (isinstance(members, list) and members):
        return problems + ["members: not a non-empty list"]
    if not all(is_bead_id(m) for m in members):
        problems.append("members: not all opensrm bead ids")
    if len(set(map(str, members))) != len(members):
        problems.append("members: duplicate id")
    if bead in members:
        problems.append("members: holds the batch's own id")
    if isinstance(diff_range, dict) and len(diff_range) > 1:
        problems.append(f"members: on a gate over several repos {sorted(diff_range)}")
    gone: list = []
    if dropped is not None:
        if not isinstance(dropped, list):
            problems.append("dropped: not a list")
        else:
            for i, d in enumerate(dropped):
                where = f"dropped[{i}]"
                if not (isinstance(d, dict) and set(d) == set(DROPPED_KEYS)):
                    problems.append(f"{where}: keys are not {list(DROPPED_KEYS)}")
                    continue
                gone.append(d["bead"])
                if not is_bead_id(d["bead"]):
                    problems.append(f"{where}.bead: not an opensrm bead id")
                elif d["bead"] in members or d["bead"] == bead:
                    problems.append(f"{where}.bead: still a member, or the batch itself")
                if not (isinstance(d["reason"], str) and d["reason"].strip()):
                    problems.append(f"{where}.reason: not non-empty text")
                shas = d["reverted_shas"]
                if not (isinstance(shas, list) and all(_sha_or_none(s) for s in shas)):
                    problems.append(f"{where}.reverted_shas: not a list of commit SHAs")
            if len(set(map(str, gone))) != len(gone):
                problems.append("dropped: a bead dropped twice")
    if batch_size is not None:
        if not (isinstance(batch_size, dict) and set(batch_size) == set(BATCH_SIZE_KEYS)):
            problems.append(f"batch_size: keys are not {list(BATCH_SIZE_KEYS)}")
        else:
            n, lines, paths = (batch_size[k] for k in BATCH_SIZE_KEYS)
            if not (_count(n) and n == len(members) + len(gone)):
                problems.append(f"batch_size.members: not the declared count "
                                f"{len(members) + len(gone)} (members plus dropped)")
            if not _count(lines):
                problems.append("batch_size.changed_lines: not a count")
            if not (isinstance(paths, list) and all(isinstance(x, str) and x for x in paths)):
                problems.append("batch_size.excluded_paths: not a list of paths")
    return problems


def derive_grouped(record: dict) -> dict:
    """``members``, ``batch_size`` and ``dropped`` from the batch events, or {}
    for a single-bead gate (opensrm-thm6.3)."""
    trail = record["audit_trail"]
    declared = None
    dropped: list[dict] = []
    started = False
    for e in trail:
        name = e.get("event")
        if name == BATCH_DECLARED:
            if declared is not None:
                raise BuildRefused("bad_batch_event", f"second batch_declared at {e.get('ts')}")
            if started:
                raise BuildRefused("bad_batch_event",
                                   f"batch_declared at {e.get('ts')} follows round 0 or a dispatch")
            declared = e
        elif name == MEMBER_DROPPED:
            if declared is None:
                raise BuildRefused("bad_batch_event",
                                   f"member_dropped at {e.get('ts')} before any batch_declared")
            dropped.append({k: copy.deepcopy(e.get(k)) for k in DROPPED_KEYS})
        elif name in (ROUND0, DISPATCH):
            started = True
    if declared is None:
        present = [k for k in GROUPED_KEYS if k in record]
        if present:
            raise BuildRefused("batch_fields_without_event", ", ".join(present))
        return {}
    listed = declared.get("members")
    gone = [d["bead"] for d in dropped]
    if not isinstance(listed, list):
        raise BuildRefused("bad_batch_event", "batch_declared.members: not a list")
    # Checked on the declared list: dropping a member removes every copy of it.
    if len(set(map(str, listed))) != len(listed):
        raise BuildRefused("bad_batch_event", "batch_declared.members: duplicate id")
    # Pre-flight measures the size (grouped-gate.md item 6): a record keeps it.
    if not isinstance(declared.get("batch_size"), dict):
        raise BuildRefused("bad_batch_event", "batch_declared.batch_size: not an object")
    strays = [b for b in gone if b not in listed]
    if strays:
        raise BuildRefused("bad_batch_event", f"member_dropped names no declared member: {strays}")
    out = {"members": [m for m in listed if m not in gone],
           "batch_size": copy.deepcopy(declared.get("batch_size")), "dropped": dropped}
    if listed and not out["members"]:
        raise BuildRefused("bad_batch_event", "every member was dropped")
    problems = grouped_problems(record.get("target_bead"), out["members"], out["batch_size"],
                                dropped, record.get("diff_range"))
    if problems:
        raise BuildRefused("bad_batch_event", "; ".join(problems))
    return out


def build(record: Any) -> dict:
    """The record with its derived keys replaced; the input is not touched."""
    if not isinstance(record, dict):
        raise BuildRefused("not_an_object", type(record).__name__)
    _refuse_round_after_verdict(record)
    rounds, _, preflight_failed, moved_head = _derive(record)
    check_against_summary(record, rounds)
    grouped = derive_grouped(record)
    out = {k: copy.deepcopy(v) for k, v in record.items()
           if k not in DERIVED_KEYS and k not in GROUPED_KEYS}
    out.update(grouped)
    repo, base, head = _single_repo(record.get("diff_range"))
    if repo is not None:
        # The record's head is where the gate ended: its last round's head,
        # else diff_range's (a gate with no fix commit ends where it began).
        heads = [r["head"] for r in rounds if r["head"] is not None]
        head = moved_head or (heads[-1] if heads else head)
    bead = record.get("target_bead")
    out.update({"bead": bead if isinstance(bead, str) else None, "repo": repo,
                # r5-state records no branch (Step 1's shape, 0 of 96 archives).
                "branch": None,
                "base": base, "head": head, "rounds": rounds,
                "verdict": derive_verdict(record, head, preflight_failed)})
    return out


# ---------------------------------------------------------------- validate

def _is_str_or_none(v: Any) -> bool:
    return v is None or isinstance(v, str)


def _is_count(v: Any) -> bool:
    return v is None or (isinstance(v, int) and not isinstance(v, bool) and v >= 0)


def _check_lens(where: str, lens: str, entry: Any, kind: str, errors: list) -> None:
    if lens not in LENSES:
        errors.append(f"{where}: lens {lens!r} is not one of {LENSES}")
    if not isinstance(entry, dict):
        errors.append(f"{where}.{lens}: not an object")
        return
    if entry.get("mode") != kind:
        errors.append(f"{where}.{lens}: mode {entry.get('mode')!r} does not match kind {kind!r}")
    for key in ("model", "tier", "skip_rule"):
        if not _is_str_or_none(entry.get(key)):
            errors.append(f"{where}.{lens}.{key}: not a string or null")
    for key in ("tokens_in", "tokens_out", "tokens_total"):
        if not _is_count(entry.get(key)):
            errors.append(f"{where}.{lens}.{key}: not a non-negative integer or null")
    d = entry.get("duration_s")
    if not (d is None or (isinstance(d, (int, float)) and not isinstance(d, bool) and d >= 0)):
        errors.append(f"{where}.{lens}.duration_s: not a non-negative number or null")
    if entry.get("status") not in LENS_STATUSES:
        errors.append(f"{where}.{lens}.status: {entry.get('status')!r} not in {LENS_STATUSES}")
    for key in PARSER_LISTS:
        if key not in entry:
            errors.append(f"{where}.{lens}.{key}: missing")
        elif not (entry[key] is None or isinstance(entry[key], list)):
            errors.append(f"{where}.{lens}.{key}: not a list or null")
    for key in MEASURED + ("mode", "status", "skip_rule"):
        if key not in entry:
            errors.append(f"{where}.{lens}.{key}: missing")


def _repin_errors(record: dict, verdict: Any) -> list[str]:
    """``validate``'s reading of ``inputs_in_force``: a built record keeps its
    trail, so its verdict is held to it again (opensrm-d7ky.12)."""
    if not all(isinstance(e, dict) for e in record["audit_trail"]):
        return []  # a trail build refuses (bad_event)
    try:
        inputs, owed = inputs_in_force(record)
    except BuildRefused as exc:
        return [f"audit_trail: {exc}"]
    if not isinstance(verdict, dict):
        return []
    errors = []
    named = verdict.get(PINNED)
    if inputs is not None and not pinned_problems(named) and named != inputs:
        errors.append(f"verdict.{PINNED}: {_inputs_diff(named, inputs)}")
    if owed is not None and verdict.get("state") == "CLEAN":
        errors.append(f"verdict.state: CLEAN after the repin at {owed.get('ts')}, with no "
                      "green round0_rerun")
    return errors


def validate(record: Any) -> dict:
    """Errors against the section 6 shape, and notes that are not errors."""
    errors: list[str] = []
    notes: list[str] = []
    if not isinstance(record, dict):
        return {"valid": False, "errors": ["not a JSON object"], "notes": []}
    for key in DERIVED_KEYS:
        if key not in record:
            errors.append(f"{key}: missing")
    for key in ("bead", "repo", "branch", "base", "head"):
        if not _is_str_or_none(record.get(key)):
            errors.append(f"{key}: not a string or null")
    dr = record.get("diff_range")
    if isinstance(dr, dict) and len(dr) > 1:
        notes.append(f"multi_repo: {sorted(dr)}; repo, base and head stay null (opensrm-6kqs.4)")
        for key in ("repo", "base", "head"):
            if record.get(key) is not None:
                errors.append(f"{key}: set on a multi-repo gate (opensrm-6kqs.4: null over several repos)")
    rounds = record.get("rounds")
    if not isinstance(rounds, list):
        errors.append("rounds: not a list")
        rounds = []
    for i, rnd in enumerate(rounds):
        where = f"rounds[{i}]"
        if not isinstance(rnd, dict):
            errors.append(f"{where}: not an object")
            continue
        if rnd.get("n") != i + 1:
            errors.append(f"{where}.n: {rnd.get('n')!r}, expected {i + 1}")
        kind = rnd.get("kind")
        if kind not in KINDS:
            errors.append(f"{where}.kind: {kind!r} not in {KINDS}")
        for key in ("head", "started", "ended"):
            if not _is_str_or_none(rnd.get(key)):
                errors.append(f"{where}.{key}: not a string or null")
        a, b = _instant(rnd.get("started")), _instant(rnd.get("ended"))
        if a and b and b < a:
            errors.append(f"{where}: ended before started")
        lenses = rnd.get("lenses")
        if not isinstance(lenses, dict):
            errors.append(f"{where}.lenses: not an object")
            lenses = {}
        if kind in MODES:
            # Sequential gate: one lens per review or verify round (bead 4).
            if len(lenses) != 1:
                errors.append(f"{where}: a {kind} round has {len(lenses)} lenses, expected 1")
            for lens, entry in lenses.items():
                _check_lens(where, lens, entry, kind, errors)
        if kind == "fix":
            if lenses:
                errors.append(f"{where}: a fix round dispatches no lens")
            fx = rnd.get("fix")
            if not isinstance(fx, dict):
                errors.append(f"{where}.fix: missing or not an object")
            else:
                if not _is_str_or_none(fx.get("commit")):
                    errors.append(f"{where}.fix.commit: not a string or null")
                st = fx.get("statuses")
                if not isinstance(st, dict) or any(v not in FIX_STATUSES for v in st.values()):
                    errors.append(f"{where}.fix.statuses: not a map to {FIX_STATUSES}")
                if not isinstance(fx.get("scope_breaches"), list):
                    errors.append(f"{where}.fix.scope_breaches: not a list")
                if "dispute_actors" in fx:
                    da = fx["dispute_actors"]
                    if not isinstance(da, dict) or not da \
                            or any(v not in DISPUTE_ACTORS for v in da.values()):
                        errors.append(f"{where}.fix.dispute_actors: not a non-empty map "
                                      f"to {DISPUTE_ACTORS}")
                    elif isinstance(st, dict) and any(st.get(fp) != "disputed" for fp in da):
                        errors.append(f"{where}.fix.dispute_actors: names a finding "
                                      f"whose status is not disputed")
                if fx.get("commit") is None:
                    notes.append(f"{where}: fix round with no single commit")
        elif "fix" in rnd:
            errors.append(f"{where}: fix object on a {kind} round")
        if kind == "preflight":
            # Round 0 (opensrm-6kqs.5; shape opensrm-6kqs.20): round 1, its
            # R5-R33 hits under lenses.provenance, its steps under preflight.
            if i != 0:
                errors.append(f"{where}: a preflight round is round 1 or absent")
            problems = _preflight_round_problems(rnd)
            errors += [f"{where}.{p}" for p in problems]
            # A malformed round is reported above and not read for failure:
            # round0_failed must not interpret a shape it does not know.
            if not problems:
                errors += _round0_outcome_problems(rnd, record.get("verdict"), where,
                                                   len(rounds))
        elif "preflight" in rnd:
            errors.append(f"{where}: preflight object on a {kind} round")
    if isinstance(record.get("audit_trail"), list):
        # Which rule refused each replaced dispatch (opensrm-6kqs.14),
        # re-derived from the kept audit_trail; a trail build refuses has none.
        try:
            for lens, ts, rule in refused_dispatches(record):
                notes.append(f"refused dispatch {lens} {ts}: {rule}")
        except BuildRefused:
            pass
    verdict = record.get("verdict")
    if verdict is not None:
        errors += [f"verdict.{p}" if not p.startswith("not ") else f"verdict: {p}"
                   for p in verdict_problems(verdict)]
        if isinstance(dr, dict) and len(dr) > 1:
            errors.append("verdict: set on a multi-repo gate (opensrm-6kqs.6: one tree per verdict)")
        if folder_flow_on(record) and isinstance(verdict, dict) and PINNED not in verdict:
            errors.append(f"verdict: no {PINNED} in a gate-folder gate (opensrm-d7ky.2)")
    if isinstance(record.get("audit_trail"), list):
        errors += _repin_errors(record, verdict)
    problem = gate_folder_problem(record)
    if problem:
        errors.append(problem)
    errors += grouped_problems(record.get("bead"), *(record.get(k) for k in GROUPED_KEYS), dr)
    size = record.get("batch_size")
    if isinstance(size, dict):
        over = [f"{k} {size[k]} > {cap}" for k, cap in SOFT_CAP.items()
                if _count(size.get(k)) and size[k] > cap]
        if over:
            notes.append(f"batch over the soft cap: {', '.join(over)} "
                         "(grouped-gate.md item 6; a note, never a refusal)")
    return {"valid": not errors, "errors": errors, "notes": notes}


# ------------------------------------------------------------ verdict check

# Why the verdict check refuses (opensrm-6kqs.6, section 6 "Verdict check").
CHECK_REFUSALS = {
    "record_refused": "the record does not build (its reason follows)",
    "multi_repo": "a gate over several repos has no one tree: gate each repo on its own",
    "no_verdict": "the record carries no verdict (a gate archived before opensrm-6kqs.6, "
                  "or one that did not finish)",
    "bad_verdict": "the verdict is not the section 6 shape",
    "not_clean": "the verdict's state is not CLEAN",
    "tree_mismatch": "the tree checked is not the tree the verdict holds for",
}


class CheckError(RuntimeError):
    """The check could not run (exit 1): never a pass, never a refusal."""


def verdict_from(data: Any) -> tuple[dict | None, str | None, str]:
    """(verdict, refusal, detail) from a record or state file, or a bare
    verdict object (epic-executor's ``verdict.json``)."""
    if not isinstance(data, dict):
        return None, "bad_verdict", "not a JSON object"
    if "audit_trail" not in data and "rounds" not in data:
        problems = verdict_problems(data)
        return (None, "bad_verdict", "; ".join(problems)) if problems else (data, None, "")
    dr = data.get("diff_range")
    if isinstance(dr, dict) and len(dr) > 1:
        return None, "multi_repo", f"diff_range names {sorted(dr)}"
    try:
        built = build(data)
    except BuildRefused as exc:
        return None, "record_refused", str(exc)
    if built["verdict"] is None:
        return None, "no_verdict", f"bead {built.get('bead')}"
    return built["verdict"], None, ""


def tree_of(repo: str, ref: str) -> str:
    """``git rev-parse <ref>^{tree}`` in ``repo``; CheckError when git cannot say."""

    try:
        out = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet",
                              f"{ref}^{{tree}}"], capture_output=True, text=True, check=False)
    except OSError as exc:
        raise CheckError(f"git: {exc}") from exc
    tree = out.stdout.strip()
    if out.returncode != 0 or not _full_sha(tree):
        raise CheckError(f"git -C {repo}: {ref} names no tree ({out.stderr.strip() or out.returncode})")
    return tree


def check(data: Any, tree: str) -> dict:
    """Section 6's verdict check of ``data`` against ``tree`` (a full SHA):
    passes when the verdict is CLEAN and holds for exactly that tree."""
    verdict, reason, detail = verdict_from(data)
    out = {"ok": False, "reason": reason, "detail": detail, "tree": tree,
           "state": None, "tree_sha": None, "head_sha": None}
    if verdict is None:
        return out
    out.update(state=verdict["state"], tree_sha=verdict["tree_sha"], head_sha=verdict["head_sha"])
    if verdict["state"] != "CLEAN":
        out.update(reason="not_clean", detail=f"state {verdict['state']}")
    elif verdict["tree_sha"] != tree:
        out.update(reason="tree_mismatch",
                   detail=f"verdict holds for tree {verdict['tree_sha']} "
                          f"(head {verdict['head_sha']}); checked tree {tree}")
    else:
        out.update(ok=True, reason=None, detail="")
    return out


def _check_cli(args: list) -> int:
    usage = "usage: r5_record.py check <record|verdict.json> (--repo <path> [--ref <rev>] | --tree <sha>)"
    if not args or args[0].startswith("-"):
        print(usage, file=sys.stderr)
        return 1
    path, opts = args[0], args[1:]
    if len(opts) % 2 or any(o not in ("--repo", "--ref", "--tree") for o in opts[::2]):
        print(usage, file=sys.stderr)
        return 1
    o = {opts[i]: opts[i + 1] for i in range(0, len(opts), 2)}
    if len(o) != len(opts) // 2 or ("--tree" in o) == ("--repo" in o) or \
            ("--ref" in o and "--repo" not in o):
        print(usage, file=sys.stderr)
        return 1
    try:
        data = _load(path)
    except (OSError, ValueError) as exc:
        print(f"r5_record: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    if "--tree" in o:
        tree = o["--tree"].lower()
        if not _full_sha(tree):
            print(f"r5_record: --tree {o['--tree']!r} is not a full 40-hex SHA", file=sys.stderr)
            return 1
    else:
        try:
            tree = tree_of(o["--repo"], o.get("--ref", "HEAD"))
        except CheckError as exc:
            print(f"r5_record: {exc}", file=sys.stderr)
            return 1
    result = check(data, tree)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    if not result["ok"]:
        print(f"r5_record: verdict check refused: {result['reason']}: {result['detail']}",
              file=sys.stderr)
    return 0 if result["ok"] else 2


# --------------------------------------------------------------------- CLI

def _load(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def run_step(name: str, argv: list[str], cwd: str | None = None) -> dict:
    """Run one round-0 tool and measure it as r5-supervise's Round 0 step 1
    asks (opensrm-6kqs.21): its argv as given (no shell), its integer exit,
    ``duration_s`` from a monotonic clock, the last PREFLIGHT_TAIL_CHARS of
    its combined stdout and stderr, and the full output's length in bytes.
    A tool that cannot start has no exit (null), no output (0 bytes), and the
    reason it did not start as its tail. There is no timeout: the step ends
    when every process holding the output pipe closes it, a background child
    the tool left running included, so the caller's own timeout bounds a hung
    tool (an exit the tool never gave is not one to invent)."""
    started = time.monotonic()
    try:
        # No stdin: a tool that waits on it would hang round 0.
        done = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              check=False)
    except OSError as exc:
        code, raw, text = None, b"", f"could not start: {type(exc).__name__}: {exc}"
    else:
        code, raw = done.returncode, done.stdout
        text = raw.decode("utf-8", "replace")
    return {"name": name, "argv": list(argv), "exit": code,
            "duration_s": round(time.monotonic() - started, 3),
            "output_tail": text[-PREFLIGHT_TAIL_CHARS:], "output_bytes": len(raw)}


def _step_cli(args: list) -> int:
    usage = "usage: r5_record.py step <name> [--cwd <dir>] -- <argv...>"
    if "--" not in args:
        print(usage, file=sys.stderr)
        return 1
    split = args.index("--")
    head, argv = args[:split], args[split + 1:]
    cwd = None
    if len(head) == 3 and head[1] == "--cwd":
        cwd = head[2]
    elif len(head) != 1:
        head = []
    if not head or not head[0].strip() or not argv or (cwd is not None and cwd.startswith("-")):
        print(usage, file=sys.stderr)
        return 1
    if cwd is not None and not Path(cwd).is_dir():
        print(f"r5_record: {cwd} is not a directory", file=sys.stderr)
        return 1
    json.dump(run_step(head[0], argv, cwd), sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


# Why ``archive`` refuses, beyond build's REFUSALS and validate's errors.
ARCHIVE_REFUSALS = {
    "not_finished": "the state's status is not completed or failed (Final step 3 "
                    "sets it before 3a archives)",
    "bad_bead": "target_bead is not an opensrm-<id> string",
    "no_rounds": "the built record has no rounds: nothing the gate did is recorded",
    "invalid": "the built record fails validate",
    "archive_exists": "every 3a name is taken (r5-state-<id>-completed.json, "
                      "r5-state-<id>-<repo>-completed.json and its numbered names; "
                      "the detail names the first and last): name it by hand",
}


class ArchiveRefused(Exception):
    def __init__(self, reason: str, detail: str = ""):
        assert reason in ARCHIVE_REFUSALS, reason
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


# How many numbered names archive() tries after the two fixed names. A bead or
# batch gated again in one repo (a re-gate after merging main, opensrm-z1ru)
# takes -<repo>-2, then -3; nothing in practice reaches the cap, which only
# keeps the search finite.
ARCHIVE_NUMBERED = 99


def archive_names(ident: str, repo: Any) -> list:
    """The 3a names in the order archive() tries them: the two fixed names,
    r5-state-<id>-completed.json and r5-state-<id>-<repo>-completed.json, then
    the numbered names, r5-state-<id>-<repo>-2-completed.json and on
    (opensrm-m57x). A record with no single repo numbers off the plain
    name, r5-state-<id>-2-completed.json."""
    names = [f"r5-state-{ident}-completed.json"]
    base = ident
    if isinstance(repo, str):
        base = f"{ident}-{repo}"
        names.append(f"r5-state-{base}-completed.json")
    names += [f"r5-state-{base}-{n}-completed.json" for n in range(2, 2 + ARCHIVE_NUMBERED)]
    return names


def archive(state_path: Path, root: Path) -> Path:
    """r5-supervise Final step 3a as one step (opensrm-edix): build the state
    file, validate the record, write it under ``<root>/.claude`` as the first
    free name of ``archive_names`` (``r5-state-<id>-completed.json``, else
    ``r5-state-<id>-<repo>-completed.json``, else that name numbered from 2,
    opensrm-m57x), never over an existing file, and only then remove the
    state file. Returns the archive's path; BuildRefused or ArchiveRefused
    leave every file as it was. A re-run that finds its own record already
    under any of the 3a names (a run stopped between the write and the
    state's removal) only removes the state file. Archives written by hand
    skipped the build (no ``rounds[]``) on 2026-11-17/18; one command cannot
    be half-run."""
    data = _load(str(state_path))
    if not isinstance(data, dict) or data.get("status") not in ("completed", "failed"):
        status = data.get("status") if isinstance(data, dict) else None
        raise ArchiveRefused("not_finished", f"status {status!r}")
    bead = data.get("target_bead")
    if not isinstance(bead, str) or not bead.startswith("opensrm-") or bead == "opensrm-":
        raise ArchiveRefused("bad_bead", repr(bead))
    record = build(data)
    if not record["rounds"]:
        raise ArchiveRefused("no_rounds", bead)
    result = validate(record)
    if not result["valid"]:
        raise ArchiveRefused("invalid", "; ".join(result["errors"])[:300])
    ident = bead[len("opensrm-"):]
    names = archive_names(ident, record.get("repo"))
    directory = root / ".claude"
    # A run killed between the link and the state's removal leaves both; the
    # re-run finds its own record and finishes, rather than writing the gate
    # a second time under the next name (edix edge-cases pass).
    for name in names:
        try:
            done = _load(str(directory / name)) == record
        except (OSError, ValueError):
            done = False
        if done:
            state_path.unlink()
            return directory / name
    tmp = directory / f".r5-archive-{ident}-{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        for name in names:
            target = directory / name
            try:
                os.link(tmp, target)  # fails if target exists: never overwrites
            except FileExistsError:
                continue
            try:
                state_path.unlink()
            except OSError:
                # If the state file cannot be removed, take the archive back
                # out, so a re-run does not write the gate twice.
                target.unlink()
                raise
            return target
    finally:
        if tmp.exists():
            tmp.unlink()
    raise ArchiveRefused("archive_exists", f"{names[0]} to {names[-1]}")


def _archive_cli(args: list) -> int:
    usage = "usage: r5_record.py archive <state.json> --root <ecosystem root>"
    if len(args) != 3 or args[1] != "--root":
        print(usage, file=sys.stderr)
        return 1
    state_path, root = Path(args[0]), Path(args[2])
    if not (root / ".claude").is_dir():
        print(f"r5_record: {root}/.claude is not a directory", file=sys.stderr)
        return 1
    try:
        target = archive(state_path, root)
    # BuildRefused is a ValueError: the refusals are caught first.
    except (BuildRefused, ArchiveRefused) as exc:
        print(f"r5_record: archive refused: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"r5_record: cannot archive {state_path}: {exc}", file=sys.stderr)
        return 1
    print(target)
    return 0


def sweep(directory: Path) -> dict:
    """Build and validate every archived record in ``directory``."""
    outcome: dict[str, Any] = {"built": [], "refused": {}, "invalid": {}, "unreadable": {}}
    for path in sorted(directory.glob("r5-state-*-completed.json")):
        try:
            record = _load(str(path))
        except (OSError, ValueError) as exc:
            outcome["unreadable"][path.name] = str(exc)
            continue
        try:
            built = build(record)
        except BuildRefused as exc:
            outcome["refused"][path.name] = exc.reason
            continue
        except Exception as exc:  # noqa: BLE001  one bad archive must not hide the rest
            outcome["invalid"][path.name] = [f"build crashed: {type(exc).__name__}: {exc}"]
            continue
        result = validate(built)
        if result["valid"]:
            outcome["built"].append(path.name)
        else:
            outcome["invalid"][path.name] = result["errors"]
    total = sum(len(v) for v in outcome.values())
    outcome["ok"] = total > 0 and not outcome["invalid"] and not outcome["unreadable"]
    return outcome


def main(argv: list) -> int:
    if argv[:1] == ["check"]:
        return _check_cli(argv[1:])
    if argv[:1] == ["archive"]:
        return _archive_cli(argv[1:])
    if argv[:1] == ["step"]:
        return _step_cli(argv[1:])
    if len(argv) != 2 or argv[0] not in ("build", "validate", "sweep"):
        print("usage: r5_record.py build <state.json> | validate <record.json> | sweep <dir>"
              " | archive <state.json> --root <dir> | step <name> [--cwd <dir>] -- <argv...>"
              " | check <record|verdict.json> (--repo <path> [--ref <rev>] | --tree <sha>)",
              file=sys.stderr)
        return 1
    command, path = argv
    if command == "sweep":
        if not Path(path).is_dir():
            print(f"r5_record: {path} is not a directory", file=sys.stderr)
            return 1
        result = sweep(Path(path))
        json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")
        return 0 if result["ok"] else 2
    try:
        data = _load(path)
    except (OSError, ValueError) as exc:
        print(f"r5_record: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    if command == "build":
        try:
            out = build(data)
        except BuildRefused as exc:
            print(f"r5_record: refused: {exc}", file=sys.stderr)
            return 2
        json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    result = validate(data)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
