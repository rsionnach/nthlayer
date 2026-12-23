# Per-gate locks and state (opensrm-d7ky.6)

Taken 2026-12-23 under "Decide, don't block" (root CLAUDE.md), as the
recommended option. It carries out item 4 of `gate-folders.md`, "Locks and
state per gate, not per repo"; that record is unchanged, and this one records
the choices it left open.

## Decision

1. **Names.** A gate's lock is
   `<root>/.claude/r5-supervisor-<repo>--<target>.lock` and its state
   `<root>/.claude/r5-active-<repo>--<bead>.json`. `<target>` is the bead the
   lock is taken for: the bead, the batch bead, or epic-executor's epic (which
   writes each task's state under the epic's lock, `--lock-target`). The repo
   stays in the name so a repo's gates are one glob (`r5-active-<repo>--*`),
   and the `r5-active-*` globs the state guard and `eco_gate.py teardown` use
   keep matching. `--` occurs in no member name and no bead id; `r5_state.py`
   and `r5-lock.sh` refuse one that holds it, so a name splits back into one
   repo and one bead (`nthlayer--x` and `nthlayer-common--x` cannot collide).
2. **One gate per session.** `r5-lock.sh acquire` refuses a session that
   holds another gate's live lock. The hook judges a dispatch against the
   session's gate, so a session with two gates could not tell which reviewer
   window a dispatch belongs to; and it keeps r5-supervise and epic-executor
   from nesting, which the per-repo lock did by refusing a second supervisor
   in the same session.
3. **Same gate, other session.** Unchanged: another supervisor on a held
   target is refused until the lease lapses, and the same supervisor on the
   same target takes the lock over, the case of one run under a changed
   session id (opensrm-gamw). Two sessions gating one bead is prevented
   upstream by `bd update --claim`.
   epic-executor's task states sit under the epic's lock, so the hook reads a
   lock's states as the target's own and its children's (`<target>.<n>`,
   bd's hierarchical ids), less a child another session gates under its own
   lock.
4. **The parallel-block hook.** Layer A, refusing any dispatch from a session
   that does not hold the repo's lock while another session does, goes: two
   gates in one repo are the point. Layer B, one reviewer in flight per gate,
   checks the session's own gates only. A session holding no lock is not
   checked.
5. **Every gate in a gate folder.** Two gates in one repo must not share a
   checkout, so `/r5-supervise` runs `--folder` by default; only `--dry-run`
   (frozen worktrees in `/tmp`) runs without one.
6. **The pull guard retires.** `scripts/r5_pull_check.py` and the
   `r5-pull-gate.sh` hook (opensrm-pt22) protected gates that read main
   checkouts. A folder gate reads none, so the install unregisters the hook
   and drops root CLAUDE.md's "pull main only between gates" and "one session
   per repo". The script and its test stay until then: the live hook runs
   main's copy and refuses every git command when it is missing, which would
   stop the very gates the install waits on. opensrm-z92k deletes them after
   the install.
7. **Rollout.** The lock helper, the hook and the sandbox test live in the
   ecosystem root's `.claude/`, in no repo. They are installed after this
   change merges, at a moment when no legacy per-repo lock
   (`r5-supervisor-<repo>.lock`) is held, because a gate in flight under the
   old names would lose its lock and state paths mid-run. Until a legacy lock
   is gone, `acquire` refuses a new gate in its repo rather than running
   beside a gate that cannot see it. The two halves switch in ONE step: the
   staged `install.sh` pulls the front door's main checkout itself, refuses
   unless the pulled `r5_state.py` speaks the per-gate names, and only then
   copies the root files. Pulling main by hand first would leave the new
   `r5_state.py` beside the old `r5-lock.sh`, which refuses every new gate's
   first state write, and installing before the pull leaves the reverse.
   A lapsed legacy lock is a crashed gate that waiting never clears: the
   installer names it, and it is archived and removed by hand.

## Canonical alternative

- **Key by bead alone** (`r5-gate-<bead>.lock`). Rejected: a repo's gates are
  then found only by opening every lock, and the existing `r5-active-*`
  readers would need the repo from inside each file.
- **Keep the per-repo lock and add a second, per-gate one.** Rejected: the
  per-repo lock then still serializes the repo, which is what this removes.
- **Several gates per session.** Rejected: nothing needs it, and the hook
  would have to know which gate a dispatch is for, which a PreToolUse payload
  does not say.
- **Keep the pull guard, taught the new names.** Rejected: it would refuse
  pulls no gate depends on, and a guard on a rule the workspace no longer
  has is dead text (`gate-folders.md`, "What is routed to no-ops").
- **Compatibility with legacy names in every reader.** Rejected for code
  that would be removed after one quiet moment; the rollout waits for one
  instead.

## What's routed to no-ops

- A session whose id changed mid-gate is no holder until it runs
  `r5-lock.sh refresh --target <bead>`, so a dispatch before that is not
  checked against its window. The supervisor skills refresh before every
  dispatch, which closes it; under the per-repo lock, layer A caught it in
  the gated repo, and that catch goes with layer A.
- The lock helper, the hook and their sandbox test stay unversioned in the
  ecosystem root, as before; moving them into the front door is a separate
  bead.

## When the decision unwinds

- If gates in one repo collide at merge often enough that the merge queue
  re-gates more than it saves (re-gates per batch in the thm6 pilot log),
  return to one gate per repo: one name per repo again in `r5_state.py`,
  `r5-lock.sh` and the hook, and restore the CLAUDE.md lane rules. The pull
  guard comes back from git history only if gates also leave their folders.

## Cross-references

- `gate-folders.md` (item 4, "Order matters"); `docs/r5-gate.md`, "Lock and
  state".
- Scripts: `scripts/r5_state.py`, `scripts/r5_gate.py`,
  `scripts/gate_overlap.py`; root `.claude/hooks/r5-lock.sh`,
  `.claude/hooks/r5-parallel-block.sh`, `.claude/hooks/test-sandbox.sh`.
- Beads: opensrm-d7ky.6, opensrm-pt22 (the pull guard), opensrm-gamw,
  opensrm-uyqr (the lane skill).
