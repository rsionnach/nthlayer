# Decision: consumers test the nthlayer-common they declare; common releases on demand

**Status:** DECIDED 2026-12-22 under "Decide, don't block", for Rob to
reverse by reading. Epic opensrm-nzs2; the work is in its children (listed
under Cross-references). Until a consumer's child lands, that consumer
keeps today's behaviour.

## Decision

1. **A consumer's required CI tests the nthlayer-common version its floor
   declares.** The test jobs check out `rsionnach/nthlayer-common` at the tag
   `v<floor>`, read from the consumer's `pyproject.toml`, and fail loudly if
   the tag does not exist. They no longer check it out at floating `main`.
   `test_declared_floor_is_the_version_under_test` stays as it is; it now
   holds by construction, and it still catches a CI change that stops
   testing the floor.
2. **A canary job tests each consumer against common's `main`.** It runs on a
   schedule and on `workflow_dispatch`, is **not** a required check, and when
   it goes red the answer is a bead or a floor-bump PR, not a red `main`. It
   keeps the early warning the floating checkout was there to give: a seam
   break shows up before anyone depends on it.
3. **A consumer bumps its floor when it needs something newer**, such as a
   cross-repo bead that uses new common API, or a canary break that a common
   fix has solved. It no longer bumps after every common release.
4. **common's release-please PR merges on demand, not on every green CI.**
   Merge it when a consumer bead is waiting on the change; otherwise merge it
   at most once a day. release-please already collects the merged changes
   into its one open PR, so this only means merging that PR later. The same
   rule suits the other members, but they have no downstream fan-out, so it
   matters less there.

## The problem, measured

Four consumers (nthlayer-core, -workers, -bench, -override-adapter) check
out nthlayer-common at `main` in CI and run `uv sync` against that sibling.
nthlayer-generate runs `uv sync --no-sources`, which resolves the newest
PyPI release in range. In both cases the version under test moves whenever
common releases, and the floor guard then fails until the consumer bumps
its floor to match. So every common release turns every consumer's `main`
red, whether or not anything changed for that consumer.

From 2026-12-21 10:47 to 2026-12-22 18:04 (UTC), nthlayer-common released
eight times: 6.1.0, 6.1.1, 6.2.0, 6.2.1, 6.3.0, 6.4.0, 6.4.1 and 6.4.2. In
the core lane that cost:

- opensrm-c4to was gated CLEAN, then failed CI on the guard because 6.3.0
  shipped mid-gate. It was reopened, its floor bumped, and the whole batch
  re-gated from round 0.
- PR #85 merged, then its release PR (5.1.0) went red on 6.4.0 minutes
  later. Core's `main` stayed red until a floor-bump bead (opensrm-yzox) was
  gated, and 6.4.1 and 6.4.2 then shipped before it could start.
- None of the 6.2.1, 6.3.0, 6.4.0, 6.4.1 or 6.4.2 changes touched anything
  core uses.

Each floor bump is also a gate under the per-repo lock, and the pull guard
(opensrm-pt22) makes it wait whenever another lane's gate is reading
common's main checkout. So the cost multiplies: releases × consumers × lock
contention.

## Canonical alternative and why it was rejected

- **Keep the floating checkout and automate floor bumps** (a bot opens the
  bump PR after each common release). This still leaves `main` red between
  the release and the merged bump, and each bump still needs a gate. It
  automates the fan-out instead of removing it.
- **Test the published range with `--resolution lowest-direct`.** This also
  tests the floor, but it drops every direct dependency to its floor, not
  only common, which changes far more than this decision needs. Pinning
  common alone is the narrow change.
- **Relax the floor guard** (allow installed > floor). Rejected: that is how
  opensrm-p3bm happened. The published range would again admit versions
  nobody ran.
- **Only batch common releases** (rule 4 without rules 1 to 3). This reduces
  the count but leaves each remaining release breaking every consumer. Worth
  doing, but not enough on its own.

## What's routed to no-ops

- Between a common release and a consumer's floor bump, the consumer is not
  tested against the new common in required CI. The canary covers that gap,
  and it reports a problem rather than blocking anything.
- The front-door seam workflows (`change-ingestion-seam.yml`,
  `component-state-seam.yml`, and others) check out `ref: main` on purpose:
  they test the seams of the unreleased tree. opensrm-nzs2.7 records which
  of them stay canaries.
- The local workspace is unchanged. `tool.uv.sources` still points every
  consumer at `../nthlayer-common` on its main checkout, and eco-doctor's
  range checks still apply to gates.

## When the decision unwinds

- If the canary breaks often and those breaks reach users because consumers
  delay their floor bumps, make the canary required for common's own CI
  instead. That is the "gate the shared repo first" rule, applied to common
  instead of to the consumer.
- If common's API settles and releases become rare, rules 1 to 3 cost almost
  nothing and can stay; rule 4 can relax to merging on green.
- To unwind rule 1: point the checkout step back at `main`. The guard and
  the floor bumps then behave as they did before.

## Cross-references

- opensrm-nzs2 (epic). Children: .1 this doc; .2 core; .3 workers; .4 bench;
  .5 override-adapter; .6 generate; .7 front-door seam workflows and the
  cadence rule in `docs/r5-gate.md` and the root CLAUDE.md.
- opensrm-p3bm: why the floor guard exists. opensrm-pt22: the pull guard.
- `fail-closed.md` and `grouped-gate.md`: the same aim of fewer, larger,
  deliberate release chains.
