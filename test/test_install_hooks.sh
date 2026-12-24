#!/usr/bin/env bash
# test_install_hooks.sh — regression test for scripts/install-hooks.sh [opensrm-uwvw].
#
# Every case runs against a throwaway ecosystem root in a temp dir, never the
# live one. The installer's contract (its header): absent -> linked, a link to
# the front door's copy -> left alone, any other link or a broken one ->
# replaced, a real file identical to the front door's -> replaced by the link,
# a real file that differs -> refused and untouched, or moved to
# .claude/hooks-preinstall/ under --migrate (never over a file already there),
# and a root with no .claude/ or a front door with no hooks/ -> usage error.
# The last case runs a hook through an installed link, so the link's own path
# names the root.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL="$HERE/../scripts/install-hooks.sh"

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

out=""; rc=0
run() { rc=0; out="$(bash "$INSTALL" "$@" 2>&1)" || rc=$?; }

# fresh <name>: a root with a front door holding two hooks, one under lib/
fresh() {
    R="$WORK/$1"
    mkdir -p "$R/.claude" "$R/nthlayer/hooks/lib"
    printf 'echo a\n' > "$R/nthlayer/hooks/a.sh"
    printf 'echo lib\n' > "$R/nthlayer/hooks/lib/l.sh"
    printf 'not a hook\n' > "$R/nthlayer/hooks/README.md"
}
linked() { [[ -L "$R/.claude/hooks/$1" && "$(readlink "$R/.claude/hooks/$1")" == "$R/nthlayer/hooks/$1" ]]; }

echo "=== Test: bash -n ==="
if bash -n "$INSTALL"; then pass "install-hooks.sh parses"; else fail "bash -n failed"; fi

echo "=== Test: a fresh root gets a link per hook, lib/ included ==="
fresh fresh; run --root "$R"
if (( rc == 0 )) && linked a.sh && linked lib/l.sh && grep -q '^installed  a.sh' <<<"$out"; then
    pass "a.sh and lib/l.sh linked (exit 0)"
else fail "fresh install: rc=$rc out=$out"; fi
[[ ! -e "$R/.claude/hooks/README.md" ]] && pass "a non-.sh file is not installed" || fail "README.md was installed"

echo "=== Test: a second run leaves current links alone ==="
run --root "$R"
if (( rc == 0 )) && grep -q '^current    a.sh' <<<"$out" && grep -q '^current    lib/l.sh' <<<"$out"; then
    pass "re-run reports current (exit 0)"
else fail "re-run: rc=$rc out=$out"; fi

echo "=== Test: a link elsewhere, or a broken one, is replaced ==="
fresh relink; mkdir -p "$R/.claude/hooks/lib"; printf 'x\n' > "$WORK/elsewhere.sh"
ln -s "$WORK/elsewhere.sh" "$R/.claude/hooks/a.sh"; ln -s "$WORK/gone.sh" "$R/.claude/hooks/lib/l.sh"
run --root "$R"
if (( rc == 0 )) && linked a.sh && linked lib/l.sh && grep -q '^relinked   a.sh' <<<"$out"; then
    pass "both relinked (exit 0)"
else fail "relink: rc=$rc out=$out"; fi

echo "=== Test: an identical real copy becomes the link ==="
fresh same; mkdir -p "$R/.claude/hooks"; cp "$R/nthlayer/hooks/a.sh" "$R/.claude/hooks/a.sh"
run --root "$R"
if (( rc == 0 )) && linked a.sh && grep -q '^linked     a.sh' <<<"$out"; then
    pass "identical copy replaced by the link"
else fail "identical: rc=$rc out=$out"; fi

echo "=== Test: a differing real file is refused and kept ==="
fresh differ; mkdir -p "$R/.claude/hooks"; printf 'local edit\n' > "$R/.claude/hooks/a.sh"
run --root "$R"
if (( rc == 1 )) && [[ ! -L "$R/.claude/hooks/a.sh" && "$(cat "$R/.claude/hooks/a.sh")" == "local edit" ]] \
        && grep -q '^refused    a.sh' <<<"$out" && linked lib/l.sh; then
    pass "refused (exit 1), file kept, the other hook still linked"
else fail "differ: rc=$rc out=$out"; fi

echo "=== Test: --migrate moves it aside, then links ==="
run --root "$R" --migrate
if (( rc == 0 )) && linked a.sh && [[ "$(cat "$R/.claude/hooks-preinstall/a.sh")" == "local edit" ]]; then
    pass "old copy at hooks-preinstall/a.sh, a.sh linked"
else fail "migrate: rc=$rc out=$out"; fi

echo "=== Test: --migrate never overwrites a file already moved aside ==="
rm "$R/.claude/hooks/a.sh"; printf 'second edit\n' > "$R/.claude/hooks/a.sh"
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
run --bogus; (( rc == 2 )) && pass "unknown argument: exit 2" || fail "unknown argument: rc=$rc"

echo "=== Test: an installed hook finds the root from the link's own path ==="
R="$WORK/real"; mkdir -p "$R/.claude" "$R/repoA" "$WORK/decoy/.claude"
git -C "$R/repoA" init -q
run --root "$R" --front-door "$HERE/.."
rc2=0; (cd "$R" && NTHLAYER_ECOSYSTEM_ROOT="$WORK/decoy" CLAUDE_CODE_SESSION_ID=T1 \
    bash "$R/.claude/hooks/r5-lock.sh" acquire r5-supervise x-1 --repo repoA >/dev/null 2>&1) || rc2=$?
if (( rc == 0 && rc2 == 0 )) && [[ -f "$R/.claude/r5-supervisor-repoA--x-1.lock" && -z "$(ls -A "$WORK/decoy/.claude")" ]]; then
    pass "the real hooks installed, and a lock taken through the link lands in its root"
else fail "real hooks: install rc=$rc, acquire rc=$rc2, out=$out"; fi

echo
echo "  Passed: $pass_count"
echo "  Failed: $fail_count"
(( fail_count == 0 ))
