#!/usr/bin/env bash
# Sandbox checks for the supervisor lock and the dispatch hook
# [opensrm-r6vd, opensrm-otq5, opensrm-gamw, opensrm-d7ky.6, opensrm-uwvw,
# opensrm-d7ky.13]. Touches nothing live: a throwaway ecosystem with three
# member repos and one sibling worktree, whose .claude/hooks/ is installed
# from the front door's hooks/ by scripts/install-hooks.sh, as the real root's
# is. Every call goes through those stubs, which name their root to the hook;
# NTHLAYER_ECOSYSTEM_ROOT points at a decoy root throughout (a gate folder sets
# it), and nothing may land there.
#
# Locks and states are per gate since opensrm-d7ky.6 (decision
# nthlayer/docs/superpowers/decisions/per-gate-locks.md):
#   .claude/r5-supervisor-<repo>--<target>.lock, .claude/r5-active-<repo>--<bead>.json
# so the cases include two gates in one repo.
#
# Usage: test/test_r5_hooks.sh [front door]     default: this script's repo
# Exit 0 when every case matches; 1 otherwise.
set -uo pipefail
FD="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
E="$T/eco"; C="$E/.claude"; mkdir -p "$C" "$E/repoA" "$E/repoB" "$E/repoA-ext" "$E/notrepo"
# repoA-ext's name extends repoA's: nthlayer and nthlayer-common are such a pair
for r in repoA repoB repoA-ext; do
  git -C "$E/$r" init -q
  git -C "$E/$r" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
done
git -C "$E/repoA" worktree add -q "$E/repoA-fix" -b fix >/dev/null 2>&1
bash "$FD/scripts/install-hooks.sh" --root "$E" --front-door "$FD" >/dev/null \
  || { echo "FAIL  install-hooks.sh could not install the sandbox's hooks"; exit 1; }
HOOKS="$C/hooks"
mkdir -p "$T/decoy/.claude"
export NTHLAYER_ECOSYSTEM_ROOT="$T/decoy"; unset CLAUDE_SESSION_ID R5_LOCK_REPO R5_ECOSYSTEM_ROOT ECOSYSTEM_ROOT

fails=0
# check <label> <expected exit> <actual exit>
check() { if [[ "$2" == "$3" ]]; then printf 'ok    %s\n' "$1"; else printf 'FAIL  %s (exit %s, expected %s)\n' "$1" "$3" "$2"; fails=$((fails+1)); fi; }
fail() { echo "FAIL  $1"; fails=$((fails+1)); }
# lock <session> <cwd> <args...>  -> exit code in $rc, stdout in $out
lock() { out="$(cd "$2" && CLAUDE_CODE_SESSION_ID="$1" bash "$HOOKS/r5-lock.sh" "${@:3}" 2>/dev/null)"; rc=$?; }
hook() { (cd "$2" && printf '{"tool_input":{"subagent_type":"general-purpose"}}' \
  | CLAUDE_CODE_SESSION_ID="$1" bash "$HOOKS/r5-parallel-block.sh" >/dev/null 2>&1); rc=$?; }
inflight='{"status":"in_progress","supervisor":"r5-supervise","target_bead":"x-1","current_pass":"correctness","audit_trail":[{"event":"reviewer_dispatched"}]}'
settled='{"status":"in_progress","audit_trail":[{"event":"findings_received"}]}'
reset() { rm -f "$C"/r5-supervisor-*.lock "$C"/r5-active-*.json; }
lockfile() { printf '%s/r5-supervisor-%s--%s.lock' "$C" "$1" "$2"; }
statefile() { printf '%s/r5-active-%s--%s.json' "$C" "$1" "$2"; }
# put <repo> <bead> <state json>: the state file of <bead>, naming it as target_bead
put() { printf '%s' "$3" | jq -c --arg b "$2" '.target_bead=$b' > "$(statefile "$1" "$2")"; }

echo "== which repo [otq5]"
lock S1 "$E" key repoA;                 check "key repoA -> repoA" 0 "$rc"; [[ "$out" == repoA ]] || fail "key printed '$out'"
lock S1 "$E" key repoA-fix;             check "key of a sibling worktree" 0 "$rc"; [[ "$out" == repoA ]] || fail "worktree key printed '$out'"
lock S1 "$E/repoA-fix" key;             check "key from inside the worktree" 0 "$rc"; [[ "$out" == repoA ]] || fail "worktree cwd key printed '$out'"
lock S1 "$E" key notrepo;               check "key of a non-repo directory is refused" 1 "$rc"
lock S1 "$E" acquire r5-supervise x-1;  check "acquire at the ecosystem root with no --repo is refused" 1 "$rc"
ls "$C"/r5-supervisor-* >/dev/null 2>&1 && fail "a lock was created with no repo"
lock S1 "$E" acquire r5-supervise x-1 --repo nope; check "acquire with an unknown --repo is refused" 1 "$rc"
lock S1 "$E" acquire r5-supervise a--b --repo repoA; check "a target holding the separator -- is refused [d7ky.6]" 1 "$rc"
lock S1 "$E" acquire r5-supervise ../x --repo repoA; check "a target that is not a bead id is refused" 1 "$rc"
ls "$C"/r5-supervisor-* >/dev/null 2>&1 && fail "a refused target left a lock"

echo "== one gate, calls from anywhere [otq5]"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA;        check "acquire --repo repoA from the root" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" ]] || fail "the lock is not at r5-supervisor-repoA--x-1.lock"
lock S1 "$E/repoB" refresh r5-supervise --repo repoA;      check "refresh from another repo's checkout, no --target" 0 "$rc"
lock S1 "$E" refresh r5-supervise --repo repoA --target x-1; check "refresh from the ecosystem root" 0 "$rc"
lock S1 "$E/repoA-fix" refresh r5-supervise;               check "refresh from the gated repo's worktree, no --repo" 0 "$rc"
lock S1 "$E/repoB" refresh r5-supervise;                   check "refresh with the WRONG repo (cwd repoB) fails" 1 "$rc"
lock S1 "$E/repoB" release r5-supervise;                   check "release with the WRONG repo does not exit 0" 1 "$rc"
lock S1 "$E" release r5-supervise --repo repoA --target y-9; check "release naming a gate it does not hold does not exit 0" 1 "$rc"
[[ -f "$(lockfile repoA x-1)" ]] || fail "repoA's lock vanished"
lock S1 "$E/repoA" state-path --repo repoA;               check "state-path without --target is refused [d7ky.6]" 1 "$rc"
lock S1 "$E/repoA" state-path --target x-1;               check "state-path without --repo is refused [r6vd gate]" 1 "$rc"
lock S1 "$E" state-path --repo repoA --target x-1;         check "state-path" 0 "$rc"; [[ "$out" == "$(statefile repoA x-1)" ]] || fail "state-path printed '$out'"
lock S1 "$E/repoB" release r5-supervise --repo repoA;      check "release from another cwd with --repo" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" ]] && fail "lock still present after release"
lock S1 "$E" release r5-supervise --repo repoA;            check "release with nothing held anywhere is a no-op" 0 "$rc"

echo "== two gates in one repo [d7ky.6]"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
lock S2 "$E" acquire r5-supervise y-1 --repo repoA;        check "a second session gates another bead in the same repo" 0 "$rc"
lock S2 "$E" acquire r5-supervise y-1 --repo repoA-fix;    check "...and re-acquires it through the worktree name" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" && -f "$(lockfile repoA y-1)" ]] || fail "the two gates do not have a lock each"
lock S2 "$E" refresh r5-supervise --repo repoA;            check "refresh with no --target finds the session's own gate" 0 "$rc"
[[ "$(jq -r .session_id "$(lockfile repoA x-1)")" == S1 ]] || fail "S2's refresh touched S1's lock"
lock S2 "$E" acquire r5-supervise z-1 --repo repoB;        check "one gate per session: a second gate, other repo, is refused" 2 "$rc"
lock S2 "$E" acquire r5-supervise z-1 --repo repoA;        check "one gate per session: a second gate, same repo, is refused" 2 "$rc"
lock S1 "$E" acquire epic-executor e-1 --repo repoA;       check "same session, other supervisor, other target is refused" 2 "$rc"
lock S1 "$E" acquire epic-executor x-1 --repo repoA;       check "same session, other supervisor, same target is a nesting refusal" 2 "$rc"
lock S3 "$E" acquire epic-executor x-1 --repo repoA;       check "another session, other supervisor, a held target is blocked" 2 "$rc"
lock S2 "$E" refresh r5-supervise --repo repoA --target q-9; check "refresh naming a gate nobody holds fails" 1 "$rc"
lock S3 "$E" release r5-supervise --repo repoA;            check "a session holding nothing releases nothing" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" && -f "$(lockfile repoA y-1)" ]] || fail "a no-lock release removed a gate's lock"
lock S2 "$E" release r5-supervise --repo repoA;            check "release with no --target drops the session's own gate" 0 "$rc"
[[ -f "$(lockfile repoA y-1)" ]] && fail "y-1's lock still present"
[[ -f "$(lockfile repoA x-1)" ]] || fail "releasing y-1 dropped x-1's lock"
lock S2 "$E" acquire r5-supervise z-1 --repo repoB;        check "after releasing, the session can start another gate" 0 "$rc"

echo "== legacy per-repo lock [d7ky.6 rollout]"
reset
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf '{"supervisor":"r5-supervise","target":"old-1","repo":"repoA","session_id":"OLD","acquired_at":"%s","refreshed_at":"%s"}' "$now" "$now" > "$C/r5-supervisor-repoA.lock"
lock S1 "$E" acquire r5-supervise x-1 --repo repoA;        check "a live legacy lock refuses a new gate in its repo" 2 "$rc"
lock S1 "$E" acquire r5-supervise x-1 --repo repoB;        check "...but not in another repo" 0 "$rc"
lock S1 "$E" release r5-supervise --repo repoB
printf '{"supervisor":"r5-supervise","target":"old-1","repo":"repoA","session_id":"OLD","acquired_at":"2026-01-01T00:00:00Z","refreshed_at":"2026-01-01T00:00:00Z"}' > "$C/r5-supervisor-repoA.lock"
lock S1 "$E" acquire r5-supervise x-1 --repo repoA;        check "a legacy lock past its absolute TTL does not" 0 "$rc"
lock S1 "$E" release r5-supervise --repo repoA
hour="$(date -u -d '-1 hour' +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -v-1H +%Y-%m-%dT%H:%M:%SZ)"
printf '{"supervisor":"r5-supervise","target":"old-1","repo":"repoA","session_id":"OLD","acquired_at":"%s","refreshed_at":"%s"}' "$hour" "$hour" > "$C/r5-supervisor-repoA.lock"
lock S1 "$E" acquire r5-supervise x-1 --repo repoA;        check "...nor does one whose lease lapsed within the TTL" 0 "$rc"
lock S1 "$E" status --repo repoA
printf '%s\n' "$out" | grep -q '^r5-supervisor-repoA\.lock$' && fail "status listed the legacy lock as a gate"
lock S1 "$E" release r5-supervise --repo repoA
printf '{"supervisor":"r5-supervise","target":"old-1","repo":"repoA","session_id":"OLD","acquired_at":"2026-01-01T00:00:00Z","refreshed_at":"%s"}' "$now" > "$C/r5-supervisor-repoA.lock"
lock S1 "$E" acquire r5-supervise x-1 --repo repoA;        check "...nor one past its absolute TTL whose lease is fresh" 0 "$rc"

echo "== one gate per session counts only live locks [d7ky.6 provenance]"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
jq -c '.refreshed_at="2026-01-01T00:00:00Z"' "$(lockfile repoA x-1)" > "$T/l" && mv "$T/l" "$(lockfile repoA x-1)"
lock S1 "$E" acquire r5-supervise z-1 --repo repoB;        check "the session's own LAPSED lock does not refuse its next gate" 0 "$rc"
lock S1 "$E" acquire r5-supervise w-1 --repo repoB;        check "...but its live one does" 2 "$rc"

echo "== session id changes under a live gate [gamw]"
reset
lock OLD "$E" acquire r5-supervise x-1 --repo repoA
lock NEW "$E" refresh r5-supervise --repo repoA;                 check "refresh under a new id, no --target, fails" 1 "$rc"
lock NEW "$E" refresh r5-supervise --repo repoA --target x-1;    check "refresh under a new id with --target succeeds" 0 "$rc"
[[ "$(jq -r .session_id "$(lockfile repoA x-1)")" == NEW ]] || fail "session_id was not rewritten"
lock NEW2 "$E" acquire r5-supervise x-1 --repo repoA;            check "acquire for the same bead under a new id takes over" 0 "$rc"
lock NEW3 "$E" release r5-supervise --repo repoA --target x-1;   check "release under a new id with --target succeeds" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" ]] && fail "lock still present after release"

echo "== dispatch hook: one reviewer in flight per gate [d7ky.6]"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
lock S2 "$E" acquire r5-supervise y-1 --repo repoA
lock S3 "$E" acquire r5-supervise w-1 --repo repoB
put repoA x-1 "$inflight"
put repoA y-1 "$settled"
hook S2 "$E/repoA";  check "the other gate in repoA dispatches while x-1's reviewer is in flight" 0 "$rc"
hook S2 "$E";        check "...from the root too" 0 "$rc"
hook S3 "$E/repoA";  check "repoB's gate dispatches from repoA's checkout [otq5]" 0 "$rc"
hook S1 "$E/repoA";  check "x-1's holder: second dispatch, cwd repoA, is blocked" 2 "$rc"
hook S1 "$E";        check "x-1's holder: second dispatch, cwd root, is blocked" 2 "$rc"
hook S1 "$E/repoB";  check "x-1's holder: second dispatch, cwd repoB, is blocked by ITS window" 2 "$rc"
hook S9 "$E/repoA";  check "a session with no lock, cwd repoA, is not checked" 0 "$rc"
hook S9 "$E/repoA-fix"; check "a session with no lock, cwd repoA's worktree, is not checked" 0 "$rc"
put repoA y-1 "$inflight"
hook S2 "$E/repoA";  check "y-1's own window blocks y-1's holder" 2 "$rc"
put repoA x-1 "$settled"
hook S1 "$E/repoA";  check "x-1's holder dispatches once its findings are recorded" 0 "$rc"
lock S6 "$E" acquire r5-supervise x-1 --repo repoB
put repoB x-1 "$inflight"
hook S1 "$E/repoA";  check "the same bead gated in another repo by another session does not block x-1's holder" 0 "$rc"
hook S6 "$E";        check "...and blocks its own holder" 2 "$rc"
lock S6 "$E" release r5-supervise --repo repoB --target x-1; rm -f "$(statefile repoB x-1)"
lock S7 "$E" acquire r5-supervise x-1 --repo repoA-ext
put repoA-ext x-1 "$inflight"
hook S1 "$E/repoA";  check "a repo whose name extends repoA (repoA-ext) does not block repoA's x-1 holder" 0 "$rc"
hook S7 "$E";        check "...and blocks its own holder" 2 "$rc"
lock S7 "$E" release r5-supervise --repo repoA-ext --target x-1; rm -f "$(statefile repoA-ext x-1)"
put repoA x-1 "$inflight"
hook NEW "$E/repoA"; check "known gap: a holder under a new id is not checked until it refreshes [gamw]" 0 "$rc"
lock NEW "$E" refresh r5-supervise --repo repoA --target x-1
hook NEW "$E/repoA"; check "...after refresh --target, its window blocks it" 2 "$rc"
put repoA x-1 "$settled"
hook NEW "$E/repoA"; check "...and it dispatches once the window closes" 0 "$rc"

echo "== dispatch hook: epic-executor writes task states under the epic's lock"
# r5_state.py makes a task's state name the epic as lock_target [d7ky.6 correctness]
task() { printf '{"status":"in_progress","supervisor":"epic-executor","target_bead":"%s","lock_target":"%s","current_pass":"correctness","audit_trail":[{"event":"%s"}]}' "$1" "$2" "$3"; }
reset
lock S1 "$E" acquire epic-executor e-1 --repo repoB
task t-7 e-1 reviewer_dispatched > "$(statefile repoB t-7)"
hook S1 "$E";        check "a task with its own id (t-7) blocks the epic's holder by lock_target" 2 "$rc"
task t-7 e-1 findings_received > "$(statefile repoB t-7)"
hook S1 "$E";        check "...and dispatches once its findings are recorded" 0 "$rc"
lock S4 "$E" acquire r5-supervise e-1.3 --repo repoB
echo "$inflight" | jq -c '.target_bead="e-1.3"' > "$(statefile repoB e-1.3)"
hook S1 "$E";        check "a child of e-1 gated under its own lock is that gate's, not the epic's" 0 "$rc"
hook S4 "$E";        check "...and blocks its own holder" 2 "$rc"
lock S5 "$E" acquire epic-executor e-2 --repo repoB
task t-8 e-2 reviewer_dispatched > "$(statefile repoB t-8)"
hook S1 "$E";        check "another epic's task window does not block e-1's holder" 0 "$rc"
hook S5 "$E";        check "...but blocks e-2's" 2 "$rc"

echo "== findings from earlier gates [r6vd, otq5]"
reset
lock S1 "$E/repoB" acquire r5-supervise x-1 --repo "";   check "an empty --repo is refused, not read as cwd [otq5]" 1 "$rc"
ls "$C"/r5-supervisor-* >/dev/null 2>&1 && fail "an empty --repo took a lock"
lock S1 "$E/repoB" acquire r5-supervise x-1 --repo=;     check "...and so is --repo=" 1 "$rc"
git init -q "$T/outside"; git -C "$T/outside" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
lock S1 "$E" acquire r5-supervise z-1 --repo "$T/outside";  check "a git repo outside the ecosystem is not a member: refused" 1 "$rc"
lock S1 "$T/outside" acquire r5-supervise z-1;             check "...and so is standing in one with no --repo" 1 "$rc"
ls "$C"/r5-supervisor-* >/dev/null 2>&1 && fail "an outside repo got a lock"

echo "== the root is the stub's own [d7ky.13, uwvw]"
reset
mkdir -p "$T/gatefolder/repoA"
lock S1 "$T/gatefolder/repoA" acquire r5-supervise x-1 --repo repoA
check "a lock call from a gate folder, NTHLAYER_ECOSYSTEM_ROOT at the decoy, acquires" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" ]] || fail "the lock is not in the stub's root"
lock S1 "$T/gatefolder/repoA" refresh r5-supervise --repo repoA --target x-1
check "...and refreshes" 0 "$rc"
lock S1 "$E" release r5-supervise --repo repoA --target x-1
out="$(cd "$E" && CLAUDE_CODE_SESSION_ID=S1 bash "$FD/hooks/r5-lock.sh" acquire r5-supervise x-1 --repo repoA 2>/dev/null)"; rc=$?
check "the front door's own copy, run outside any root, cannot place the lock" 3 "$rc"
out="$(cd "$T" && R5_ECOSYSTEM_ROOT="$E" CLAUDE_CODE_SESSION_ID=S1 bash "$FD/hooks/r5-lock.sh" acquire r5-supervise x-1 --repo repoA 2>/dev/null)"; rc=$?
check "...but R5_ECOSYSTEM_ROOT names one explicitly" 0 "$rc"
[[ -f "$(lockfile repoA x-1)" ]] || fail "R5_ECOSYSTEM_ROOT did not place the lock"
# W is a second root the walk up from PWD finds: the sentinel pyproject.toml,
# a .claude/ and a member, as the real root has.
W="$T/walk"; mkdir -p "$W/.claude" "$W/repoA"; git -C "$W/repoA" init -q
printf '[project]\nname = "nthlayer-ecosystem"\n' > "$W/pyproject.toml"
out="$(cd "$W/repoA" && CLAUDE_CODE_SESSION_ID=S1 bash "$FD/hooks/r5-lock.sh" acquire r5-supervise x-2 --repo repoA 2>/dev/null)"; rc=$?
check "with no R5_ECOSYSTEM_ROOT, the walk up from PWD finds the root" 0 "$rc"
[[ -f "$W/.claude/r5-supervisor-repoA--x-2.lock" ]] || fail "the walk-up did not place the lock in its root"
out="$(cd "$W/repoA" && R5_ECOSYSTEM_ROOT="$T/gatefolder" CLAUDE_CODE_SESSION_ID=S1 bash "$FD/hooks/r5-lock.sh" acquire r5-supervise x-3 --repo repoA 2>/dev/null)"; rc=$?
check "an R5_ECOSYSTEM_ROOT with no .claude/ is refused, not passed over for the walk-up" 3 "$rc"
[[ ! -e "$W/.claude/r5-supervisor-repoA--x-3.lock" ]] || fail "a refused R5_ECOSYSTEM_ROOT fell through to the walk-up's root"
[[ -z "$(ls -A "$T/decoy/.claude")" ]] || fail "something was written under NTHLAYER_ECOSYSTEM_ROOT's decoy"
[[ ! -e "$T/gatefolder/.claude" ]] || fail "a .claude/ was made in the gate folder"

echo "== status"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
lock S2 "$E" acquire r5-supervise y-1 --repo repoA
lock S3 "$E" acquire r5-supervise w-1 --repo repoB
lock S1 "$E" status --repo repoA --target x-1
[[ "$(printf '%s' "$out" | jq -r .target 2>/dev/null)" == x-1 ]] || fail "status --target x-1 did not print x-1's lock"
lock S1 "$E" status --repo repoA
listed="$(printf '%s\n' "$out" | grep -c '^r5-supervisor-repoA--[xy]-1\.lock$')"
[[ "$listed" == 2 ]] || fail "status --repo repoA listed $listed of repoA's 2 locks"
printf '%s\n' "$out" | grep -q 'repoB' && fail "status --repo repoA listed repoB's lock"
lock S1 "$E/repoB" status
[[ "$(printf '%s\n' "$out" | grep -c '^r5-supervisor-repoB--w-1\.lock$')" == 1 ]] || fail "status from repoB did not list repoB's lock"
lock S1 "$E" status
listed="$(printf '%s\n' "$out" | grep -c '^r5-supervisor-repo[AB]--.*\.lock$')"
[[ "$listed" == 3 ]] || fail "status from the root listed $listed of the 3 locks"
lock S1 "$E" status --repo repoA --target q-9
[[ "$out" == "no lock (q-9 in repoA)" ]] || fail "status of an unheld gate printed '$out'"
reset
lock S1 "$E" status;  [[ "$out" == "no lock (any repo)" ]] || fail "status with no lock printed '$out'"

echo "== wait [qk8w]"
# lwait <args...>: r5-lock.sh wait through the stub, exit in $rc, seconds in $took.
# A 1 s poll (WPOLL) keeps the sandbox quick; `timeout 30` bounds a wait that never wakes.
lwait() {
  local t0; t0=$(date +%s)
  (cd "$E" && CLAUDE_CODE_SESSION_ID=W R5_LOCK_WAIT_POLL="${WPOLL:-1}" timeout 30 bash "$HOOKS/r5-lock.sh" wait "$@" >/dev/null 2>&1)
  rc=$?; took=$(( $(date +%s) - t0 ))
}
ago() { date -u -d "@$(( $(date +%s) - $1 ))" +%Y-%m-%dT%H:%M:%SZ; }
# setlock <file> <field> <value>: rewrite one field of a lock in place
setlock() { jq --arg f "$2" --arg v "$3" '.[$f]=$v' "$1" > "$1.t" && mv "$1.t" "$1"; }
reset
lwait --repo repoA --target x-1
check "wait on a gate with no lock exits 0 at once" 0 "$rc"; (( took <= 2 )) || fail "wait on a missing lock took ${took}s"
for mode in inotify stat; do
  reset
  lock S1 "$E" acquire r5-supervise x-1 --repo repoA
  ( sleep 2; cd "$E" && CLAUDE_CODE_SESSION_ID=S1 bash "$HOOKS/r5-lock.sh" release r5-supervise --repo repoA --target x-1 ) &
  # inotify: a 10 s poll, so waking within 6 s shows the watch fired, not the poll
  if [[ "$mode" == stat ]]; then export R5_LOCK_WAIT_NO_INOTIFY=1 WPOLL=1; else WPOLL=10; fi
  if [[ "$mode" == inotify ]] && ! command -v inotifywait >/dev/null; then
    # CI installs inotify-tools; there a missing watcher is a failure, not a pass on the stat path
    if [[ -n "${CI:-}" ]]; then fail "inotifywait missing under CI: the inotify path is untested"; fi
    echo "note  inotifywait missing: the inotify case runs the stat path"; WPOLL=1
  fi
  lwait --repo repoA --target x-1 --timeout 20
  unset R5_LOCK_WAIT_NO_INOTIFY WPOLL; wait
  check "a release wakes wait ($mode)" 0 "$rc"; (( took <= 6 )) || fail "wait ($mode) woke ${took}s after a release at 2s"
done
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
lwait --repo repoA --target x-1 --timeout 2
check "a live lock held past --timeout exits 5" 5 "$rc"
setlock "$(lockfile repoA x-1)" refreshed_at "$(ago 1000)"
lwait --repo repoA --target x-1 --timeout 20
check "a lease refreshed over 900s ago exits 4 (stale)" 4 "$rc"; (( took <= 2 )) || fail "a stale lease took ${took}s"
lock S2 "$E" acquire epic-executor x-1 --repo repoA
check "the stale lease wait reported is one acquire (another supervisor) reclaims" 0 "$rc"
# The boundary, on a frozen clock (R5_LOCK_TEST_NOW): wait must call a lease
# stale exactly when acquire would reclaim it, never a second before. The
# contender is another supervisor: the same supervisor and target takes the
# lock over at any age [gamw], so only a different one meets the lease.
iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ; }
NOW=$(date +%s)
for field in refreshed_at:900 acquired_at:86400; do
  name="${field%%:*}"; limit="${field##*:}"
  reset
  lock S1 "$E" acquire r5-supervise x-1 --repo repoA
  setlock "$(lockfile repoA x-1)" refreshed_at "$(iso "$NOW")"
  setlock "$(lockfile repoA x-1)" "$name" "$(iso $(( NOW - limit )))"
  (cd "$E" && CLAUDE_CODE_SESSION_ID=W R5_LOCK_TEST_NOW="$NOW" R5_LOCK_WAIT_POLL=1 timeout 3 \
    bash "$HOOKS/r5-lock.sh" wait --repo repoA --target x-1 >/dev/null 2>&1); rc=$?
  check "$name exactly $limit s old: wait keeps waiting" 124 "$rc"
  export R5_LOCK_TEST_NOW="$NOW"; lock S2 "$E" acquire epic-executor x-1 --repo repoA; unset R5_LOCK_TEST_NOW
  check "$name exactly $limit s old: acquire refuses too" 2 "$rc"
  (cd "$E" && CLAUDE_CODE_SESSION_ID=W R5_LOCK_TEST_NOW=$(( NOW + 1 )) timeout 3 \
    bash "$HOOKS/r5-lock.sh" wait --repo repoA --target x-1 >/dev/null 2>&1); rc=$?
  check "$name one second past: wait reports stale" 4 "$rc"
  export R5_LOCK_TEST_NOW=$(( NOW + 1 )); lock S2 "$E" acquire epic-executor x-1 --repo repoA; unset R5_LOCK_TEST_NOW
  check "$name one second past: acquire reclaims" 0 "$rc"
done
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
setlock "$(lockfile repoA x-1)" refreshed_at "$(ago 897)"      # stale in 3s
( sleep 1; cd "$E" && CLAUDE_CODE_SESSION_ID=S1 bash "$HOOKS/r5-lock.sh" refresh r5-supervise --repo repoA --target x-1 ) &
lwait --repo repoA --target x-1 --timeout 6
wait
check "a refresh moves the deadline: timeout (5), not stale (4)" 5 "$rc"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
setlock "$(lockfile repoA x-1)" acquired_at "$(ago 90000)"     # past the 24h TTL, refreshed now
lwait --repo repoA --target x-1 --timeout 20
check "a gate lock past the absolute TTL exits 4" 4 "$rc"
lwait --lock "r5-supervisor-repoA--x-1.lock" --timeout 20
check "a gate lock named by --lock keeps the absolute TTL" 4 "$rc"
# the merge lock as r5_merge_queue.py writes it, aged past the gate TTL
python3 "$FD/scripts/r5_merge_queue.py" --root "$E" lock acquire --repo repoA --session M1 >/dev/null 2>&1 \
  || fail "r5_merge_queue.py could not take the sandbox's merge lock"
setlock "$C/r5-merge-repoA.lock" acquired_at "$(ago 90000)"
lwait --lock r5-merge-repoA.lock --timeout 2
check "a merge lock has no absolute TTL: a fresh lease waits to the timeout" 5 "$rc"
setlock "$C/r5-merge-repoA.lock" refreshed_at "$(ago 1000)"
lwait --lock r5-merge-repoA.lock --timeout 20
check "a merge lock with a stale lease exits 4" 4 "$rc"
setlock "$C/r5-merge-repoA.lock" refreshed_at "$(ago 0)"
( sleep 2; rm -f "$C/r5-merge-repoA.lock" ) &
lwait --lock r5-merge-repoA.lock --timeout 20
wait
check "removing the merge lock wakes --lock wait" 0 "$rc"; (( took <= 6 )) || fail "--lock woke ${took}s after a removal at 2s"
reset
lwait;                                       check "wait with neither --target nor --lock is refused" 1 "$rc"
lwait r5-supervise --repo repoA --target x-1; check "wait with a positional argument is refused" 1 "$rc"
lwait --lock ../r5-x.lock;                   check "--lock with a path is refused" 1 "$rc"
lwait --lock notes.txt;                      check "--lock that is not an r5-*.lock name is refused" 1 "$rc"
lwait --lock r5-a..b.lock;                   check "--lock holding .. is refused" 1 "$rc"
lwait --repo repoA --target x-1 --timeout 2m; check "--timeout that is not whole seconds is refused" 1 "$rc"
# Each sleep stops at the timeout and at the lease deadline, not at the poll:
# with a 30 s poll, a wait that slept a whole poll would overrun both.
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
WPOLL=30 lwait --repo repoA --target x-1 --timeout 2
check "a 30 s poll still stops at a 2 s timeout" 5 "$rc"; (( took <= 4 )) || fail "the 2 s timeout took ${took}s"
setlock "$(lockfile repoA x-1)" refreshed_at "$(ago 897)"      # stale in 3s
R5_LOCK_WAIT_NO_INOTIFY=1 WPOLL=30 lwait --repo repoA --target x-1 --timeout 25
check "a 30 s poll still stops at the lease deadline" 4 "$rc"; (( took <= 6 )) || fail "a deadline 3 s away took ${took}s"
# inotifywait that cannot watch (exit 1): wait sleeps instead, never spins
mkdir -p "$T/fakebin"; : > "$T/inw.calls"
printf '#!/usr/bin/env bash\necho x >> "%s"\nexit 1\n' "$T/inw.calls" > "$T/fakebin/inotifywait"; chmod +x "$T/fakebin/inotifywait"
reset
lock S1 "$E" acquire r5-supervise x-1 --repo repoA
PATH="$T/fakebin:$PATH" lwait --repo repoA --target x-1 --timeout 3
calls=$(wc -l < "$T/inw.calls")
check "inotifywait that cannot watch: wait still times out" 5 "$rc"
(( calls >= 1 && calls <= 6 )) || fail "a failing inotifywait ran $calls times in 3 s (a spin, or never used)"
[[ -z "$(ls -A "$T/decoy/.claude")" ]] || fail "wait wrote under NTHLAYER_ECOSYSTEM_ROOT's decoy"

echo
if (( fails )); then echo "$fails case(s) FAILED"; exit 1; fi
echo "all cases passed"
