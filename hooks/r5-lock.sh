#!/usr/bin/env bash
# r5-lock.sh — shared supervisor mutex for r5-supervise and epic-executor.
#
# These two skills are alternative supervisors over the same primitive
# (rule-of-five-review). They must never nest. This helper provides a
# run-level lock that both supervisors honour: acquire on start, refresh per
# subagent dispatch, release on every exit path.
#
# Storage, one pair PER GATE [opensrm-d7ky.6; decision
# nthlayer/docs/superpowers/decisions/per-gate-locks.md]:
#   <ECOSYSTEM_ROOT>/.claude/r5-supervisor-<repo>--<target>.lock   the lock
#   <ECOSYSTEM_ROOT>/.claude/r5-active-<repo>--<bead>.json         that gate's state
#
# <target> is the bead the lock is taken for (a batch's batch bead,
# epic-executor's epic); <bead> is the bead the state is for, the same bead
# except under epic-executor, which writes each task's state under the
# epic's lock. "--" occurs in no repo name and no bead id, and both are
# refused if they hold it, so a name splits back into one repo and one bead.
# Two gates in one repo run at once; each runs in its own gate folder, so
# they share no checkout. Until opensrm-d7ky.6 the pair was per member repo,
# r5-supervisor-<repo>.lock and r5-active-<repo>.json; while such a legacy
# lock is live, acquire refuses a new gate in its repo (that gate cannot see
# the new names).
#
# ONE GATE PER SESSION. acquire refuses a session that holds another gate's
# lock: the dispatch hook judges a dispatch against the session's gate, and
# this keeps the two supervisors from nesting.
#
# Anchored at the ecosystem-root absolute path (via the shared resolver),
# NOT cwd-relative. The state file is named r5-active-*, not
# r5-state-<repo>.json, because archives already use
# r5-state-<bead>[-<repo>].json names (e.g. r5-state-1dua-common.json).
#
# WHICH REPO [opensrm-otq5]. Name it: `--repo <member>` on every call (or
# $R5_LOCK_REPO). `<member>` is a member repo's directory name, a sibling
# worktree's name, or a path to either; a worktree maps to its parent repo
# (via --git-common-dir), so nthlayer-workers-fix-foo and nthlayer-workers
# contend for the same lock. Without --repo the repo is taken from cwd, and
# that is only right while you stand inside the gated repo: a supervisor cds
# into opensrm/ for bd and into other members for tests. A cwd that is not
# inside a member repo is refused; it used to yield a lock named
# "ecosystem" that excluded nothing.
#
# WHO OWNS IT [opensrm-gamw]. The lock records the session id, but
# $CLAUDE_CODE_SESSION_ID has been seen to change inside one session. So
# refresh and release also accept `--target <bead>`: a caller naming the
# supervisor and the bead the lock was taken for owns it, and the lock's
# session_id is rewritten to the caller's (announced on stderr). acquire for
# the same supervisor and target likewise takes the lock over. Two sessions
# gating the same bead is prevented upstream by `bd update --claim`.
# refresh and release without --target act on the lock this session holds
# in the repo (there is at most one).
#
# Lock shape (JSON):
#   {
#     "supervisor":   "r5-supervise" | "epic-executor",
#     "target":       "<bead-id> | <epic-id> | <batch-bead-id>",  (a grouped gate's target is its batch bead [opensrm-thm6])
#     "repo":         "<member repo>",
#     "session_id":   "<CLAUDE_CODE_SESSION_ID>",
#     "acquired_at":  "<ISO-8601 UTC>",
#     "refreshed_at": "<ISO-8601 UTC>"
#   }
#
# Subcommands (each takes --repo <member>; refresh/release take --target <bead>):
#   acquire <supervisor> <target> [session_id]   - claim the gate's lock
#   refresh <supervisor> [session_id]            - bump refreshed_at
#   release <supervisor> [session_id]            - drop the lock
#   status                                       - print the gate's lock (--target), the repo's
#                                                  locks (--repo), or every lock
#   state-path                                   - print the gate's state file (--repo, --target)
#   key [path]                                   - print the member repo for a path (default: cwd)
#   wait [--timeout <s>]                         - block until the gate's lock (--repo, --target),
#                                                  or --lock <file name> in .claude/, is free
#
# WAIT [opensrm-qk8w; design docs/superpowers/specs/2026-12-19-lock-wait-design.md].
# A session that finds a lock held runs `wait` as ONE background command: it
# blocks in the shell, costing no model turns, and exits once, when the lock
# file is gone (0), its lease has gone stale (4: refreshed_at older than
# LEASE_SECONDS, or, for a gate lock, acquired_at older than
# ABSOLUTE_TTL_SECONDS, the two cases acquire reclaims), or --timeout seconds
# have passed (5). It never takes the lock: acquire stays the only arbiter,
# so two waiters woken together race in acquire and the loser waits again.
# The deadline is re-read from the lock on every wake, so a refresh moves it.
# --lock names any lease lock beside the gate locks, such as the merge queue's
# r5-merge-<repo>.lock (same refreshed_at field, same 900 s lease; it has no
# absolute TTL). It watches .claude/ with inotifywait where that exists, else
# sleeps; either way it re-checks at least every R5_LOCK_WAIT_POLL seconds
# (default 15), so a missed event costs at most that.
#
# session_id defaults to $CLAUDE_CODE_SESSION_ID when omitted.
#
# Exit codes:
#   0   - success (acquired, refreshed, released, or printed)
#   1   - usage error, unknown repo, or refresh/release called by non-holder
#   2   - cross-session block, same-session nesting refusal, a second gate
#         in one session, or a live legacy per-repo lock
#   3   - internal error (cannot resolve ecosystem root, jq missing)
#   4   - wait: the lease went stale (acquire would reclaim it)
#   5   - wait: --timeout passed with the lock still held

set -uo pipefail

# Lease window: refreshed_at older than this is reclaimable by another
# supervisor (with a warning). Tune up if a real dispatch ever exceeds
# this; do not weaken the per-dispatch refresh cadence.
LEASE_SECONDS=900

# Absolute backstop: acquired_at older than this is reclaimable even if
# refreshed_at looks fresh (defends against a runaway refresh loop on a
# wedged session).
ABSOLUTE_TTL_SECONDS=86400  # 24h

# Resolve ECOSYSTEM_ROOT via the shared resolver.
_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/resolve-ecosystem-root.sh
source "$_SCRIPT_DIR/lib/resolve-ecosystem-root.sh" || {
  printf 'r5-lock: cannot resolve ecosystem root\n' >&2
  exit 3
}

LOCK_DIR="$ECOSYSTEM_ROOT/.claude"
mkdir -p "$LOCK_DIR" || { printf 'r5-lock: cannot create %s\n' "$LOCK_DIR" >&2; exit 3; }

# jq is required for safe JSON read/write.
command -v jq >/dev/null 2>&1 || { printf 'r5-lock: jq is required\n' >&2; exit 3; }

# ------------------------------------------------------------ arguments
SUBCMD="${1:-}"
[[ $# -gt 0 ]] && shift
REPO_OPT="${R5_LOCK_REPO:-}"
TARGET_OPT=""
LOCK_OPT=""
TIMEOUT_OPT=""
POS=()
while (( $# )); do
  case "$1" in
    --repo|--target)
      [[ $# -ge 2 ]] || { printf 'r5-lock: %s needs a value\n' "$1" >&2; exit 1; }
      if [[ "$1" == --repo ]]; then REPO_OPT="$2"; REPO_GIVEN=1; else TARGET_OPT="$2"; fi
      shift 2 ;;
    --lock|--timeout)
      [[ $# -ge 2 ]] || { printf 'r5-lock: %s needs a value\n' "$1" >&2; exit 1; }
      if [[ "$1" == --lock ]]; then LOCK_OPT="$2"; else TIMEOUT_OPT="$2"; fi
      shift 2 ;;
    --repo=*)   REPO_OPT="${1#--repo=}"; REPO_GIVEN=1; shift ;;
    --target=*) TARGET_OPT="${1#--target=}"; shift ;;
    *) POS+=("$1"); shift ;;
  esac
done
# An empty --repo (an unset variable: `--repo "$REPO"`) would fall back to
# cwd without a word, the very guess --repo exists to stop [opensrm-otq5,
# opensrm-r6vd gate].
if [[ -n "${REPO_GIVEN:-}" && -z "$REPO_OPT" ]]; then
  printf 'r5-lock: --repo is empty; name the member repo\n' >&2
  exit 1
fi

# ------------------------------------------------------------ which repo
# The member repo a directory belongs to: <repo>/.git -> <repo>, and a
# sibling worktree -> its parent repo. Prints nothing and returns 1 when the
# directory is not inside a git checkout.
_repo_of_dir() {
  local dir="$1" common_dir repo_root
  # No --path-format=absolute: git < 2.31 echoes the unknown flag and exits 0,
  # which would turn every key into the same constant [opensrm-bnal].
  common_dir="$(git -C "$dir" rev-parse --git-common-dir 2>/dev/null)" || return 1
  [[ -n "$common_dir" ]] || return 1
  [[ "$common_dir" == /* ]] || common_dir="$dir/$common_dir"
  repo_root="$(cd "$(dirname "$common_dir")" 2>/dev/null && pwd)" || return 1
  basename "$repo_root"
}

# Sets REPO_KEY, or prints why not and returns 1. $1 overrides the name
# (used by `key <path>`).
_resolve_repo() {
  local name="${1:-$REPO_OPT}" dir key
  if [[ -n "$name" ]]; then
    if [[ "$name" == */* ]]; then dir="$name"; else dir="$ECOSYSTEM_ROOT/$name"; fi
    key="$(_repo_of_dir "$dir")" || {
      printf 'r5-lock: %s is not a member repo or a worktree of one (looked in %s)\n' "$name" "$dir" >&2
      return 1
    }
  else
    key="$(_repo_of_dir "$PWD")" || {
      printf 'r5-lock: cannot tell which member repo from cwd (%s is not inside one). Pass --repo <member>.\n' "$PWD" >&2
      return 1
    }
  fi
  # A member repo is a git checkout directly under the ecosystem root.
  if [[ ! -e "$ECOSYSTEM_ROOT/$key/.git" ]]; then
    printf 'r5-lock: "%s" is not a member repo under %s. Pass --repo <member>.\n' "$key" "$ECOSYSTEM_ROOT" >&2
    return 1
  fi
  REPO_KEY="$key"
}

# A repo name or bead id: letters, digits, ".", "_", "-", and no "--", the
# separator of the per-gate names (r5_state.py checks the same).
_valid_key() {
  [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ && "$1" != *--* ]]
}

# Sets LOCK_FILE and STATE_FILE for the gate of $1 in REPO_KEY.
_set_paths() {
  local target="$1"
  if ! _valid_key "$target"; then
    printf 'r5-lock: "%s" is not a bead id (letters, digits, ".", "_", "-"; no "--")\n' "$target" >&2
    exit 1
  fi
  if ! _valid_key "$REPO_KEY"; then
    printf 'r5-lock: repo "%s" holds "--", which per-gate names cannot carry\n' "$REPO_KEY" >&2
    exit 1
  fi
  LOCK_FILE="$LOCK_DIR/r5-supervisor-$REPO_KEY--$target.lock"
  STATE_FILE="$LOCK_DIR/r5-active-$REPO_KEY--$target.json"
}

# Every per-gate lock, optionally only one repo's. A legacy per-repo lock
# (no "--" in its name) is not listed.
_gate_locks() {
  local repo="${1:-}" lf name
  for lf in "$LOCK_DIR"/r5-supervisor-*--*.lock; do
    [[ -f "$lf" ]] || continue
    if [[ -n "$repo" ]]; then
      name="${lf##*/r5-supervisor-}"
      [[ "${name%%--*}" == "$repo" ]] || continue
    fi
    printf '%s\n' "$lf"
  done
}

# Is the lock in $1 live: refreshed within the lease and acquired within the
# absolute TTL?
_live() {
  local file="$1" now_epoch
  now_epoch=$(_clock)
  (( now_epoch - $(_epoch "$(_lock_get refreshed_at "$file")") <= LEASE_SECONDS )) || return 1
  (( now_epoch - $(_epoch "$(_lock_get acquired_at "$file")") <= ABSOLUTE_TTL_SECONDS )) || return 1
}

# refresh/release without --target: the gate this session holds in the repo.
# Sets GATE_TARGET, or leaves it empty.
_session_target() {
  local session="$1" lf
  GATE_TARGET=""
  [[ -n "$session" ]] || return 0
  while IFS= read -r lf; do
    if [[ "$(_lock_get session_id "$lf")" == "$session" ]]; then
      GATE_TARGET="$(_lock_get target "$lf")"
      return 0
    fi
  done < <(_gate_locks "$REPO_KEY")
}

# Default session id from env when caller omits it.
_default_session() {
  if [[ -n "${CLAUDE_CODE_SESSION_ID:-}" ]]; then
    printf '%s' "$CLAUDE_CODE_SESSION_ID"
  elif [[ -n "${CLAUDE_SESSION_ID:-}" ]]; then
    printf '%s' "$CLAUDE_SESSION_ID"
  else
    printf ''
  fi
}

_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# The epoch seconds every age is judged by (lease, TTL, wait's deadline).
# R5_LOCK_TEST_NOW freezes it for test/test_r5_hooks.sh, which checks that wait
# and acquire draw the stale line at the same second [opensrm-8cmf]; nothing
# else sets it. Timestamps written to a lock (_now) always use the real clock.
_clock() {
  if [[ -n "${R5_LOCK_TEST_NOW:-}" ]]; then printf '%s' "$R5_LOCK_TEST_NOW"; else date -u +%s; fi
}

# Parse an ISO-8601 Z timestamp to epoch seconds. Returns 0 on bad input.
_epoch() {
  local ts="${1:-}"
  [[ -z "$ts" ]] && { printf '0'; return; }
  # macOS BSD date wants -j -f; GNU date wants -d. Try GNU first, fall
  # back to BSD; if neither parses, return 0 so callers treat as stale.
  date -u -d "$ts" +%s 2>/dev/null || \
    date -u -j -f "%Y-%m-%dT%H:%M:%SZ" "$ts" +%s 2>/dev/null || \
    printf '0'
}

# Read a field from a lockfile (printing empty on any failure).
_lock_get() {
  local field="$1" file="${2:-$LOCK_FILE}"
  [[ -f "$file" ]] || { printf ''; return; }
  jq -r --arg f "$field" '.[$f] // ""' "$file" 2>/dev/null
}

# Atomic write: write to temp file, then mv.
_lock_write() {
  local supervisor="$1" target="$2" session="$3" acquired_at="$4" refreshed_at="$5"
  local tmp="$LOCK_FILE.tmp.$$"
  jq -n \
    --arg supervisor "$supervisor" \
    --arg target "$target" \
    --arg repo "$REPO_KEY" \
    --arg session_id "$session" \
    --arg acquired_at "$acquired_at" \
    --arg refreshed_at "$refreshed_at" \
    '{supervisor:$supervisor, target:$target, repo:$repo, session_id:$session_id, acquired_at:$acquired_at, refreshed_at:$refreshed_at}' \
    > "$tmp" || { rm -f "$tmp"; return 1; }
  mv "$tmp" "$LOCK_FILE"
}

# Does the caller own the lock in $LOCK_FILE? By session id, or by naming
# the bead it was taken for (--target) [opensrm-gamw].
_owns() {
  local supervisor="$1" session="$2"
  [[ "$(_lock_get supervisor)" == "$supervisor" ]] || return 1
  [[ -n "$session" && "$(_lock_get session_id)" == "$session" ]] && return 0
  [[ -n "$TARGET_OPT" && "$(_lock_get target)" == "$TARGET_OPT" ]] && return 0
  return 1
}

# The caller named (or stood in) a gate whose lock it does not hold. If it
# holds ANOTHER gate's lock, say so: that is a wrong --repo, --target or cwd,
# not a lost lock, and the run must not be aborted for it [opensrm-otq5].
_hint_other_lock() {
  local supervisor="$1" session="$2" lf repo
  while IFS= read -r lf; do
    [[ "$lf" != "${LOCK_FILE:-}" ]] || continue
    [[ "$(_lock_get supervisor "$lf")" == "$supervisor" ]] || continue
    if [[ -n "$session" && "$(_lock_get session_id "$lf")" == "$session" ]] \
       || [[ -n "$TARGET_OPT" && "$(_lock_get target "$lf")" == "$TARGET_OPT" ]]; then
      repo="$(_lock_get repo "$lf")"
      printf '  You hold the lock for %s in "%s". Re-run with --repo %s --target %s.\n' \
        "$(_lock_get target "$lf")" "$repo" "$repo" "$(_lock_get target "$lf")" >&2
      return 0
    fi
  done < <(_gate_locks)
  return 1
}

# ---------------------------------------------------------------- acquire
_cmd_acquire() {
  local supervisor="${1:-}" target="${2:-}" session="${3:-}"
  [[ -z "$supervisor" || -z "$target" ]] && {
    printf 'usage: r5-lock.sh acquire <supervisor> <target> [session_id] --repo <member>\n' >&2
    exit 1
  }
  [[ -z "$session" ]] && session="$(_default_session)"
  [[ -z "$session" ]] && {
    printf 'r5-lock: no session id (CLAUDE_CODE_SESSION_ID not set, none passed)\n' >&2
    exit 1
  }
  _resolve_repo || exit 1
  _set_paths "$target"

  local now="$(_now)" lf legacy="$LOCK_DIR/r5-supervisor-$REPO_KEY.lock"

  # A live legacy per-repo lock: that gate runs under the old names and
  # cannot see this one [opensrm-d7ky.6].
  if [[ -f "$legacy" ]] && _live "$legacy"; then
    cat >&2 <<EOF
r5-lock: a legacy per-repo lock is live in $REPO_KEY.
  target:  $(_lock_get target "$legacy")
  session: $(_lock_get session_id "$legacy")
That gate runs under the per-repo names and cannot see per-gate locks; wait
for it to finish (or its lease to lapse). Manual override: rm "$legacy"
EOF
    exit 2
  fi

  # One gate per session [opensrm-d7ky.6]: the session holds another gate.
  while IFS= read -r lf; do
    [[ "$lf" != "$LOCK_FILE" ]] || continue
    [[ "$(_lock_get session_id "$lf")" == "$session" ]] || continue
    _live "$lf" || continue   # a lapsed lock is no gate in flight [d7ky.6 provenance]
    cat >&2 <<EOF
r5-lock: one gate per session.
  This session holds $(_lock_get supervisor "$lf") on $(_lock_get target "$lf") in $(_lock_get repo "$lf").
  Do not start $supervisor on $target in $REPO_KEY beside it: finish or
  release that gate first (a nested supervisor is refused the same way).
EOF
    exit 2
  done < <(_gate_locks)

  # No existing lock — fresh acquire.
  if [[ ! -f "$LOCK_FILE" ]]; then
    _lock_write "$supervisor" "$target" "$session" "$now" "$now"
    exit 0
  fi

  # Lock exists — inspect holder.
  local held_supervisor held_session held_target held_refreshed held_acquired
  held_supervisor="$(_lock_get supervisor)"
  held_session="$(_lock_get session_id)"
  held_target="$(_lock_get target)"
  held_refreshed="$(_lock_get refreshed_at)"
  held_acquired="$(_lock_get acquired_at)"

  # Same session + same supervisor => idempotent re-acquire (bumps refreshed_at).
  if [[ "$held_session" == "$session" && "$held_supervisor" == "$supervisor" ]]; then
    _lock_write "$supervisor" "$target" "$session" "$held_acquired" "$now"
    exit 0
  fi

  # Same session + different supervisor => nesting, refuse.
  if [[ "$held_session" == "$session" && "$held_supervisor" != "$supervisor" ]]; then
    cat >&2 <<EOF
r5-lock: don't nest supervisors.
  $held_supervisor is in flight on $held_target in this session.
  Do not start $supervisor on $target inside the same session — the two
  supervisors are alternatives, not layers. Finish or abort the current
  run first.
EOF
    exit 2
  fi

  # Different session id, same supervisor and same bead => the same run under
  # a changed id, or a resume of that bead. Take it over [opensrm-gamw].
  if [[ "$held_supervisor" == "$supervisor" && "$held_target" == "$target" ]]; then
    printf 'r5-lock: taking over %s/%s in %s from session %s (same supervisor and target).\n' \
      "$supervisor" "$target" "$REPO_KEY" "$held_session" >&2
    _lock_write "$supervisor" "$target" "$session" "$held_acquired" "$now"
    exit 0
  fi

  # Different session — check lease + absolute TTL for stale reclaim.
  local now_epoch refreshed_epoch acquired_epoch refresh_age acquire_age
  now_epoch=$(_clock)
  refreshed_epoch=$(_epoch "$held_refreshed")
  acquired_epoch=$(_epoch "$held_acquired")
  refresh_age=$(( now_epoch - refreshed_epoch ))
  acquire_age=$(( now_epoch - acquired_epoch ))

  if (( refresh_age > LEASE_SECONDS )); then
    printf 'r5-lock: stale lease (refreshed_at %ss ago > %ss), reclaiming from %s/%s in session %s\n' \
      "$refresh_age" "$LEASE_SECONDS" "$held_supervisor" "$held_target" "$held_session" >&2
    _lock_write "$supervisor" "$target" "$session" "$now" "$now"
    exit 0
  fi

  if (( acquire_age > ABSOLUTE_TTL_SECONDS )); then
    printf 'r5-lock: absolute TTL exceeded (acquired %ss ago > %ss), reclaiming from %s/%s in session %s\n' \
      "$acquire_age" "$ABSOLUTE_TTL_SECONDS" "$held_supervisor" "$held_target" "$held_session" >&2
    _lock_write "$supervisor" "$target" "$session" "$now" "$now"
    exit 0
  fi

  # Lease fresh, held by someone else — block.
  cat >&2 <<EOF
r5-lock: this gate's lock is held by another session.
  repo:       $REPO_KEY
  supervisor: $held_supervisor
  target:     $held_target
  session:    $held_session
  refreshed:  $held_refreshed (${refresh_age}s ago)

If this state is stale (the prior supervisor crashed or the session was
abandoned), the lease will auto-reclaim in $(( LEASE_SECONDS - refresh_age ))s.
Manual override: rm "$LOCK_FILE"
EOF
  exit 2
}

# ---------------------------------------------------------------- refresh
_cmd_refresh() {
  local supervisor="${1:-}" session="${2:-}"
  [[ -z "$supervisor" ]] && {
    printf 'usage: r5-lock.sh refresh <supervisor> [session_id] --repo <member> --target <bead>\n' >&2
    exit 1
  }
  [[ -z "$session" ]] && session="$(_default_session)"
  _resolve_repo || exit 1
  local gate="$TARGET_OPT"
  if [[ -z "$gate" ]]; then
    _session_target "$session"; gate="$GATE_TARGET"
  fi
  [[ -n "$gate" ]] || {
    printf 'r5-lock: refresh: this session holds no gate in "%s"; pass --target <bead>\n' "$REPO_KEY" >&2
    LOCK_FILE=""; _hint_other_lock "$supervisor" "$session"
    exit 1
  }
  _set_paths "$gate"

  [[ -f "$LOCK_FILE" ]] || {
    printf 'r5-lock: refresh: no lock for %s in "%s" (you do not hold it)\n' "$gate" "$REPO_KEY" >&2
    _hint_other_lock "$supervisor" "$session"
    exit 1
  }
  local held_supervisor held_session held_target held_acquired
  held_supervisor="$(_lock_get supervisor)"
  held_session="$(_lock_get session_id)"
  held_target="$(_lock_get target)"
  held_acquired="$(_lock_get acquired_at)"

  if ! _owns "$supervisor" "$session"; then
    printf 'r5-lock: refresh: lock for %s in "%s" held by %s/%s, not %s/%s\n' \
      "$held_target" "$REPO_KEY" "$held_supervisor" "$held_session" "$supervisor" "$session" >&2
    _hint_other_lock "$supervisor" "$session" \
      || printf '  If this is your own gate under a changed session id, pass --target <bead>.\n' >&2
    exit 1
  fi

  if [[ -n "$session" && "$held_session" != "$session" ]]; then
    printf 'r5-lock: session id changed (%s -> %s); kept the lock by target %s.\n' \
      "$held_session" "$session" "$held_target" >&2
  else
    session="$held_session"
  fi
  _lock_write "$supervisor" "$held_target" "$session" "$held_acquired" "$(_now)"
  exit 0
}

# ---------------------------------------------------------------- release
_cmd_release() {
  local supervisor="${1:-}" session="${2:-}"
  [[ -z "$supervisor" ]] && {
    printf 'usage: r5-lock.sh release <supervisor> [session_id] --repo <member> --target <bead>\n' >&2
    exit 1
  }
  [[ -z "$session" ]] && session="$(_default_session)"
  _resolve_repo || exit 1
  local gate="$TARGET_OPT"
  if [[ -z "$gate" ]]; then
    _session_target "$session"; gate="$GATE_TARGET"
  fi
  if [[ -n "$gate" ]]; then _set_paths "$gate"; else LOCK_FILE=""; fi

  if [[ -z "$LOCK_FILE" || ! -f "$LOCK_FILE" ]]; then
    # Nothing to release HERE. If the caller holds another gate's lock, a
    # silent exit 0 would leave that gate locked [opensrm-otq5].
    if _hint_other_lock "$supervisor" "$session"; then
      printf 'r5-lock: release: no lock for %s in "%s"; nothing was released.\n' "${gate:-this session}" "$REPO_KEY" >&2
      exit 1
    fi
    exit 0
  fi

  local held_supervisor held_session
  held_supervisor="$(_lock_get supervisor)"
  held_session="$(_lock_get session_id)"

  if ! _owns "$supervisor" "$session"; then
    printf 'r5-lock: release: lock for %s in "%s" held by %s/%s, not %s/%s — refusing to drop\n' \
      "$(_lock_get target)" "$REPO_KEY" "$held_supervisor" "$held_session" "$supervisor" "$session" >&2
    _hint_other_lock "$supervisor" "$session" \
      || printf '  If this is your own gate under a changed session id, pass --target <bead>.\n' >&2
    exit 1
  fi

  rm -f "$LOCK_FILE"
  [[ -f "$LOCK_FILE" ]] && { printf 'r5-lock: release: could not remove %s\n' "$LOCK_FILE" >&2; exit 3; }
  exit 0
}

# ---------------------------------------------------------------- status
_cmd_status() {
  local lf any=0 repo=""
  if [[ -n "$REPO_OPT" ]] || _repo_of_dir "$PWD" >/dev/null 2>&1; then
    _resolve_repo || exit 1
    repo="$REPO_KEY"
    if [[ -n "$TARGET_OPT" ]]; then
      _set_paths "$TARGET_OPT"
      if [[ ! -f "$LOCK_FILE" ]]; then printf 'no lock (%s in %s)\n' "$TARGET_OPT" "$REPO_KEY"; exit 0; fi
      cat "$LOCK_FILE"; printf '\n'
      exit 0
    fi
  fi
  # Every gate's lock, the repo's when one is named or stood in.
  while IFS= read -r lf; do
    any=1
    printf '%s\n' "${lf##*/}"; cat "$lf"; printf '\n'
  done < <(_gate_locks "$repo")
  (( any )) || printf 'no lock (%s)\n' "${repo:-any repo}"
  exit 0
}

# ------------------------------------------------------------- state-path
_cmd_state_path() {
  # --repo (or R5_LOCK_REPO) is required: from cwd alone this printed
  # whatever repo the shell stood in, which is the wrong file exactly when a
  # supervisor has cd'd elsewhere [opensrm-r6vd gate].
  if [[ -z "$REPO_OPT" || -z "$TARGET_OPT" ]]; then
    printf 'r5-lock: state-path needs --repo <member> --target <bead>\n' >&2
    exit 1
  fi
  _resolve_repo || exit 1
  _set_paths "$TARGET_OPT"
  printf '%s\n' "$STATE_FILE"
  exit 0
}

# -------------------------------------------------------------------- key
_cmd_key() {
  if [[ -n "${1:-}" ]]; then _resolve_repo "$1" || exit 1; else _resolve_repo || exit 1; fi
  printf '%s\n' "$REPO_KEY"
  exit 0
}

# ------------------------------------------------------------------- wait
_cmd_wait() {
  local file has_ttl=0 start now deadline abs step rc inotify=0 refreshed acquired
  local poll="${R5_LOCK_WAIT_POLL:-15}"
  [[ "$poll" =~ ^[1-9][0-9]*$ ]] || poll=15
  if [[ -n "$LOCK_OPT" ]]; then
    # a file name in .claude/, never a path: nothing outside the lock dir
    if [[ ! "$LOCK_OPT" =~ ^r5-[A-Za-z0-9._-]+\.lock$ || "$LOCK_OPT" == *..* ]]; then
      printf 'r5-lock: --lock takes a lock file name in %s, such as r5-merge-<repo>.lock\n' "$LOCK_DIR" >&2
      exit 1
    fi
    file="$LOCK_DIR/$LOCK_OPT"
    [[ "$LOCK_OPT" == r5-supervisor-* ]] && has_ttl=1
  else
    if [[ -z "$TARGET_OPT" ]]; then
      printf 'r5-lock: wait needs --repo <member> --target <bead> (a gate lock) or --lock <file name>\n' >&2
      exit 1
    fi
    _resolve_repo || exit 1
    _set_paths "$TARGET_OPT"
    file="$LOCK_FILE"; has_ttl=1
  fi
  if [[ -n "$TIMEOUT_OPT" && ! "$TIMEOUT_OPT" =~ ^[1-9][0-9]*$ ]]; then
    printf 'r5-lock: --timeout takes a whole number of seconds, not "%s"\n' "$TIMEOUT_OPT" >&2
    exit 1
  fi
  [[ -z "${R5_LOCK_WAIT_NO_INOTIFY:-}" ]] && command -v inotifywait >/dev/null 2>&1 && inotify=1
  start=$(_clock)
  while :; do
    if [[ ! -f "$file" ]]; then
      printf 'r5-lock: %s is free\n' "${file##*/}" >&2
      exit 0
    fi
    now=$(_clock)
    # both stamps from one read, so a release and re-acquire between two
    # reads cannot pair one lock's refresh with another's acquire
    refreshed=""; acquired=""
    read -r refreshed acquired < <(jq -r '"\(.refreshed_at // "") \(.acquired_at // "")"' "$file" 2>/dev/null)
    deadline=$(( $(_epoch "$refreshed") + LEASE_SECONDS ))
    if (( has_ttl )); then
      abs=$(( $(_epoch "$acquired") + ABSOLUTE_TTL_SECONDS ))
      (( abs < deadline )) && deadline=$abs
    fi
    # strictly past, as acquire reclaims only when the age is OVER the lease
    # or TTL: at exactly the deadline an acquire would still be refused
    if (( now > deadline )); then
      # released between the existence check and the reads (an empty field
      # reads as epoch 0): free, not stale
      [[ -f "$file" ]] || continue
      printf 'r5-lock: %s lease is stale; acquire will reclaim it\n' "${file##*/}" >&2
      exit 4
    fi
    if [[ -n "$TIMEOUT_OPT" ]] && (( now - start >= TIMEOUT_OPT )); then
      printf 'r5-lock: %s still held after %ss\n' "${file##*/}" "$TIMEOUT_OPT" >&2
      exit 5
    fi
    step=$(( deadline - now ))
    (( step > poll )) && step=$poll
    [[ -n "$TIMEOUT_OPT" ]] && (( start + TIMEOUT_OPT - now < step )) && step=$(( start + TIMEOUT_OPT - now ))
    (( step < 1 )) && step=1
    if (( inotify )); then
      inotifywait -qq -t "$step" -e delete -e moved_from -e moved_to -e close_write -e create \
        "$LOCK_DIR" >/dev/null 2>&1
      rc=$?
      (( rc == 1 )) && sleep "$step"   # could not watch: sleep instead
    else
      sleep "$step"
    fi
  done
}

# Dispatch.
case "$SUBCMD" in
  acquire)    _cmd_acquire "${POS[@]:-}" ;;
  refresh)    _cmd_refresh "${POS[@]:-}" ;;
  release)    _cmd_release "${POS[@]:-}" ;;
  status)     _cmd_status ;;
  state-path) _cmd_state_path ;;
  key)        _cmd_key "${POS[@]:-}" ;;
  wait)
    # no positional argument: the lock file alone says who holds it
    if [[ -n "${POS[*]:-}" ]]; then
      printf 'r5-lock: wait takes no positional argument (got "%s"); name the lock with --repo/--target or --lock\n' "${POS[*]}" >&2
      exit 1
    fi
    _cmd_wait ;;
  *)
    cat >&2 <<EOF
usage: r5-lock.sh <subcommand> [args] --repo <member> [--target <bead>]
  acquire <supervisor> <target> [session_id]
  refresh <supervisor> [session_id]      (--target keeps the lock across a session-id change)
  release <supervisor> [session_id]      (--target, as refresh)
  status                                 (--target: the gate's lock; else the repo's, or every lock)
  state-path                             (--repo and --target)
  key [path]
  wait [--timeout <s>]                   (--repo and --target, or --lock <file name>;
                                          exit 0 free, 4 stale lease, 5 timeout)

session_id defaults to \$CLAUDE_CODE_SESSION_ID. One gate per session.
Locks: $LOCK_DIR/r5-supervisor-<repo>--<target>.lock
EOF
    exit 1
    ;;
esac
