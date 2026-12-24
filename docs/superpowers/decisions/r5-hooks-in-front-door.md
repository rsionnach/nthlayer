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
2. **Installed as links.** `scripts/install-hooks.sh` links each
   `hooks/**/*.sh` into `<root>/.claude/hooks/`, to the front door's main
   checkout, as `install-skills.sh` does for skills. A real file identical to
   the front door's becomes the link; one that differs is refused, or moved to
   `.claude/hooks-preinstall/` under `--migrate`. `settings.local.json` keeps
   naming `.claude/hooks/<name>`, so registering a hook does not change.
3. **The root comes from where the resolver was sourced.** Order:
   `$R5_ECOSYSTEM_ROOT`, then `<root>` when the resolver sits at
   `<root>/.claude/hooks/lib/` (the link's logical path), then the walk up
   from `$PWD` to the ecosystem `pyproject.toml`. It no longer reads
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
- **Copy, not link.** A copy drifts the moment main moves and needs a re-run
  per pull; a link to the main checkout follows main, which is how skills
  work already.
- **Keep `NTHLAYER_ECOSYSTEM_ROOT` behind a guard** (use it only when it has a
  `.claude/` with locks). A guessed root is the failure the resolver exists to
  stop; an explicit, differently named variable says what it means.

## When the decision unwinds

If the workspace root becomes a repo, the hooks can move there and the links
go. Grep `See docs/superpowers/decisions/r5-hooks-in-front-door.md`.

## Cross-references

- `per-gate-locks.md` (the names the hooks use), `gate-folders.md` (the
  folder environment), `docs/r5-gate.md` "Lock and state".
