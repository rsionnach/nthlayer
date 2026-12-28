#!/usr/bin/env bash
# r5-merge-gate.sh — PreToolUse hook (matcher Bash) [opensrm-6kqs.6, R5-R49].
#
# Refuses a `gh pr merge` whose bead has no CLEAN gate verdict for the PR
# head's tree. The real check is nthlayer/scripts/r5_merge_check.py, versioned
# and tested in the front door (test/test_r5_merge_check.py); this is a shim,
# as .claude/bin/r5-record.sh is, because the workspace root is not a git repo.
#
# Exit 0 allows the Bash call; exit 2 blocks it, stderr shown to the session.
# Commands that do not mention "merge" never start Python. A merge the
# check cannot judge (front door missing included) is refused: a guard that
# fails open is the merge-before-gate it exists to stop. The owner can still
# merge by hand.
set -uo pipefail
payload="$(cat)"
case "$payload" in
  *merge*) ;;
  *) exit 0 ;;
esac
# The installed stub names the root; the script is this front door's own.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${R5_ECOSYSTEM_ROOT:-$(cd "$HERE/../.." && pwd)}"
REAL="$HERE/../scripts/r5_merge_check.py"
if [[ ! -f "$REAL" ]]; then
  echo "r5-merge-gate: merge refused: cannot find $REAL (the front-door checkout must be present)" >&2
  exit 2
fi
printf '%s' "$payload" | python3 "$REAL" hook --root "$ROOT"
rc=$?
# The hook protocol reads only 0 and 2; anything else would let the call through.
[[ $rc -eq 0 ]] && exit 0
exit 2
