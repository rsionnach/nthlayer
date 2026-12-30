# Decision: gate a batch of beads as one unit

**Status:** DECIDED 2026-12-17 (Rob), under opensrm-thm6. The tooling it
needs is in the child beads listed below. Until they land, every bead is
gated on its own, as before, and nothing here applies.

**Context:** opensrm-thm6. The R5 gate has run once per task bead since it
began, and on 2026-11-03 the R5 Gate v2 spec made that a decision ("No
batching across beads; no landing on main before the gate", §7). This
decision lifts the first half and keeps the second. Related: the gate
description `docs/r5-gate.md`, the spec
`docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md` (amended at
v1.20 for this), and cúramóir's `docs/r5-gate-v2-curamoir-spec.md` (mirrored
at its v1.22).

**Terminology.** The specs already say "batched gate" for something else:
the lenses dispatched in parallel (Phase B). This decision is about how many
beads one gate covers, so it says **grouped gate** and **batch bead**, and
the record fields are `members`, `batch_size` and `dropped`.

## The problem, measured

Every gate carries a fixed cost that does not depend on the size of the
diff: the lock, eco-doctor, a full-suite round 0, at least five sequential
reviewer dispatches (three blocking, two advisory), the record and archive,
and then a PR, CI, a release-please PR, its CI and a PyPI publish. Over the
313 archived gate records (258 beads) at 2026-12-17, the median gate took 8
sequential model steps, and the longest 28 (`.claude/bin/r5-baseline.sh`).

In the two days before this decision:

- opensrm-8jpp paid for three gates and three release chains (opensrm,
  nthlayer-common, nthlayer-generate).
- The nthlayer-generate gate in that set ran all five lenses on a floor bump
  and golden files Rob had already approved line by line.
- opensrm-e8sd paid for a fourth release chain (nthlayer-workers 5.5.1) for a
  change of about 60 lines, and its follow-ups opensrm-le9v and opensrm-iwax
  touch the same module and would each pay another.

The gate's value did not come from its per-bead shape. The two escapes
`CLAUDE.md` records as the reason the gate is enforced (opensrm-z3ab,
opensrm-3470) came from merging before gating, not from gating several beads
together. Over the same 313 records, the blocking CRITICALs came from
provenance (258), correctness (15) and edge-cases (14), and every one of
those lenses reads a diff, not a bead.

## Decision

A batch of related beads in **one repository** is gated as one unit: one
branch, one combined diff, one gate, one verdict keyed to the tree, one PR
and one release. Gate before merge does not change.

1. **The batch is a bead.** A batch bead is an epic whose children are the
   members. Its id is the gate's target: the lock's `--target`, the state
   file's `target_bead`, the report directory, the archive name
   (`r5-state-<batch>-completed.json`) and the r5 fix commits'
   `· <batch>` suffix. `target_bead` stays a single id, so the record shape
   cúramóir validates is unchanged.
2. **One repository.** Every member's commits are in the batch's repository.
   A bead whose work spans repositories is split into one child per
   repository, each in its own repository's batch, and the shared library's
   batch is gated and released first ("Cross-repo beads: gate the shared repo
   first" in `CLAUDE.md` still holds).
3. **One branch, honest range.** The gate's range is `merge-base(branch,
   main)..tip`. Every commit subject in it names a member or the batch;
   a commit that names neither stops the gate before round 0 ("stray
   commit").
4. **Same gate.** Round 0, the roster (correctness, edge-cases, provenance
   blocking; clarity and excellence advisory), the fix loop, the kill checks
   and the record are exactly today's, run over the combined diff. Each
   reviewer brief lists the members and their descriptions.
5. **The record says what it covered.** Three optional fields:
   `members` (the member ids), `batch_size` (`{members, changed_lines,
   excluded_paths}`) and `dropped` (`[{bead, reason, reverted_shas}]`). A
   record without them is a single-bead gate, read exactly as today.
6. **Soft cap.** A batch should hold at most five members and about 400
   changed lines, not counting golden files and lockfiles. Pre-flight prints
   the size and the record keeps it. Nothing refuses: the pilot decides
   whether a hard cap is needed.
7. **Dropping a member.** If one member holds the batch back (a CRITICAL
   that its own scope cannot fix, say), its commits are reverted on the
   branch, `member_dropped` is logged, and it leaves the batch and returns to
   ready for the next one. A member can be dropped only before the verdict.
8. **Close and merge together.** After `r5-record.sh check` passes on the
   batch's tree, every member and the batch bead close in one `bd close`. The
   merge check allows the PR only when one CLEAN archive for its head tree,
   in its repository, covers every bead id in its commit subjects
   (members, dropped members and the batch itself). That rule also closes a
   gap that exists today: the check currently allows a PR when any one of
   the beads it names has a CLEAN archive (opensrm-thm6.2).
9. **One PR, one release.** The PR title summarises the batch, and the body
   lists the members. Merge commits keep each member's `feat:` or `fix:`
   commit, so release-please lists each change once.
10. **A batch of one is today's gate.** Single-bead gates stay valid and need
    no batch bead.

Risk tiering, a lighter gate for mechanical changes such as floor bumps and
approved golden regeneration, is a separate decision, so the pilot can tell
the two effects apart.

**Amended 2026-12-30** (opensrm-v72rq,
[`fewer-follow-up-beads.md`](fewer-follow-up-beads.md)). "Related" is a theme for
P0 to P2 beads. P3 and P4 beads may share a batch on their repository alone, and are not gated
singly except as rule 4 there allows. In item 4, the two advisory lenses now run before the
three blocking ones.

## Canonical alternative (rejected)

**A label, not a bead.** Members tagged `batch:<name>`, and a record that
lists them with no single owner. Lighter in `bd`, but `target_bead` would
have no single value, and the lock, the archive name, the merge check and
cúramóir's record path (`.curamoir/state/r5/<bead>/record.json`) all key on
one. It would have been a schema change on both sides of the shared contract
for no gain over an epic.

**The feature epic as the batch.** Gate at the level of the epic a feature
was planned under. Fewer objects, but epics are sized by feature, not by
review load or risk, and many span repositories. A batch bead can sit under
any epic or none.

**Batches across repositories.** One gate over a shared library and its
consumer. The lock, the state file and the verdict are per repository, and
`r5_record.py` refuses a verdict over several (`verdict_on_multi_repo`)
because nothing would exclude a second gate in the other repository. The
shared-first rule exists because opensrm-3470 built a consumer against an
ungated library.

**Merge first, gate the batch after.** This is what opensrm-z3ab and
opensrm-3470 did, at a cost of 2 and 6 follow-up PRs. Not reconsidered.

## What's routed to no-ops

- Until opensrm-thm6.2, .3 and .4 have merged and `r5-supervise --batch`
  exists (opensrm-thm6.5), no grouped gate can run: the merge check would
  refuse its PR. Every bead is gated alone.
- `epic-executor` gains a grouped mode in opensrm-thm6.5, off by default until
  the pilot reports.
- Until opensrm-thm6.6 lands, `r5_baseline.py` counts a grouped gate as one
  row with no member count, so per-member figures for the pilot are worked
  out from the record by hand.
- corpus-v1 is frozen and holds no grouped gate. A grouped record enters a
  later corpus only (opensrm-thm6.7), so comparisons with v1 stay per bead.

## When the decision unwinds

- **An escape traced to a batch.** A CRITICAL that reaches `main` from a
  grouped gate, where the reviewers' reports show the member was read thinly.
  Record it as an amendment here; the first response is a hard cap, the
  second is returning that repository to single-bead gates.
- **No saving.** If, over the pilot's two or three batches, sequential model
  steps per member are not at most half the single-bead median (8, so 4), the
  fixed cost was not the problem, and grouping is withdrawn.
- **cúramóir takes the gate.** When cúramóir's gate replaces the skill
  (Phase D), its R5-R8 decides the unit; this decision is carried there or
  retired.

Unwinding is mechanical: stop creating batch beads. Single-bead gates never
stopped working, and a record without `members` is read as before.

## Cross-references

- Beads: opensrm-thm6 (epic); .1 this doc and the spec amendment; .2 the merge
  check requires every named bead to be gated; .3 the record fields; .4 the
  merge check accepts a grouped archive; .5 `r5-supervise --batch`,
  `epic-executor` and `CLAUDE.md`; .6 `r5_baseline.py`; .7 `r5_corpus.py`.
- Spec: `docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md` v1.20
  (§6, §7, §8); cúramóir `docs/r5-gate-v2-curamoir-spec.md` v1.22 (R5-R8,
  §11, §12, §13).
- Gate description: `docs/r5-gate.md`.
- Code that will reference this file: `scripts/r5_merge_check.py`,
  `scripts/r5_record.py`.
