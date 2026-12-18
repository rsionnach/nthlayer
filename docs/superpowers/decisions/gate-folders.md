# Decision: every gate tests pinned inputs in its own folder

**Status:** DECIDED 2026-12-18 (Rob), under opensrm-d7ky. The tooling it
needs is in the child beads listed below. Until they land, gates run as
before and nothing here applies. The merge-collision question below is still
open.

**Context:** opensrm-d7ky, raised by the opensrm lane on 2026-12-18. It
replaces opensrm-pt22 (a hook that refuses pulls during a gate) if adopted.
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
| `.claude/bin/*.sh` shims | every gate step (r5-record, r5-state, r5-findings, eco-doctor, ...) | the front door's main checkout |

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

Every relative path in the table above then resolves inside the gate's own
folder, so the sibling layout that CLAUDE.md protects still holds:
`../nthlayer-common` from the branch is the pinned common, and `parents[2]`
from a test lands on the gate folder, which holds the pinned opensrm. The
shims run the pinned front door through `NTHLAYER_FRONT_DOOR`. Worktrees
share each repo's object store, so a folder is cheap, and uv's cache keeps
the venvs fast.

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
4. **The per-repo lock may narrow.** With no shared checkout to protect, it
   is left serializing state files and merges. opensrm-d7ky.6 reviews
   whether state files keyed per gate let it go.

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

## Open question for Rob

**Merge collisions.** A gate judges its branch against the `main` it started
from. If another PR in the same repo merges first, the merged result was
never gated (opensrm-z1ru's re-gate, 2026-12-17). Gate folders do not change
this. The two options are to require a branch to be up to date before merging
(each collision costs a re-gate, and the merge hook already re-checks the
tree), or to accept the risk for batches whose files do not overlap.

## Costs and risks

- **Not yet prototyped.** The table above was checked across the members'
  tracked files on 2026-12-18, but `opensrm-d7ky.1` must prove it with the
  same placement checks eco-worktree.sh runs (the archetype test collecting,
  not skipping).
- **More shims to change.** Only r5-record, r5-state and r5-findings honour
  `NTHLAYER_FRONT_DOOR` today; eco-doctor, eco-worktree, r5-baseline and
  r5-corpus do not (opensrm-d7ky.3). Those shims, the hooks and the skill
  live in the ecosystem root's `.claude/`, which is in no repo, so those
  edits are local-only and are listed in each child's PR body.
- **Disk and setup time per gate:** one worktree per input member and one
  venv per gated repo. Teardown happens on archive and refuses while a state
  file names the folder.

## What is routed to no-ops

Nothing until the children land: gates keep running from sibling worktrees
against shared main checkouts, and the CLAUDE.md pull rules stay in force.
Once the folder flow is on, `eco-worktree.sh` remains for work outside a gate
(writing code before gating), and the pull rules are dropped by
opensrm-d7ky.6, not left as dead text.

## When the decision unwinds

- If a member gains a cross-repo read with no relative form (an absolute
  path, or a path through the ecosystem root that no gate folder can stand
  in for), the folder stops pinning that input. Fix the read, or add the
  input to the folder; do not gate with it unpinned.
- If gate folders cost more than the incidents they remove (setup time per
  gate measured by `r5-baseline.sh` against the pre-folder median), revisit
  opensrm-pt22 as the cheaper guard.
- Unwinding: build gates with `eco-worktree.sh` again, restore the pull
  rules in CLAUDE.md, and drop `inputs` from the verdict (r5_record keeps
  reading records with or without it).

## Cross-references

- Root CLAUDE.md: "Parallel lanes", "Parallel work: worktrees MUST be
  siblings", "The gate now refuses to run against a drifted workspace".
- `docs/r5-gate.md`; `grouped-gate.md` (a batch is still one folder).
- Scripts: `scripts/eco_doctor.py`, `scripts/r5_record.py`,
  `scripts/r5_state.py`; root `.claude/bin/eco-worktree.sh`.
- Beads: opensrm-d7ky and children, opensrm-pt22, opensrm-p3bm,
  opensrm-boar (the detached HEAD), opensrm-ku6i (the gate the pull ran
  under), opensrm-z1ru (merge collision).

## Child beads

| Bead | Change |
|---|---|
| opensrm-d7ky.1 | Gate folder builder (`scripts/eco_gate.py` + shim), with placement checks |
| opensrm-d7ky.2 | Pinned input SHAs in round 0 and the verdict; eco-doctor reads them |
| opensrm-d7ky.3 | Every gate shim honours `NTHLAYER_FRONT_DOOR` |
| opensrm-d7ky.4 | Provenance pass mutates a scratch copy |
| opensrm-d7ky.5 | Tool-owned gate bookkeeping |
| opensrm-d7ky.6 | Retire the pull rules, close opensrm-pt22, review the lock's scope |
