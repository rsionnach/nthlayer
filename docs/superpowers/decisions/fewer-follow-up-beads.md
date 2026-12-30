# Decision: fewer follow-up beads

**Status:** DECIDED 2026-12-30 (Rob), opensrm-v72rq.

**Context:** Work was closing about as fast as it was filed, but much of what
was filed came from the work itself. Counted over the bead database and the 303
gates started from 2026-12-10 to 2026-12-30:

| | |
|---|---|
| New beads per closed bead (batch beads left out) | 0.4 to 0.6, estimated |
| Beads raised by other work | at least 195 of 448 |
| Of those, in the same repo as the bead that raised them | about two thirds |
| Of those, from MINOR findings or advisory notes | at least 70, 64 of them P3 or P4 |
| Reviews per bead, gated alone | 5.8 |
| Reviews per bead, in a batch | 2.5 |
| P3 and P4 beads gated alone | 85 |

Origins come from matching words in titles and descriptions, checked on a
sample by hand, so those rows are estimates. The longest chain was seven beads,
each raised by the one before, and ended in the wording of a Bench label.

Two causes were in the procedure. The advisory reads ran after the blocking
passes, so nobody would review a fix for their notes, and any note whose fix
changed behaviour was filed. And nothing said what is not worth a bead.

## Decision

1. **Fix small finds in the branch.** A bug found on the way is fixed there
   when it is in a file the branch already changes, small, and no contract or
   design change, while a blocking review will still read it.
2. **Advisory reads run first.** Clarity and excellence run after round 0 and
   before the blocking passes. Their notes are settled in one fold-in commit,
   which all three blocking lenses then read.
3. **Polish is not filed.** It is fixed now or dropped with a line in the PR
   body. A follow-up bead never spawns a P3 or P4 follow-up.
4. **P3 and P4 beads are gated in batches**, by theme if they can be and by
   repository if not. Alone only when urgent, blocking, or asked for by name.

The working rules are in `docs/r5-gate.md` ("A bug or note found on the way",
"The roster", "Grouped gates"), `skills/lane` and `skills/r5-supervise`. The
gate itself is unchanged: the same five lenses, the same three blocking, the
same verdict on the same tree. No script enforces the order or the filing rule.

## Canonical alternative (rejected)

- **Fix every bug in place.** Batches already run past the 400-line cap, and
  the largest needed the most provenance rounds. An unrelated fix in another
  module also makes the diff harder to review.
- **Keep the advisory reads last and re-gate after a behaviour change.** It
  costs a second gate for a note that never blocked.
- **Run them first and again at the end.** Two more reviews per gate, to catch
  naming in the blocking passes' own fixes.
- **One standing "polish" bead per repo.** It collects what nobody will do, and
  is a backlog under another name.

## What's routed to no-ops

- Notes on code the blocking passes add are no longer raised by clarity or
  excellence.
- A dropped note is recorded only in the PR body. Nothing tracks it.
- `docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md` still says the
  advisory lenses read the final tree. It is the Phase A plan as written; this
  decision replaces that line.
- Deferred beads are untouched (Rob, 2026-12-30: they stay).

## When the decision unwinds

- **A defect that reached `main` was in a "Not done" line.** Tighten rule 3
  first: that note was a defect, not polish.
- **Fold-ins make the blocking passes longer.** If reviews per bead rise
  against the figures above, put the advisory reads back at the end.
- Unwinding is a change of order in the skill text. The record and the scripts
  read a gate in either order.

## Cross-references

- `docs/r5-gate.md`, `skills/lane/SKILL.md`, `skills/r5-supervise/SKILL.md`.
- [grouped-gate.md](grouped-gate.md), amended by rule 4.
- `test/test_r5_gate.py`, the advisory-first gate.
