# R5 hooks versioned in the front door (opensrm-oqzp)

Taken 2026-12-24 under "Decide, don't block" (root CLAUDE.md), as the
recommended option. It covers batch opensrm-oqzp: opensrm-uwvw (move the
hooks), opensrm-d7ky.13 (the lock resolver must ignore a gate folder's
`NTHLAYER_ECOSYSTEM_ROOT`) and opensrm-z92k (delete the retired pull check).

## Decision

1. **The hooks live in `hooks/`.** `r5-lock.sh`, `r5-parallel-block.sh`,
   `r5-merge-gate.sh`, `r5-state-guard.sh` and `lib/resolve-ecosystem-root.sh`
   move from the ecosystem root's `.claude/hooks/`, which is in no repo, to the
   front door's `hooks/`. Hard rule 1 already admits tooling that operates on
   the workspace; these were its last unversioned case besides
   `eco-worktree.sh`. The sandbox moves with them, to `test/test_r5_hooks.sh`,
   and runs in `ci.yml` with `test/test_install_hooks.sh`.
2. **Installed as stubs.** `scripts/install-hooks.sh` writes one small stub
   per `hooks/*.sh` at `<root>/.claude/hooks/<name>.sh`. The stub runs the
   front door's main-checkout hook (so pulling main updates it) with
   `R5_ECOSYSTEM_ROOT` set to its own root, and exits 2 when that hook is
   missing. A symlink would follow main as well, but a dangling one leaves
   bash's exit 127, which a PreToolUse hook treats as non-blocking: the merge,
   dispatch and state guards would fail open (found by this batch's edge-cases
   review). Stubs are written to a temporary name and renamed over the target.
   A real file identical to the front door's hook is replaced; one that
   differs is refused, or moved to `.claude/hooks-preinstall/` under
   `--migrate`. `lib/` is not installed: the hooks source it from the front
   door. `settings.local.json` keeps naming `.claude/hooks/<name>`, so
   registering a hook does not change.
3. **The stub names the root.** The resolver's order is
   `$R5_ECOSYSTEM_ROOT`, then the walk up from `$PWD` to the ecosystem
   `pyproject.toml`. It no longer reads
   `$NTHLAYER_ECOSYSTEM_ROOT`: a gate folder sets that to the folder, and a lock
   call made with it loaded looked in `<folder>/.claude`, refused, and left an
   empty `.claude/` that made teardown refuse (opensrm-d7ky.13). The
   `/Users/...` fallback, a path from the old machine in public code, goes.
4. **The pull check is deleted.** `scripts/r5_pull_check.py`, its test and
   their CI steps go (opensrm-z92k); the per-gate install unregistered the hook
   that ran it on 2026-12-23.

## Rejected

- **Keep the hooks at the root and add only the resolver fix.** Fixes
  d7ky.13, but leaves the gate's mutex untested in CI and unreviewable; the
  per-gate lock change (d7ky.6) needed a staged copy and a one-off installer
  for exactly that reason.
- **Copy the hooks.** A copy drifts the moment main moves and needs a re-run
  per pull; the stub runs main's file.
- **Symlinks, as for skills.** Follows main, and the root could be read from
  the link's own path, but a dangling link fails open (item 2). A skill that
  goes missing is loud; a guard that goes missing must block.
- **`|| exit 2` in each hook's registration.** Fails closed too, but lives in
  `settings.local.json`, which no repo reviews.
- **Keep `NTHLAYER_ECOSYSTEM_ROOT` behind a guard** (use it only when it has a
  `.claude/` with locks). A guessed root is the failure the resolver exists to
  stop; an explicit, differently named variable says what it means.

## When the decision unwinds

If the workspace root becomes a repo, the hooks can move there and the stubs
go. Grep `See docs/superpowers/decisions/r5-hooks-in-front-door.md`.

## Cross-references

- `per-gate-locks.md` (the names the hooks use), `gate-folders.md` (the
  folder environment), `docs/r5-gate.md` "Lock and state".
