# Decision: one canary watcher and one floor-tag script for all consumers

**Status:** DECIDED 2026-12-22 under "Decide, don't block", for Rob to
reverse by reading. Beads opensrm-nzs2.8 (alerting) and opensrm-nzs2.9
(script), children of epic opensrm-nzs2.

## Decision

Context: `dependency-pinning-and-release-cadence.md` (opensrm-nzs2.1) made
required CI test the common tag that each consumer's floor declares, and added
a canary that runs against common `main` on a schedule. nthlayer-core did it
first (opensrm-nzs2.2). Its excellence and edge-cases reviews raised two
questions that have to be answered before workers, bench, override-adapter and
generate (nzs2.3 to nzs2.6) copy what core did. When this doc was written,
generate's branch had already added its own `scripts/common_floor.py` and
`common-canary.yml`, which differ from core's in both file name and content.
That is the drift the second question was about.

### 1. Who hears about a red canary (nzs2.8)

**Decision: one front-door nightly workflow, `canary-watch.yml`, reads the
latest run of `common-main-canary.yml` in each consumer repo. It goes red,
and opens or updates a single issue in the front door, when any consumer's
latest run failed or when no run has finished in the last 48 hours.**

- The workflow file name is fixed across consumers: `common-main-canary.yml`,
  the name core uses. The watcher looks the workflow up by that name, so a
  consumer that names it differently counts as missing, and the watcher goes
  red for it.
- The repos are public, so the default `GITHUB_TOKEN` can read their Actions
  runs. The watcher needs `issues: write` on the front door only.
- The watcher keeps one open issue, titled with a fixed string, and edits it
  on each red run so it does not pile up duplicates. A green run closes it.

Canonical alternatives (rejected):

- **An `if: failure()` step in each consumer's canary that opens an issue in
  that repo.** It would need five copies of the issue logic and
  `issues: write` in five repos. It also cannot see the failure that matters
  most: when GitHub turns off a schedule after 60 days without activity in
  the repo, the canary never runs, so its failure step never runs either.
- **Leave it as GitHub's email to the cron's last editor.** That reaches one
  person, and only if they read it. The cadence decision assumes "the canary
  reports a problem", and with this option that does not reliably happen.

The front door's own schedule can be turned off the same way. It is the
ecosystem's most active repo, so that is unlikely. It also fails loudly: the
issue stops being updated, and the nightly is listed with the other seam
workflows that nzs2.7 records.

### 2. The floor-tag script (nzs2.9)

**Decision: core's `scripts/common_floor_tag.py` is the reference. Each
consumer carries a byte-identical copy at `scripts/common_floor_tag.py`,
along with its tests at `tests/test_common_floor_tag.py`. The front-door
`canary-watch.yml` compares every consumer's copy on `main` with core's and
goes red on any difference.**

- Copies, because the floor has to be read before the sibling checkout
  happens, using only the runner's `python3`, and each repo's CI has to keep
  working when only that repo is checked out. This is the same reason the
  dependency guards are copied.
- The parity check lives in the watcher, not in each consumer, so nothing
  in a consumer's required CI depends on another repo's `main`. A difference
  shows up within a day, not when it is merged. That is a known gap, and a
  small one: the script changes rarely, and a pull request that changes it
  should name every consumer.
- A change to the script lands in core first, and then in each consumer as a
  verbatim copy.

Canonical alternatives (rejected):

- **A composite action in the front door, referenced by each consumer.** A
  floating `@main` reference would bring back the problem nzs2.1 removed, one
  repo's `main` changing another repo's required CI. A tag or SHA reference
  is one more cross-repo pin to bump, for a 130-line script.
- **A separate script in each repo** (where generate's branch is heading).
  Five readers of PEP 508 floors would disagree on edge cases (`~=`, `==`,
  extras, a missing floor) one at a time, and each would need its own review
  to find out.

## What's routed to no-ops

- Until the front door's `canary-watch.yml` lands, a red canary still
  reaches only GitHub's email to the cron's last editor.
- Until a consumer copies core's script, the parity check reports it as
  different, which is the signal to copy it.

## Consequences

- opensrm-nzs2.6 (generate, gate in flight): adopt core's file names
  (`scripts/common_floor_tag.py`, `common-main-canary.yml`) and copy the script
  verbatim. If that gate closes first, fix it in a follow-up generate bead.
- nzs2.3, nzs2.4 and nzs2.5 copy core's files verbatim.
- The front door gets `canary-watch.yml` and its script (a repo:nthlayer child
  of nzs2.8), next to the seam workflows that nzs2.7 records.
- Core changes nothing.

## When the decision unwinds

- Alerting: delete `canary-watch.yml`. The canaries keep running and keep
  sending GitHub's default email.
- Script: drop the parity step. The copies then drift independently, which is
  the rejected option above.

## Added later

- 2026-12-30 (opensrm-hecqw): the watcher also reads each consumer's weekly
  `lock-refresh.yml`, for the same reason. See `consumer-lock-refresh.md`.

## Cross-references

- `dependency-pinning-and-release-cadence.md` (opensrm-nzs2.1), the decision
  this one completes.
- nthlayer-core `scripts/common_floor_tag.py`, `tests/test_common_floor_tag.py`
  and `.github/workflows/common-main-canary.yml` (opensrm-nzs2.2), the
  reference.
- opensrm-nzs2.3 to nzs2.6, the consumers that copy it; opensrm-nzs2.7, the
  front-door seam workflow list.
