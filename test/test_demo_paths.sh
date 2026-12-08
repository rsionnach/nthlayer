#!/usr/bin/env bash
# test_demo_paths.sh — regression test for demo/demo.sh path resolution.
#
# Surfaced by opensrm-oey5. The path-resolution fix in nthlayer@ae21c26
# split the conflated ECOSYSTEM_DIR into FRONTDOOR_ROOT (this repo) and
# WORKSPACE_ROOT (parent dir for sibling component repos). Nothing in CI
# asserted the new layout held; a future refactor could silently regress
# it back to the conflated form.
#
# What this test checks:
#   1. bash -n on demo.sh — syntax regression catcher (cheap).
#   2. Sourcing demo/_paths.sh resolves FRONTDOOR_ROOT to this repo and
#      WORKSPACE_ROOT to the parent dir.
#   3. WORKSPACE_ROOT contains the four sibling component dirs that
#      cmd_start_preflight requires (nthlayer-core/-workers/-bench/-common).
#      In CI workers, bench and common are empty placeholders (the test
#      asserts shape, not contents); core is a sparse checkout Test 4 reads.
#   4. Every core start command (demo/demo.sh, test/_three_tier_lib.sh)
#      invokes a console script nthlayer-core DECLARES and a subcommand its
#      CLI defines [opensrm-dww5]. Both run uv against core's own project,
#      so a script name core does not declare fails only at boot, behind
#      docker. Read from ../nthlayer-core, so the expectation traces to
#      core rather than to the scripts under test; CI sparse-checks-out
#      core's pyproject.toml and cli.py for it [opensrm-92z3.1]. Core
#      missing is a FAIL: there is no pinned fallback.
#
#   5. scenario-runner.py declares every non-stdlib import in its PEP 723
#      block, and demo.sh starts it through uv, which provides them
#      [opensrm-6qcb].
#   6. demo.sh notices a runner that exited before step 3 (demo/_scenario.sh)
#      instead of waiting out the breach timeout [opensrm-6qcb].
#
# No Docker. Test 4 needs ../nthlayer-core and a Python with tomllib (3.11+,
# or uv to fetch one); Test 5 needs uv (the first run fetches
# pyyaml into uv's cache).

set -euo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

pass_count=0
fail_count=0

pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

assert_eq() {
    local actual="$1" expected="$2" desc="$3"
    if [[ "$actual" == "$expected" ]]; then
        pass "$desc"
    else
        fail "$desc — expected '$expected', got '$actual'"
    fi
}

assert_dir_exists() {
    local path="$1" desc="$2"
    if [[ -d "$path" ]]; then
        pass "$desc"
    else
        fail "$desc — directory missing: $path"
    fi
}

echo "=== Test 1: bash -n syntax check on demo/demo.sh ==="
if bash -n "$FRONTDOOR/demo/demo.sh"; then
    pass "demo.sh parses cleanly"
else
    fail "demo.sh has a shell syntax error"
fi

echo
echo "=== Test 2: source _paths.sh and assert FRONTDOOR_ROOT / WORKSPACE_ROOT ==="
# Source in a subshell so we don't pollute this script's env.
paths_output="$(
    source "$FRONTDOOR/demo/_paths.sh"
    echo "DEMO_DIR=$DEMO_DIR"
    echo "FRONTDOOR_ROOT=$FRONTDOOR_ROOT"
    echo "WORKSPACE_ROOT=$WORKSPACE_ROOT"
)"
eval "$paths_output"

assert_eq "$DEMO_DIR" "$FRONTDOOR/demo" "DEMO_DIR resolves to <repo>/demo"
assert_eq "$FRONTDOOR_ROOT" "$FRONTDOOR" "FRONTDOOR_ROOT resolves to repo root"
assert_eq "$WORKSPACE_ROOT" "$(cd "$FRONTDOOR/.." && pwd)" "WORKSPACE_ROOT resolves to parent dir"

echo
echo "=== Test 3: WORKSPACE_ROOT contains sibling component dirs ==="
for sibling in nthlayer-core nthlayer-workers nthlayer-bench nthlayer-common; do
    assert_dir_exists "$WORKSPACE_ROOT/$sibling" "$sibling exists under WORKSPACE_ROOT"
done

echo
echo "=== Test 4: core start commands name a script and subcommand core declares ==="
CORE_DIR="$WORKSPACE_ROOT/nthlayer-core"
if [[ -f "$CORE_DIR/pyproject.toml" ]]; then
    core_read_hint="core's pyproject.toml or src/nthlayer_core/cli.py could not be read or parsed"
    py=""
    for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
        command -v "$candidate" >/dev/null 2>&1 || continue
        if "$candidate" -c 'import tomllib' >/dev/null 2>&1; then py="$candidate"; break; fi
    done
    if [[ -n "$py" ]]; then
        run_py() { "$py" - "$@"; }
    elif command -v uv >/dev/null 2>&1; then
        run_py() { uv run --quiet --no-project --python 3.12 python - "$@"; }
    else
        run_py() { return 1; }
        core_read_hint="no Python with tomllib (3.11+) and no uv to fetch one"
    fi
    # One name per line. A failure here is a FAIL, not a skip: an unreadable
    # core is the case this check exists to surface.
    core_scripts="$(run_py "$CORE_DIR/pyproject.toml" <<'PY' || true
import sys, tomllib
with open(sys.argv[1], "rb") as f:
    scripts = tomllib.load(f).get("project", {}).get("scripts", {})
print("\n".join(scripts))
PY
)"
    core_subcommands="$(run_py "$CORE_DIR/src/nthlayer_core/cli.py" <<'PY' || true
import ast, sys
tree = ast.parse(open(sys.argv[1]).read())
for node in ast.walk(tree):
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_parser" and node.args
            and isinstance(node.args[0], ast.Constant)):
        print(node.args[0].value)
PY
)"
    source_desc="declared by $CORE_DIR"
else
    core_scripts=""
    core_subcommands=""
    source_desc="declared by core (not checked out)"
    core_read_hint="$CORE_DIR/pyproject.toml is missing; CI sparse-checks-out it and src/nthlayer_core/cli.py"
fi

if [[ -n "$core_scripts" && -n "$core_subcommands" ]]; then
    pass "core scripts [$(tr '\n' ' ' <<<"$core_scripts" | sed 's/ $//')] and subcommands [$(tr '\n' ' ' <<<"$core_subcommands" | sed 's/ $//')] read ($source_desc)"
else
    fail "could not read core's scripts/subcommands from $CORE_DIR ($core_read_hint)"
fi

for f in demo/demo.sh test/_three_tier_lib.sh; do
    # The start line is `<runner> <script> <subcommand> ...` where the runner
    # is the uv-against-core prefix: $RUN_CORE in demo.sh, ${run_core} in the lib.
    invocations="$(grep -E '^[[:space:]]*(\$RUN_CORE|\$\{run_core\})[[:space:]]+' "$FRONTDOOR/$f" \
        | awk '{print $2, $3}' || true)"
    if [[ -z "$invocations" ]]; then
        fail "$f: no core start command found — the extraction no longer matches"
        continue
    fi
    while read -r script subcommand; do
        if grep -qxF -- "$script" <<<"$core_scripts" && grep -qxF -- "$subcommand" <<<"$core_subcommands"; then
            pass "$f starts core with '$script $subcommand' ($source_desc)"
        else
            fail "$f starts core with '$script $subcommand', not a script+subcommand $source_desc"
        fi
    done <<<"$invocations"
done

echo
echo "=== Test 5: scenario-runner runs with the dependencies it declares [opensrm-6qcb] ==="
# demo.sh used to start it with the system python3, which need not have pyyaml:
# the runner then exited at import, the incident never fired, and step 3 timed
# out. It declares its dependencies in a PEP 723 block, and demo.sh must start
# it through uv, which reads that block.
RUNNER="$FRONTDOOR/demo/scenario-runner.py"
if ! command -v uv >/dev/null 2>&1; then
    fail "uv not on PATH: Test 5 needs it (demo-paths.yml installs it)"
else
    # (a) Every import outside the standard library is declared. A new import
    # missing from MODULE_TO_DIST fails rather than passing unchecked.
    undeclared="$(uv run --quiet --no-project --python ">=3.11" python - "$RUNNER" <<'PY' 2>&1 || echo "could not check the declared dependencies"
import ast, re, sys, tomllib
MODULE_TO_DIST = {"yaml": "pyyaml"}
src = open(sys.argv[1]).read()
block = re.search(r"(?m)^# /// script\n((?:#.*\n)*?)# ///$", src)
if not block:
    sys.exit("no PEP 723 '# /// script' block")
# PEP 723: each content line is "# " plus TOML, or a bare "#" for a blank line.
body = "".join(l[2:] if l.startswith("# ") else l[1:] for l in block.group(1).splitlines(True))
meta = tomllib.loads(body)
declared = {re.split(r"[<>=!~ \[;]", d, maxsplit=1)[0].lower() for d in meta.get("dependencies", [])}
imported = set()
for node in ast.walk(ast.parse(src)):
    if isinstance(node, ast.Import):
        imported |= {a.name.split(".")[0] for a in node.names}
    elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
        imported.add(node.module.split(".")[0])
for mod in sorted(imported - set(sys.stdlib_module_names)):
    dist = MODULE_TO_DIST.get(mod)
    if dist is None:
        print(f"import {mod}: not in MODULE_TO_DIST, add its distribution name")
    elif dist not in declared:
        print(f"import {mod}: {dist} is not in the script's dependencies")
PY
)"
    if [[ -z "$undeclared" ]]; then
        pass "every non-stdlib import of scenario-runner.py is declared in its script block"
    else
        fail "scenario-runner.py: $undeclared"
    fi

    # (b) demo.sh starts it through $RUN_SCENARIO, and that is uv run --script.
    launch="$(grep -E '"\$SCENARIO_RUNNER"' "$FRONTDOOR/demo/demo.sh" | grep -vE '^[[:space:]]*#' || true)"
    run_scenario="$(sed -nE 's/^RUN_SCENARIO="(.*)"$/\1/p' "$FRONTDOOR/demo/demo.sh")"
    if [[ -z "$launch" ]]; then
        fail "demo.sh: no line starts \"\$SCENARIO_RUNNER\"; the extraction no longer matches"
    elif grep -qvE '^[[:space:]]*\$RUN_SCENARIO[[:space:]]+"\$SCENARIO_RUNNER"' <<<"$launch"; then
        fail "demo.sh starts scenario-runner without \$RUN_SCENARIO: $(head -1 <<<"$launch")"
    elif [[ "$run_scenario" != "uv run "*"--script"* ]]; then
        fail "RUN_SCENARIO is '$run_scenario', not a uv run --script command"
    else
        pass "demo.sh starts scenario-runner with RUN_SCENARIO='$run_scenario'"
    fi

    # (c) That command gets the script past its imports. --help exits 0 only
    # after `import yaml` has succeeded.
    if [[ -n "$run_scenario" ]] && (cd "$FRONTDOOR" && $run_scenario "$RUNNER" --help >/dev/null 2>&1); then
        pass "\$RUN_SCENARIO scenario-runner.py --help exits 0"
    else
        fail "'$run_scenario $RUNNER --help' did not exit 0"
    fi
fi

echo
echo "=== Test 6: demo.sh notices a scenario-runner that exited early [opensrm-6qcb] ==="
# Step 3 used to wait 180s for a breach a dead runner could never cause.
# The real child processes below stand in for the runner.
t6_out="${TMPDIR:-/tmp}/t6.$$"
t6_start=$SECONDS
(
    source "$FRONTDOOR/demo/_scenario.sh"
    t6_log="$(mktemp)"
    trap 'rm -f "$t6_log"' EXIT
    bash -c 'exit 3' >>"$t6_log" 2>&1 &
    dead=$!
    while kill -0 "$dead" 2>/dev/null; do sleep 0.05; done
    rc=0; _scenario_runner_exited_early "$dead" "$t6_log" 2>/dev/null || rc=$?
    [[ $rc -eq 0 ]] || { echo "dead runner: returned $rc, want 0"; exit 1; }
    [[ "$SCENARIO_RUNNER_RC" == 3 ]] || { echo "dead runner: reaped status '$SCENARIO_RUNNER_RC', want 3"; exit 1; }
    sleep 30 &
    alive=$!
    rc=0; _scenario_runner_exited_early "$alive" "$t6_log" 2>/dev/null || rc=$?
    # KILL, not TERM: a TERM sent this soon after the fork was lost in most
    # runs, and the wait below then sat out the whole sleep 30 [opensrm-8kou].
    kill -KILL "$alive" 2>/dev/null; wait "$alive" 2>/dev/null || true
    [[ $rc -eq 1 ]] || { echo "live runner: returned $rc, want 1"; exit 1; }
) >"$t6_out" 2>&1 && t6_rc=0 || t6_rc=$?
if [[ $t6_rc -eq 0 ]]; then
    pass "_scenario_runner_exited_early: 0 and its status for an exited runner, 1 for a running one"
else
    fail "_scenario_runner_exited_early: $(cat "$t6_out")"
fi
rm -f "$t6_out"
# A lost signal shows only as time: the check above still passes. The timer
# spans the whole subshell, but only a lost kill can take tens of seconds.
t6_secs=$((SECONDS - t6_start))
if (( t6_secs < 10 )); then
    pass "Test 6's runner checks finished in ${t6_secs}s (under 10s)"
else
    fail "Test 6's runner checks took ${t6_secs}s: most likely the kill of the live runner's sleep 30 was lost"
fi
# demo.sh must define the function: called undefined it returns 127 on the
# left of &&, which set -e ignores, so the check would silently do nothing.
# Run demo.sh's own top-level `source "$DEMO_DIR/_*.sh"` lines.
demo_sources="$(grep -E '^source "\$DEMO_DIR/_[a-z_]+\.sh"$' "$FRONTDOOR/demo/demo.sh" || true)"
if (DEMO_DIR="$FRONTDOOR/demo"; eval "$demo_sources"; declare -F _scenario_runner_exited_early) >/dev/null 2>&1; then
    pass "demo.sh's source lines define _scenario_runner_exited_early"
else
    fail "demo.sh's source lines do not define _scenario_runner_exited_early"
fi
# And it must stop step 2, failing the run, when the runner has gone, not
# carry on to the wait [opensrm-8lnu].
if grep -qE '^[[:space:]]*_scenario_runner_exited_early[[:space:]]+"\$SCENARIO_PID"[[:space:]]+"[^"]+"[[:space:]]+&&[[:space:]]+return[[:space:]]+1[[:space:]]*$' "$FRONTDOOR/demo/demo.sh"; then
    pass "demo.sh returns 1 when _scenario_runner_exited_early \"\$SCENARIO_PID\" finds the runner gone"
else
    fail "demo.sh no longer returns 1 on _scenario_runner_exited_early \"\$SCENARIO_PID\""
fi
# Where it runs matters: after the launch and its ramp wait (a runner checked
# at once is still starting), and before step 3's 180s breach wait, which is
# what it exists to cut short. Each must occur exactly once.
order="$(awk '
    /^[[:space:]]*\$RUN_SCENARIO[[:space:]]+"\$SCENARIO_RUNNER"/ { n["launch"]++; l["launch"]=NR }
    /^[[:space:]]*sleep 35[[:space:]]*$/                           { n["ramp"]++;   l["ramp"]=NR }
    /^[[:space:]]*_scenario_runner_exited_early[[:space:]]/        { n["check"]++;  l["check"]=NR }
    /^[[:space:]]*header "Step 3:/                                 { n["step3"]++;  l["step3"]=NR }
    END {
        for (k in n) if (n[k] != 1) { print k " occurs " n[k] " times"; exit }
        if (length(n) != 4) { print "launch, ramp, check or step 3 not found"; exit }
        if (!(l["launch"] < l["ramp"] && l["ramp"] < l["check"] && l["check"] < l["step3"]))
            print "order is launch " l["launch"] ", ramp " l["ramp"] ", check " l["check"] ", step 3 " l["step3"]
    }' "$FRONTDOOR/demo/demo.sh")"
if [[ -z "$order" ]]; then
    pass "demo.sh checks the runner after the launch and ramp, before step 3"
else
    fail "demo.sh runner check out of place: $order"
fi

echo
echo "=== Test 7: SITE_DIR defaults to the workspace sibling, overridable [opensrm-ya7a] ==="
# It used to default to one machine's absolute path, so everywhere else the
# browser demo skipped with only a warning. demo.sh is sourceable [opensrm-8lnu].
t7_default="$(unset SITE_DIR; source "$FRONTDOOR/demo/demo.sh" && printf '%s' "$SITE_DIR")" || t7_default="<sourcing demo.sh failed>"
assert_eq "$t7_default" "$(cd "$FRONTDOOR/.." && pwd)/nthlayer-site" "SITE_DIR defaults to nthlayer-site beside the front door"
t7_override="$(SITE_DIR=/srv/elsewhere/site; export SITE_DIR; source "$FRONTDOOR/demo/demo.sh" && printf '%s' "$SITE_DIR")" || t7_override="<sourcing demo.sh failed>"
assert_eq "$t7_override" "/srv/elsewhere/site" "an exported SITE_DIR overrides the default"
echo ""

echo "==============================================="
echo "  Passed: $pass_count"
echo "  Failed: $fail_count"
echo "==============================================="

if (( fail_count > 0 )); then
    exit 1
fi
exit 0
