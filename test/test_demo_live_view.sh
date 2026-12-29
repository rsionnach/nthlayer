#!/usr/bin/env bash
# test_demo_live_view.sh — `demo.sh demo` shows the running demo through
# NthLayer's own interfaces [opensrm-a5dh].
#
# The live view is nthlayer-bench against the demo core, plus the Prometheus
# and Grafana the stack runs (Rob, 2026-12-16). It used to open
# nthlayer-site's walkthrough, which is example data, not the running demo.
# Expectations are read from the components, not from demo.sh:
#
# In the order they run:
#
#   1. nthlayer-bench's CLI (src/nthlayer_bench/cli.py) defines --core-url
#      and --operator, the flags demo.sh passes it.
#   2. cmd_start's docker compose call brings Grafana up (PATH docker stub).
#   3. wait_grafana_ready polls /api/health on the port test/docker-compose.yml
#      publishes for its grafana service, returns 0 when it answers, and fails
#      within GRAFANA_WAIT when it never does.
#   4. cmd_demo asks core for the health route core registers
#      (../nthlayer-core/src/nthlayer_core/server.py), refuses (exit 1) when
#      core does not answer, and opens and runs nothing.
#   5. With no terminal, cmd_demo opens Grafana, and the Prometheus graph of
#      the error-budget series nthlayer-common names (manifest/slo_series.py
#      ERROR_BUDGET_REMAINING, the series generate's recording rules write and
#      observe reads), and does not start bench (a TUI needs a terminal). It
#      prints the command to run in one, which a shell reads back as the
#      argv Test 6 wants, a name with a space included.
#   6. In a terminal (script(1) gives it one), cmd_demo runs the console
#      script nthlayer-bench declares (../nthlayer-bench/pyproject.toml)
#      against the demo core, and bench's exit status is cmd_demo's. It names
#      the operator: the demo core has no tokens, and there the Bench takes an
#      approve or a reject only from a name other than its default label
#      (sre/operator_check.py). The name is the variable the Bench itself reads
#      (sre/operator_identity.py), else the login name; a blank variable is
#      unset, as it is to the Bench [opensrm-b0pd0].
#   7. open_url uses xdg-open when it exists, not open (on Linux `open` can
#      be openvt).
#   8. teardown stops a verdict-feed sidecar and HTTP server left by a start
#      from before a5dh, whose PID files demo-output/ held.
#   9. An opener that does not return (xdg-open's generic mode runs the
#      browser in the foreground) does not hold bench back.
#  10. grafana_port_taken: a listener on GRAFANA_PORT, on 127.0.0.1 or on ::1
#      alone, is taken; a free port is not; the stack's own Grafana (docker
#      compose ps -q grafana) is not.
#  11. cmd_start refuses a taken Grafana port before docker compose up.
#  12. wait_grafana_ready refuses a GRAFANA_WAIT that is not whole seconds.
#
# No Docker, no network: curl, docker, xdg-open, open and bench are stubs.
# Needs ../nthlayer-bench, ../nthlayer-common and ../nthlayer-core (CI
# sparse-checks-out the files read), python3 3.11+ (tomllib), script(1) and
# an IPv6 loopback.

set -euo pipefail
# compose's Grafana port and demo.sh's both follow this variable; the
# expectations below are the defaults, so a value left in the caller's shell
# (from test_demo_dashboards.sh, say) must not reach either.
unset NTHLAYER_TEST_GRAFANA_PORT
# Test 6 sets the operator's name itself.
unset NTHLAYER_OPERATOR

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTDOOR="$(cd "$TEST_DIR/.." && pwd)"
WORKSPACE="$(cd "$FRONTDOOR/.." && pwd)"
BENCH_DIR="$WORKSPACE/nthlayer-bench"
BENCH_IDENTITY="$BENCH_DIR/src/nthlayer_bench/sre/operator_identity.py"
SLO_SERIES="$WORKSPACE/nthlayer-common/src/nthlayer_common/manifest/slo_series.py"
CORE_SERVER="$WORKSPACE/nthlayer-core/src/nthlayer_core/server.py"

pass_count=0
fail_count=0
pass() { echo "  PASS: $1"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $1"; fail_count=$((fail_count + 1)); }

for f in "$BENCH_DIR/pyproject.toml" "$BENCH_DIR/src/nthlayer_bench/cli.py" "$BENCH_IDENTITY" "$SLO_SERIES" "$CORE_SERVER"; do
    [[ -f "$f" ]] || { echo "FAIL: $f not found (the expectations are read from it)" >&2; exit 1; }
done
command -v script >/dev/null || { echo "FAIL: script(1) not found" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/out"

# --- expectations, read from the components --------------------------------
BENCH_SCRIPT="$(python3 - "$BENCH_DIR/pyproject.toml" <<'PY'
import sys, tomllib
scripts = tomllib.load(open(sys.argv[1], "rb"))["project"]["scripts"]
print(next(name for name, target in scripts.items() if target == "nthlayer_bench.cli:main"))
PY
)"
# The variable the Bench takes the operator's name from, and the label it uses
# with no name, which may not approve or reject.
read -r OPERATOR_ENV DEFAULT_OPERATOR < <(python3 - "$BENCH_IDENTITY" <<'PY'
import ast, sys
names = {node.targets[0].id: node.value.value for node in ast.parse(open(sys.argv[1]).read()).body
         if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)}
print(names["OPERATOR_ENV"], names["DEFAULT_OPERATOR"])
PY
) || true
BUDGET_SERIES="$(python3 - "$SLO_SERIES" <<'PY'
import ast, sys
tree = ast.parse(open(sys.argv[1]).read())
for node in tree.body:
    if isinstance(node, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "ERROR_BUDGET_REMAINING" for t in node.targets
    ):
        print(node.value.args[0].value)
        break
PY
)"
# The path core routes to its health handler: Route("<path>", health, ...).
CORE_HEALTH_PATH="$(python3 - "$CORE_SERVER" <<'PY'
import ast, sys
for node in ast.walk(ast.parse(open(sys.argv[1]).read())):
    if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Route"
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Name)
            and node.args[1].id == "health"):
        print(node.args[0].value)
        break
PY
)"
# The host side of the grafana service's port mapping, "HOST:3000". HOST may
# be compose interpolation, "${VAR:-DEFAULT}" (the variable lets tests run a
# second Grafana beside the demo, opensrm-ama5). This harness does not set
# it, so compose publishes DEFAULT, and that is the expectation.
GRAFANA_PORT="$(python3 - "$TEST_DIR/docker-compose.yml" <<'PY'
import sys
lines = open(sys.argv[1]).read().splitlines()
start = lines.index("  grafana:")
in_ports = False
for line in lines[start + 1:]:
    if line.startswith("  ") and not line.startswith("   "):
        break  # the next service
    stripped = line.strip()
    if stripped == "ports:":
        in_ports = True
        continue
    if in_ports and stripped.startswith("- "):
        host = stripped[2:].strip().strip('"').rsplit(":", 1)[0]
        if host.startswith("${") and host.endswith("}") and ":-" in host:
            host = host[2:-1].split(":-", 1)[1]
        if host.isdigit():
            print(host)
        break
PY
)"
[[ -n "$BENCH_SCRIPT" && -n "${OPERATOR_ENV:-}" && -n "${DEFAULT_OPERATOR:-}" && -n "$BUDGET_SERIES" && -n "$GRAFANA_PORT" && -n "$CORE_HEALTH_PATH" ]] \
    || { echo "FAIL: could not read an expectation (bench='$BENCH_SCRIPT' operator='${OPERATOR_ENV:-}' '${DEFAULT_OPERATOR:-}' series='$BUDGET_SERIES' port='$GRAFANA_PORT' health='$CORE_HEALTH_PATH')" >&2; exit 1; }

# --- stubs ------------------------------------------------------------------
cat > "$WORK/bin/curl" <<'SH'
#!/usr/bin/env bash
# Answers when CURL_OK=1; records each URL asked for.
for a in "$@"; do [[ "$a" == http* ]] && echo "$a" >> "$STUB_LOG.curl"; done
[[ "${CURL_OK:-0}" == 1 ]]
SH
cat > "$WORK/bin/xdg-open" <<'SH'
#!/usr/bin/env bash
echo "$1" >> "$STUB_LOG.xdg-open"
# XDG_BLOCK=N: stay in the foreground N seconds, as xdg-open's generic mode
# does while the browser it launched runs.
if [[ "${XDG_BLOCK:-0}" != 0 ]]; then
    sleep "$XDG_BLOCK" & echo $! >> "$STUB_LOG.block-pids"
    wait
fi
SH
cat > "$WORK/bin/open" <<'SH'
#!/usr/bin/env bash
echo "$1" >> "$STUB_LOG.open"
SH
cat > "$WORK/bin/bench" <<'SH'
#!/usr/bin/env bash
# RUN_BENCH stub: records its argv (one per line), exits BENCH_RC.
printf '%s\n' "$@" > "$STUB_LOG.bench"
exit "${BENCH_RC:-0}"
SH
cat > "$WORK/bin/docker" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG.docker"
# `compose ... ps -q grafana`: print DOCKER_PS (a container id, or nothing).
if [[ " $* " == *" ps "* ]]; then
    [[ -n "${DOCKER_PS:-}" ]] && echo "$DOCKER_PS"
    exit 0
fi
exit "${DOCKER_RC:-1}"
SH
cat > "$WORK/bin/generate" <<'SH'
#!/usr/bin/env bash
echo "groups: []" > "$5"
SH
chmod +x "$WORK/bin/"*

# A port nothing listens on, and a listener to take one.
free_port() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
# listen_on <port> [host]: background listener on host (127.0.0.1, or ::1
# alone, with IPV6_V6ONLY); sets listener_pid.
listen_on() {
    local host="${2:-127.0.0.1}"
    python3 -c '
import socket, sys, time
host, port = sys.argv[1], int(sys.argv[2])
s = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
if ":" in host:
    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
s.bind((host, port)); s.listen(); time.sleep(120)' "$host" "$1" &
    listener_pid=$!
    for _ in $(seq 50); do (exec 3<>"/dev/tcp/$host/$1") 2>/dev/null && return 0; sleep 0.1; done
    return 1
}
# wait_lines <file> <n>: the detached opener writes after cmd_demo returns.
wait_lines() {
    for _ in $(seq 50); do
        [[ -e "$1" && $(wc -l < "$1") -ge $2 ]] && return 0
        sleep 0.1
    done
    return 1
}
# demo.sh fixes GRAFANA_URL from its own GRAFANA_PORT (3000) when it is
# sourced, so the harness's later GRAFANA_PORT reaches only what reads the
# port at call time: grafana_port_taken and cmd_start's check of it. Test 3
# and 5 check GRAFANA_URL against the compose file's port; Tests 10 and 11
# point the port probe at PROBE_PORT, a free port unless a test says
# otherwise.
DEFAULT_PROBE_PORT="$(free_port)"

# harness <name> <body>: a script that sources demo.sh with demo-owned paths
# in scratch and RUN_BENCH stubbed, then runs <body>.
harness() {
    cat > "$WORK/$1.sh" <<SH
source "$FRONTDOOR/demo/demo.sh"
OUTPUT_DIR="$WORK/out"
STATE_DB="\$OUTPUT_DIR/three-tier.db"
CORE_PID_FILE="\$OUTPUT_DIR/core.pid"
WORKERS_PID_FILE="\$OUTPUT_DIR/workers.pid"
GENERATED_RULES_DIR="\$OUTPUT_DIR/rules"
RUN_BENCH="$WORK/bin/bench"
RUN_GENERATE="$WORK/bin/generate"
GRAFANA_PORT="\${PROBE_PORT:-$DEFAULT_PROBE_PORT}"
$2
SH
}
# run <name> [env...]: run harness <name> with no terminal; sets rc.
run() {
    local name=$1; shift
    rm -f "$WORK/log".*
    rc=0
    env PATH="$WORK/bin:$PATH" STUB_LOG="$WORK/log" "$@" \
        bash "$WORK/$name.sh" </dev/null >"$WORK/$name.out" 2>&1 || rc=$?
}

echo "Test 1: nthlayer-bench's CLI defines the flags demo.sh passes it"
for flag in --core-url --operator; do
    if grep -q "add_argument(\"$flag\"" "$BENCH_DIR/src/nthlayer_bench/cli.py"; then
        pass "nthlayer-bench's CLI defines $flag"
    else
        fail "nthlayer-bench's CLI defines no $flag"
    fi
done

echo "Test 2: cmd_start's docker compose call brings Grafana up"
mkdir -p "$WORK/workspace"/{nthlayer-core,nthlayer-workers,nthlayer-bench,nthlayer-common,nthlayer-generate}
harness start "WORKSPACE_ROOT=\"$WORK/workspace\"; CORE_PORT=1; cmd_start"
run start
compose_up="$(grep -m1 ' up ' "$WORK/log.docker" 2>/dev/null || true)"
if [[ " $compose_up " == *" grafana "* ]]; then
    pass "docker compose up names grafana: $compose_up"
else
    fail "docker compose up without grafana: '${compose_up:-<no docker call>}' (see $WORK/start.out)"
fi

echo "Test 3: wait_grafana_ready polls the published Grafana port"
harness wait 'wait_grafana_ready'
run wait CURL_OK=1
if [[ $rc -eq 0 ]] && grep -qx "http://localhost:$GRAFANA_PORT/api/health" "$WORK/log.curl" 2>/dev/null; then
    pass "returns 0 once http://localhost:$GRAFANA_PORT/api/health answers"
else
    fail "rc=$rc, asked for: $(tr '\n' ' ' < "$WORK/log.curl" 2>/dev/null)"
fi
start_s=$(date +%s)
run wait CURL_OK=0 GRAFANA_WAIT=2
took=$(( $(date +%s) - start_s ))
if [[ $rc -ne 0 && $took -le 10 ]]; then
    pass "fails (rc=$rc) after ${took}s when Grafana never answers"
else
    fail "rc=$rc after ${took}s when Grafana never answers"
fi

echo "Test 4: cmd_demo asks core's health route, and refuses when core does not answer"
harness demo 'cmd_demo'
run demo CURL_OK=0
if [[ $rc -eq 1 && ! -e "$WORK/log.xdg-open" && ! -e "$WORK/log.bench" ]]; then
    pass "exit 1, nothing opened, bench not run"
else
    fail "rc=$rc opened=$(cat "$WORK/log.xdg-open" 2>/dev/null | tr '\n' ' ') bench=$([[ -e "$WORK/log.bench" ]] && echo ran || echo no)"
fi
asked=()
[[ -e "$WORK/log.curl" ]] && mapfile -t asked < "$WORK/log.curl"
if [[ "${asked[*]-}" == "http://localhost:8000$CORE_HEALTH_PATH" ]]; then
    pass "asked core for http://localhost:8000$CORE_HEALTH_PATH, the route core registers"
else
    fail "asked for '${asked[*]-<nothing>}', want http://localhost:8000$CORE_HEALTH_PATH"
fi

echo "Test 5: with no terminal, cmd_demo opens Grafana and the budget graph only"
run demo CURL_OK=1
opened=()
wait_lines "$WORK/log.xdg-open" 2 || true
[[ -e "$WORK/log.xdg-open" ]] && mapfile -t opened < "$WORK/log.xdg-open"
if [[ $rc -eq 0 ]]; then pass "exit 0"; else fail "rc=$rc (see $WORK/demo.out)"; fi
if [[ " ${opened[*]-} " == *" http://localhost:$GRAFANA_PORT "* ]]; then
    pass "opened Grafana at http://localhost:$GRAFANA_PORT"
else
    fail "did not open Grafana; opened: ${opened[*]-<nothing>}"
fi
graphed=""
for url in "${opened[@]-}"; do
    [[ "$url" == http://localhost:9090/* ]] || continue
    graphed="$(python3 -c 'import sys, urllib.parse as u; print(u.parse_qs(u.urlsplit(sys.argv[1]).query)["g0.expr"][0])' "$url")"
done
if [[ "$graphed" == "$BUDGET_SERIES" ]]; then
    pass "the Prometheus graph plots $BUDGET_SERIES"
else
    fail "the Prometheus graph plots '${graphed:-<none opened>}', want $BUDGET_SERIES"
fi
if [[ ! -e "$WORK/log.bench" ]]; then
    pass "bench not started without a terminal"
else
    fail "bench started without a terminal"
fi
# Paste what it printed into a shell: the stub then records the argv.
run demo CURL_OK=1 "$OPERATOR_ENV=Ada Lovelace"
printed="$(sed -n 's/.*run it in one: //p' "$WORK/demo.out")"
env PATH="$WORK/bin:$PATH" STUB_LOG="$WORK/log" bash -c "$printed" >/dev/null 2>&1 || true
want=("$BENCH_SCRIPT" --core-url http://localhost:8000 "--operator=Ada Lovelace")
if [[ -e "$WORK/log.bench" && "$(cat "$WORK/log.bench")" == "$(printf '%s\n' "${want[@]}")" ]]; then
    pass "the command it prints runs: $printed"
else
    fail "the command it prints, '$printed', gave bench '$(tr '\n' '|' < "$WORK/log.bench" 2>/dev/null)', want '$(printf '%s|' "${want[@]}")'"
fi

echo "Test 6: in a terminal, cmd_demo runs bench against the demo core"
login="$(id -un 2>/dev/null)" || login="uid-$(id -u)"
if [[ "$login" != "$DEFAULT_OPERATOR" ]]; then
    pass "the login name, $login, is not the Bench's default label"
else
    fail "run this as a user not called '$login': the Bench would refuse its a and x"
fi
# run_tty <exit status bench gives> [env...]: cmd_demo in a terminal; sets rc
# and argv, bench's.
run_tty() {
    local bench_rc=$1; shift
    rm -f "$WORK/log".*
    rc=0
    env "$@" PATH="$WORK/bin:$PATH" STUB_LOG="$WORK/log" CURL_OK=1 BENCH_RC="$bench_rc" \
        script -qec "bash $WORK/demo.sh" /dev/null >"$WORK/demo-tty.out" 2>&1 </dev/null || rc=$?
    argv=()
    [[ -e "$WORK/log.bench" ]] && mapfile -t argv < "$WORK/log.bench"
    return 0
}
# check_argv <case> <operator>: bench ran against the demo core as <operator>.
check_argv() {
    local got want
    got="$(printf '%s|' "${argv[@]-}")"
    want="$(printf '%s|' "$BENCH_SCRIPT" --core-url http://localhost:8000 "--operator=$2")"
    if [[ "$got" == "$want" ]]; then
        pass "$1: ran $got"
    else
        fail "$1: bench argv '$got', want '$want' (see $WORK/demo-tty.out)"
    fi
}
for want_rc in 0 3; do
    run_tty $want_rc
    check_argv "no name given" "$login"
    if [[ $rc -eq $want_rc ]]; then
        pass "cmd_demo exit $rc is bench's"
    else
        fail "cmd_demo exit $rc, bench exited $want_rc"
    fi
done
run_tty 0 "$OPERATOR_ENV=Ada Lovelace"
check_argv "$OPERATOR_ENV set" "Ada Lovelace"
# argparse takes a value that starts with a dash only after "=".
run_tty 0 "$OPERATOR_ENV=-ada"
check_argv "$OPERATOR_ENV with a dash" "-ada"
for blank in " " $'\t' $' \n'; do
    run_tty 0 "$OPERATOR_ENV=$blank"
    check_argv "$OPERATOR_ENV blank ($(printf '%q' "$blank"))" "$login"
done
# A container or a cron job often has no USER; the login name needs none.
run_tty 0 -u USER
check_argv "USER unset" "$login"
# A uid with no passwd entry (a container run with -u): id -un prints the uid
# and exits 1.
mkdir -p "$WORK/nameless"
cat > "$WORK/nameless/id" <<'SH'
#!/usr/bin/env bash
if [[ "$1" == -u ]]; then echo 54321; exit 0; fi
echo "id: cannot find name for user ID 54321" >&2
echo 54321
exit 1
SH
chmod +x "$WORK/nameless/id"
ln -s "$WORK/nameless/id" "$WORK/bin/id"
run_tty 0
rm "$WORK/bin/id"
check_argv "a user with no name" "uid-54321"

echo "Test 7: open_url prefers xdg-open to open"
harness openurl 'open_url http://example.invalid/x'
run openurl
wait_lines "$WORK/log.xdg-open" 1 || true
if [[ -e "$WORK/log.xdg-open" && ! -e "$WORK/log.open" ]]; then
    pass "xdg-open used, open not"
else
    fail "xdg-open=$([[ -e "$WORK/log.xdg-open" ]] && echo yes || echo no) open=$([[ -e "$WORK/log.open" ]] && echo yes || echo no)"
fi

echo "Test 8: teardown stops a legacy verdict-feed and HTTP server"
mkdir -p "$WORK/out"
sleep 300 & feed_pid=$!
sleep 300 & http_pid=$!
echo "$feed_pid" > "$WORK/out/verdict-feed.pid"
echo "$http_pid" > "$WORK/out/http-server.pid"
harness teardown 'cmd_teardown'
run teardown DOCKER_RC=0
for entry in "verdict-feed:$feed_pid" "http-server:$http_pid"; do
    pid=${entry#*:}
    if kill -0 "$pid" 2>/dev/null; then
        fail "${entry%%:*} (PID $pid) still running after teardown (rc=$rc, see $WORK/teardown.out)"
        kill "$pid" 2>/dev/null || true
    else
        pass "${entry%%:*} (PID $pid) stopped by teardown"
    fi
done
wait "$feed_pid" "$http_pid" 2>/dev/null || true

echo "Test 9: an opener that stays in the foreground does not hold bench back"
rm -f "$WORK/log".*
rc=0
start_s=$(date +%s)
env PATH="$WORK/bin:$PATH" STUB_LOG="$WORK/log" CURL_OK=1 XDG_BLOCK=60 \
    timeout 30 script -qec "bash $WORK/demo.sh" /dev/null >"$WORK/demo-block.out" 2>&1 </dev/null || rc=$?
took=$(( $(date +%s) - start_s ))
[[ -e "$WORK/log.block-pids" ]] && xargs kill < "$WORK/log.block-pids" 2>/dev/null || true
if [[ $rc -eq 0 && -e "$WORK/log.bench" && $took -lt 20 ]]; then
    pass "bench ran after ${took}s with the opener still open"
else
    fail "rc=$rc after ${took}s, bench $([[ -e "$WORK/log.bench" ]] && echo ran || echo 'did not run') (see $WORK/demo-block.out)"
fi

echo "Test 10: grafana_port_taken"
harness porttaken 'grafana_port_taken'
taken_port="$(free_port)"
listen_on "$taken_port" || fail "could not start a listener on $taken_port"
run porttaken PROBE_PORT="$taken_port"
if [[ $rc -eq 0 ]]; then pass "a listener on $taken_port is taken"; else fail "a listener on $taken_port reads as free (rc=$rc)"; fi
run porttaken PROBE_PORT="$taken_port" DOCKER_PS=abc123
if [[ $rc -ne 0 ]]; then pass "the stack's own Grafana does not count as taken"; else fail "the stack's own Grafana read as taken"; fi
kill "$listener_pid" 2>/dev/null; wait "$listener_pid" 2>/dev/null || true
run porttaken PROBE_PORT="$(free_port)"
if [[ $rc -ne 0 ]]; then pass "a free port is not taken"; else fail "a free port reads as taken"; fi
taken_port="$(free_port)"
listen_on "$taken_port" ::1 || fail "could not start a listener on [::1]:$taken_port"
run porttaken PROBE_PORT="$taken_port"
kill "$listener_pid" 2>/dev/null; wait "$listener_pid" 2>/dev/null || true
if [[ $rc -eq 0 ]]; then pass "a listener on ::1 alone is taken"; else fail "a listener on [::1]:$taken_port alone reads as free (rc=$rc)"; fi

echo "Test 11: cmd_start refuses a taken Grafana port before docker compose up"
taken_port="$(free_port)"
listen_on "$taken_port" || fail "could not start a listener on $taken_port"
run start PROBE_PORT="$taken_port"
kill "$listener_pid" 2>/dev/null; wait "$listener_pid" 2>/dev/null || true
if [[ $rc -ne 0 ]] && ! grep -q ' up ' "$WORK/log.docker" 2>/dev/null; then
    pass "start exited $rc with no docker compose up"
else
    fail "rc=$rc, docker calls: $(tr '\n' ';' < "$WORK/log.docker" 2>/dev/null)"
fi

echo "Test 12: wait_grafana_ready refuses a GRAFANA_WAIT that is not whole seconds"
# Refused means returned to the caller: a bash arithmetic error on the same
# value would end the whole script instead, so the caller's handler records it.
harness waitcaller "wait_grafana_ready || echo \$? > \"$WORK/handled\""
for bad in abc 1.5 -3; do
    rm -f "$WORK/handled"
    run waitcaller CURL_OK=0 GRAFANA_WAIT="$bad"
    handled="$(cat "$WORK/handled" 2>/dev/null || echo none)"
    if [[ "$handled" == 1 && ! -e "$WORK/log.curl" ]]; then
        pass "GRAFANA_WAIT=$bad refused (returned 1 to the caller) before polling"
    else
        fail "GRAFANA_WAIT=$bad: caller saw '$handled', rc=$rc, polled=$([[ -e "$WORK/log.curl" ]] && echo yes || echo no)"
    fi
done

echo ""
echo "Passed: $pass_count  Failed: $fail_count"
(( fail_count == 0 ))
