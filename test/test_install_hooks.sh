#!/usr/bin/env bash
# test_install_hooks.sh — regression test for scripts/install-hooks.sh [opensrm-uwvw].
#
# Every case runs against a throwaway ecosystem root in a temp dir, never the
# live one. The installer's contract (its header): absent -> a stub; the
# current stub -> left alone; a stub for another front door or a symlink ->
# replaced; a real file identical to the front door's hook -> replaced; any
# other real file -> refused and untouched, or moved to
# .claude/hooks-preinstall/ under --migrate (never over a file already there);
# lib/ is never installed; a root with no .claude/ or a front door with no
# hooks/ -> usage error. Then the stub itself: it runs the front door's hook
# with its own root named, and when that hook is missing it exits 2, the code
# a PreToolUse hook blocks on, never bash's 127, which lets the call through
# (3 for r5-lock.sh, whose 2 means "held").

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL="$HERE/../scripts/install-hooks.sh"
MARKER="# r5-hook stub, written by nthlayer/scripts/install-hooks.sh [opensrm-uwvw]; do not edit."

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

out=""; rc=0
run() { rc=0; out="$(bash "$INSTALL" "$@" 2>&1)" || rc=$?; }

# fresh <name>: a root whose front door has one hook, a lib/ file and a non-hook
fresh() {
    R="$WORK/$1"
    mkdir -p "$R/.claude" "$R/nthlayer/hooks/lib"
    # prints the root it was given, the argument count, then each argument bracketed
    printf '%s\n' 'printf "a:%s:%s" "$R5_ECOSYSTEM_ROOT" "$#"; printf "[%s]" "$@"' > "$R/nthlayer/hooks/a.sh"
    printf 'echo lib\n' > "$R/nthlayer/hooks/lib/l.sh"
    printf 'not a hook\n' > "$R/nthlayer/hooks/README.md"
}
# stubbed <name>: the installed file is a stub (not a link) naming this front door's hook
stubbed() {
    local f="$R/.claude/hooks/$1"
    [[ -f "$f" && ! -L "$f" && -x "$f" && "$(sed -n 2p "$f")" == "$MARKER" ]] \
        && grep -qF "$R/nthlayer/hooks/$1" "$f"
}

echo "=== Test: bash -n ==="
if bash -n "$INSTALL"; then pass "install-hooks.sh parses"; else fail "bash -n failed"; fi

echo "=== Test: a fresh root gets a stub per hook, and nothing else ==="
fresh fresh; run --root "$R"
if (( rc == 0 )) && stubbed a.sh && grep -q '^installed  a.sh' <<<"$out"; then
    pass "a.sh installed as a stub (exit 0)"
else fail "fresh install: rc=$rc out=$out"; fi
if [[ "$(ls -A "$R/.claude/hooks")" == "a.sh" ]]; then
    pass "a.sh is the only file installed: no lib/, no non-.sh file"
else fail "installed more than the hooks: $(ls -A "$R/.claude/hooks")"; fi
[[ -z "$(find "$R/.claude/hooks" -name '.*.install.*')" ]] && pass "no temporary file left" || fail "temporary file left"

echo "=== Test: the stub runs the hook with its own root, arguments intact ==="
got="$(cd "$WORK" && NTHLAYER_ECOSYSTEM_ROOT="$WORK/decoy" bash "$R/.claude/hooks/a.sh" 'x y' z)"
[[ "$got" == "a:$R:2[x y][z]" ]] && pass "R5_ECOSYSTEM_ROOT=$R, two arguments, boundaries kept" || fail "stub ran: $got"

echo "=== Test: a second run leaves the stub alone ==="
before="$(stat -c %i "$R/.claude/hooks/a.sh")"
run --root "$R"
if (( rc == 0 )) && grep -q '^current    a.sh' <<<"$out" && [[ "$(stat -c %i "$R/.claude/hooks/a.sh")" == "$before" ]]; then
    pass "re-run reports current and rewrites nothing (exit 0)"
else fail "re-run: rc=$rc out=$out"; fi

echo "=== Test: a link, live or broken, becomes the stub ==="
fresh relink; mkdir -p "$R/.claude/hooks"; ln -s "$WORK/gone.sh" "$R/.claude/hooks/a.sh"
run --root "$R"
if (( rc == 0 )) && stubbed a.sh && grep -q '^replaced   a.sh (was a link' <<<"$out"; then
    pass "broken link replaced by the stub"
else fail "relink: rc=$rc out=$out"; fi

echo "=== Test: a link to a directory is replaced, not written into ==="
fresh dirlink; mkdir -p "$R/.claude/hooks" "$WORK/somedir"; ln -s "$WORK/somedir" "$R/.claude/hooks/a.sh"
run --root "$R"
if (( rc == 0 )) && stubbed a.sh && [[ -z "$(ls -A "$WORK/somedir")" ]]; then
    pass "the link itself became the stub; the directory is untouched"
else fail "dirlink: rc=$rc out=$out somedir=$(ls -A "$WORK/somedir")"; fi

echo "=== Test: a stub for another front door is rewritten ==="
fresh other; run --root "$R" --front-door "$WORK/fresh/nthlayer"
before="$(stat -c %i "$R/.claude/hooks/a.sh")"
run --root "$R"
if (( rc == 0 )) && stubbed a.sh && grep -q '^rewrote    a.sh' <<<"$out"; then
    pass "stub now names this root's front door"
else fail "other stub: rc=$rc out=$out"; fi
if [[ "$(stat -c %i "$R/.claude/hooks/a.sh")" != "$before" && -z "$(find "$R/.claude/hooks" -name '.*.install.*')" ]]; then
    pass "the rewrite is a new file renamed over the old (new inode, no temporary left)"
else fail "the rewrite was not a rename over the target"; fi

echo "=== Test: an identical real copy becomes the stub ==="
fresh same; mkdir -p "$R/.claude/hooks"; cp "$R/nthlayer/hooks/a.sh" "$R/.claude/hooks/a.sh"
run --root "$R"
if (( rc == 0 )) && stubbed a.sh && grep -q '^replaced   a.sh (was an identical copy)' <<<"$out"; then
    pass "identical copy replaced"
else fail "identical: rc=$rc out=$out"; fi

echo "=== Test: a differing real file is refused and kept ==="
fresh differ; mkdir -p "$R/.claude/hooks"; printf 'local edit\n' > "$R/.claude/hooks/a.sh"
run --root "$R"
if (( rc == 1 )) && [[ "$(cat "$R/.claude/hooks/a.sh")" == "local edit" ]] && grep -q '^refused    a.sh' <<<"$out"; then
    pass "refused (exit 1), file kept"
else fail "differ: rc=$rc out=$out"; fi

echo "=== Test: --migrate moves it aside, then installs ==="
run --root "$R" --migrate
if (( rc == 0 )) && stubbed a.sh && [[ "$(cat "$R/.claude/hooks-preinstall/a.sh")" == "local edit" ]]; then
    pass "old copy at hooks-preinstall/a.sh, stub installed"
else fail "migrate: rc=$rc out=$out"; fi

echo "=== Test: --migrate never overwrites a file already moved aside ==="
printf 'second edit\n' > "$R/.claude/hooks/a.sh"
run --root "$R" --migrate
if (( rc == 1 )) && [[ "$(cat "$R/.claude/hooks-preinstall/a.sh")" == "local edit" \
        && "$(cat "$R/.claude/hooks/a.sh")" == "second edit" ]]; then
    pass "refused (exit 1), both copies kept"
else fail "migrate twice: rc=$rc out=$out"; fi

echo "=== Test: usage errors ==="
mkdir -p "$WORK/noclaude/nthlayer/hooks"
run --root "$WORK/noclaude"; (( rc == 2 )) && pass "no .claude/: exit 2" || fail "no .claude/: rc=$rc"
fresh nohooks; rm -rf "$R/nthlayer/hooks"
run --root "$R"; (( rc == 2 )) && pass "no hooks/: exit 2" || fail "no hooks/: rc=$rc"
fresh usage
run --root "$R" --bogus
(( rc == 2 )) && [[ ! -e "$R/.claude/hooks" ]] && pass "unknown argument: exit 2, nothing installed" || fail "unknown argument: rc=$rc"
run --root "$R" --front-door
(( rc == 2 )) && [[ ! -e "$R/.claude/hooks" ]] && pass "--front-door with no value: exit 2" || fail "--front-door no value: rc=$rc"
run --front-door "$R/nthlayer" --root
(( rc == 2 )) && [[ ! -e "$R/.claude/hooks" ]] && pass "--root with no value: exit 2" || fail "--root no value: rc=$rc"

echo "=== Test: the real hooks, installed, take the lock in the stub's root ==="
R="$WORK/real"; mkdir -p "$R/.claude" "$R/repoA" "$WORK/decoy/.claude"
git -C "$R/repoA" init -q
run --root "$R" --front-door "$HERE/.."
rc2=0; (cd "$R" && NTHLAYER_ECOSYSTEM_ROOT="$WORK/decoy" CLAUDE_CODE_SESSION_ID=T1 \
    bash "$R/.claude/hooks/r5-lock.sh" acquire r5-supervise x-1 --repo repoA >/dev/null 2>&1) || rc2=$?
if (( rc == 0 && rc2 == 0 )) && [[ -f "$R/.claude/r5-supervisor-repoA--x-1.lock" && -z "$(ls -A "$WORK/decoy/.claude")" ]]; then
    pass "lock taken through the stub lands in its root, none in the decoy"
else fail "real hooks: install rc=$rc, acquire rc=$rc2, out=$out"; fi

echo "=== Test: the shims, through their stubs, run this front door's scripts ==="
# A front door outside <root>/nthlayer, whose two scripts record how they were run.
FD="$WORK/fd2"; mkdir -p "$FD/scripts"; cp -r "$HERE/../hooks" "$FD/"
for s in r5_merge_check r5_state; do
    printf 'import sys\nopen(%s, "w").write(" ".join(sys.argv[1:]) + "|" + sys.stdin.read())\n' \
        "\"$WORK/ran-$s\"" > "$FD/scripts/$s.py"
done
R="$WORK/shims"; mkdir -p "$R/.claude" "$R/nthlayer/scripts"
run --root "$R" --front-door "$FD"
m='{"tool_name":"Bash","tool_input":{"command":"gh pr merge 5 -R a/b"}}'
s='{"tool_name":"Write","tool_input":{"file_path":".claude/r5-active-x--y.json"}}'
rc2=0; printf '%s' "$m" | env -u NTHLAYER_FRONT_DOOR bash "$R/.claude/hooks/r5-merge-gate.sh" >/dev/null 2>&1 || rc2=$?
[[ $rc2 == 0 && "$(cat "$WORK/ran-r5_merge_check" 2>/dev/null)" == "hook --root $R|$m" ]] \
    && pass "r5-merge-gate.sh ran $FD's r5_merge_check.py with --root $R and the payload" \
    || fail "merge gate: rc=$rc2 ran=$(cat "$WORK/ran-r5_merge_check" 2>/dev/null)"
rc2=0; printf '%s' "$s" | env -u NTHLAYER_FRONT_DOOR bash "$R/.claude/hooks/r5-state-guard.sh" >/dev/null 2>&1 || rc2=$?
[[ $rc2 == 0 && "$(cat "$WORK/ran-r5_state" 2>/dev/null)" == "hook|$s" ]] \
    && pass "r5-state-guard.sh ran $FD's r5_state.py with the payload" \
    || fail "state guard: rc=$rc2 ran=$(cat "$WORK/ran-r5_state" 2>/dev/null)"

echo "=== Test: a stub whose hook is missing refuses: 2, or 3 for r5-lock.sh ==="
FD="$WORK/fd"; mkdir -p "$FD"; cp -r "$HERE/../hooks" "$HERE/../scripts" "$FD/"
R="$WORK/gone"; mkdir -p "$R/.claude"
run --root "$R" --front-door "$FD"
mv "$FD/hooks" "$FD/hooks.moved"
for h in r5-merge-gate.sh r5-parallel-block.sh r5-state-guard.sh r5-lock.sh; do
    want=2; [[ $h == r5-lock.sh ]] && want=3
    rc2=0
    printf '%s' '{"tool_name":"Bash","tool_input":{"command":"gh pr merge 5 -R a/b > .claude/r5-active-x--y.json"}}' \
        | bash "$R/.claude/hooks/$h" status >/dev/null 2>&1 || rc2=$?
    (( rc == 0 && rc2 == want )) && pass "$h: exit $want" || fail "$h: install rc=$rc, stub rc=$rc2 (want $want)"
done

echo
echo "  Passed: $pass_count"
echo "  Failed: $fail_count"
(( fail_count == 0 ))
