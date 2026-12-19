#!/usr/bin/env bash
# test_demo_frozen_locks.sh — demo.sh never rewrites a sibling's uv.lock
# [opensrm-rav4], and nor do the three-tier harnesses by default
# [opensrm-ruhn].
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
echo "=== Test: the three-tier harnesses' default mode leaves every uv.lock unchanged ==="
# opensrm-ruhn: the harnesses run every sibling uv call through
# _three_tier_lib.sh's TT_UV_RUN, --frozen unless THREE_TIER_RELOCK=1. Each
# command runs as the harnesses run it: the lib sourced with the switch
# unset, then `$TT_UV_RUN --directory <sibling>`, and for common the lib's
# own fake-service call (--extra otel --with prometheus-client).
LIB="$FRONTDOOR/test/_three_tier_lib.sh"
for name in nthlayer-core nthlayer-workers nthlayer-bench nthlayer-common; do
    extra=()
    [[ "$name" == nthlayer-common ]] && extra=(--extra otel --with prometheus-client)
    if ! out="$(
        unset THREE_TIER_RELOCK
        # shellcheck disable=SC1090
        source "$LIB"
        $TT_UV_RUN --directory "$WS/$name" "${extra[@]}" python -c "import nthlayer_common" 2>&1
    )"; then
        fail "TT_UV_RUN could not run in $name: $out"
        continue
    fi
    pass "TT_UV_RUN ran in $name"
done
for name in nthlayer-common "${siblings[@]}"; do
    if cmp -s "$WS/$name/uv.lock.before" "$WS/$name/uv.lock"; then
        pass "$name/uv.lock unchanged by the harness default"
    else
        fail "$name/uv.lock was rewritten by the harness default"
    fi
done

echo
echo "=== Test: THREE_TIER_RELOCK=1 drops --frozen; another value is refused ==="
# The switch must really relock, or the workflow's released leg would run
# frozen without saying so. Run last: it rewrites core's lock.
if out="$(
    export THREE_TIER_RELOCK=1
    # shellcheck disable=SC1090
    source "$LIB"
    $TT_UV_RUN --directory "$WS/nthlayer-core" python -c "import nthlayer_common" 2>&1
)"; then
    if cmp -s "$WS/nthlayer-core/uv.lock.before" "$WS/nthlayer-core/uv.lock"; then
        fail "THREE_TIER_RELOCK=1 left nthlayer-core/uv.lock unchanged: the switch did not drop --frozen"
    else
        pass "THREE_TIER_RELOCK=1 relocked nthlayer-core"
    fi
else
    fail "THREE_TIER_RELOCK=1 run failed: $out"
fi
for value in 0 ""; do
    mode="$(export THREE_TIER_RELOCK="$value"; source "$LIB"; printf '%s' "$TT_UV_RUN")"
    if [[ "$mode" == "uv run --frozen" ]]; then
        pass "THREE_TIER_RELOCK='$value' runs frozen"
    else
        fail "THREE_TIER_RELOCK='$value' gave TT_UV_RUN='$mode', not frozen"
    fi
done
for value in yes true 2; do
    if (export THREE_TIER_RELOCK="$value"; source "$LIB") 2>/dev/null; then
        fail "THREE_TIER_RELOCK=$value was accepted"
    else
        pass "THREE_TIER_RELOCK=$value refused"
    fi
done
# e2e-test.sh is run by no workflow and always runs frozen: it refuses the
# switch before it sets anything up (exit 2, no stack, no work dir).
set +e
THREE_TIER_RELOCK=1 bash "$FRONTDOOR/test/e2e-test.sh" >/dev/null 2>&1
rc=$?
set -e
if [[ $rc -eq 2 ]]; then
    pass "e2e-test.sh refuses THREE_TIER_RELOCK=1 (exit 2)"
else
    fail "e2e-test.sh exited $rc with THREE_TIER_RELOCK=1, not 2"
fi

echo
echo "=== Test: no harness runs uv against a sibling except frozen ==="
# Each harness's sibling uv calls go through ${TT_UV_RUN} (the lib's switch)
# or spell --frozen (the harnesses no workflow runs). The checker reads every
# `uv` word, wherever it stands (after NAME=value assignments, `env`,
# `timeout 60`, a continuation line or another command on the same line),
# and refuses a run/sync/lock/pip/add/remove/tool call whose options lack
# --frozen. Comment lines are skipped; `uv` followed by anything but a
# subcommand (require_cmd's list of commands) is not a call. The one
# assignment allowed is the lib's relock arm, TT_UV_RUN="uv run".
cat > "$WS/check_uv_frozen.py" <<'PY'
import re, sys

SUBCOMMANDS = {"run", "sync", "lock", "pip", "add", "remove", "tool"}
VALUED = {"--directory", "--project", "--python", "-p", "--cache-dir",
          "--config-file", "--extra", "--with", "--group"}
STOP = {"&&", "||", "|", ";", "&", ")", "<<EOF", "<<'EOF'"}
UV = re.compile(r"(?<![\w$.{/-])uv(?![\w-])")


def logical_lines(text):
    buf, start = "", None
    for n, line in enumerate(text.splitlines(), 1):
        if not buf and line.lstrip().startswith("#"):
            continue
        start = start or n
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        yield start, buf + line
        buf, start = "", None
    if buf:
        yield start, buf


def unfrozen(text, allow_relock_arm):
    bad = []
    for n, line in logical_lines(text):
        for m in UV.finditer(line):
            if allow_relock_arm and line[:m.start()].endswith('TT_UV_RUN="'):
                continue
            tokens = [tok.strip("\"'") for tok in line[m.end():].split()]
            opts, sub, k = [], None, 0
            while k < len(tokens) and tokens[k] not in STOP:
                tok = tokens[k]
                if tok.startswith("-"):
                    opts.append(tok)
                    k += 2 if tok in VALUED else 1
                    continue
                if sub is None:
                    sub = tok
                    k += 1
                    continue
                break
            if sub in SUBCOMMANDS and "--frozen" not in opts:
                bad.append(f"{n}: {line.strip()}")
    return bad


if sys.argv[1] == "--self-test":
    must_flag = [
        'uv run --directory "$W" python',
        'PATH="$X:$PATH" uv run --directory "$W" python',
        "FOO=1 uv run --directory w python",
        "timeout 60 uv run --directory w python",
        "env uv run --directory w python",
        "nohup uv run --directory w python &",
        "uv run --frozen --directory a python && uv run --directory b python",
        "uv --directory w run python",
        "PATH=a GIT_CONFIG_GLOBAL=/dev/null \\\n  uv run --directory w python",
        "x=$(uv run --directory w python)",
        "uv lock --directory w",
        'TT_UV_RUN="uv run"',
    ]
    must_pass = [
        'uv run --frozen --directory "$W" python',
        "PATH=a GIT_CONFIG_GLOBAL=/dev/null \\\n  uv run --frozen --directory w python",
        "${TT_UV_RUN} --directory w python",
        'RUN_CORE="${TT_UV_RUN} --directory ${WORKSPACE_ROOT}/nthlayer-core"',
        "require_cmd docker uv curl python3 jq lsof",
        "# uv run --directory w python",
        "uv --directory w run --frozen python",
    ]
    errors = [f"not flagged: {s!r}" for s in must_flag if not unfrozen(s, False)]
    errors += [f"flagged: {s!r}" for s in must_pass if unfrozen(s, False)]
    if not unfrozen('    1)    TT_UV_RUN="uv run"', True) == []:
        errors.append("the lib's relock arm was flagged")
    print("\n".join(errors) or f"{len(must_flag)} flagged, {len(must_pass)} passed")
    sys.exit(1 if errors else 0)

path, allow = sys.argv[1], sys.argv[2] == "lib"
found = unfrozen(open(path).read(), allow)
print("\n".join(found))
sys.exit(1 if found else 0)
PY
if out="$(python3 "$WS/check_uv_frozen.py" --self-test 2>&1)"; then
    pass "the uv checker flags every unfrozen spelling and passes frozen ones ($out)"
else
    fail "the uv checker: $out"
fi
harnesses=(_three_tier_lib.sh integration-three-tier.sh integration-thresholds.sh
           e2e-test.sh learn-recommendations-integration.sh)
for h in "${harnesses[@]}"; do
    [[ -f "$FRONTDOOR/test/$h" ]] || { fail "harness $h not found"; continue; }
    mode=other
    [[ "$h" == _three_tier_lib.sh ]] && mode=lib
    if bad="$(python3 "$WS/check_uv_frozen.py" "$FRONTDOOR/test/$h" "$mode" 2>&1)"; then
        pass "$h runs uv only frozen or through TT_UV_RUN"
    else
        fail "$h runs uv unfrozen: $bad"
    fi
done

echo
echo "=== Test: the workflow-run harnesses take their uv commands from the switch ==="
# The two harnesses integration-three-tier.yml runs must build every RUN_*
# from TT_UV_RUN, so THREE_TIER_RELOCK=1 really relocks in the released leg;
# a RUN_* hard-coded `uv run --frozen` would pass the frozen check above and
# silently stop the leg relocking (opensrm-1uth). Each harness's own RUN_*
# assignment lines are evaluated after the lib is sourced with the switch on:
# every one must be plain `uv run --directory ...`, with no --frozen.
declare -A want_runs=([integration-three-tier.sh]=3 [integration-thresholds.sh]=2)
for h in "${!want_runs[@]}"; do
    file="$FRONTDOOR/test/$h"
    runs="$(grep -E '^RUN_(CORE|WORKERS|BENCH)=' "$file" || true)"
    n="$(printf '%s\n' "$runs" | grep -c '^RUN_' || true)"
    if [[ "$n" -ne "${want_runs[$h]}" ]]; then
        fail "$h defines $n RUN_* commands, expected ${want_runs[$h]}"
        continue
    fi
    if ! out="$(
        export THREE_TIER_RELOCK=1 WORKSPACE_ROOT=/ws
        # shellcheck disable=SC1090
        source "$LIB"
        eval "$runs"
        for var in RUN_CORE RUN_WORKERS RUN_BENCH; do
            [[ -n "${!var:-}" ]] || continue
            [[ "${!var}" == "uv run --directory /ws/"* ]] \
                || { echo "$var='${!var}' is not built from TT_UV_RUN"; exit 1; }
        done
    )"; then
        fail "$h: $out"
    else
        pass "$h builds every RUN_* from TT_UV_RUN (relocks with the switch on)"
    fi
done

echo
echo "=== Test: a refused switch stops a harness before it makes anything ==="
# Every harness that reads the switch sources the lib (or refuses it) before
# it creates its work dir, so a bad THREE_TIER_RELOCK exits 2 and leaves
# nothing in TMPDIR. Each runs only to that refusal: no stack starts.
for h in integration-three-tier.sh integration-thresholds.sh e2e-test.sh; do
    tmp="$WS/tmpdir-$h"
    mkdir -p "$tmp"
    set +e
    TMPDIR="$tmp" THREE_TIER_RELOCK=bogus bash "$FRONTDOOR/test/$h" >/dev/null 2>&1
    rc=$?
    set -e
    left="$(find "$tmp" -mindepth 1 | head -3)"
    if [[ $rc -eq 2 && -z "$left" ]]; then
        pass "$h refuses THREE_TIER_RELOCK=bogus (exit 2) and makes no work dir"
    else
        fail "$h with THREE_TIER_RELOCK=bogus: exit $rc, left in TMPDIR: ${left:-nothing}"
    fi
done

echo
echo "=== Test: each harness that reads the switch reports its mode ==="
# The ruling: the harness prints which mode it is in. Checked on the script,
# not its output: after the lib is sourced, a non-comment line passes
# TT_UV_MODE to the harness's info helper.
for h in integration-three-tier.sh integration-thresholds.sh e2e-test.sh; do
    file="$FRONTDOOR/test/$h"
    src="$(grep -nE '^source .*_three_tier_lib\.sh' "$file" | head -1 | cut -d: -f1 || true)"
    mode="$(grep -nE '^[[:space:]]*info .*\$\{TT_UV_MODE\}' "$file" | head -1 | cut -d: -f1 || true)"
    if [[ -n "$src" && -n "$mode" && "$mode" -gt "$src" ]]; then
        pass "$h reports TT_UV_MODE after sourcing the lib"
    else
        fail "$h does not report TT_UV_MODE after sourcing the lib (source line ${src:-none}, report line ${mode:-none})"
    fi
done

echo
echo "=== Test: integration-three-tier.yml sets the switch on both jobs ==="
# The released leg relocks against the released nthlayer-common
# (opensrm-1uth); without THREE_TIER_RELOCK=1 the harness would run frozen
# there. Every job that runs a harness must set it, and there must be two.
if ! out="$(uv run --quiet --no-project --with pyyaml python - \
        "$FRONTDOOR/.github/workflows/integration-three-tier.yml" 2>&1 <<'PY'
import sys, yaml
jobs = yaml.safe_load(open(sys.argv[1]))["jobs"]
harnesses = ("integration-three-tier.sh", "integration-thresholds.sh")
running = {name: job for name, job in jobs.items()
           if any(any(h in str(step.get("run", "")) for h in harnesses)
                  for step in job.get("steps", []))}
if len(running) != 2:
    sys.exit(f"expected 2 jobs running a harness, found {sorted(running)}")
for name, job in running.items():
    if (job.get("env") or {}).get("THREE_TIER_RELOCK") != "1":
        sys.exit(f"job {name} does not set THREE_TIER_RELOCK: \"1\"")
print(" ".join(sorted(running)))
PY
)"; then
    fail "workflow switch: $out"
else
    pass "both harness jobs set THREE_TIER_RELOCK=1 ($out)"
fi

echo
echo "Summary: $pass_count passed, $fail_count failed"
[[ $fail_count -eq 0 ]]
