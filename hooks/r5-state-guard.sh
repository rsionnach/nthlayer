#!/usr/bin/env bash
# r5-state-guard.sh — PreToolUse hook (Bash, Write|Edit|MultiEdit|NotebookEdit)
# [opensrm-uhq8]. Refuses a tool call that writes a gate's state file,
# .claude/r5-active-<repo>.json, other than through .claude/bin/r5-state.sh.
# The judgement is nthlayer/scripts/r5_state.py's `hook`, versioned and tested
# in the front door (test/test_r5_state.py); this is a shim, as
# r5-merge-gate.sh is. A payload that never names a state file exits 0 here,
# without starting Python.
set -uo pipefail
payload="$(cat)"
case "$payload" in
  *r5-active-*) ;;
  *) exit 0 ;;
esac
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REAL="${NTHLAYER_FRONT_DOOR:-$ROOT/nthlayer}/scripts/r5_state.py"
if [[ ! -f "$REAL" ]]; then
  echo "r5-state-guard: refused: the call names a gate state file and $REAL is missing (the front-door checkout must be present)" >&2
  exit 2
fi
printf '%s' "$payload" | python3 "$REAL" hook
rc=$?
[[ $rc -eq 0 ]] && exit 0
exit 2
