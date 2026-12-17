#!/usr/bin/env bash
# test_demo_scrape_targets.sh — demo.sh start fails while a scrape target is
# down [opensrm-adza].
#
# Rehearsal 2026-12-16 on a Linux host: start printed "Infrastructure ready"
# while all eight fake-service targets were down in Prometheus (a host
# firewall dropped scrapes from the compose network), so every SLO read
# NO_DATA for the whole scenario with no error.
#
# A stub Prometheus serves GET /api/v1/targets from a file the test rewrites.
# Its bodies follow the Prometheus HTTP API's documented response
# (https://prometheus.io/docs/prometheus/latest/querying/api/#targets):
# {"status": "success", "data": {"activeTargets": [...], ...}}, each target
# with labels.job, scrapeUrl, lastError and health, which is "up", "down"
# or "unknown". test_demo_generate.sh checks the same functions against the
# pinned real Prometheus.
#
#   1. Every target up: down_scrape_targets prints nothing, and
#      wait_scrape_targets_up returns 0.
#   2. A down and an unknown target: each is listed (job, scrapeUrl), the up
#      one is not, and the wait fails.
#   3. No active target yet: one "(no active scrape target)" line, and the
#      wait fails rather than passing on an empty list.
#   4. A body that is not JSON, and a Prometheus that does not answer: the
#      query fails, and so does the wait.
#   5. A target that comes up during the wait: the wait returns 0.
#   6. cmd_start with a target down exits non-zero before it starts core
#      (with its slow steps stubbed out), having brought up exactly
#      DEMO_STACK_SERVICES and a fake service on every DEMO_FAKE_SERVICES port.
#
# Needs: bash, curl, jq, python3. No Docker.

set -euo pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

WORK="$(mktemp -d)"
STUB_PID=""
cleanup() {
    [[ -n "$STUB_PID" ]] && kill "$STUB_PID" 2>/dev/null || true
    local f pid
    for f in "$WORK"/start-out/*.pid; do
        [[ -f "$f" ]] || continue
        pid="$(cat "$f" 2>/dev/null || true)"
        [[ -n "$pid" ]] && kill "$pid" 2>/dev/null || true
    done
    rm -rf "$WORK"
}
trap cleanup EXIT

# A Prometheus stub: /api/v1/targets serves $WORK/targets.json as it is at
# each request (so the test can change it mid-wait); /-/ready answers 200.
cat > "$WORK/stub.py" <<'PY'
import http.server, pathlib, sys

body_file = pathlib.Path(sys.argv[1])

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/v1/targets"):
            body = body_file.read_bytes()
        elif self.path == "/-/ready":
            body = b"Prometheus Server is Ready.\n"
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

srv = http.server.HTTPServer(("127.0.0.1", 0), H)
print(srv.server_address[1], flush=True)
srv.serve_forever()
PY

# One documented target object; health and lastError vary per case.
target() {  # job port health lastError
    printf '{"discoveredLabels":{"__address__":"host.docker.internal:%s","job":"%s"},' "$2" "$1"
    printf '"labels":{"instance":"%s","job":"%s"},"scrapePool":"%s",' "$2" "$1" "$1"
    printf '"scrapeUrl":"http://host.docker.internal:%s/metrics",' "$2"
    printf '"globalUrl":"http://host.docker.internal:%s/metrics","lastError":"%s",' "$2" "$4"
    printf '"lastScrape":"2026-12-17T10:00:00.000Z","lastScrapeDuration":0.003,'
    printf '"health":"%s","scrapeInterval":"5s","scrapeTimeout":"5s"}' "$3"
}
serve() {  # target objects...
    local IFS=,
    printf '{"status":"success","data":{"activeTargets":[%s],"droppedTargets":[]}}' "$*" \
        > "$WORK/targets.json"
}

serve "$(target fake-services 8001 up "")"
python3 "$WORK/stub.py" "$WORK/targets.json" > "$WORK/stub.port" &
STUB_PID=$!
for _ in $(seq 50); do [[ -s "$WORK/stub.port" ]] && break; sleep 0.1; done
STUB_URL="http://127.0.0.1:$(cat "$WORK/stub.port")"

# Every case runs in a subshell that sources demo.sh and points it at the stub.
in_demo() {  # body...
    (
        # shellcheck disable=SC1091
        source "$FRONTDOOR/demo/demo.sh"
        PROMETHEUS_URL="$STUB_URL"
        SCRAPE_TARGETS_WAIT="${SCRAPE_TARGETS_WAIT:-1}"
        eval "$*"
    )
}
# The first two fields of each line down_scrape_targets prints.
listed() { in_demo down_scrape_targets | awk '{print $1, $2}'; }

echo "Test 1: every target up"
serve "$(target fake-services 8001 up "")" "$(target otel-collector 8889 up "")"
if out="$(in_demo down_scrape_targets)" && [[ -z "$out" ]]; then
    pass "down_scrape_targets lists nothing"
else
    fail "down_scrape_targets printed '$out' with every target up"
fi
if in_demo wait_scrape_targets_up 2>/dev/null; then
    pass "wait_scrape_targets_up returns 0"
else
    fail "wait_scrape_targets_up failed with every target up"
fi

echo "Test 2: a down and an unknown target"
serve "$(target fake-services 8001 up "")" \
      "$(target fake-services 8002 down 'Get \"http://host.docker.internal:8002/metrics\": context deadline exceeded')" \
      "$(target otel-collector 8889 unknown "")"
want="fake-services http://host.docker.internal:8002/metrics
otel-collector http://host.docker.internal:8889/metrics"
got="$(listed)"
if [[ "$got" == "$want" ]]; then
    pass "the down and the unknown target are listed, the up one is not"
else
    fail "listed '$got', want '$want'"
fi
if in_demo wait_scrape_targets_up 2>/dev/null; then
    fail "wait_scrape_targets_up returned 0 with a target down"
else
    pass "wait_scrape_targets_up fails with a target down"
fi

echo "Test 3: no active target yet"
serve
got="$(in_demo down_scrape_targets)"
if [[ "$got" == "(no active scrape target)" ]]; then
    pass "an empty target list is reported, not read as all up"
else
    fail "down_scrape_targets printed '$got' for an empty target list"
fi
if in_demo wait_scrape_targets_up 2>/dev/null; then
    fail "wait_scrape_targets_up returned 0 with no target"
else
    pass "wait_scrape_targets_up fails with no target"
fi

echo "Test 4: an unreadable answer, and no Prometheus"
printf 'not json' > "$WORK/targets.json"
if in_demo down_scrape_targets >/dev/null 2>&1; then
    fail "down_scrape_targets succeeded on a body that is not JSON"
else
    pass "down_scrape_targets fails on a body that is not JSON"
fi
if in_demo wait_scrape_targets_up 2>/dev/null; then
    fail "wait_scrape_targets_up returned 0 on a body that is not JSON"
else
    pass "wait_scrape_targets_up fails on a body that is not JSON"
fi
# A port nothing listens on: bind one, read its number, release it.
dead_port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
if in_demo "PROMETHEUS_URL=http://127.0.0.1:$dead_port; down_scrape_targets" >/dev/null 2>&1; then
    fail "down_scrape_targets succeeded with no Prometheus"
else
    pass "down_scrape_targets fails with no Prometheus"
fi
if in_demo "PROMETHEUS_URL=http://127.0.0.1:$dead_port; wait_scrape_targets_up" 2>/dev/null; then
    fail "wait_scrape_targets_up returned 0 with no Prometheus"
else
    pass "wait_scrape_targets_up fails with no Prometheus"
fi

echo "Test 5: a target that comes up during the wait"
serve "$(target fake-services 8001 unknown "")"
( sleep 2; serve "$(target fake-services 8001 up "")" ) &
flip=$!
if SCRAPE_TARGETS_WAIT=15 in_demo wait_scrape_targets_up 2>/dev/null; then
    pass "wait_scrape_targets_up returns 0 once the target is up"
else
    fail "wait_scrape_targets_up failed although the target came up"
fi
wait "$flip"

echo "Test 5b: a SCRAPE_TARGETS_WAIT that is not whole seconds fails cleanly"
# Every target up, so only the validation can fail the wait. "08" is the
# octal trap: 10# reads it as eight seconds, so it must pass. An empty value
# is the default (${SCRAPE_TARGETS_WAIT:-30}), as for GRAFANA_WAIT.
serve "$(target fake-services 8001 up "")"
for bad in 30s abc -3; do
    rc=0
    in_demo "SCRAPE_TARGETS_WAIT='$bad'; wait_scrape_targets_up || echo handled >'$WORK/handled'" 2>/dev/null || rc=$?
    if [[ -f "$WORK/handled" && $rc -eq 0 ]]; then
        pass "SCRAPE_TARGETS_WAIT='$bad' refused, returned to the caller"
    else
        fail "SCRAPE_TARGETS_WAIT='$bad' was not refused cleanly (rc=$rc)"
    fi
    rm -f "$WORK/handled"
done
if in_demo "SCRAPE_TARGETS_WAIT=08; wait_scrape_targets_up" 2>/dev/null; then
    pass "SCRAPE_TARGETS_WAIT=08 is read as eight seconds"
else
    fail "SCRAPE_TARGETS_WAIT=08 failed with every target up"
fi

echo "Test 6: cmd_start stops before core while a target is down"
serve "$(target fake-services 8001 down 'connection refused')"
mkdir -p "$WORK/start-out" "$WORK/bin"
for d in nthlayer-core nthlayer-workers nthlayer-bench nthlayer-common nthlayer-generate; do
    mkdir -p "$WORK/workspace/$d"
done
# RUN_FAKE stand-in: answers the environment probe, and stays up as a
# "service" until the cleanup kills it.
cat > "$WORK/bin/fake" <<SH
#!/usr/bin/env bash
[[ "\${1:-}" == python && "\${2:-}" == -c ]] && exit 0
# A fake service: record the port it was started on.
while [[ \$# -gt 0 ]]; do [[ "\$1" == --port ]] && echo "\$2" >> "$WORK/fake-ports"; shift; done
exec sleep 300
SH
# RUN_CORE stand-in: records that core was started.
cat > "$WORK/bin/core" <<SH
#!/usr/bin/env bash
touch "$WORK/core-started"
exec sleep 300
SH
chmod +x "$WORK/bin/fake" "$WORK/bin/core"
start_rc=0
in_demo "
OUTPUT_DIR='$WORK/start-out'
WORKSPACE_ROOT='$WORK/workspace'
STATE_DB=\"\$OUTPUT_DIR/three-tier.db\"
CORE_PID_FILE=\"\$OUTPUT_DIR/core.pid\"
WORKERS_PID_FILE=\"\$OUTPUT_DIR/workers.pid\"
CORE_PORT=1
RUN_FAKE='$WORK/bin/fake'
RUN_CORE='$WORK/bin/core'
grafana_port_taken() { return 1; }
generate_rules() { mkdir -p \"\$GENERATED_RULES_DIR\"; }
generate_dashboards() { mkdir -p \"\$GENERATED_DASHBOARDS_DIR\"; }
load_generated_dashboards() { :; }
start_docker_stack() { printf '%s\\n' \"\$@\" > '$WORK/stack-services'; }
wait_generated_rules_loaded() { :; }
loaded_generated_rules() { :; }
wait_grafana_ready() { :; }
cmd_start
" >"$WORK/start.out" 2>&1 || start_rc=$?
if [[ $start_rc -ne 0 ]]; then
    pass "cmd_start exits non-zero (exit $start_rc)"
else
    fail "cmd_start exited 0 with a scrape target down (see $WORK/start.out)"
fi
if [[ -e "$WORK/core-started" ]]; then
    fail "cmd_start started core with a scrape target down"
else
    pass "cmd_start did not start core"
fi
# What cmd_start started is what demo.sh says it starts: test_demo_generate.sh
# checks those lists against the targets the real Prometheus scrapes.
want_stack="$(in_demo 'printf "%s\n" "${DEMO_STACK_SERVICES[@]}"')"
got_stack="$(cat "$WORK/stack-services" 2>/dev/null || true)"
if [[ -n "$want_stack" && "$got_stack" == "$want_stack" ]]; then
    pass "cmd_start brought up exactly DEMO_STACK_SERVICES"
else
    fail "cmd_start brought up '$got_stack', want '$want_stack'"
fi
want_ports="$(in_demo 'for s in "${DEMO_FAKE_SERVICES[@]}"; do echo "${s##*:}"; done' | sort)"
got_ports="$(sort "$WORK/fake-ports" 2>/dev/null || true)"
if [[ -n "$want_ports" && "$got_ports" == "$want_ports" ]]; then
    pass "cmd_start started a fake service on every DEMO_FAKE_SERVICES port"
else
    fail "fake services started on '$(echo $got_ports)', want '$(echo $want_ports)'"
fi

echo
echo "Summary: $pass_count passed, $fail_count failed"
[[ $fail_count -eq 0 ]]
