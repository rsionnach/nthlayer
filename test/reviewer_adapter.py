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
- No confidence (``nthlayer.decision.confidence`` is not set), no reversals,
  and no outcomes from this module yet: a gate's outcome comes only from an
  escape Rob has marked, and a block gets none.
- Every event carries the record's own time (A1 T1): the reviewer's
  ``findings_received`` and the gate's ``verdict_recorded`` timestamp.

A record ``scripts/r5_record.py`` refuses to build (a named reason, such as
``verify_count_mismatch``) emits nothing, and neither does a dry run; a
``findings_received`` event with no ``counts`` is skipped, never read as a
pass. Each is reported in the summary, by reason.

The collector stamps each counter delta with its arrival time, not the
event's, so a replay of the whole archive at once would be one burst in every
``rate()`` window. Events are therefore paced (``--rate``) in the order of
their own times. The escape-rate SLO reads totals, not a window.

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
import sys
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import r5_record  # noqa: E402  (scripts/ is not a package)

SERVICE_NAME = "r5-gate"
GATE = "gate"
PASS = "pass"
BLOCK = "block"
BLOCKING_SEVERITIES = ("critical", "important")
RECORD_GLOB = "r5-state-*-completed.json"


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


@dataclass
class Summary:
    records: int = 0
    emitted_from: int = 0
    skipped: Counter = None  # reason -> records or events
    decisions: Counter = None  # (type, value) -> count

    def __post_init__(self) -> None:
        self.skipped = Counter()
        self.decisions = Counter()

    def to_dict(self) -> dict:
        return {
            "records": self.records,
            "records_with_decisions": self.emitted_from,
            "skipped": dict(sorted(self.skipped.items())),
            "decisions": {f"{t}:{v}": n for (t, v), n in sorted(self.decisions.items())},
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


def load_decisions(records_dir: Path, summary: Summary) -> list[Decision]:
    """Every decision in every archive under ``records_dir``, oldest first."""
    paths = sorted(records_dir.glob(RECORD_GLOB))
    if not paths:
        raise SystemExit(f"[reviewer-adapter] no {RECORD_GLOB} under {records_dir}")
    decisions: list[Decision] = []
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
        decisions.extend(decisions_from_record(record, summary))
    decisions.sort(key=lambda d: (d.timestamp, d.id))
    return decisions


def paced(decisions: list[Decision], rate: float) -> Iterator[Decision]:
    """Yield the decisions at ``rate`` per second (0: as fast as possible)."""
    interval = 1.0 / rate if rate > 0 else 0.0
    for d in decisions:
        yield d
        if interval:
            time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--records", type=Path, required=True,
                        help="directory holding the r5-state-*-completed.json archives")
    parser.add_argument("--rate", type=float, default=20.0,
                        help="decisions emitted per second (default 20; 0 = no pacing)")
    parser.add_argument("--otlp-endpoint", default="http://localhost:4317",
                        help="OTLP gRPC endpoint (default http://localhost:4317)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the decisions as JSON lines; emit nothing")
    parser.add_argument("--summary", type=Path,
                        help="write the JSON summary to this file instead of stderr")
    args = parser.parse_args(argv)
    if args.rate < 0:
        parser.error("--rate must not be negative")

    summary = Summary()
    decisions = load_decisions(args.records, summary)

    if args.dry_run:
        for d in decisions:
            print(json.dumps({"timestamp": d.timestamp.isoformat(), "bead": d.bead,
                              **d.attributes()}))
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
        for d in paced(decisions, args.rate):
            emit_event("nthlayer.decision", d.attributes(), timestamp=d.timestamp)
    report = json.dumps(summary.to_dict(), indent=2)
    if args.summary is not None:
        args.summary.write_text(report + "\n")
    else:
        print(report, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
