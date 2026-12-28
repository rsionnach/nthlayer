#!/usr/bin/env bash
# Parallel-block hook for r5-supervise / audit-supervise / epic-executor.
#
# One reviewer in flight PER GATE [opensrm-d7ky.6; decision
# nthlayer/docs/superpowers/decisions/per-gate-locks.md]. A session runs one
# gate at a time (r5-lock.sh refuses a second), so a dispatch belongs to the
# gate whose lock the session holds:
#
#   <ECOSYSTEM_ROOT>/.claude/r5-supervisor-<repo>--<target>.lock
#
# and that gate's states are the r5-active-<repo>--<bead>.json files whose
# `lock_target` names the lock's target, or, with no `lock_target`, whose
# `target_bead` does. epic-executor writes each task's state under the epic's
# lock, and r5_state.py makes such a state name the epic as `lock_target`: a
# task's id need not derive from the epic's (bd update --parent keeps it).
# If such a state is in progress and its last event is `reviewer_dispatched`,
# the supervisor has not yet recorded that reviewer's findings, and a second
# dispatch of ANY subagent type is refused (exit 2). Every other dispatch is
# allowed.
#
# Until opensrm-d7ky.6 the lock was per repo, and a layer A refused any
# dispatch from a session that did not hold the repo's lock while another
# session did. That is gone: two gates in one repo are the point, and each
# runs in its own gate folder. Another session's gate, in this repo or
# another, never blocks a dispatch, and a session that holds no lock is not
# checked. Known gap [opensrm-gamw]: a holder whose session id has changed is
# no holder until it runs `r5-lock.sh refresh --target`; the supervisor
# skills refresh before every dispatch, which closes it.
#
# Stale-window escape: the owner removes the state by hand (opensrm-uhq8; a
# session's own rm is refused by r5-state-guard.sh).
set -euo pipefail

# Resolve ecosystem root via the shared resolver. Both this hook and the
# r5-lock.sh helper must agree on the path or the window check is a no-op.
_HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/resolve-ecosystem-root.sh
source "$_HOOK_DIR/lib/resolve-ecosystem-root.sh" || {
  printf 'r5-parallel-block: cannot resolve ecosystem root; permitting dispatch\n' >&2
  exit 0  # fail open — never block a legitimate dispatch on a misconfigured hook
}

# The PreToolUse JSON payload. Prefer $CLAUDE_CODE_SESSION_ID (set on the CC
# process for every hook); older CC versions put session_id in the payload.
PAYLOAD=$(cat)
CURRENT_SESSION="${CLAUDE_CODE_SESSION_ID:-${CLAUDE_SESSION_ID:-}}"
if [[ -z "$CURRENT_SESSION" ]]; then
  CURRENT_SESSION=$(printf '%s' "$PAYLOAD" | jq -r '.session_id // ""' 2>/dev/null)
fi
[[ -n "$CURRENT_SESSION" ]] || exit 0

CLAUDE_DIR="$ECOSYSTEM_ROOT/.claude"
SUBAGENT=$(printf '%s' "$PAYLOAD" | jq -r '.tool_input.subagent_type // "general-purpose"' 2>/dev/null || echo general-purpose)

# Every gate lock this session holds (one, unless something went around
# r5-lock.sh; each is checked, so a second cannot hide the first's window).
for _lf in "$CLAUDE_DIR"/r5-supervisor-*--*.lock; do
  [[ -f "$_lf" ]] || continue
  [[ "$(jq -r '.session_id // ""' "$_lf" 2>/dev/null)" == "$CURRENT_SESSION" ]] || continue
  _repo="$(jq -r '.repo // ""' "$_lf" 2>/dev/null)"
  _target="$(jq -r '.target // ""' "$_lf" 2>/dev/null)"
  [[ -n "$_repo" && -n "$_target" ]] || continue
  for _sf in "$CLAUDE_DIR/r5-active-$_repo--"*.json; do
    [[ -f "$_sf" ]] || continue
    [[ "$(jq -r '.lock_target // .target_bead // ""' "$_sf" 2>/dev/null)" == "$_target" ]] || continue
    [[ "$(jq -r '.status // ""' "$_sf" 2>/dev/null || echo "")" == "in_progress" ]] || continue
    [[ "$(jq -r '.audit_trail[-1].event // ""' "$_sf" 2>/dev/null || echo "")" == "reviewer_dispatched" ]] || continue
    SUPERVISOR=$(jq -r '.supervisor // "unknown"' "$_sf")
    TARGET=$(jq -r '.target_bead // "unknown"' "$_sf")
    PASS=$(jq -r '.current_pass // "unknown"' "$_sf")
    cat >&2 <<EOF
parallel reviewer dispatch blocked.

A reviewer is already in flight in this session's gate, so this $SUBAGENT
dispatch waits:
  repo:       $_repo
  supervisor: $SUPERVISOR
  target:     $TARGET
  pass:       $PASS

If this state is stale (the previous supervisor crashed or the user
abandoned the run), ask the user: the owner removes it by hand
(opensrm-uhq8; a session's own rm is refused by r5-state-guard.sh):
  $_sf
EOF
    exit 2
  done
done
exit 0
