#!/usr/bin/env bash
# test_demo_frozen_locks.sh — demo.sh never rewrites a sibling's uv.lock
# [opensrm-rav4].
#
# Rehearsal 2026-12-16: after `demo.sh start`, the nthlayer-core, -workers and
# -bench main checkouts each had a modified uv.lock (editable nthlayer-common
# 5.21.0 -> 5.22.1). demo.sh runs `uv run --directory <sibling>`, and a plain
# `uv run` relocks whenever the lock is stale against the editable
# ../nthlayer-common, which every common release makes it. A main checkout
# with a dirty lock leaks into every other lane's gate.
#
# The test builds a throwaway workspace with the same shape: a copy of demo/,
# and synthetic siblings (core, workers, bench, generate) that depend on an
# editable ../nthlayer-common through tool.uv.sources, as the real ones do.
# It locks each one, then moves common to a new version, so every lock is
# stale exactly as in the rehearsal. Each RUN_* command the sourced demo.sh
# defines then runs once, and every uv.lock must be byte-identical
# afterwards, and no demo.sh function may run uv except through one of
# them. Without --frozen uv rewrites them (checked by hand when this was
# written: a plain `uv run` rewrote the lock, `uv run --frozen` did not).
#
# Needs uv and Python >= 3.11. The synthetic common builds with hatchling, so
# the first run fetches it (and prometheus-client, for RUN_FAKE's --with) into
# uv's cache. No Docker, no real sibling is touched.

set -euo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

WS="$(mktemp -d)"
trap 'rm -rf "$WS"' EXIT

# The editable path source the four component repos declare (their
# pyproject.toml: nthlayer-common = { path = "../nthlayer-common",
# editable = true }).
mkdir -p "$WS/nthlayer-common/src/nthlayer_common"
: > "$WS/nthlayer-common/src/nthlayer_common/__init__.py"
cat > "$WS/nthlayer-common/pyproject.toml" <<'EOF'
[project]
name = "nthlayer-common"
version = "5.21.0"
requires-python = ">=3.11"

[project.optional-dependencies]
otel = []

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
EOF

siblings=(nthlayer-core nthlayer-workers nthlayer-bench nthlayer-generate)
for name in "${siblings[@]}"; do
    mkdir -p "$WS/$name"
    cat > "$WS/$name/pyproject.toml" <<EOF
[project]
name = "$name"
version = "1.0.0"
requires-python = ">=3.11"
dependencies = ["nthlayer-common"]

[tool.uv.sources]
nthlayer-common = { path = "../nthlayer-common", editable = true }
EOF
done

echo "=== Setup: lock every synthetic project ==="
for name in nthlayer-common "${siblings[@]}"; do
    uv lock --quiet --directory "$WS/$name"
done

# The demo as it is in this checkout, at the layout _paths.sh resolves:
# WORKSPACE_ROOT is the front door's parent.
mkdir -p "$WS/nthlayer"
cp -R "$FRONTDOOR/demo" "$WS/nthlayer/demo"

# A common release: every lock above is now stale against it.
sed -i.bak 's/^version = "5.21.0"$/version = "5.22.1"/' "$WS/nthlayer-common/pyproject.toml"
rm -f "$WS/nthlayer-common/pyproject.toml.bak"
grep -q '^version = "5.22.1"$' "$WS/nthlayer-common/pyproject.toml" \
    || { echo "setup: common's version did not change" >&2; exit 1; }

for name in nthlayer-common "${siblings[@]}"; do
    cp "$WS/$name/uv.lock" "$WS/$name/uv.lock.before"
done

echo
echo "=== Test: every RUN_* command leaves every sibling's uv.lock unchanged ==="
# Each command runs in a subshell that sources the copied demo.sh, so the
# definitions are demo.sh's own and point at the throwaway workspace.
run_names=(RUN_CORE RUN_WORKERS RUN_BENCH RUN_GENERATE RUN_FAKE RUN_REVIEWER)
for var in "${run_names[@]}"; do
    if ! out="$(
        # shellcheck disable=SC1091
        source "$WS/nthlayer/demo/demo.sh"
        cmd="${!var:-}"
        [[ -n "$cmd" ]] || { echo "demo.sh defines no $var"; exit 3; }
        $cmd python -c "import nthlayer_common" 2>&1
    )"; then
        fail "$var could not run: $out"
        continue
    fi
    pass "$var ran against the throwaway workspace"
done

for name in nthlayer-common "${siblings[@]}"; do
    if cmp -s "$WS/$name/uv.lock.before" "$WS/$name/uv.lock"; then
        pass "$name/uv.lock unchanged"
    else
        fail "$name/uv.lock was rewritten"
    fi
done

echo
echo "=== Test: no demo.sh function runs uv itself ==="
# Every sibling uv call must go through a RUN_* variable, the commands the
# test above runs. declare -f prints each function's body without comments,
# one command per line, so a direct uv call in any function (as cmd_reviewer
# had, unfrozen) shows: uv in command position, however its options are
# spelled (`uv run --directory X`, `uv --directory X run`), after a keyword
# such as `if` or `while` too. A `uv` that is
# only a word in a list (cmd_start_preflight's required commands) is not one.
uv_command='(^[[:space:]]*|[;&|({][[:space:]]*|\$\([[:space:]]*|(then|do|else|if|elif|while|until|exec|command|!)[[:space:]]+)uv[[:space:]]'
direct="$(
    # shellcheck disable=SC1091
    source "$FRONTDOOR/demo/demo.sh"
    declare -f | grep -nE "$uv_command" || true
)"
if [[ -z "$direct" ]]; then
    pass "no demo.sh function runs uv except through a RUN_* variable"
else
    fail "demo.sh functions run uv directly: $direct"
fi

echo
echo "Summary: $pass_count passed, $fail_count failed"
[[ $fail_count -eq 0 ]]
