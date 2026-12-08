#!/usr/bin/env bash
# Scenario-runner liveness check. Sourced by demo/demo.sh and by
# test/test_demo_paths.sh (Test 6), so it can be exercised without Docker,
# as _paths.sh and _start_lock.sh are [opensrm-6qcb].
#
# _scenario_runner_exited_early <pid> <log>
#   The runner is started in the background and its scenario lasts about two
#   minutes, so a runner already gone when step 3 begins failed to start (uv
#   could not resolve its dependencies offline, say). Returns 0 when it has
#   exited, after reaping it into SCENARIO_RUNNER_RC and printing that status
#   and the end of its log to stderr; returns 1 while it is still running.
SCENARIO_RUNNER_RC=""
_scenario_runner_exited_early() {
    local pid="$1" log="$2"
    kill -0 "$pid" 2>/dev/null && return 1
    SCENARIO_RUNNER_RC=0
    wait "$pid" 2>/dev/null || SCENARIO_RUNNER_RC=$?
    echo "  ⚠ scenario-runner exited (status $SCENARIO_RUNNER_RC) before the incident began; the end of $log:" >&2
    tail -n 5 "$log" >&2 2>/dev/null || true
    return 0
}
