#!/usr/bin/env bash
# test_demo_scenario_exit.sh — `demo.sh scenario` fails when a step fails
# [opensrm-8lnu].
#
# It used to print "no quality_breach after 180s" and exit 0, so a failed demo
# read as a success to any caller or CI. This sources demo/demo.sh (which
# dispatches only when run) and drives cmd_scenario with its external tools
# stubbed, one case per failure, asserting the exit status and which steps ran.
#
# The stubs keep the contracts of what they replace:
#   - bench: test/three_tier_assertions.py. A wait-* command prints KEY=value
#     lines and exits 0, or times out with exit 1 (_print_kv / _fail).
#   - workers: `nthlayer-workers gate` prints JSON with "decision" (APPROVED,
#     WARNING, BLOCKED) and exits 0 approved or warning, 1 evaluation error,
#     2 blocked (nthlayer-workers cli.py _run_gate); render_explanation.py
#     exits 0.
#   - runner: scenario-runner.py, which runs for the scenario's length.
#   - loaded_generated_rules (demo.sh): one "<file> <count>" line per
#     nthlayer-generate rule file Prometheus has loaded, nothing when none
#     is [opensrm-oj7a]. STUB_GENERATED_RULES is its output.
#
# No Docker, no network. Runs in about 35s (each case waits for its stub
# runner, ~2s).

set -uo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
STUBS="$WORK/stubs"
mkdir -p "$STUBS"

# Every stub appends what it was asked for to $STUB_LOG, one line per call.
cat > "$STUBS/bench" <<'SH'
#!/usr/bin/env bash
# argv: python <assertions.py> <subcommand> [<type-or-kind>] --options...
sub="$3"
case "$sub" in
    wait-verdict-type|wait-assessment-kind) key="$4" ;;
    wait-case) key="case" ;;
    *) key="$sub" ;;
esac
echo "$key" >> "$STUB_LOG"
# Each call's argv too, one line per call, for the option checks.
printf '%s\n' "$*" >> "$STUB_LOG.argv"
# STUB_FAIL lists keys to time out: "key" on every call, "key#N" on the Nth.
n="$(grep -cxF -- "$key" "$STUB_LOG")"
# render-portfolio's diagnostics go to stderr, which demo.sh keeps in a log:
# each call writes its own number, so each call site's redirect is checked.
[[ "$sub" == render-portfolio ]] && echo "$n" >&2
for f in ${STUB_FAIL:-}; do
    if [[ "$f" == "$key" || "$f" == "$key#$n" ]]; then
        echo "$key: timed out after 1s" >&2
        exit 1
    fi
done
case "$sub" in
    wait-verdict-type)
        echo "VERDICT_ID=v-$key"; echo "VERDICT_CREATED_AT=2026-12-08T00:00:00Z"
        echo "VERDICT_SERVICE=fraud-detect"; echo "VERDICT_SEVERITY=" ;;
    wait-assessment-kind)
        echo "ASSESSMENT_ID=a-$key"; echo "ASSESSMENT_CREATED_AT=2026-12-08T00:00:00Z"
        echo "ASSESSMENT_SERVICE=" ;;
    wait-case)
        # STUB_CASE_EMPTY: the wait succeeds but names no case.
        [[ -n "${STUB_CASE_EMPTY:-}" ]] && exit 0
        echo "CASE_ID=c-1"; echo "CASE_PRIORITY=P1"
        echo "CASE_CREATED_AT=2026-12-08T00:00:00Z"; echo "CASE_UNDERLYING_VERDICT=v-breach" ;;
    wait-retrospective)
        echo "RETRO_ID=retro-csn-1"; echo "RETRO_CLOSED_BY=quiet" ;;
esac
exit 0
SH
cat > "$STUBS/workers" <<'SH'
#!/usr/bin/env bash
# argv: nthlayer-workers gate ...   or   python <render_explanation.py> ...
# Both write a diagnostic to stderr, which demo.sh keeps in a log.
echo "stub diagnostic" >&2
if [[ "$1" == "nthlayer-workers" && "$2" == "gate" ]]; then
    echo "gate" >> "$STUB_LOG"
    # STUB_GATE_DECISION=none prints nothing, as when uv cannot launch it.
    [[ "${STUB_GATE_DECISION:-BLOCKED}" == none ]] \
        || echo "{\"decision\": \"${STUB_GATE_DECISION:-BLOCKED}\"}"
    exit "${STUB_GATE_EXIT:-2}"
fi
echo "explanation" >> "$STUB_LOG"
exit 0
SH
cat > "$STUBS/runner" <<'SH'
#!/usr/bin/env bash
echo "runner" >> "$STUB_LOG"
sleep "${STUB_RUNNER_SECS:-2}"
exit "${STUB_RUNNER_RC:-0}"
SH
chmod +x "$STUBS/bench" "$STUBS/workers" "$STUBS/runner"

# Runs cmd_scenario in its own bash process, so demo.sh's set -e behaves as it
# does when run (a subshell on the left of || would switch it off).
cat > "$WORK/harness.sh" <<SH
source "$FRONTDOOR/demo/demo.sh"
RUN_BENCH="$STUBS/bench"
RUN_WORKERS="$STUBS/workers"
RUN_SCENARIO="$STUBS/runner"
OUTPUT_DIR="$WORK/out"
DEMO_PAUSE=0
curl() { return 0; }             # core's /health and ancestry lookups
loaded_generated_rules() {
    echo "generated_rules" >> "\$STUB_LOG"
    [[ -n "\${STUB_GENERATED_RULES-payment-api.yaml 8}" ]] \
        && printf '%s\\n' "\${STUB_GENERATED_RULES-payment-api.yaml 8}"
    return 0
}
# The 35s ramp and the pauses. With STUB_RUNNER_SECS=0 the ramp waits for the
# runner to be gone, so the early-exit check never races it; otherwise the
# stub runner (2s) outlives the 0.2s ramp.
sleep() {
    if [[ "\$1" == 35 && "\${STUB_RUNNER_SECS:-2}" == 0 ]]; then
        while kill -0 "\$SCENARIO_PID" 2>/dev/null; do command sleep 0.05; done
    else
        command sleep 0.2
    fi
}
cmd_scenario
SH

# run_case <name> <want: 0|1> [VAR=value ...]; sets $ran to the steps called.
run_case() {
    local name="$1" want="$2"; shift 2
    : > "$WORK/stub.log"
    : > "$WORK/stub.log.argv"
    local rc=0
    env STUB_LOG="$WORK/stub.log" "$@" bash "$WORK/harness.sh" >"$WORK/$name.out" 2>&1 || rc=$?
    ran="$(tr '\n' ' ' < "$WORK/stub.log")"
    cp "$WORK/stub.log.argv" "$WORK/$name.argv"
    if [[ $rc -eq $want ]]; then
        pass "$name: exit $rc"
    else
        fail "$name: exit $rc, want $want (steps: $ran); output in the case log below"
        tail -n 15 "$WORK/$name.out" >&2
    fi
}

# assert_argv <name> <subcommand> <option...>: some call of the bench
# subcommand carried every option given, each as its own argv words.
assert_argv() {
    local name="$1" sub="$2"; shift 2
    local line opt hit=no
    while IFS= read -r line; do
        [[ " $line " == *" $sub "* ]] || continue
        hit=yes
        for opt in "$@"; do
            [[ " $line " == *" $opt "* ]] || { hit=no; break; }
        done
        [[ $hit == yes ]] && break
    done < "$WORK/stub.log.argv"
    if [[ $hit == yes ]]; then
        pass "$name: $sub called with $*"
    else
        fail "$name: no $sub call with $* (calls: $(tr '\n' '|' < "$WORK/stub.log.argv"))"
    fi
}

# assert_ran <name> <step> yes|no
assert_ran() {
    local name="$1" step="$2" want="$3" got=no
    [[ " $ran " == *" $step "* ]] && got=yes
    if [[ "$got" == "$want" ]]; then
        pass "$name: $step called=$got"
    else
        fail "$name: $step called=$got, want $want (steps: $ran)"
    fi
}

# assert_calls <name> <step> <n>: the step was called exactly n times.
assert_calls() {
    local name="$1" step="$2" want="$3" got=0 w
    for w in $ran; do [[ "$w" == "$step" ]] && got=$((got + 1)); done
    if [[ $got -eq $want ]]; then
        pass "$name: $step called $got times"
    else
        fail "$name: $step called $got times, want $want (steps: $ran)"
    fi
}

echo "=== Every step succeeds: exit 0 ==="
rm -rf "$WORK/out"
run_case all-ok 0
# The helpers' stderr is kept in demo-output, not thrown away: a failure
# step_failed points at (gate.err) or an empty table must have its reason.
portfolio_calls=()
[[ -e "$WORK/out/render-portfolio.log" ]] && mapfile -t portfolio_calls < "$WORK/out/render-portfolio.log"
if [[ "${portfolio_calls[*]-}" == "1 2" ]]; then
    pass "all-ok: both render-portfolio calls (steps 1 and 8) keep their stderr"
else
    fail "all-ok: render-portfolio.log holds calls '${portfolio_calls[*]-}', want 1 and 2"
fi
for log in render-explanation.log gate.err; do
    if [[ -s "$WORK/out/$log" ]]; then
        pass "all-ok: helper stderr kept in $log"
    else
        fail "all-ok: no helper stderr in $WORK/out/$log"
    fi
done
assert_ran all-ok gate yes
assert_ran all-ok wait-retrospective yes
# Step 6 waits for the operator to resolve the case the triage opened, then
# for the retrospective learn writes once the chain is quiet [opensrm-478h].
assert_calls all-ok case 2
assert_argv all-ok wait-case --where id=c-1 --where state=resolved
# Each wait for this run's own rows is bound to it. The breach, snapshot,
# triage, case and deploy_gate waits all take rows created since one run
# start, and the
# case wait takes this run's case in any state (claimed in Bench, it is
# leased) [opensrm-gtdg]. The retrospective is the one of the snapshot the
# case is anchored on (a trigger: respond anchors it on the first breach
# verdict), not the newest in core.
run_started=()
for wait in "wait-verdict-type quality_breach" "wait-assessment-kind correlation_snapshot --created-after" \
            "wait-verdict-type triage" "wait-case --service fraud-detect" \
            "wait-assessment-kind deploy_gate"; do
    line="$(grep -m1 -F -- " $wait " "$WORK/stub.log.argv" || true)"
    read -ra argv <<< "$line"
    value=""
    for i in "${!argv[@]}"; do
        [[ "${argv[$i]}" == --created-after ]] && value="${argv[$((i + 1))]:-}"
    done
    [[ " $line " == *" --where state="* ]] && fail "all-ok: $wait filters on state: $line"
    run_started+=("${value:-<none>}")
done
if [[ "${run_started[0]}" != "<none>" && $(printf '%s\n' "${run_started[@]}" | sort -u | wc -l) -eq 1 ]]; then
    pass "all-ok: breach, snapshot, triage, case and deploy_gate waits take rows created since ${run_started[0]}"
else
    fail "all-ok: --created-after per wait: ${run_started[*]}"
fi
assert_argv all-ok correlation_snapshot --contains data.parent_ids=v-breach
assert_argv all-ok wait-retrospective --snapshot-id a-correlation_snapshot --closed-by quiet

echo
echo "=== A step later steps need fails: exit 1 at once ==="
run_case runner-died-early 1 STUB_RUNNER_SECS=0 STUB_RUNNER_RC=1
assert_ran runner-died-early quality_breach no
run_case no-breach 1 STUB_FAIL=quality_breach
assert_ran no-breach correlation_snapshot no
run_case no-correlation 1 STUB_FAIL=correlation_snapshot
assert_ran no-correlation triage no
run_case no-triage 1 STUB_FAIL=triage
assert_ran no-triage gate no

echo
echo "=== Any other step fails: the narrative finishes, then exit 1 ==="
run_case no-portfolio-baseline 1 "STUB_FAIL=portfolio_status#1"
assert_ran no-portfolio-baseline gate yes
run_case no-portfolio-post 1 "STUB_FAIL=portfolio_status#2"
run_case no-case 1 STUB_FAIL=case
assert_ran no-case wait-retrospective no
assert_ran no-case gate yes
run_case case-not-resolved 1 "STUB_FAIL=case#2"
assert_ran case-not-resolved wait-retrospective no
assert_ran case-not-resolved gate yes
run_case case-without-id 1 STUB_CASE_EMPTY=1
assert_calls case-without-id case 1
assert_ran case-without-id wait-retrospective no
assert_ran case-without-id gate yes
run_case bad-resolve-wait 1 CASE_RESOLVE_WAIT=10m
assert_calls bad-resolve-wait case 1
assert_ran bad-resolve-wait gate yes
run_case no-snapshot-of-case 1 "STUB_FAIL=correlation_snapshot#2"
assert_ran no-snapshot-of-case wait-retrospective no
assert_ran no-snapshot-of-case gate yes
run_case no-retrospective 1 STUB_FAIL=wait-retrospective
assert_ran no-retrospective calibration_signal no
assert_ran no-retrospective gate yes
run_case no-slo-anchor 1 STUB_FAIL=slo_status
assert_ran no-slo-anchor gate yes
run_case no-gate-anchor 1 STUB_FAIL=deploy_gate
assert_calls no-gate-anchor portfolio_status 2   # step 8 still ran
run_case runner-failed 1 STUB_RUNNER_RC=4
assert_ran runner-failed gate yes
run_case no-generated-rules 1 STUB_GENERATED_RULES=
assert_ran no-generated-rules generated_rules yes
assert_ran no-generated-rules gate yes
run_case gate-eval-error 1 STUB_GATE_EXIT=1
run_case gate-inconclusive 1 STUB_GATE_EXIT=3
run_case gate-exit2-no-json 1 STUB_GATE_EXIT=2 STUB_GATE_DECISION=none
run_case gate-exit0-no-json 1 STUB_GATE_EXIT=0 STUB_GATE_DECISION=none
run_case gate-exit-decision-disagree 1 STUB_GATE_EXIT=0 STUB_GATE_DECISION=BLOCKED

echo
echo "=== Gate verdicts are not failures: exit 0 ==="
run_case gate-approved 0 STUB_GATE_EXIT=0 STUB_GATE_DECISION=APPROVED
run_case gate-warning 0 STUB_GATE_EXIT=0 STUB_GATE_DECISION=WARNING

echo
echo "=== demo start gives learn a quiet period step 6 can wait out ==="
# cmd_start runs serve_workers. Learn writes the retrospective once the
# chain has been quiet for --retrospective-quiet-minutes (workers' default
# is 10), so the value passed must be RETRO_QUIET_MINUTES, the one step 6's
# retrospective wait is computed from, and that wait (the --timeout the
# all-ok case passed) must outlast it [opensrm-478h].
serve_argv="$(bash -c 'source "$1"; RUN_WORKERS="printf %s\n"; serve_workers' _ "$FRONTDOOR/demo/demo.sh" 2>/dev/null)"
quiet="$(bash -c 'source "$1"; echo "$RETRO_QUIET_MINUTES"' _ "$FRONTDOOR/demo/demo.sh" 2>/dev/null)"
passed="$(awk 'prev == "--retrospective-quiet-minutes" { print; exit } { prev = $0 }' <<<"$serve_argv")"
if [[ -n "$quiet" && "$passed" == "$quiet" ]]; then
    pass "serve_workers passes --retrospective-quiet-minutes $passed"
else
    fail "serve_workers passes --retrospective-quiet-minutes '${passed:-<absent>}', want RETRO_QUIET_MINUTES '${quiet:-<unset>}'"
fi
retro_timeout="$(awk '/ wait-retrospective / { for (i = 1; i < NF; i++) if ($i == "--timeout") print $(i + 1) }' "$WORK/all-ok.argv")"
if [[ "$quiet" =~ ^[0-9]+$ && "$retro_timeout" =~ ^[0-9]+$ ]] && (( retro_timeout > quiet * 60 )); then
    pass "step 6 waits ${retro_timeout}s for a retrospective after a ${quiet}-minute quiet period"
else
    fail "step 6 waits '${retro_timeout:-<none>}'s for a retrospective, not past the ${quiet:-?}-minute quiet period"
fi

echo
echo "=== demo-output/ (logs, pids, three-tier.db) is not committed ==="
# OUTPUT_DIR as demo.sh resolves it, so a rename of either side shows here.
out_dir="$(bash -c 'source "$1"; echo "$OUTPUT_DIR"' _ "$FRONTDOOR/demo/demo.sh" 2>/dev/null)"
# A pid file: *.db and *.log are ignored repo-wide, so only the directory
# rule covers everything demo.sh writes there.
if [[ -n "$out_dir" ]] && git -C "$FRONTDOOR" check-ignore -q "$out_dir/core.pid"; then
    pass "git ignores ${out_dir#"$FRONTDOOR"/}/"
else
    fail "git does not ignore demo.sh's OUTPUT_DIR '${out_dir:-<unresolved>}'"
fi

echo
echo "==============================================="
echo "  Passed: $pass_count"
echo "  Failed: $fail_count"
echo "==============================================="

(( fail_count == 0 ))
