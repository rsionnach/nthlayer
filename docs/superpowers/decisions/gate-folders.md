# Decision: gate folders, parallel gates, serial merges

**Status:** DECIDED 2026-12-18 (Rob), under opensrm-d7ky. The tooling it
needs is in the child beads listed below. Until they land, gates run as
before (one gate per repo) and nothing here applies.

**Goal (Rob, 2026-12-18):** several batches in one repo, gated at the same
time, without weakening the R5 gate.

**Context:** opensrm-d7ky, raised by the opensrm lane on 2026-12-18. It
replaces opensrm-pt22 (a hook that refuses pulls during a gate).
Related: `docs/r5-gate.md`, `grouped-gate.md`, and the root CLAUDE.md
sections "Parallel lanes" and "Parallel work: worktrees MUST be siblings".

## The problem

A gate reads main checkouts it does not own. Measured across the members on
2026-12-18:

| Read | Where | Resolves to |
|---|---|---|
| `nthlayer-common = { path = "../nthlayer-common" }` | generate, core, workers, bench, override-adapter `pyproject.toml` | common's main checkout |
| `opensrm_spec_dir = "../opensrm"` (`OPENSRM_SPEC_DIR` overrides) | common, workers `pyproject.toml` + `tests/conftest.py` | opensrm's main checkout |
| `Path(__file__).resolve().parents[N] / "opensrm"` | generate tests (`test_v2_manifest_routing.py`, `golden/_corpus.py`, and others) | opensrm's main checkout |
| `.claude/bin/*.sh` shims and `.claude/hooks/*.sh` | every gate step (r5-record, r5-state, r5-findings, eco-doctor, ...) and the state and merge hooks | the front door's main checkout |
| a consumer's suite run as a round 0 step | an opensrm gate runs nthlayer-common's suite in common's main checkout, with `OPENSRM_SPEC_DIR` set to the gated worktree (opensrm-boar's `common-spec-tests`, 96 s) | common's main checkout |
| `scripts/r5_corpus.py` `DEFAULT_WORKSPACE = parents[2]` | the r5-corpus shim, which passes no workspace | the ecosystem root |
| `../nthlayer-<member>` and `${WORKSPACE_ROOT}/nthlayer-<member>` | the front door's `test/` and `demo/`: `demo.sh` and `integration-thresholds.sh` (`$WORKSPACE_ROOT/nthlayer-*`), `test_demo_live_view.sh` (bench, common, core), `test_demo_paths.sh` (core), `test_demo_generate.sh` and `test_demo_dashboards.sh` (generate, and through it common), `fake-service.py` and `reviewer_adapter.py` (common), the seam and eval harnesses (`--with-editable ../nthlayer-workers`), `test_jmy18_smoke.py` (override-adapter, installed by `override-binding-smoke.yml` with `--with-editable ../nthlayer-override-adapter`) | those members' main checkouts |
| `$NTHLAYER_ECOSYSTEM_ROOT` (absolute, set by the operator or CI) | the front door's `test_error_budget_seam.py`: `opensrm/spec/v2/examples` and `nthlayer-generate/examples` | whatever directory it names, the ecosystem root by convention |

So anything that moves one of those checkouts while a gate is running
changes what the gate tests, and the gate still writes a clean record. Every
incident of this kind so far has been that one fault:

- **opensrm-p3bm:** four passes ran with common two commits behind the floor
  the package declared.
- **The archetype test's silent skip:** a worktree placed where
  `parents[2]` missed opensrm.
- **uv.lock rewrites:** a consumer suite run in a sibling's main checkout.
- **2026-12-18:** the opensrm lane pulled opensrm's main checkout while
  opensrm-ku6i held the opensrm lock. That gate ran in its own worktree, so
  it was unaffected. The same pull during an nthlayer-common gate would have
  changed that gate's spec inputs, because common's tests read `../opensrm`.

Today we defend against this with rules: pull only between gates, check the
lock first, never run a consumer suite in a main checkout. opensrm-pt22 would
make the first rule a hook. That still leaves a race (a lock taken between
the check and the pull), and it would need a dependency map kept in step with
every `pyproject.toml`.

## The decision

**Build every gate in its own folder, from detached worktrees at recorded
SHAs.**

```
<eco>/.gates/<batch>/
  nthlayer-workers/    the branch under gate (a worktree on its branch)
  nthlayer-common/     detached worktree at a recorded SHA
  opensrm/             detached worktree at a recorded SHA
  nthlayer/            detached worktree at a recorded SHA (gate tooling)
  inputs.json          {repo: sha} for every input
```

The members pinned are the ones the gated repo reads, from the table above:
a workers gate needs common, opensrm and the front door; a front-door gate
also needs core, workers, bench, generate, common and the override adapter,
because its own tests run them.

The lane builds the folder at kickoff and works in it, instead of a separate
`eco-worktree.sh` worktree, so the branch is checked out once and never has
to be handed over (git refuses a second worktree on the same branch). If
nthlayer-common releases mid-gate and the floor is bumped in the branch, the
folder's common worktree is moved to the released commit, `inputs.json` is
rewritten, and round 0 runs again; the verdict names the inputs in force when
it is recorded, and the audit trail keeps the earlier ones ("Recording a
repin", below).

Every relative path in the table above then resolves inside the gate's own
folder, so the sibling layout that CLAUDE.md protects still holds:
`../nthlayer-common` from the branch is the pinned common, and `parents[2]`
from a test lands on the gate folder, which holds the pinned opensrm. The
shims run the pinned front door through `NTHLAYER_FRONT_DOOR`. Absolute roots
do not follow the folder by themselves: a gate sets each one it runs under
(`OPENSRM_SPEC_DIR`, `NTHLAYER_ECOSYSTEM_ROOT`) to the folder's copy, and
records it in `inputs.json`. Worktrees share each repo's object store, so a
folder is cheap, and uv's cache keeps the venvs fast.

What changes:

1. **Pulls stop mattering.** Main checkouts become copies of `origin/main`
   that anyone may pull at any time. "Pull only between gates" and
   opensrm-pt22 retire, and so does the race.
2. **The verdict names its inputs.** Round 0 and `verdict_recorded` carry
   `inputs`. eco-doctor checks the pinned common SHA against the declared
   floor, so p3bm is closed by construction, not by a pre-flight.
3. **Provenance mutates a scratch copy.** Its kill checks run in another
   detached worktree of the gate head inside the folder, which is removed
   after the pass. On 2026-12-18 (opensrm-boar) the pass left the gate
   worktree on a detached HEAD with a clean tree; the next commit missed the
   branch, and the PR first showed the wrong head. A scratch copy removes
   that, the "commit before mutating" rule, and the dirty-tree re-dispatch.
4. **Locks and state per gate, not per repo.** With no shared checkout to
   protect, the per-repo lock only serializes one state file and one
   reviewer window. Both move to the gate: the lock and
   `r5-active-*.json` are keyed by the batch bead, and the parallel-block
   hook keeps one reviewer in flight per gate. R5's sequential rule (fix
   between passes) is about passes within one gate, and it is unchanged.
   Two gates in one repo then run at the same time (opensrm-d7ky.6). A
   session runs one gate at a time, so the hook matches a dispatch to the
   session's gate; r5-supervise and epic-executor stay mutually exclusive,
   now per gate rather than per repo.

## Parallel gates, serial merges

Parallel gates need one serial step, the merge. Two branches gated against
the same `main` can each pass and still break once combined. That gap
already exists with one gate per repo: a branch gated on an older `main`
merges without its combination with newer commits ever being tested
(opensrm-z1ru's collision, 2026-12-17). Parallel gates make it more frequent,
so they ship with a merge queue that closes it (opensrm-d7ky.8):

1. A per-repo merge lock, held from step 2 through the merge in step 5, with
   a lease and a manual escape like the gate lock's, so a crash frees it.
2. If current `main` is an ancestor of the gated head, the merge adds
   nothing the gate did not see, and it merges as today. "`main` has not
   moved since the gate started" is not enough: a branch cut before `main`
   moved is gated from its older merge-base.
3. Otherwise the batch merges current `main` into its branch (a merge
   commit, never a rebase: the gated commits stay as they were) and pushes
   it, so the updated head is the PR head. Its own change must be unchanged.
   The **gated diff** is old merge-base..gated head, where the old merge-base
   is the gate's recorded base; the **updated diff** is current
   `main`..updated head. The two, each taken as `git diff -U0` with the
   `index` lines removed (kept for binary files, where they are the only
   record of the content) and every hunk header reduced to `@@` (line
   numbers and git's function context both go), must be byte-identical,
   with two exceptions, each checked rather than assumed:
   - **A hunk `main` already made.** A gated hunk may drop out of the
     updated diff only when `main`'s own diff since the old merge-base has
     an identical hunk (same `-` and `+` lines) in the same file at the same
     pre-image line. Text that merely appears somewhere in `main` does not
     count: short hunks recur, and a hunk lost in a conflict resolution
     would hide behind them. This keeps the routine case, two batches making
     the same nthlayer-common floor bump, from forcing a re-gate.
   - **Lockfiles** (`uv.lock`) are compared by what they resolve, not as
     text. The batch's lock change is the package set (name and version) it
     adds, removes or moves between the old merge-base's lock and the gated
     lock. The same delta, taken between current `main`'s lock and the updated
     lock, must be identical, except that a package change may drop out when
     `main`'s own lock delta since the old merge-base has the same change: the
     same package moved between the same versions, or added or removed at the
     same version (the lock form of the hunk exception above). A lock
     regenerated during the update that drops the batch's own bump, or moves a
     pin nobody reviewed, differs. Round 0 then runs `uv sync --locked`, which
     fails on a lock that no longer matches `pyproject.toml` (`--frozen` does
     not: reproduced 2026-12-18).

   Outside those two exceptions, a conflict resolution, a re-indent or any
   other edit to the branch's lines, or a dropped line of `main`'s, makes the
   diffs differ, and that is a full re-gate. Not `git patch-id`: it ignores
   whitespace, so a re-indent in Python passes it, and it hashes context
   lines, so an edit to `main` next to the branch's lines fails it. Both were
   reproduced on 2026-12-18.
4. With identical diffs, round 0 (lint and the full suite on every CI
   Python) runs on the updated tree, recorded as `merge_verified`. It runs in
   a separate folder, `<eco>/.gates/<batch>-merge/`, holding a detached
   worktree of the updated head and the other inputs pinned to current
   `main` (the branch stays checked out in the gate's own folder, and git
   refuses a second checkout of it).
5. The merge hook accepts a CLEAN verdict on the gated tree plus
   `merge_verified` for the PR head, and only while current `main` is an
   ancestor of that head; the merge is bound to the head with
   `--match-head-commit`, as today. Merges that never take the merge lock
   still move `main`: release-please and dependabot PRs (exempt from the
   gate) and the owner merging by hand. The ancestor check at merge time
   sends the batch back to step 2 when that happens, rather than merging a
   combination nobody tested. The check runs just before `gh pr merge`, and
   `--match-head-commit` binds the head, not the base, so `main` can still
   move in between. A rule on `main` closes that window by making GitHub
   refuse the merge itself: a ruleset with no bypass actors (or classic
   protection with admins included), at least one required status check,
   and branches required to be up to date before merging. Lane merges run
   as the owner, so a rule the owner can bypass closes nothing. No member
   has such a rule today (nthlayer's one ruleset targets no branch, checked
   2026-12-18), so it is a repository settings change for Rob to approve.
   Its cost: release-please updates its own branch, but dependabot rebases
   only on a conflict, so its PRs need an update (`@dependabot rebase`)
   before they can merge.

Every exit from steps 2 to 5 releases the merge lock: a merge, a differing
diff (the batch is re-gated, outside the lock, and queues again with its new
verdict), a red round 0 (the batch is fixed and re-gated), and the ancestor
check failing (the batch queues again at step 2).

Which mechanism is the guarantee: the hook's check, a CLEAN verdict plus
`merge_verified` for the PR head with `main` its ancestor, is what refuses an
untested combination. The merge lock only keeps two batches from verifying
against the same `main` at once, and the branch rule only closes the seconds
between the hook's check and GitHub's merge. If Rob declines the rule, that
window is accepted and named here as residual risk. Round 0 runs locally
beside required CI because CI does not test the pinned inputs:
nthlayer-common's CI checks opensrm out at floating `main`, and the gate
record the hook reads holds round 0, not CI.

This changes the tree-keyed verdict invariant in `docs/r5-gate.md` and the
root CLAUDE.md "Gate before merge" section, which today refuse any commit
after the verdict: a merge of `main` into the branch passes when the
comparison and `merge_verified` hold, and every other commit still refuses.
opensrm-d7ky.8 rewrites both.

At lane kickoff and gate start, a check lists the files each in-flight
branch in the repo changes and reports overlap with the new batch
(opensrm-d7ky.9). It only steers batch formation away from collisions; the
diff comparison is the guarantee.

Goldens are compared like code: they are reviewed output. Two batches that
change the same golden differently have changed one generator's output twice,
and that re-gate is real; it is a cost of running such batches in parallel,
which the kickoff check steers away from.

What is left uncaught: a semantic clash that the full suite does not detect,
across files or with `main`'s edits next to the branch's lines, which the
comparison deliberately ignores; and a resolution that moves the branch's
lines unchanged to another place in the same file. One gate per repo does
not catch the first either. Round 0 on the updated tree catches every clash
the full suite does detect.

**Speed.** Batching keeps its value: the sequential reviewer passes, the
expensive part, are still paid once per batch, and steps per member are
unchanged. The merge queue adds no reviewer step: nothing when `main` is an
ancestor of the gated head, one round 0 run when it is not (common's full
suite took about 1.5 minutes on 2026-12-18), and a re-gate only when the
branch's own lines changed in the update, which a textual collision already
forces today. What it removes is the biggest wait now: a second batch
in a repo waiting for the first gate to finish (opensrm-boar took about
1h40m from round 0 to close). The pilot log records re-gates per batch and
merge-queue minutes, so a rising collision rate shows; the answer to that is
smaller batches or a stricter kickoff check, not serial gates.

## Canonical alternatives, rejected

- **A hook that refuses pulls while a dependent gate runs (opensrm-pt22).**
  It keeps main checkouts shared and guards them. It leaves a race between
  the lock check and the pull, it needs a dependency map kept in step with
  every `pyproject.toml` and test path, and it does nothing for the other
  ways a main checkout moves under a gate (a suite run that rewrites a
  `uv.lock`, a manual checkout).
- **Environment overrides only, no folder.** `OPENSRM_SPEC_DIR` and
  `NTHLAYER_FRONT_DOOR` already exist, but a uv path source and the
  `parents[N] / "opensrm"` paths in generate's tests have no override. Adding
  one per read site is the dependency map again, spread across the members.
- **Merge collisions: a full re-gate whenever `main` moves.** Safe, but it
  spends a whole gate on branches whose own change did not change, which is
  most of them. The diff comparison re-gates only the ones whose own lines
  changed.
- **Merge collisions: keep today's rule** (merge when GitHub reports no
  textual conflict). It leaves the combined tree untested, and parallel
  gates would hit that every day.
- **GitHub's merge queue.** It does what the queue above does, but as far
  as we know it needs an organization-owned repository, and the members are
  user-owned.
- **Gate against published packages.** A consumer gate would then test the
  released common, not the commit it will ship with. "Gate the shared repo
  first" already orders releases, so this adds a release wait to every
  consumer gate without removing the shared checkouts the gate tooling uses.

## Also in this epic

**Gate bookkeeping owned by a tool (opensrm-d7ky.5).** A gate run today
writes its state file by hand with jq about fifteen times and retypes each
reviewer report into a file. The gate-operations lessons collected so far
(a lock acquire clobbering a live state file, a wrong target, missing fields)
come from that. Subcommands that own each transition, and reviewers that
write their own report file, remove the class.

## Costs and risks

- **Not yet prototyped.** The table above was checked across the members'
  tracked files on 2026-12-18, but `opensrm-d7ky.1` must prove it with the
  same placement checks eco-worktree.sh runs (the archetype test collecting,
  not skipping).
- **More shims to change.** Only r5-record, r5-state and r5-findings, and the
  r5-state-guard hook, honour `NTHLAYER_FRONT_DOOR` today; eco-doctor,
  eco-worktree, r5-baseline, r5-corpus and the r5-merge-gate hook do not, and
  r5_corpus.py's default workspace is the ecosystem root (opensrm-d7ky.3).
  Those shims, the hooks and the skill live in the ecosystem root's
  `.claude/`, which is in no repo, so those edits are local-only and are
  listed in each child's PR body.
- **Order matters.** Per-gate locks (opensrm-d7ky.6) must not land before
  the merge queue (opensrm-d7ky.8): parallel gates without serial merges
  widen the collision gap.
- **Disk and setup time per gate:** one worktree per input member and one
  venv per gated repo. Teardown happens on archive and refuses while a state
  file names the folder.

## What is routed to no-ops

Nothing until the children land: gates keep running from sibling worktrees
against shared main checkouts, and the CLAUDE.md pull rules stay in force.
Once the folder flow is on, `eco-worktree.sh` remains for work outside a gate
(writing code before gating). The pull rules and "one session per repo" are
dropped by opensrm-d7ky.6, not left as dead text.

## When the decision unwinds

- If a member gains a cross-repo read with no relative form (an absolute
  path, or a path through the ecosystem root that no gate folder can stand
  in for), the folder stops pinning that input. Fix the read, or add the
  input to the folder; do not gate with it unpinned.
- If gate folders cost more than the incidents they remove (setup time per
  gate measured by `r5-baseline.sh` against the pre-folder median), revisit
  opensrm-pt22 as the cheaper guard.
- If re-gates per batch stay high after the kickoff overlap check, return to
  one gate per repo for that repo (keep the folders and the merge queue).
- Unwinding: build gates with `eco-worktree.sh` again, restore the pull
  rules in CLAUDE.md, and drop `inputs` from the verdict (r5_record keeps
  reading records with or without it).

## Cross-references

- Root CLAUDE.md: "Parallel lanes", "Parallel work: worktrees MUST be
  siblings", "The gate now refuses to run against a drifted workspace".
- `docs/r5-gate.md`; `grouped-gate.md` (a batch is still one folder).
- Scripts: `scripts/eco_doctor.py`, `scripts/r5_record.py`,
  `scripts/r5_state.py`, `scripts/r5_merge_check.py`; root
  `.claude/bin/eco-worktree.sh`, `.claude/hooks/r5-lock.sh`,
  `.claude/hooks/r5-parallel-block.sh`.
- Beads: opensrm-d7ky and children, opensrm-pt22, opensrm-p3bm,
  opensrm-boar (the detached HEAD), opensrm-ku6i (the gate the pull ran
  under), opensrm-z1ru (merge collision).

## Recording a repin (opensrm-d7ky.12, 2026-12-30)

`eco-gate.sh repin` moves an input. The gate then logs two events in its audit
trail, through `r5-gate.sh`:

- `repinned` compares `inputs.json` with the inputs in force and logs one
  `input_repinned` (`member`, `from`, `to`) for each member that moved.
- `round0-rerun` logs round 0's results on the moved inputs: the same fields
  as `round0_completed`, with `pinned_inputs` naming every input in force.

**Neither is a round.** Spec section 6 gives a record one preflight round,
round 1, and cúramóir's validator holds it to that. The re-run stays in the
audit trail, as the merge queue's round 0 stays in `merge_verified`. The
record's `build` and `validate` hold the trail to these rules:

- `from` is the commit in force. A re-run names exactly the inputs in force,
  and its head is the gate's head, so every commit is logged first. It started
  at or after the repin, so an earlier round 0's results cannot stand in.
  `round0-rerun` also refuses results older than the commit it runs on.
- No input moves, and round 0 does not re-run, while a reviewer is in flight:
  the reviewer reads the folder. If one moves anyway, even if it moves back,
  that review is UNAVAILABLE and is sent again, after the re-run if one is
  owed. No commit is logged then either: it would be no part of any round.
- After a repin, no reviewer is dispatched and no CLEAN verdict is recorded
  until a re-run is green. A red one is fixed and run again, or the gate stops
  with another verdict, such as `ESCALATED`. A review launched before the green re-run is not
  taken: it is dispatched again.
- The verdict's `pinned_inputs` are the inputs in force. A verdict that names
  others refuses, so a repin nobody logged cannot pass.

The passes already complete stay complete: they judged the change, and the
change is the same. Round 0 is what tests it against the new input.

Rejected:

- **A second preflight round in the record.** It needs a section 6 version and
  a change in cúramóir first. No reader of the rounds would use it.
- **Abort and gate again**, as the skill said until now. It repeats every
  finished pass because an input moved.

None of the 70 folder gates archived by 2026-12-30 has a verdict that names
other inputs than its round 0, so the stricter check refuses no old record.

## Child beads

| Bead | Change |
|---|---|
| opensrm-d7ky.1 | Gate folder builder (`scripts/eco_gate.py` + shim), with placement checks |
| opensrm-d7ky.2 | Pinned input SHAs in round 0 and the verdict; eco-doctor reads them |
| opensrm-d7ky.3 | Every gate shim honours `NTHLAYER_FRONT_DOOR` |
| opensrm-d7ky.4 | Provenance pass mutates a scratch copy |
| opensrm-d7ky.5 | Tool-owned gate bookkeeping |
| opensrm-d7ky.6 | Lock and state per gate; retire the pull rules and "one session per repo"; close opensrm-pt22 |
| opensrm-d7ky.7 | This decision record |
| opensrm-d7ky.8 | Merge queue: ancestor check, normalized diff comparison, round 0 on the merged tree |
| opensrm-d7ky.9 | Kickoff overlap check against in-flight branches |
| opensrm-d7ky.12 | A mid-gate repin and its second round 0 in the audit trail |
