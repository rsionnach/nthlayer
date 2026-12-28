#!/usr/bin/env python3
"""reviewer_adapter.py — the R5 gate's reviewer as an ai-gate (opensrm-lw3j).

Reads the archived R5 gate records (``r5-state-*-completed.json``, written by
``/r5-supervise`` and ``scripts/r5_record.py archive``) and emits each review
decision the AI reviewer made as an OpenSRM Addendum A1 §4.1
``nthlayer.decision`` event, as ``fake-service.py`` does for the demo's fraud
gate. The OTel Collector in ``test/docker-compose.yml`` counts them into
``nthlayer_decisions_total``, and ``demo/specs/r5-gate.yaml`` is the
manifest NthLayer measures the reviewer by.

Rob's rulings (2026-12-07, recorded on opensrm-lw3j and opensrm-e5tn):

- An adapter in the front door reads the gate records; cúramóir's code does
  not change and no worker emits for it.
- Two kinds of decision (``nthlayer.decision.type``):
  - a lens decision, named after the lens (``correctness``, ``edge_cases``,
    ``provenance``, and ``clarity`` / ``excellence`` in the records where they
    were blocking): one reviewer's answer in one review or re-review. Value
    ``block`` when it reported a CRITICAL or IMPORTANT finding, else ``pass``.
  - ``gate``: the overall verdict on a tree, ``pass`` for CLEAN and ``block``
    for any other state, only from a record that shows how the gate ended
    (a ``verdict_recorded`` event), and only when a reviewer ran in it: a
    gate that ended in round 0 (PREFLIGHT_FAILED, the scripts' refusal before
    any review) is no decision of the reviewer's and is counted as skipped.
- No confidence (``nthlayer.decision.confidence`` is not set) and no
  reversals.
- Every decision carries the record's own time (A1 T1): the reviewer's
  ``findings_received`` and the gate's ``verdict_recorded`` timestamp.

Outcomes (Rob, 2026-12-18 and 2026-12-19, opensrm-qfdv): only a gate ``pass``
gets an A1 §4.3 ``nthlayer.outcome``; a block and a lens answer get none.

- ``incorrect`` (source ``marked_escape``, type ``defect``) when a
  ``scripts/r5_corpus.py`` KNOWN_ESCAPES entry names the gate, at the entry's
  ``determined`` time. An entry without one gives no outcome. An entry's
  optional ``gate_head`` (a prefix of the passed verdict's ``head_sha``)
  names the one gate it escaped: the bead's other gates are judged as if it
  had no entry. A key without ``gate_head`` that more than one gate passed
  gives none of them an outcome (``escape_ambiguous_record``), since which
  gate missed it is not recorded, and so does a ``gate_head`` that is not 7
  to 40 lower-case hex, or whose record has no readable verdict head
  (``escape_gate_head_unreadable``), or that names none of
  the bead's passed gates (``escape_gate_head_unmatched``) (opensrm-ipem).
- ``correct`` (source ``escape_window_silence``, type ``none``) when the
  manifest's ``outcome_signal.window`` has passed since the decision, no
  escape candidate on the gate awaits vetting (PENDING_ESCAPE_CANDIDATES),
  and the window ended before the last candidate sweep
  (CANDIDATES_SWEPT_THROUGH), at the decision's time plus the window:
  silence decides it then.
- No ``correct`` at all while no ``incorrect`` exists: a replay before the
  first confirmed escape emits no outcome.

The window is read from the manifest (``--manifest``, default
``demo/specs/r5-gate.yaml``), never hard-coded here.

A record ``scripts/r5_record.py`` refuses to build (a named reason, such as
``verify_count_mismatch``) emits nothing, and neither does a dry run; a
``findings_received`` event with no ``counts`` is skipped, never read as a
pass. Each is reported in the summary, by reason.

The collector stamps each counter delta with its arrival time, not the
event's, so a replay of the whole archive at once would be one burst in every
``rate()`` window. Events are therefore paced (``--rate``) in the order of
their own times. The outcomes SLO's A1 ratio reads ``increase()`` over its
window, which counts a counter's first burst only because the demo's
Prometheus ingests a zero at each series' created time (opensrm-qfdv).

Usage (from the front door's root; the otel extra comes from nthlayer-common):

    uv run --directory ../nthlayer-common --extra otel \\
        python "$PWD/test/reviewer_adapter.py" --records ../.claude --rate 20
    python test/reviewer_adapter.py --records ../.claude --dry-run   # JSONL, emits nothing

The decision ids are derived from the record, so a second replay emits the
same ids; the collector's counters still count both (A1 §4.6 C1 dedupes on
the id where events are stored, which counters are not).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import r5_corpus  # noqa: E402  (scripts/ is not a package)
import r5_record  # noqa: E402

SERVICE_NAME = "r5-gate"
GATE = "gate"
PASS = "pass"
BLOCK = "block"
BLOCKING_SEVERITIES = ("critical", "important")
RECORD_GLOB = "r5-state-*-completed.json"
DEFAULT_MANIFEST = Path(__file__).resolve().parent.parent / "demo" / "specs" / "r5-gate.yaml"

# A1 §4.3 values. The two sources are distinct so a silence-derived
# `correct` is never read as a vetted one (ruling condition 4).
CORRECT = "correct"
INCORRECT = "incorrect"
SOURCE_MARKED_ESCAPE = "marked_escape"
SOURCE_WINDOW_SILENCE = "escape_window_silence"
OUTCOME_TYPES = {INCORRECT: "defect", CORRECT: "none"}

# Escape candidates on a recorded clean gate that Rob has not yet ruled on,
# keyed (gated bead, repo) as KNOWN_ESCAPES is, a grouped gate's members
# looked up as well as its batch. The candidates come from
# planning/2026-12-07-lw3j-escape-candidates.md, less the twelve Rob ruled
# not escapes on 2026-12-08; a gate listed here gets no outcome until each
# candidate is traced and ruled on (moved to KNOWN_ESCAPES, or removed).
# Candidates whose gates have no record (opensrm-pnmv, opensrm-wo62.1) give
# no gate decision, so they are not listed.
#
# The table is only as current as the sweep that filled it. A bug found
# after CANDIDATES_SWEPT_THROUGH is in no sweep yet, so a gate whose window
# ends after that time could hold a candidate nobody has listed: it gets no
# `correct` (ruling condition 2). A new sweep updates the table and moves
# the time forward. Marked escapes are unaffected: they are confirmed.
#
# Sweep of 2026-12-21 (opensrm-tmlc): qdem, oljj and wdhy traced and ruled not
# escapes (qdem closed without a fix as srm/v1-only; oljj's gap was outside
# omij's diff; wdhy's lines predate wnub's goldens-only range), as were the
# bugs filed since the first sweep against gated beads. tyid's two open bugs
# join 8vyl. The traces: planning/2026-12-21-tmlc-escape-verdicts.md at the
# ecosystem root.
CANDIDATES_SWEPT_THROUGH = datetime.datetime(2026, 12, 21, 20, 42, 19, tzinfo=datetime.UTC)
PENDING_ESCAPE_CANDIDATES = {
    ("opensrm-b9m8", "nthlayer-generate"): ("opensrm-8vyl",),
    ("opensrm-tyid", "nthlayer-common"): ("opensrm-gqx0", "opensrm-y7u9"),
}

# OpenSRM v2's Duration (spec/v2/schema.json): an integer and a unit.
DURATION = re.compile(r"[0-9]+(ms|s|m|h|d|w)")
DURATION_UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


@dataclass(frozen=True)
class Decision:
    """One nthlayer.decision event, before emission."""

    id: str
    type: str
    value: str
    timestamp: datetime.datetime
    bead: str

    def attributes(self) -> dict[str, object]:
        """The A1 §4.1 attributes. Confidence is deliberately absent."""
        return {
            "nthlayer.decision.id": self.id,
            "nthlayer.decision.type": self.type,
            "nthlayer.decision.value": self.value,
            # The supervisor acts on each answer, and closes the bead on a
            # CLEAN verdict, without a human approving it first.
            "nthlayer.decision.autonomous": True,
            # A finding can be disputed and a closed bead reopened.
            "nthlayer.decision.reversible": True,
        }


@dataclass(frozen=True)
class Outcome:
    """One nthlayer.outcome event, before emission."""

    decision_id: str
    value: str
    source: str
    timestamp: datetime.datetime
    bead: str

    @property
    def id(self) -> str:
        """For ordering beside the decisions; an outcome has no id of its own
        in A1 §4.3, and one decision gets at most one here."""
        return "r5o-" + hashlib.sha256(self.decision_id.encode()).hexdigest()[:32]

    def attributes(self) -> dict[str, object]:
        """The A1 §4.3 attributes: the Required three, and the type."""
        return {
            "nthlayer.outcome.decision_id": self.decision_id,
            "nthlayer.outcome.value": self.value,
            "nthlayer.outcome.source": self.source,
            "nthlayer.outcome.type": OUTCOME_TYPES[self.value],
        }


@dataclass
class Summary:
    records: int = 0
    emitted_from: int = 0
    skipped: Counter = None  # reason -> records or events
    decisions: Counter = None  # (type, value) -> count
    outcomes: Counter = None  # (value, source) -> count

    def __post_init__(self) -> None:
        self.skipped = Counter()
        self.decisions = Counter()
        self.outcomes = Counter()

    def to_dict(self) -> dict:
        return {
            "records": self.records,
            "records_with_decisions": self.emitted_from,
            "skipped": dict(sorted(self.skipped.items())),
            "decisions": {f"{t}:{v}": n for (t, v), n in sorted(self.decisions.items())},
            "outcomes": {f"{v}:{src}": n for (v, src), n in sorted(self.outcomes.items())},
        }


def _instant(ts: object) -> datetime.datetime | None:
    """An aware datetime from an ISO-8601 timestamp, or None. A naive one is
    refused: its offset is unknown, so its place in time is too."""
    if not isinstance(ts, str):
        return None
    try:
        when = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _decision_id(bead: str, started: str, ordinal: int) -> str:
    """Stable across replays: the same record yields the same ids. A gate
    run is its bead and start (a bead gated twice has two), and the event's
    place in that run's audit trail names the decision; real trails hold
    two reviews of one lens stamped in the same second."""
    key = json.dumps([bead, started, ordinal], separators=(",", ":"))
    return "r5-" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _blocking_lenses(record: dict) -> set[str]:
    passes = record.get("passes")
    if not isinstance(passes, list):
        return set()
    return {r5_record.schema_lens(p) for p in passes if isinstance(p, str)}


def _blocking_count(counts: object) -> int | None:
    """CRITICAL + IMPORTANT from a findings_received ``counts``, or None when
    it is not a mapping of non-negative integers (never read as zero)."""
    if not isinstance(counts, dict):
        return None
    total = 0
    for key in BLOCKING_SEVERITIES:
        value = counts.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        total += value
    return total


def decisions_from_record(record: dict, summary: Summary) -> list[Decision]:
    """Every decision one gate record shows, in audit-trail order."""
    summary.records += 1
    if record.get("dry_run"):
        summary.skipped["record:dry_run"] += 1
        return []
    try:
        r5_record.build(record)
    except r5_record.BuildRefused as refused:
        summary.skipped[f"record:refused:{refused.reason}"] += 1
        return []
    bead = record.get("target_bead")
    started = record.get("started_at")
    if not isinstance(bead, str) or not isinstance(started, str):
        summary.skipped["record:no_bead_or_start"] += 1
        return []
    blocking = _blocking_lenses(record)
    trail = record.get("audit_trail") or []
    reviewed = any(isinstance(e, dict) and e.get("event") == "findings_received" for e in trail)
    out: list[Decision] = []
    for ordinal, event in enumerate(trail):
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "findings_received":
            lens = event.get("pass")
            lens = r5_record.schema_lens(lens) if isinstance(lens, str) else None
            if lens not in blocking:
                summary.skipped["event:lens_not_blocking"] += 1
                continue
            blockers = _blocking_count(event.get("counts"))
            when = _instant(event.get("ts"))
            if blockers is None:
                summary.skipped["event:no_counts"] += 1
                continue
            if when is None:
                summary.skipped["event:no_time"] += 1
                continue
            out.append(Decision(_decision_id(bead, started, ordinal),
                                lens, BLOCK if blockers else PASS, when, bead))
        elif kind == "verdict_recorded":
            state = event.get("state")
            when = _instant(event.get("ts"))
            if not isinstance(state, str) or when is None:
                summary.skipped["event:verdict_unreadable"] += 1
                continue
            if not reviewed:
                summary.skipped["event:verdict_without_review"] += 1
                continue
            out.append(Decision(_decision_id(bead, started, ordinal),
                                GATE, PASS if state == "CLEAN" else BLOCK, when, bead))
    if out:
        summary.emitted_from += 1
    for d in out:
        summary.decisions[(d.type, d.value)] += 1
    return out


def parse_duration(text: object) -> datetime.timedelta:
    """An OpenSRM v2 Duration as a timedelta. ValueError for anything the
    schema's pattern refuses, and for zero: a zero wait would read every
    gate's silence as its outcome the moment it passed."""
    match = DURATION.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError(f"not an OpenSRM Duration: {text!r}")
    seconds = int(text[: match.start(1)]) * DURATION_UNITS[match.group(1)]
    if seconds <= 0:
        raise ValueError(f"an outcome window must be longer than zero: {text!r}")
    try:
        window = datetime.timedelta(seconds=seconds)
        # A window that cannot be added to a date in this era cannot be
        # waited out either.
        datetime.datetime(2000, 1, 1) + window
    except OverflowError:
        raise ValueError(f"an outcome window too long to add to a date: {text!r}") from None
    return window


def outcome_window(manifest: Path) -> datetime.timedelta:
    """``outcome_signal.window`` of the manifest's ``outcomes`` judgment SLO,
    read through nthlayer-common's manifest parser (``load_manifest``; the
    signal is ``SLODefinition.measurement.outcome_signal`` since common 6.2.1,
    opensrm-ecna), so the adapter accepts exactly the manifests NthLayer does.
    SystemExit when the parser refuses the manifest or it holds no such
    window (each naming the manifest), and when the installed common is
    older than 6.2.1 (naming the floor)."""
    # only here: the decision path needs no nthlayer-common
    from nthlayer_common.manifest import ManifestLoadError, load_manifest

    try:
        loaded = load_manifest(str(manifest))
    except (OSError, ManifestLoadError, ValueError) as exc:
        raise SystemExit(f"[reviewer-adapter] cannot load {manifest}: {exc}") from exc
    found = [s for s in loaded.slos if s.judgment_type == "outcomes"]
    if len(found) != 1:
        raise SystemExit(f"[reviewer-adapter] {manifest} declares {len(found)} outcomes "
                         "judgment SLOs; the outcome window needs one")
    measurement = found[0].measurement
    if measurement is not None and not hasattr(measurement, "outcome_signal"):
        raise SystemExit("[reviewer-adapter] nthlayer-common is too old to read outcome_signal; "
                         "install nthlayer-common>=6.2.1,<7 (opensrm-ecna)")
    signal = measurement.outcome_signal if measurement is not None else None
    try:
        return parse_duration(signal.window if signal else None)
    except ValueError as exc:
        raise SystemExit(f"[reviewer-adapter] {manifest}: outcome_signal.window: {exc}") from exc


def _gate_beads(record: dict) -> list[str]:
    """The beads a gate answers for: a grouped gate's members, then its batch."""
    members = record.get("members")
    return [*(members if isinstance(members, list) else []), record.get("target_bead")]


def _verdict_head(record: dict) -> str | None:
    """The head_sha of the record's last verdict_recorded event, if readable."""
    heads = [e.get("head_sha") for e in record.get("audit_trail") or []
             if isinstance(e, dict) and e.get("event") == "verdict_recorded"]
    return heads[-1] if heads and isinstance(heads[-1], str) and heads[-1] else None


def _repos(record: dict) -> list[str]:
    diff_range = record.get("diff_range")
    return sorted(diff_range) if isinstance(diff_range, dict) else []


_HEX = frozenset("0123456789abcdef")


def passed_heads(records_decisions: list[tuple[dict, list[Decision]]]
                 ) -> dict[tuple[str, str], list[str | None]]:
    """Each (bead, repo) a gate passed for, with the verdict head of every
    record that passed it, one per record (a grouped gate's members and batch
    each get the record's)."""
    passed: dict[tuple[str, str], list[str | None]] = {}
    for record, decisions in records_decisions:
        if any(d.type == GATE and d.value == PASS for d in decisions):
            head = _verdict_head(record)
            for key in {(bead, repo) for bead in _gate_beads(record) for repo in _repos(record)}:
                passed.setdefault(key, []).append(head)
    return passed


def _readable_gate_head(gate_head: object) -> bool:
    """A prefix a verdict head_sha (40 lower-case hex, r5_record) can have."""
    return isinstance(gate_head, str) and 7 <= len(gate_head) <= 40 and set(gate_head) <= _HEX


def outcome_for_gate(record: dict, decision: Decision, window: datetime.timedelta,
                     now: datetime.datetime, summary: Summary,
                     passed: dict[tuple[str, str], list[str | None]] | None = None
                     ) -> Outcome | None:
    """The outcome of one gate pass, or None (counted in ``summary.skipped``).
    ``passed`` is passed_heads over the whole replay; without it, each key is
    taken as passed by this record alone."""
    repos = _repos(record)
    if not repos:
        summary.skipped["outcome:no_repo"] += 1
        return None
    escapes = []
    for repo in repos:
        try:
            hit = r5_corpus.escape_for(record, repo)
        except r5_corpus.CorpusError:
            summary.skipped["outcome:escape_ambiguous"] += 1
            return None
        if hit is None:
            continue
        key, escape = hit
        heads = (passed or {}).get(key, [])
        if "gate_head" not in escape:
            if len(heads) > 1:
                summary.skipped["outcome:escape_ambiguous_record"] += 1
                return None
        else:
            gate_head, head = escape["gate_head"], _verdict_head(record)
            if not _readable_gate_head(gate_head) or head is None:
                summary.skipped["outcome:escape_gate_head_unreadable"] += 1
                return None
            if passed is not None and not any(h and h.startswith(gate_head) for h in heads):
                # Names no gate this bead passed: which one missed it is unknown.
                summary.skipped["outcome:escape_gate_head_unmatched"] += 1
                return None
            if not head.startswith(gate_head):
                continue  # another of this bead's gates missed it
        escapes.append(escape)
    if escapes:
        times = [_instant(escape.get("determined")) for escape in escapes]
        if None in times:
            summary.skipped["outcome:escape_undated"] += 1
            return None
        determined = min(times)
        if not decision.timestamp <= determined <= now:
            # Confirmed before its gate ended, or in the future: a mistyped
            # time, and an outcome stamped with it would misplace the escape.
            summary.skipped["outcome:escape_time_out_of_range"] += 1
            return None
        return Outcome(decision.id, INCORRECT, SOURCE_MARKED_ESCAPE, determined, decision.bead)
    if any((bead, repo) in PENDING_ESCAPE_CANDIDATES
           for bead in _gate_beads(record) for repo in repos):
        summary.skipped["outcome:candidate_pending"] += 1
        return None
    due = decision.timestamp + window
    if due > now:
        summary.skipped["outcome:within_window"] += 1
        return None
    if due > CANDIDATES_SWEPT_THROUGH:
        summary.skipped["outcome:window_after_candidate_sweep"] += 1
        return None
    return Outcome(decision.id, CORRECT, SOURCE_WINDOW_SILENCE, due, decision.bead)


def outcomes_from_record(record: dict, decisions: list[Decision], window: datetime.timedelta,
                         now: datetime.datetime, summary: Summary,
                         passed: dict[tuple[str, str], list[str | None]] | None = None
                         ) -> list[Outcome]:
    """The outcome of each gate pass among one record's decisions."""
    out = []
    for d in decisions:
        if d.type == GATE and d.value == PASS:
            outcome = outcome_for_gate(record, d, window, now, summary, passed)
            if outcome is not None:
                out.append(outcome)
    return out


def no_correct_before_an_incorrect(outcomes: list[Outcome], summary: Summary) -> list[Outcome]:
    """Ruling condition 1: while no ``incorrect`` exists, emit no ``correct``."""
    if any(o.value == INCORRECT for o in outcomes):
        return outcomes
    if outcomes:
        summary.skipped["outcome:no_confirmed_escape_yet"] += len(outcomes)
    return []


def load(records_dir: Path, summary: Summary, window: datetime.timedelta | None = None,
         now: datetime.datetime | None = None) -> tuple[list[Decision], list[Outcome]]:
    """Every decision and, given a window, every outcome in every archive
    under ``records_dir``, each list oldest first."""
    paths = sorted(records_dir.glob(RECORD_GLOB))
    if not paths:
        raise SystemExit(f"[reviewer-adapter] no {RECORD_GLOB} under {records_dir}")
    if window is not None and now is None:
        raise ValueError("outcomes need the time they are judged at")
    records: list[tuple[dict, list[Decision]]] = []
    for path in paths:
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            summary.records += 1
            summary.skipped["record:unreadable"] += 1
            continue
        if not isinstance(record, dict):
            summary.records += 1
            summary.skipped["record:not_an_object"] += 1
            continue
        records.append((record, decisions_from_record(record, summary)))
    decisions = [d for _, found in records for d in found]
    outcomes: list[Outcome] = []
    if window is not None:
        passed = passed_heads(records)
        for record, found in records:
            outcomes.extend(outcomes_from_record(record, found, window, now, summary, passed))
    decisions.sort(key=lambda d: (d.timestamp, d.id))
    outcomes = sorted(no_correct_before_an_incorrect(outcomes, summary),
                      key=lambda o: (o.timestamp, o.id))
    for o in outcomes:
        summary.outcomes[(o.value, o.source)] += 1
    return decisions, outcomes


def paced(events: list, rate: float) -> Iterator:
    """Yield the events at ``rate`` per second (0: as fast as possible)."""
    interval = 1.0 / rate if rate > 0 else 0.0
    for event in events:
        yield event
        if interval:
            time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--records", type=Path, required=True,
                        help="directory holding the r5-state-*-completed.json archives")
    parser.add_argument("--rate", type=float, default=20.0,
                        help="events (decisions and outcomes) emitted per second"
                             " (default 20; 0 = no pacing)")
    parser.add_argument("--otlp-endpoint", default="http://localhost:4317",
                        help="OTLP gRPC endpoint (default http://localhost:4317)")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST,
                        help="the manifest whose outcomes SLO declares outcome_signal.window"
                             " (default demo/specs/r5-gate.yaml)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the decisions and outcomes as JSON lines; emit nothing")
    parser.add_argument("--summary", type=Path,
                        help="write the JSON summary to this file instead of stderr")
    args = parser.parse_args(argv)
    if args.rate < 0:
        parser.error("--rate must not be negative")

    summary = Summary()
    window = outcome_window(args.manifest)
    decisions, outcomes = load(args.records, summary, window,
                               datetime.datetime.now(datetime.UTC))
    # One stream in event-time order; an outcome is never earlier than its
    # decision (the window is positive, and an escape is confirmed later).
    events = sorted([*decisions, *outcomes], key=lambda e: (e.timestamp, e.id))

    if args.dry_run:
        for e in events:
            print(json.dumps({"timestamp": e.timestamp.isoformat(), "bead": e.bead,
                              **e.attributes()}))
    else:
        # The provider flushes its batch at interpreter exit
        # (nthlayer_common.telemetry installs it with shutdown_on_exit).
        from nthlayer_common.telemetry import emit_event, init_telemetry

        status = init_telemetry(SERVICE_NAME, endpoint=args.otlp_endpoint)
        if not status.exporting:
            raise SystemExit(
                f"[reviewer-adapter] telemetry not exporting ({status.value}); "
                "run with nthlayer-common's otel extra (see the module docstring)"
            )
        for e in paced(events, args.rate):
            name = "nthlayer.outcome" if isinstance(e, Outcome) else "nthlayer.decision"
            emit_event(name, e.attributes(), timestamp=e.timestamp)
    report = json.dumps(summary.to_dict(), indent=2)
    if args.summary is not None:
        args.summary.write_text(report + "\n")
    else:
        print(report, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
