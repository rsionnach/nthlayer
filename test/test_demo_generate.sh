#!/usr/bin/env bash
# test_demo_generate.sh — demo/demo.sh loads nthlayer-generate's recording
# rules into the demo Prometheus [opensrm-oj7a].
#
# observe reads the error budget from slo:error_budget_remaining:ratio, which
# only nthlayer-generate's recording rules write. Before oj7a the demo never
# ran generate, so every SLO read NO_DATA and nothing failed. These tests use
# the real generate CLI (../nthlayer-generate, at whatever it is checked out
# at) over the real demo/specs, and a real Prometheus at the image
# test/docker-compose.yml pins.
#
#   1. generate_rules writes one non-empty rule file per demo spec, and
#      promtool (the pinned Prometheus image) accepts every file.
#   2. payment-api's rules record its availability budget: demo/specs/
#      payment-api.yaml declares an availability SLO, and observe reads
#      slo:error_budget_remaining:ratio{service, slo} for it.
#   3. generate_rules fails when generate exits non-zero (even having written
#      a file), and when generate exits 0 but writes no file: two stubs, so
#      neither check can hide the other.
#   4. An empty specs directory fails generate_rules.
#   5. A rule file from an earlier run whose spec is gone is removed.
#   6. Brought up by start_docker_stack, the function cmd_start uses, with
#      NTHLAYER_GENERATED_RULES_DIR unset in the test's own environment,
#      Prometheus loads every generated file (wait_generated_rules_loaded
#      returns 0, loaded_generated_rules lists them all).
#   6b. On that Prometheus, the otel-collector target (not started here) is
#      listed by down_scrape_targets and wait_scrape_targets_up fails: the
#      target check, run against the real API's answer [opensrm-adza]. And
#      every target it scrapes is one cmd_start starts (DEMO_FAKE_SERVICES'
#      ports, DEMO_STACK_SERVICES), each fake service included.
#   7. With NTHLAYER_GENERATED_RULES_DIR unset, the mount is the empty
#      tracked dir and wait_generated_rules_loaded fails, so a broken mount
#      cannot pass as loaded.
#   8. cmd_start itself hands docker compose the generated-rules directory:
#      run with a PATH docker stub that records NTHLAYER_GENERATED_RULES_DIR
#      and its arguments, then exits 1 (so nothing else starts).
#
# Needs: uv, docker, jq, curl, and ../nthlayer-generate with its
# ../nthlayer-common path source. Runs Prometheus under its own compose
# project and port, so a running demo is not touched.

set -euo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

for cmd in uv docker jq curl; do
    command -v "$cmd" >/dev/null || { echo "FAIL: $cmd not found" >&2; exit 1; }
done

WORK="$(mktemp -d)"
PROJECT="nthlayer-oj7a-test-$$"
PROM_PORT="${NTHLAYER_TEST_PROMETHEUS_PORT:-19090}"
cleanup() {
    docker compose -p "$PROJECT" -f "$TEST_DIR/docker-compose.yml" down -v >/dev/null 2>&1 || true
    rm -rf "$WORK"
}

# Source demo.sh for its functions (it returns before dispatch when sourced),
# then point its output paths at the scratch directory.
# shellcheck source=../demo/demo.sh
source "$FRONTDOOR/demo/demo.sh"
# demo.sh owns the EXIT trap (_start_lock.sh's cleanup registry): a trap set
# here would be replaced by sourcing it, leaving Prometheus running.
_demo_register_cleanup cleanup
set +e  # each test checks its own exit status
OUTPUT_DIR="$WORK/out"
GENERATED_RULES_DIR="$OUTPUT_DIR/rules"
mkdir -p "$OUTPUT_DIR"

if [[ ! -d "$WORKSPACE_ROOT/nthlayer-generate" ]]; then
    echo "FAIL: nthlayer-generate not found at $WORKSPACE_ROOT/nthlayer-generate" >&2
    exit 1
fi

PROM_IMAGE="$(awk '/^  prometheus:/{p=1} p && /image:/{print $2; exit}' "$TEST_DIR/docker-compose.yml")"
[[ -n "$PROM_IMAGE" ]] || { echo "FAIL: no prometheus image in docker-compose.yml" >&2; exit 1; }

echo "Test 1: one rule file per demo spec, each accepted by promtool"
if generate_rules; then
    pass "generate_rules exits 0 over $SPECS_DIR"
else
    fail "generate_rules failed over $SPECS_DIR"
fi
spec_count=0
for spec in "$SPECS_DIR"/*.yaml; do
    spec_count=$((spec_count + 1))
    name="$(basename "$spec" .yaml)"
    if [[ -s "$GENERATED_RULES_DIR/$name.yaml" ]]; then
        pass "$name: rule file written"
    else
        fail "$name: no rule file"
    fi
done
(( spec_count > 0 )) || fail "no specs found in $SPECS_DIR"
# sh -c so the container expands the glob; the host's paths differ.
if docker run --rm --entrypoint sh -v "$GENERATED_RULES_DIR:/rules:ro" \
        "$PROM_IMAGE" -c 'promtool check rules /rules/*.yaml' >"$WORK/promtool.log" 2>&1; then
    pass "promtool ($PROM_IMAGE) accepts every generated file"
else
    fail "promtool rejected generated rules: $(tail -5 "$WORK/promtool.log")"
fi

echo "Test 2: payment-api's availability budget is recorded"
budget_labels="$(uv run --quiet --no-project --with pyyaml python - "$GENERATED_RULES_DIR/payment-api.yaml" <<'PY'
import sys, yaml
doc = yaml.safe_load(open(sys.argv[1]))
for group in doc.get("groups", []):
    for rule in group.get("rules", []):
        if rule.get("record") == "slo:error_budget_remaining:ratio":
            labels = rule.get("labels", {})
            print(f'{labels.get("service")}/{labels.get("slo")}')
PY
)"
if grep -qxF "payment-api/availability" <<<"$budget_labels"; then
    pass "slo:error_budget_remaining:ratio{service=payment-api, slo=availability}"
else
    fail "no availability budget for payment-api (got: ${budget_labels:-none})"
fi

echo "Test 3: generate_rules fails on either kind of generate failure"
# Stubs for RUN_GENERATE, called as:
#   <stub> nthlayer-generate generate-recording-rules <spec> --output <file>
cat > "$WORK/generate-exits-1" <<'SH'
#!/usr/bin/env bash
# Writes a non-empty rule file, then exits 1.
echo "groups: []" > "$5"
exit 1
SH
cat > "$WORK/generate-writes-nothing" <<'SH'
#!/usr/bin/env bash
# Exits 0 without writing the output file.
exit 0
SH
chmod +x "$WORK/generate-exits-1" "$WORK/generate-writes-nothing"
saved_run_generate="$RUN_GENERATE"
RUN_GENERATE="$WORK/generate-exits-1"
if generate_rules 2>/dev/null; then
    fail "generate_rules exited 0 although generate exited 1"
else
    pass "generate_rules exits non-zero when generate exits 1 (file written)"
fi
RUN_GENERATE="$WORK/generate-writes-nothing"
if generate_rules 2>/dev/null; then
    fail "generate_rules exited 0 although generate wrote no rules"
else
    pass "generate_rules exits non-zero when generate writes no rules"
fi
RUN_GENERATE="$saved_run_generate"
# Back to real rules for the tests that follow.
generate_rules >/dev/null 2>&1 || fail "generate_rules failed restoring real rules"

echo "Test 4: an empty specs directory fails generate_rules"
saved_specs_dir="$SPECS_DIR"
SPECS_DIR="$WORK/no-specs"
mkdir -p "$SPECS_DIR"
if generate_rules 2>/dev/null; then
    fail "generate_rules exited 0 with no specs"
else
    pass "generate_rules exits non-zero with no specs"
fi
SPECS_DIR="$saved_specs_dir"

echo "Test 5: a stale rule file is removed"
echo "groups: []" > "$GENERATED_RULES_DIR/gone-service.yaml"
generate_rules >/dev/null 2>&1
if [[ -e "$GENERATED_RULES_DIR/gone-service.yaml" ]]; then
    fail "stale gone-service.yaml survived generate_rules"
else
    pass "stale gone-service.yaml removed"
fi

PROMETHEUS_URL="http://localhost:$PROM_PORT"
GENERATED_RULES_WAIT=20
prom_ready() {
    local i
    for i in $(seq 1 30); do
        curl -sf "$PROMETHEUS_URL/-/ready" >/dev/null 2>&1 && return 0
        sleep 1
    done
    return 1
}

echo "Test 6: Prometheus loads every generated file through the compose mount"
# The bring-up cmd_start runs; it, not this test, must point the mount.
unset NTHLAYER_GENERATED_RULES_DIR
if COMPOSE_PROJECT_NAME="$PROJECT" NTHLAYER_TEST_PROMETHEUS_PORT="$PROM_PORT" \
        start_docker_stack --force-recreate prometheus >/dev/null 2>&1 && prom_ready; then
    if wait_generated_rules_loaded; then
        pass "wait_generated_rules_loaded returns 0"
    else
        fail "wait_generated_rules_loaded failed with the mount set"
    fi
    loaded="$(loaded_generated_rules | awk '{print $1}')"
    for f in "$GENERATED_RULES_DIR"/*.yaml; do
        b="$(basename "$f")"
        if grep -qxF "$b" <<<"$loaded"; then
            pass "Prometheus loaded $b"
        else
            fail "Prometheus did not load $b"
        fi
    done
else
    fail "Prometheus did not start under compose project $PROJECT"
fi

echo "Test 6b: the scrape-target check reads the real Prometheus's targets"
# Only Prometheus is up in this project, so its otel-collector target (a
# compose service) cannot be scraped: it is listed as down or not yet
# scraped, and the wait fails [opensrm-adza]. The fake-service targets are
# the host's, so a running demo may have them up; they are not asserted.
# Polled: just after Test 6's /-/reload, Prometheus briefly reports no
# active target at all (which the check rightly reads as not ready).
otel_url="http://otel-collector:8889/metrics"
# Sets down, which the failure message below reports.
listed_otel() {
    down="$(down_scrape_targets)" \
        && grep -qxF "otel-collector $otel_url" <<<"$(awk '{print $1, $2}' <<<"$down")"
}
for _ in $(seq 1 20); do listed_otel && break; sleep 1; done
if listed_otel; then
    pass "down_scrape_targets lists otel-collector at $otel_url"
else
    fail "down_scrape_targets did not list otel-collector at $otel_url: '${down:-}'"
fi
# Every target the real Prometheus scrapes is one cmd_start brings up: a
# fake service's port on the host, or a compose service it starts. A job for
# anything else (the nthlayer-respond:8090 job adza removed) would hold the
# scrape wait down on every start. Read from the real targets, not the YAML.
want_hosts=""
for svc in "${DEMO_FAKE_SERVICES[@]}"; do want_hosts+=" host.docker.internal:${svc##*:}"; done
targets="$(curl -fsS "$PROMETHEUS_URL/api/v1/targets?state=active" \
    | jq -r '.data.activeTargets[] | .labels.job + " " + (.scrapeUrl | sub("^[a-z]+://"; "") | sub("/.*$"; ""))')" || targets=""
unexpected=""
seen_hosts=""
while read -r job addr; do
    [[ -n "$addr" ]] || continue
    if [[ " $want_hosts " == *" $addr "* ]]; then
        seen_hosts+=" $addr"
    elif [[ " ${DEMO_STACK_SERVICES[*]} " == *" ${addr%%:*} "* ]]; then
        :
    else
        unexpected+=" $job=$addr"
    fi
done <<<"$targets"
if [[ -n "$targets" && -z "$unexpected" ]]; then
    pass "every scrape target is a fake service or a compose service cmd_start starts"
else
    fail "scrape targets cmd_start never starts:${unexpected:- (no targets read)}"
fi
missing=""
for h in $want_hosts; do [[ " $seen_hosts " == *" $h "* ]] || missing+=" $h"; done
if [[ -z "$missing" ]]; then
    pass "every fake service cmd_start starts is scraped"
else
    fail "fake services not scraped:$missing"
fi
if SCRAPE_TARGETS_WAIT=5 wait_scrape_targets_up 2>/dev/null; then
    fail "wait_scrape_targets_up returned 0 with otel-collector not running"
else
    pass "wait_scrape_targets_up fails with otel-collector not running"
fi

echo "Test 7: without the mount, the load check fails"
# test/docker-compose.yml on its own, as the integration harnesses run it.
if NTHLAYER_TEST_PROMETHEUS_PORT="$PROM_PORT" docker compose -p "$PROJECT" \
        -f "$TEST_DIR/docker-compose.yml" up -d --force-recreate prometheus >/dev/null 2>&1 \
        && prom_ready; then
    if wait_generated_rules_loaded 2>/dev/null; then
        fail "wait_generated_rules_loaded returned 0 with nothing mounted"
    else
        pass "wait_generated_rules_loaded fails when the rules are not mounted"
    fi
else
    fail "Prometheus did not start under compose project $PROJECT"
fi

echo "Test 8: cmd_start points docker compose's mount at the generated rules"
mkdir -p "$WORK/bin" "$WORK/start-out"
for d in nthlayer-core nthlayer-workers nthlayer-bench nthlayer-common nthlayer-generate; do
    mkdir -p "$WORK/workspace/$d"
done
cat > "$WORK/bin/docker" <<'SH'
#!/usr/bin/env bash
# Records what cmd_start's docker call was given, then fails the start.
printf 'MOUNT=%s\n' "${NTHLAYER_GENERATED_RULES_DIR-<unset>}" >> "$DOCKER_STUB_LOG"
printf 'ARGS=%s\n' "$*" >> "$DOCKER_STUB_LOG"
# How many rule files the mount holds when docker is called: cmd_start
# generates them before Prometheus starts.
n=0
for f in "${NTHLAYER_GENERATED_RULES_DIR:-/nonexistent}"/*.yaml; do [[ -e "$f" ]] && n=$((n + 1)); done
printf 'RULE_FILES=%s\n' "$n" >> "$DOCKER_STUB_LOG"
exit 1
SH
cat > "$WORK/bin/generate" <<'SH'
#!/usr/bin/env bash
# RUN_GENERATE stub: writes a non-empty rule file to --output ($5).
echo "groups: []" > "$5"
SH
chmod +x "$WORK/bin/docker" "$WORK/bin/generate"
cat > "$WORK/start-harness.sh" <<SH
source "$FRONTDOOR/demo/demo.sh"
OUTPUT_DIR="$WORK/start-out"
GENERATED_RULES_DIR="\$OUTPUT_DIR/rules"
# cmd_start's preflight wants the sibling component directories; CI checks
# out only generate and common, so give it a workspace of empty ones. The
# docker stub stops the start before anything would run from them.
WORKSPACE_ROOT="$WORK/workspace"
# Every path set from OUTPUT_DIR at source time, so a running demo's pid
# files are not read as this start's.
STATE_DB="\$OUTPUT_DIR/three-tier.db"
CORE_PID_FILE="\$OUTPUT_DIR/core.pid"
WORKERS_PID_FILE="\$OUTPUT_DIR/workers.pid"
RUN_GENERATE="$WORK/bin/generate"
CORE_PORT=1
# Port 3000's state is not this test's: test_demo_live_view.sh covers the
# Grafana port check, which would otherwise be docker's first call here.
grafana_port_taken() { return 1; }
cmd_start
SH
unset NTHLAYER_GENERATED_RULES_DIR
start_rc=0
env -u NTHLAYER_GENERATED_RULES_DIR PATH="$WORK/bin:$PATH" DOCKER_STUB_LOG="$WORK/docker.log" \
    bash "$WORK/start-harness.sh" >"$WORK/start.out" 2>&1 || start_rc=$?
if [[ $start_rc -ne 0 ]]; then
    pass "cmd_start stops when docker compose fails (exit $start_rc)"
else
    fail "cmd_start exited 0 although docker compose failed"
fi
mount_seen="$(sed -n 's/^MOUNT=//p' "$WORK/docker.log" 2>/dev/null | head -1)"
args_seen="$(sed -n 's/^ARGS=//p' "$WORK/docker.log" 2>/dev/null | head -1)"
if [[ "$mount_seen" == "$WORK/start-out/rules" ]]; then
    pass "docker compose got NTHLAYER_GENERATED_RULES_DIR=$mount_seen"
else
    fail "docker compose got NTHLAYER_GENERATED_RULES_DIR='${mount_seen:-<no docker call>}', want $WORK/start-out/rules (see $WORK/start.out)"
    tail -5 "$WORK/start.out" >&2
fi
files_seen="$(sed -n 's/^RULE_FILES=//p' "$WORK/docker.log" 2>/dev/null | head -1)"
spec_files=("$SPECS_DIR"/*.yaml)
if [[ "${files_seen:-0}" -eq ${#spec_files[@]} ]]; then
    pass "the mount held ${files_seen} rule files (one per spec) when docker was called"
else
    fail "the mount held '${files_seen:-<no docker call>}' rule files when docker was called, want ${#spec_files[@]}"
fi
if [[ " $args_seen " == *" compose "*" up "*" prometheus "* ]]; then
    pass "the call was docker compose ... up ... prometheus"
else
    fail "unexpected docker call: '${args_seen:-<none>}'"
fi

echo ""
echo "Passed: $pass_count  Failed: $fail_count"
(( fail_count == 0 ))
