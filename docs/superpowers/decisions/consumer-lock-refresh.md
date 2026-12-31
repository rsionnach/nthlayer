# Consumers refresh their own lock, not Dependabot

**Status:** Decided 2026-12-29 (`opensrm-qr1w`), first in nthlayer-bench. Taken
in the nthlayer-bench lane under "decide, don't block"; reversible, see the end.

## The problem

Every consumer of nthlayer-common declares it as a path source
(`[tool.uv.sources]`, `../nthlayer-common`). Dependabot reads only the files of
the repo it runs on, so its Python run ends with
`path_dependencies_not_reachable`. The runs of 2026-12-20 and 2026-12-28 failed
that way in nthlayer-bench, nthlayer-core, nthlayer-workers and
nthlayer-override-adapter, and none of the four has ever had a Python update.

It went unseen because nothing depends on those runs. The cost: users install
the newest versions the ranges allow, while CI tests the versions in `uv.lock`.
For nthlayer-bench those were eight months old, with 15 packages a major (or a
0.x) behind.

## Decision

A weekly workflow, `lock-refresh.yml`, in the consumer itself:

1. Check out the repo and nthlayer-common beside it, at the tag of the declared
   floor, as CI does.
2. `uv lock --upgrade --no-build`: the newest versions the ranges allow, without
   running any package's build code.
3. Only then create the release App's token, and let `scripts/propose_lock.py`
   push one branch (`lock-refresh`) and open or update one pull request. With
   `GITHUB_TOKEN` the pull request would open without CI.

The Python entry leaves `dependabot.yml`; the GitHub Actions entry stays.

**Nothing merges it by itself.** It carries majors, and one pull request cannot
be split by risk as Dependabot's were. Its text lists what may break first.

**It never raises the nthlayer-common floor.** That stays a choice made when a
consumer needs newer common (`dependency-pinning-and-release-cadence.md`).

**A fix pushed to the branch is safe.** The job fails rather than replace a
commit that is not its own.

**The lint rules are named** in `pyproject.toml`. Ruff 0.17 selects many more
rules by default than 0.15, so an upgrade alone would turn CI red.

## Alternatives rejected

- **Drop the path source.** Local work and CI both use the common checkout
  beside the repo; without the source they would test the published one.
- **A git source or a submodule.** Dependabot could read it, but it changes what
  every development install uses, and adds a second place that pins common.
- **Renovate.** Needs a Mend.io account, the reason it was dropped before.
- **`exclude-newer`, to wait some days before taking a release.** uv writes it
  into the lock and resolves again when a later command does not pass it too.
- **Merging patch updates by itself.** Possible later; one pull request a week
  is little to look at.

## Consequences

- The merge check (`scripts/r5_merge_check.py`) exempts a pull request that
  only modifies `uv.lock`, whatever its branch, when the merge is bound to its
  head (opensrm-hecqw, 2026-12-30). A session can then merge it on green CI,
  after reading what it upgrades. A fix pushed to the branch needs a gate.
- Canary-watch reads this workflow too: a failed run, or none for over 8 days,
  turns it red (opensrm-hecqw). A consumer without the workflow shows "not set
  up yet" and is not red. When one gets it, add the repo to `LOCK_REFRESHERS` in
  `scripts/canary_watch.py`, so that removing it later is red. Then run
  the workflow once by hand (`gh workflow run`): it is red until its first
  completed run, which the schedule alone can leave for a week.
- The other consumers need the same workflow and script.
- `--no-build` alone finds no solution where a package has no wheel at all.
  nthlayer-generate has three, etcd3, jsmin and csscompressor (opensrm-3c32g).
  Its workflow lets each through with `--no-binary-package <name>`, and
  `[[tool.uv.dependency-metadata]]` in its `pyproject.toml` says what each
  depends on, so uv still runs no build code. The refresh fails on a new
  package without a wheel until it has the flag. Add its metadata in the same
  change: with the flag alone the refresh passes, and uv runs the package's
  build code. Leave `version` out of the entry: with one, uv builds the next
  release to read its metadata. The entry then covers every release, so read it
  again when a refresh moves the package. generate's
  `tests/test_propose_lock.py` checks both rules.

## Reversing it

Delete the workflow and the script, and put the `uv` entry back in
`dependabot.yml` if Dependabot learns to read a source outside the repo.
