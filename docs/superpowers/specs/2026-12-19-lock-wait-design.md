# Waiting for a freed gate lock without polling (opensrm-osn7)

Status: design note, explore only. Nothing is built from it until Rob rules.

## The problem

A lane that finds `.claude/r5-supervisor-<repo>.lock` held must wait
(CLAUDE.md: "when it does contend, **wait**"). Today it waits one of two ways:

- **A background sleep loop.** A shell loop that checks the lock file and
  sleeps. It costs no model calls until it exits, but it is hand-written each
  time, and nothing about the lease is in it.
- **A ScheduleWakeup or Monitor poll.** Each check is a model turn. Over a 20
  to 40 minute gate that is the token waste Rob called an antipattern
  (2026-12-18).

The bead asks whether the holder should instead message the waiting sessions
when it releases the lock: SendMessage to a name each waiter registers in a
waiters list kept beside the lock.

## What changes under opensrm-d7ky

Under d7ky.6 the gate lock moves from the repo to the gate (the batch bead), so
two gates in one repo run at once, and a lane no longer waits for another
lane's gate. The one serial step left is the per-repo **merge lock** of d7ky.8.
It is held from the ancestor check through the merge, for minutes, not for a
whole gate. Both the gate lock and the merge lock carry a lease and a manual
escape. So the wait this bead is about shrinks: a shorter wait, on a different
lock file, with the same lease shape. A wait mechanism should be keyed by the
lock file it waits on, not written for the gate lock alone.

## The facts that decide it

1. **`r5-lock.sh` cannot send a message.** SendMessage is a tool of the model,
   not a command. A release that wakes waiters has to be done by the holder's
   model, on every exit path. The skill already needs a release-on-exit
   invariant because those paths are easy to miss (failed, aborted, round 0
   failed, design question resumed, dry-run cleanup). Each would also need a
   send.
2. **A crashed holder sends nothing.** The lease (`LEASE_SECONDS=900`) frees
   the lock by letting the next `acquire` reclaim it. A waiter woken only by a
   message waits forever on a crash. So every waiter needs a timer at the lease
   deadline anyway, and that timer alone already covers the normal case.
3. **Delivery is narrower than "every waiter".** A cross-session send reaches
   a session that ListAgents lists on this machine (or a connected remote
   one). A session in a different permission mode holds the message for its
   user's approval and may let it expire. A waiter that has exited is not
   listed, so its entry in a waiters list goes stale, and something has to
   prune it.
4. **A message costs the same model turn as a background command that
   exits.** Either way the waiter's model wakes once. A message saves nothing
   over a blocking background command, and it adds registration, pruning and
   the holder's sends.
5. **`notify_when_idle` is not a lock signal.** It fires when a session next
   goes idle. A gate supervisor is often idle while a background reviewer
   runs, so an idle holder still holds the lock.

## Recommendation: one blocking wait, run in the background

Add `r5-lock.sh wait <supervisor> --repo <member> [--lock <name>]`, run by the
waiter as one background Bash command. It blocks in the shell, with no model
calls, and exits once:

- **exit 0, the lock is gone.** The holder released it. The waiter acquires
  as usual. Acquire stays the only arbiter: two waiters can wake together,
  one wins and the other is refused (exit 2) and waits again.
- **exit 4, the lease went stale.** No release and no refresh for
  `LEASE_SECONDS`, so the holder is presumed crashed. The waiter acquires, and
  acquire reclaims with its usual warning. The waiter computes the deadline
  from the lock's `refreshed_at` and moves it whenever a refresh rewrites the
  file.
- **exit 5, timeout.** A ceiling the caller passes (say 2h), so a wedged
  holder that keeps refreshing cannot hold a waiter forever.
  `ABSOLUTE_TTL_SECONDS` stays the backstop for acquire.

How it watches the file:

- `inotifywait` on `.claude/` where available (it is on the current Linux
  host). It wakes on the lock file's delete, and re-reads `refreshed_at` on
  each rewrite.
- Otherwise a stat loop every 15 s in the shell (macOS without `fswatch`).
  Shell checks cost no tokens, so the interval only sets how quickly it
  notices.

Questions the bead raised:

| Question | Answer under this design |
|---|---|
| How a waiter registers and is removed | It does not register. The background command is the registration, and it ends when the command exits. |
| A crashed holder must still wake waiters | Exit 4 at the lease deadline, read from the lock itself. |
| Delivery across sessions; a waiter that exited | No delivery. An exited waiter's background command dies with its session and leaves nothing behind. |
| Whether d7ky.6 and d7ky.8 change the shape | They change which lock is waited on (the merge lock, for minutes). `--lock` names it, so one primitive serves both. |

## Where messaging still fits: information, not wake-up

A message is worth sending when it carries something the lock file does not.
After d7ky.8, a merge that moves `main` changes what every other gate in the
repo will merge into. "Merged #N, main is now `<sha>`" would let a waiting lane
pull or re-check before acquiring. That is optional, best-effort, and safe to
lose, because the merge queue's ancestor check catches a moved `main` anyway.
Defer it until the merge queue exists and the collision rate it reports says
it would help.

## Rejected

- **A waiters list beside the lock, woken by SendMessage.** Facts 1 to 4: it
  needs a send on every exit path, a timer for crashes anyway, pruning of
  exited waiters, and handling for held or expired cross-session messages.
  And it buys no saving in model turns.
- **`notify_when_idle` on the holder's session.** Fact 5.
- **ScheduleWakeup or Monitor polls.** The antipattern the bead names.

## If Rob agrees: the build

One bead, after d7ky.8 lands so `--lock` can name the merge lock (or before
it, on the gate lock only, then widened):

- `wait` in `.claude/hooks/r5-lock.sh` (exits 0, 4 and 5 as above; the
  inotify path and the stat fallback).
- Cases in `.claude/hooks/test-sandbox.sh`: release wakes it, a stale lease
  wakes it, a refresh moves the deadline, timeout, and a missing lock exits 0
  at once.
- CLAUDE.md's "when it does contend, wait" and the r5-supervise pre-flight 0
  point at `r5-lock.sh wait` (run in the background) in place of a hand-made
  loop.

Both files are in the ecosystem root's `.claude/`, which is in no repo, so
that bead's PR body lists them as local-only edits, as d7ky's children do.
