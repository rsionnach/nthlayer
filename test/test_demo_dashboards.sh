#!/usr/bin/env bash
# test_demo_dashboards.sh — demo.sh start loads nthlayer-generate's own
# dashboards into the demo Grafana [opensrm-ama5].
#
# Before ama5 the demo's Grafana held only the verdict-accuracy dashboard.
# generate-dashboard writes one dashboard per spec in the body of Grafana's
# dashboard API (POST /api/dashboards/db: {dashboard, message, overwrite}),
# which file provisioning cannot read, so start POSTs each file as written.
# It runs the real generate CLI (../nthlayer-generate) over the real
# demo/specs, and a real Grafana at the image test/docker-compose.yml pins.
#
#   1. generate_dashboards writes one non-empty file per demo spec, each a
#      dashboard API body: a .dashboard object with a uid, and .overwrite.
#   2. generate_dashboards fails when generate exits non-zero, when it exits
#      0 but writes nothing, and when there is no spec; a file from an
#      earlier run whose spec is gone is removed.
#   3. load_generated_dashboards stores every file in Grafana: one
#      "<name> <url>" line each, and each dashboard is then readable by an
#      anonymous viewer at its uid with the file's panel count.
#   4. With the wrong admin password Grafana refuses and the load fails.
#      Throughout, NTHLAYER_GRAFANA_ADMIN_PASSWORD is a non-default value,
#      so test 3 passes only when compose and demo.sh share it.
#   5. cmd_start stops when either step fails: a failed generate_dashboards
#      before docker starts, a failed load before the fake services start.
#   6. demo.sh's Grafana URL is the port compose publishes, with
#      NTHLAYER_TEST_GRAFANA_PORT set and without it (docker compose config,
#      so compose's own reading, not a copy of its port line).
#
# Needs: uv, docker, jq, curl, and ../nthlayer-generate with its
# ../nthlayer-common path source. Runs Grafana under its own compose project
# and port, so a running demo is not touched.

set -euo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

passed=0
failed=0
pass() { echo "  PASS: $*"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $*" >&2; failed=$((failed + 1)); }

WORK="$(mktemp -d)"
PROJECT="nthlayer-ama5-test-$$"
GRAFANA_TEST_PORT="${NTHLAYER_TEST_GRAFANA_PORT:-13000}"
cleanup() {
    docker compose -p "$PROJECT" -f "$TEST_DIR/docker-compose.yml" down -v >/dev/null 2>&1 || true
    rm -rf "$WORK"
}

# A password that is not Grafana's default, in the environment both compose
# and demo.sh read: the load succeeds only if they take it from the same
# variable [opensrm-ama5].
export NTHLAYER_GRAFANA_ADMIN_PASSWORD="ama5-test-$$"

# shellcheck disable=SC1091
source "$FRONTDOOR/demo/demo.sh"
# demo.sh owns the EXIT trap (_start_lock.sh's cleanup registry): a trap set
# here before the source would be replaced, and Grafana left running.
_demo_register_cleanup cleanup
OUTPUT_DIR="$WORK/out"
GENERATED_DASHBOARDS_DIR="$OUTPUT_DIR/dashboards"
mkdir -p "$OUTPUT_DIR"

echo "Test 1: generate_dashboards writes one dashboard API body per spec"
if generate_dashboards; then
    pass "generate_dashboards returns 0"
else
    fail "generate_dashboards failed over demo/specs"
fi
for spec in "$SPECS_DIR"/*.yaml; do
    name="$(basename "$spec" .yaml)"
    f="$GENERATED_DASHBOARDS_DIR/$name.json"
    if [[ -s "$f" ]] && jq -e '(.dashboard | type == "object") and (.dashboard.uid | type == "string" and length > 0) and has("overwrite")' "$f" >/dev/null 2>&1; then
        pass "$name.json is a dashboard API body with a uid"
    else
        fail "$name.json is missing or not a dashboard API body"
    fi
done

echo "Test 2: generate_dashboards fails on a refusal, on no output, on no spec"
mkdir -p "$WORK/bin"
cat > "$WORK/bin/refuse" <<'SH'
#!/usr/bin/env bash
# Writes a file, then exits 1: the exit code alone must fail the step.
echo '{}' > "$5"
exit 1
SH
cat > "$WORK/bin/silent" <<'SH'
#!/usr/bin/env bash
exit 0
SH
cat > "$WORK/bin/obliging" <<'SH'
#!/usr/bin/env bash
# Writes a file and exits 0 for any path, even an unexpanded glob: only
# generate_dashboards' own no-spec check can fail the step.
echo '{}' > "$5"
exit 0
SH
chmod +x "$WORK/bin/refuse" "$WORK/bin/silent" "$WORK/bin/obliging"
if (RUN_GENERATE="$WORK/bin/refuse"; generate_dashboards 2>/dev/null); then
    fail "generate_dashboards returned 0 when generate exited 1"
else
    pass "generate_dashboards fails when generate exits non-zero"
fi
if (RUN_GENERATE="$WORK/bin/silent"; generate_dashboards 2>/dev/null); then
    fail "generate_dashboards returned 0 when generate wrote nothing"
else
    pass "generate_dashboards fails when generate writes nothing"
fi
mkdir -p "$WORK/nospecs"
if (SPECS_DIR="$WORK/nospecs"; RUN_GENERATE="$WORK/bin/obliging"; generate_dashboards 2>/dev/null); then
    fail "generate_dashboards returned 0 with no spec"
else
    pass "generate_dashboards fails with no spec"
fi
generate_dashboards >/dev/null 2>&1 || true
echo '{"dashboard": {"uid": "gone"}}' > "$GENERATED_DASHBOARDS_DIR/gone-service.json"
generate_dashboards >/dev/null 2>&1 || true
if [[ -e "$GENERATED_DASHBOARDS_DIR/gone-service.json" ]]; then
    fail "stale gone-service.json survived generate_dashboards"
else
    pass "stale gone-service.json removed"
fi

echo "Test 3: load_generated_dashboards stores every dashboard in Grafana"
GRAFANA_URL="http://localhost:$GRAFANA_TEST_PORT"
grafana_up=0
if NTHLAYER_TEST_GRAFANA_PORT="$GRAFANA_TEST_PORT" docker compose -p "$PROJECT" \
        -f "$TEST_DIR/docker-compose.yml" up -d grafana >/dev/null 2>&1 \
        && GRAFANA_WAIT=90 wait_grafana_ready >/dev/null 2>&1; then
    grafana_up=1
else
    fail "Grafana did not start under compose project $PROJECT"
fi
if [[ $grafana_up -eq 1 ]]; then
    if loaded="$(load_generated_dashboards)"; then
        pass "load_generated_dashboards returns 0"
    else
        fail "load_generated_dashboards failed"
        loaded=""
    fi
    for f in "$GENERATED_DASHBOARDS_DIR"/*.json; do
        name="$(basename "$f" .json)"
        uid="$(jq -r '.dashboard.uid' "$f")"
        want_panels="$(jq '.dashboard.panels | length' "$f")"
        if grep -q "^$name " <<<"$loaded"; then
            pass "$name reported loaded"
        else
            fail "$name not reported loaded: '$loaded'"
        fi
        # Read back as the demo's viewer does: anonymously, no credentials.
        got_panels="$(curl -fsS "$GRAFANA_URL/api/dashboards/uid/$uid" | jq '.dashboard.panels | length')" || got_panels=""
        if [[ "$got_panels" == "$want_panels" ]]; then
            pass "$name readable anonymously at uid $uid with $want_panels panels"
        else
            fail "$name at uid $uid: got '${got_panels}' panels, want $want_panels"
        fi
    done

    echo "Test 4: the wrong admin password fails the load"
    if (GRAFANA_ADMIN_PASSWORD="not-the-password"; load_generated_dashboards >/dev/null 2>&1); then
        fail "load_generated_dashboards returned 0 with the wrong password"
    else
        pass "load_generated_dashboards fails when Grafana refuses"
    fi
fi

echo "Test 5: cmd_start stops when a dashboard step fails"
for d in nthlayer-core nthlayer-workers nthlayer-bench nthlayer-common nthlayer-generate; do
    mkdir -p "$WORK/workspace/$d"
done
cat > "$WORK/bin/fake" <<SH
#!/usr/bin/env bash
touch "$WORK/fake-started"
[[ "\${1:-}" == python && "\${2:-}" == -c ]] && exit 0
exec sleep 300
SH
chmod +x "$WORK/bin/fake"
start_harness() {  # extra definitions...
    (
        # shellcheck disable=SC1091
        source "$FRONTDOOR/demo/demo.sh"
        OUTPUT_DIR="$WORK/start-out"
        GENERATED_RULES_DIR="$OUTPUT_DIR/rules"
        GENERATED_DASHBOARDS_DIR="$OUTPUT_DIR/dashboards"
        WORKSPACE_ROOT="$WORK/workspace"
        STATE_DB="$OUTPUT_DIR/three-tier.db"
        CORE_PID_FILE="$OUTPUT_DIR/core.pid"
        WORKERS_PID_FILE="$OUTPUT_DIR/workers.pid"
        CORE_PORT=1
        PROMETHEUS_URL="http://127.0.0.1:1"
        RUN_FAKE="$WORK/bin/fake"
        grafana_port_taken() { return 1; }
        generate_rules() { mkdir -p "$GENERATED_RULES_DIR"; }
        start_docker_stack() { touch "$WORK/docker-started"; }
        # Prometheus "ready", rules "loaded", Grafana "ready": the steps
        # before the dashboards are not this test's.
        curl() { [[ "$*" == *"/-/ready"* ]] && return 0; command curl "$@"; }
        wait_generated_rules_loaded() { :; }
        loaded_generated_rules() { :; }
        wait_grafana_ready() { :; }
        eval "$*"
        cmd_start
    ) >"$WORK/start.out" 2>&1
}
rm -rf "$WORK/start-out" "$WORK/docker-started" "$WORK/fake-started"
if start_harness 'generate_dashboards() { return 1; }'; then
    fail "cmd_start exited 0 when generate_dashboards failed"
else
    pass "cmd_start stops when generate_dashboards fails"
fi
if [[ -e "$WORK/docker-started" ]]; then
    fail "cmd_start started docker after generate_dashboards failed"
else
    pass "cmd_start did not start docker"
fi
rm -rf "$WORK/start-out" "$WORK/docker-started" "$WORK/fake-started"
if start_harness 'generate_dashboards() { mkdir -p "$GENERATED_DASHBOARDS_DIR"; }; load_generated_dashboards() { return 1; }'; then
    fail "cmd_start exited 0 when load_generated_dashboards failed"
else
    pass "cmd_start stops when load_generated_dashboards fails"
fi
if [[ ! -e "$WORK/docker-started" ]]; then
    fail "cmd_start never reached the dashboard load (see $WORK/start.out)"
elif [[ -e "$WORK/fake-started" ]]; then
    fail "cmd_start started the fake services after the load failed"
else
    pass "cmd_start reached the load and did not start the fake services"
fi

echo "Test 6: demo.sh's Grafana URL follows the port compose publishes"
for port in "" 13999; do
    published="$(
        if [[ -n "$port" ]]; then export NTHLAYER_TEST_GRAFANA_PORT="$port"; else unset NTHLAYER_TEST_GRAFANA_PORT; fi
        docker compose -f "$FRONTDOOR/test/docker-compose.yml" config --format json 2>/dev/null \
            | jq -r '.services.grafana.ports[] | select(.target == 3000) | .published'
    )" || published=""
    url="$(
        if [[ -n "$port" ]]; then export NTHLAYER_TEST_GRAFANA_PORT="$port"; else unset NTHLAYER_TEST_GRAFANA_PORT; fi
        # shellcheck disable=SC1091
        source "$FRONTDOOR/demo/demo.sh"
        echo "$GRAFANA_URL"
    )"
    if [[ -n "$published" && "$url" == "http://localhost:$published" ]]; then
        pass "NTHLAYER_TEST_GRAFANA_PORT='$port': compose publishes $published, demo.sh uses $url"
    else
        fail "NTHLAYER_TEST_GRAFANA_PORT='$port': compose publishes '$published', demo.sh uses '$url'"
    fi
done

echo
echo "Passed: $passed  Failed: $failed"
[[ $failed -eq 0 ]]
