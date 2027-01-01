#!/usr/bin/env bash
# demo.sh — NthLayer ecosystem demo orchestrator
#
# Usage: ./demo/demo.sh {start|demo|scenario|reviewer|teardown}
#
# Three-tier rewrite (opensrm-saun.3): start launches nthlayer-core +
# nthlayer-workers rather than the deprecated nthlayer-* CLI components.
# scenario observes the worker pipeline via core's HTTP API while
# preserving the 8-step trigger-chain narrative operators learned from the
# legacy demo.
#
# Note: `set -euo pipefail` is in force. Risky pipelines (e.g. the deploy
# gate output read at Step 7) wrap themselves in `set +e` blocks where
# their non-zero exit is intentional.
set -euo pipefail

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

# BASH_SOURCE, not $0, so test/test_demo_scenario_exit.sh can source this file
# [opensrm-8lnu]. Foundational paths factored into _paths.sh so the test rig at
# test/test_demo_paths.sh (opensrm-oey5) can source them in isolation.
# Defines: DEMO_DIR, FRONTDOOR_ROOT, WORKSPACE_ROOT.
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_paths.sh"
TEST_DIR="$FRONTDOOR_ROOT/test"
OUTPUT_DIR="$FRONTDOOR_ROOT/demo-output"

SCENARIO_FILE="$DEMO_DIR/scenario-cascading-failure.yaml"
FAKE_SERVICE_SCRIPT="$TEST_DIR/fake-service.py"
SCENARIO_RUNNER="$DEMO_DIR/scenario-runner.py"
ASSERTIONS="$TEST_DIR/three_tier_assertions.py"
RENDER_EXPLANATION="$DEMO_DIR/render_explanation.py"

CORE_PORT="${CORE_PORT:-8000}"
CORE_URL="http://localhost:${CORE_PORT}"
PROMETHEUS_URL="http://localhost:9090"
# The host port test/docker-compose.yml publishes for its grafana service:
# both read NTHLAYER_TEST_GRAFANA_PORT, so a shell that still exports it (a
# test run beside the demo) moves them together, never apart.
GRAFANA_PORT="${NTHLAYER_TEST_GRAFANA_PORT:-3000}"
GRAFANA_URL="http://localhost:${GRAFANA_PORT}"
# learn writes an incident's retrospective once no case is open on it and
# nothing has joined its chain for this long (workers'
# --retrospective-quiet-minutes, default 10). Short, so it lands during the
# scenario after the presenter resolves the case [opensrm-478h].
RETRO_QUIET_MINUTES=1
SPECS_DIR="$DEMO_DIR/specs"

# Three-tier process directories (v1.5)
# Every `uv run` against a sibling is --frozen: it runs from the sibling's own
# uv.lock and never rewrites it. Without it, uv relocks whenever the lock is
# stale against the editable ../nthlayer-common (any common release), and the
# sibling's main checkout is left with a modified uv.lock that leaks into other
# lanes' gates [opensrm-rav4]. The editable common's code is read from its
# checkout, but every dependency version, common's own included, comes from the
# sibling's lock: a common release that adds a dependency shows up here as an
# ImportError until that sibling's lock is refreshed (by its own repo, not here).
RUN_CORE="uv run --frozen --directory $WORKSPACE_ROOT/nthlayer-core"
RUN_WORKERS="uv run --frozen --directory $WORKSPACE_ROOT/nthlayer-workers"
RUN_BENCH="uv run --frozen --directory $WORKSPACE_ROOT/nthlayer-bench"
# The demo's recording rules come from nthlayer-generate's own CLI, run over
# demo/specs at start [opensrm-oj7a]: observe reads the error budgets they
# record, and nothing else writes them.
RUN_GENERATE="uv run --frozen --directory $WORKSPACE_ROOT/nthlayer-generate"
# fake-service.py emits ai-gate events through nthlayer_common.telemetry,
# which needs the otel extra; prometheus-client is its own exporter.
RUN_FAKE="uv run --frozen --directory $WORKSPACE_ROOT/nthlayer-common --extra otel --with prometheus-client"
# The R5 gate replay (cmd_reviewer) emits through the same telemetry.
RUN_REVIEWER="uv run --frozen --directory $WORKSPACE_ROOT/nthlayer-common --extra otel"
# scenario-runner.py declares its own dependencies (pyyaml) in a PEP 723 block;
# the system python3 may not have them [opensrm-6qcb].
RUN_SCENARIO="uv run --quiet --script"

# Persistent state file paths under OUTPUT_DIR
STATE_DB="$OUTPUT_DIR/three-tier.db"
CORE_PID_FILE="$OUTPUT_DIR/core.pid"
WORKERS_PID_FILE="$OUTPUT_DIR/workers.pid"
# generate's rule files, one per spec; test/docker-compose.yml mounts this
# directory into Prometheus as /etc/prometheus/generated [opensrm-oj7a].
GENERATED_RULES_DIR="$OUTPUT_DIR/rules"
# What cmd_start brings up: the compose services, and the fake services
# ("name:type:port") on the host. Every target test/prometheus.yml scrapes is
# one of these, and every fake service is scraped, which
# test/test_demo_generate.sh checks against the real Prometheus: a job for
# anything else would never come up, and wait_scrape_targets_up would fail
# every start [opensrm-adza].
DEMO_STACK_SERVICES=(prometheus alertmanager otel-collector grafana)
DEMO_FAKE_SERVICES=(
    "fraud-detect:ai-gate:8001"
    "payment-api:api:8002"
    "checkout-svc:api:8003"
    "order-service:api:8004"
    "user-service:api:8005"
    "auth-service:api:8006"
    "stripe-api:api:8007"
    "analytics-api:api:8008"
)
# nthlayer-generate's dashboards for demo/specs, loaded into Grafana at start
# [opensrm-ama5]. Loading writes, so it uses Grafana's admin, which
# test/docker-compose.yml sets from the same variable.
GENERATED_DASHBOARDS_DIR="$OUTPUT_DIR/dashboards"
GRAFANA_ADMIN_PASSWORD="${NTHLAYER_GRAFANA_ADMIN_PASSWORD:-admin}"
PROMETHEUS_GENERATED_DIR="/etc/prometheus/generated"

# ---------------------------------------------------------------------------
# Styled output helpers (plain — no external dependencies)
# ---------------------------------------------------------------------------

info()    { echo "  ▸ $*"; }
success() { echo "  ✓ $*"; }
warn()    { echo "  ⚠ $*" >&2; }
error()   { echo "  ✗ $*" >&2; }

# Start-lock primitives (cleanup registry, atomic acquire, EXIT trap).
# Factored into _start_lock.sh so test/test_demo_start_lock.sh
# (opensrm-36es) can source them in isolation.
source "$DEMO_DIR/_start_lock.sh"
source "$DEMO_DIR/_scenario.sh"

detect_llm_model() {
    # Choose the workers' model: a named one, else by API key, else the stub.
    if [[ -n "${NTHLAYER_MODEL:-}" ]]; then
        success "NTHLAYER_MODEL set: ${NTHLAYER_MODEL}"
    elif [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
        # Left unset: nthlayer-common's own default is an Anthropic model.
        success "ANTHROPIC_API_KEY set — using nthlayer-common's default model"
    elif [[ -n "${OPENAI_API_KEY:-}" ]]; then
        export NTHLAYER_MODEL="openai/gpt-4o"
        success "OPENAI_API_KEY set — using default OpenAI model"
    else
        warn "No NTHLAYER_MODEL or LLM API key set."
        warn "Falling back to NTHLAYER_LLM_STUB=canned for deterministic local demo."
        warn "(Set ANTHROPIC_API_KEY or OPENAI_API_KEY for real LLM-driven agent verdicts.)"
        export NTHLAYER_LLM_STUB=canned
    fi
}

header() {
    local text="$*"
    local bar
    bar="$(printf '─%.0s' $(seq 1 $((${#text} + 4))))"
    echo ""
    echo "┌─${bar}─┐"
    echo "│  ${text}  │"
    echo "└─${bar}─┘"
    echo ""
}

# ---------------------------------------------------------------------------
# Pre-flight check
# ---------------------------------------------------------------------------

cmd_start_preflight() {
    header "NthLayer Demo — Pre-flight Check"

    local missing=0

    local -a required_cmds=(docker python3 curl uv jq)
    for cmd in "${required_cmds[@]}"; do
        if command -v "$cmd" &>/dev/null; then
            success "$cmd found"
        else
            error "$cmd not found — install it before running the demo"
            missing=$((missing + 1))
        fi
    done

    # Three-tier package directories (saun.3 — replaces the legacy
    # nthlayer-learn / nthlayer-measure / etc. checks)
    local -a packages=(nthlayer-core nthlayer-workers nthlayer-bench nthlayer-common nthlayer-generate)
    for pkg in "${packages[@]}"; do
        if [[ -d "$WORKSPACE_ROOT/$pkg" ]]; then
            success "$pkg directory found"
        else
            error "$pkg not found at $WORKSPACE_ROOT/$pkg"
            missing=$((missing + 1))
        fi
    done

    # fake-service.py
    if [[ -f "$FAKE_SERVICE_SCRIPT" ]]; then
        success "fake-service.py found"
    else
        error "fake-service.py not found at $FAKE_SERVICE_SCRIPT"
        missing=$((missing + 1))
    fi

    # three_tier_assertions.py — helper used by cmd_scenario
    if [[ -f "$ASSERTIONS" ]]; then
        success "three_tier_assertions.py found"
    else
        error "three_tier_assertions.py not found at $ASSERTIONS"
        missing=$((missing + 1))
    fi

    # demo specs
    if [[ -d "$SPECS_DIR" ]]; then
        success "demo specs found at $SPECS_DIR"
    else
        error "demo specs not found at $SPECS_DIR"
        missing=$((missing + 1))
    fi

    # LLM provider (warn only — falls back to NTHLAYER_LLM_STUB=canned)
    detect_llm_model

    if [[ $missing -gt 0 ]]; then
        error "$missing required component(s) missing — cannot start"
        exit 1
    fi

    success "Pre-flight passed"
}

# ---------------------------------------------------------------------------
# Recording rules from nthlayer-generate [opensrm-oj7a]
# ---------------------------------------------------------------------------

# Run generate's generate-recording-rules over every spec in $SPECS_DIR,
# one rule file per spec in $GENERATED_RULES_DIR. The demo adds nothing to
# what generate writes. Any spec generate refuses fails the start: a demo
# without a service's rules would show that service as NO_DATA, silently.
generate_rules() {
    mkdir -p "$GENERATED_RULES_DIR"
    # Files from an earlier start whose spec is gone would still load.
    rm -f "$GENERATED_RULES_DIR"/*.yaml
    local -a specs=("$SPECS_DIR"/*.yaml)
    if [[ ! -e "${specs[0]}" ]]; then
        error "no specs in $SPECS_DIR to generate recording rules from"
        return 1
    fi
    local spec name log
    for spec in "${specs[@]}"; do
        name="$(basename "$spec" .yaml)"
        log="$OUTPUT_DIR/generate-${name}.log"
        if ! $RUN_GENERATE nthlayer-generate generate-recording-rules "$spec" \
                --output "$GENERATED_RULES_DIR/${name}.yaml" >"$log" 2>&1; then
            error "nthlayer-generate refused $spec (log: $log)"
            return 1
        fi
        if [[ ! -s "$GENERATED_RULES_DIR/${name}.yaml" ]]; then
            error "nthlayer-generate wrote no rules for $spec (log: $log)"
            return 1
        fi
    done
}

# Run generate's generate-dashboard over every spec in $SPECS_DIR, one
# dashboard per spec in $GENERATED_DASHBOARDS_DIR, in the shape generate
# writes: Grafana's dashboard API body, {dashboard, message, overwrite}. The
# demo adds nothing to it, and a spec generate refuses fails the start, as
# for the rules [opensrm-ama5].
generate_dashboards() {
    mkdir -p "$GENERATED_DASHBOARDS_DIR"
    rm -f "$GENERATED_DASHBOARDS_DIR"/*.json
    local -a specs=("$SPECS_DIR"/*.yaml)
    if [[ ! -e "${specs[0]}" ]]; then
        error "no specs in $SPECS_DIR to generate dashboards from"
        return 1
    fi
    local spec name log
    for spec in "${specs[@]}"; do
        name="$(basename "$spec" .yaml)"
        log="$OUTPUT_DIR/generate-dashboard-${name}.log"
        if ! $RUN_GENERATE nthlayer-generate generate-dashboard "$spec" \
                --output "$GENERATED_DASHBOARDS_DIR/${name}.json" >"$log" 2>&1; then
            error "nthlayer-generate refused $spec (log: $log)"
            return 1
        fi
        if [[ ! -s "$GENERATED_DASHBOARDS_DIR/${name}.json" ]]; then
            error "nthlayer-generate wrote no dashboard for $spec (log: $log)"
            return 1
        fi
    done
}

# POST every generated dashboard, as generate wrote it, to Grafana's
# /api/dashboards/db, and print one "<name> <dashboard url path>" line per
# dashboard Grafana stored. Fails on the first one Grafana does not answer
# with status "success" [opensrm-ama5].
load_generated_dashboards() {
    local f name resp
    for f in "$GENERATED_DASHBOARDS_DIR"/*.json; do
        [[ -e "$f" ]] || { error "no generated dashboards in $GENERATED_DASHBOARDS_DIR"; return 1; }
        name="$(basename "$f" .json)"
        if ! resp="$(curl -sS -u "admin:$GRAFANA_ADMIN_PASSWORD" \
                -H 'Content-Type: application/json' \
                --data-binary "@$f" "$GRAFANA_URL/api/dashboards/db")"; then
            error "Grafana at $GRAFANA_URL did not answer for dashboard $name"
            return 1
        fi
        if ! jq -e '.status == "success"' <<<"$resp" >/dev/null 2>&1; then
            error "Grafana did not store dashboard $name: $resp"
            return 1
        fi
        printf '%s %s\n' "$name" "$(jq -r '.url' <<<"$resp")"
    done
}

# Print one line per generated rule file Prometheus has loaded:
# "<file basename> <recording rule count>". Reads Prometheus, not the files,
# so it reports what is being evaluated.
loaded_generated_rules() {
    curl -fsS "$PROMETHEUS_URL/api/v1/rules?type=record" \
        | jq -r --arg dir "$PROMETHEUS_GENERATED_DIR/" '
            [.data.groups[] | select(.file | startswith($dir))]
            | group_by(.file)[]
            | "\(.[0].file | ltrimstr($dir)) \([.[].rules[]] | length)"'
}

# Reload Prometheus and wait until every file generate_rules wrote is loaded.
wait_generated_rules_loaded() {
    local -a want=()
    local f
    for f in "$GENERATED_RULES_DIR"/*.yaml; do
        [[ -e "$f" ]] && want+=("$(basename "$f")")
    done
    curl -fsS -X POST "$PROMETHEUS_URL/-/reload" >/dev/null \
        || { error "Prometheus refused /-/reload"; return 1; }
    local wait_s="${GENERATED_RULES_WAIT:-30}"
    local deadline=$(( $(date +%s) + wait_s )) loaded missing
    while :; do
        loaded="$(loaded_generated_rules 2>/dev/null | awk '{print $1}')" || loaded=""
        missing=""
        for f in "${want[@]}"; do
            grep -qxF "$f" <<<"$loaded" || missing+=" $f"
        done
        [[ -z "$missing" ]] && return 0
        if [[ $(date +%s) -ge $deadline ]]; then
            error "Prometheus has not loaded generated rules after ${wait_s}s:$missing"
            error "check the generated-rules mount in test/docker-compose.yml"
            return 1
        fi
        sleep 1
    done
}

# Prometheus's active scrape targets that are not up, one per line:
# "<job> <scrapeUrl> <health>: <lastError>" (health is "down" or "unknown"),
# or one "(no active scrape target)" line before Prometheus has discovered
# any. Prints nothing when every target is up; fails when Prometheus cannot
# be read. Shape: Prometheus HTTP API, GET /api/v1/targets [opensrm-adza].
down_scrape_targets() {
    local body
    body="$(curl -fsS "$PROMETHEUS_URL/api/v1/targets?state=active")" || return 1
    jq -r '.data.activeTargets
        | if length == 0 then "(no active scrape target)"
          else .[] | select(.health != "up")
               | "\(.labels.job) \(.scrapeUrl) \(.health): \(.lastError)"
          end' <<<"$body" 2>/dev/null
}

# Wait until every scrape target in test/prometheus.yml is up. Before this,
# start said "Infrastructure ready" while Prometheus could reach none of the
# fake services, and every SLO read NO_DATA for the whole scenario with no
# error [opensrm-adza]. Fails naming each target still down.
wait_scrape_targets_up() {
    local wait_s="${SCRAPE_TARGETS_WAIT:-30}"
    case "$wait_s" in
        ''|*[!0-9]*) error "SCRAPE_TARGETS_WAIT must be a whole number of seconds, got '$wait_s'"; return 1 ;;
    esac
    local deadline=$(( $(date +%s) + 10#$wait_s )) down
    while :; do
        if down="$(down_scrape_targets)"; then
            [[ -z "$down" ]] && return 0
        else
            down="Prometheus at $PROMETHEUS_URL did not answer /api/v1/targets"
        fi
        if [[ $(date +%s) -ge $deadline ]]; then
            error "Prometheus scrape targets not up after ${wait_s}s:"
            local line
            while IFS= read -r line; do error "  $line"; done <<<"$down"
            error "On Linux, a host firewall can drop scrapes from the compose network to"
            error "the host's ports 8001-8008 (docs/integration-testing.md, \"Linux hosts\")."
            return 1
        fi
        sleep 1
    done
}

# Bring up the named services of test/docker-compose.yml with Prometheus's
# generated-rules mount pointed at $GENERATED_RULES_DIR. A function so
# test/test_demo_generate.sh runs the bring-up cmd_start runs [opensrm-oj7a].
start_docker_stack() {
    NTHLAYER_GENERATED_RULES_DIR="$GENERATED_RULES_DIR" \
        docker compose -f "$TEST_DIR/docker-compose.yml" up -d "$@"
}

# The workers process cmd_start runs. A function so
# test/test_demo_scenario_exit.sh can check the quiet period it passes
# against the window step 6 waits for the retrospective [opensrm-478h].
serve_workers() {
    $RUN_WORKERS nthlayer-workers serve \
        --core-url "$CORE_URL" \
        --instance-id "demo" \
        --prometheus-url "$PROMETHEUS_URL" \
        --collect-interval 10 \
        --measure-interval 10 \
        --correlate-interval 10 \
        --respond-interval 10 \
        --retrospective-interval 15 \
        --retrospective-quiet-minutes "$RETRO_QUIET_MINUTES" \
        --outcome-interval 30
}

# Poll Grafana's /api/health for up to GRAFANA_WAIT seconds (default 30).
# A function so test/test_demo_live_view.sh runs the check cmd_start runs
# [opensrm-a5dh].
wait_grafana_ready() {
    local wait_s="${GRAFANA_WAIT:-30}"
    case "$wait_s" in
        ''|*[!0-9]*) error "GRAFANA_WAIT must be a whole number of seconds, got '$wait_s'"; return 1 ;;
    esac
    local deadline=$(( $(date +%s) + 10#$wait_s ))
    info "Polling $GRAFANA_URL/api/health ..."
    until curl -sf "$GRAFANA_URL/api/health" &>/dev/null; do
        if [[ $(date +%s) -ge $deadline ]]; then
            error "Grafana did not become ready in GRAFANA_WAIT=${wait_s}s; see: docker compose -f $TEST_DIR/docker-compose.yml logs grafana"
            return 1
        fi
        sleep 1
    done
    success "Grafana is ready at $GRAFANA_URL"
}

# Is GRAFANA_PORT taken by something other than this stack's own Grafana?
# Compose would fail on it after Prometheus is already up, so start checks
# first. Probes with bash's /dev/tcp: no lsof or ss needed [opensrm-a5dh].
# Both loopbacks: a listener on ::1 alone still stops compose binding the
# port [opensrm-4ex5].
grafana_port_taken() {
    [[ -n "$(docker compose -f "$TEST_DIR/docker-compose.yml" ps -q grafana 2>/dev/null)" ]] && return 1
    local host
    for host in 127.0.0.1 ::1; do
        (exec 3<>"/dev/tcp/${host}/${GRAFANA_PORT}") 2>/dev/null && return 0
    done
    return 1
}

# ---------------------------------------------------------------------------
# start — bring up infrastructure
# ---------------------------------------------------------------------------

cmd_start() {
    cmd_start_preflight

    # 0a. Acquire start lock. Two simultaneous `./demo.sh start` calls
    #     would otherwise race on PID files, ports 8001-8008 / 8000, and
    #     docker-compose state. The lock is a directory rather than a
    #     flock(1) handle (flock isn't installed on macOS by default).
    #
    #     Atomicity (m7su R5 findings #1, #2; opensrm-s41c): mkdir,
    #     then an exclusive (noclobber) create of the pid file, which
    #     is what decides the winner: mkdir's exit status is not a
    #     test-and-set on every host (uutils on Ubuntu 26.04), and a
    #     shell `mv` into an existing directory moves *into* it rather
    #     than failing — see _start_lock.sh. The holder then writes
    #     the owner tag; a concurrent reader uses _read_lock_state to
    #     poll up to ~200ms for the metadata to appear. If the poll
    #     completes with empty metadata AND the lock dir is present, the
    #     reader refuses with a manual-cleanup hint rather than
    #     auto-reclaiming (a slow alive holder is indistinguishable
    #     from a dead mid-establisher from the outside, so the safer
    #     default is refuse-don't-destroy — 36es R5 Pass 1).
    #
    #     Owner tag (m7su R5 finding #4): a file called "owner" holds
    #     the literal "demo.sh-start-lock". Stale-lock reclaim treats a
    #     lock as alive only if BOTH the recorded PID responds to
    #     kill -0 AND the owner tag matches. This protects against PID
    #     recycling pointing at an unrelated process after wraparound.
    #
    #     Symlink refusal (m7su R5 finding #6): $OUTPUT_DIR must be a
    #     real directory. The cleanup path uses rm -rf and would follow
    #     a symbolic link in adversarial conditions.
    if [[ -L "$OUTPUT_DIR" ]]; then
        error "$OUTPUT_DIR is a symbolic link. Refusing to start —"
        error "the lock cleanup path uses rm -rf and could follow"
        error "the link. Replace it with a real directory."
        exit 1
    fi
    if [[ -e "$OUTPUT_DIR" && ! -d "$OUTPUT_DIR" ]]; then
        error "$OUTPUT_DIR exists but is not a directory."
        error "Remove it or set OUTPUT_DIR to a writable path."
        exit 1
    fi
    mkdir -p "$OUTPUT_DIR" 2>/dev/null || {
        error "Cannot create $OUTPUT_DIR (read-only filesystem? Permission denied?)."
        exit 1
    }
    local lock_dir="$OUTPUT_DIR/.start.lock"

    # Publish lock_dir to the script-global so _demo_cleanup_start_lock
    # (registered next) can find it without depending on local scope.
    # Register the hook BEFORE the acquire attempt so a SIGINT
    # mid-establish leaves no orphan lock_dir (m7su R5 #5).
    _DEMO_START_LOCK_DIR="$lock_dir"
    _demo_register_cleanup _demo_cleanup_start_lock

    if ! _acquire_start_lock "$lock_dir"; then
        # Contended. _read_lock_state polls briefly to tolerate the
        # window where another holder has mkdir'd but not yet finished
        # writing pid/owner (m7su R5 #2).
        _read_lock_state "$lock_dir"
        if [[ "$_LOCK_OWNER" == "demo.sh-start-lock" ]] \
           && [[ -n "$_LOCK_PID" ]] \
           && kill -0 "$_LOCK_PID" 2>/dev/null; then
            error "Another ./demo.sh start is already in flight (PID $_LOCK_PID)."
            error "Wait for it to finish, or kill PID $_LOCK_PID if it appears hung."
            exit 1
        fi
        # Lock dir exists but the 200ms poll did not surface readable
        # metadata. Two scenarios produce this state:
        #   (a) a prior holder mkdir'd then died mid-establish (SIGKILL,
        #       OOM, power loss between mkdir and the two echos);
        #   (b) a current holder is alive but scheduler-stalled past
        #       the 200ms window (heavily-loaded VM / noisy CI runner).
        # The two are indistinguishable from the outside. Auto-reclaim
        # would destroy a live lock in case (b), producing concurrent
        # boots — the very bug this guard exists to prevent. Refuse
        # with a manual-cleanup hint: false refusal costs the user one
        # `rm -rf`, false reclaim costs port collisions and corrupted
        # docker-compose state (36es R5 Pass 1).
        if [[ -d "$lock_dir" ]] \
           && { [[ -z "$_LOCK_PID" ]] || [[ -z "$_LOCK_OWNER" ]]; }; then
            error "Start lock at $lock_dir has incomplete metadata after"
            error "the establish-window poll (200ms). Either another"
            error "invocation is initialising right now, or a prior"
            error "holder was killed mid-setup. Wait a moment and re-run;"
            error "if the lock persists, remove $lock_dir manually."
            exit 1
        fi
        warn "Removing stale start lock from PID ${_LOCK_PID:-?}"
        # Compare-and-rm: defense against the concurrent stale-reclaim
        # race (36es R5 Pass 3). If another reclaimer beat us to the
        # rm-and-acquire, the pid file now holds a fresh holder's PID,
        # not the stale one we decided about — skip the rm and let
        # the retry-acquire below decide whether the new lock is ours
        # or theirs. With an empty $_LOCK_PID (the lock dir was gone
        # when we looked) there is nothing stale to remove and the
        # helper removes nothing (opensrm-1c0f).
        _compare_and_rm_stale_lock "$lock_dir" "$_LOCK_PID"
        # Retry. If we lose this race too, a third concurrent invocation
        # won — exit with a clear message rather than aborting silently
        # under set -e.
        if ! _acquire_start_lock "$lock_dir"; then
            error "Lost race to reclaim a stale start lock (another"
            error "concurrent invocation won). Re-run ./demo.sh start."
            exit 1
        fi
    fi

    # 0b. Refuse to start if any demo-owned process is already alive
    #     (a prior cmd_start that completed successfully). The
    #     reconciliation block below handles only stale PID files
    #     (files whose process has since exited).
    local -a running=()
    for pid_file in "$OUTPUT_DIR"/fake-*.pid "$WORKERS_PID_FILE" "$CORE_PID_FILE"; do
        [[ -f "$pid_file" ]] || continue
        local pid
        pid="$(cat "$pid_file" 2>/dev/null || true)"
        [[ -n "$pid" ]] || continue
        if kill -0 "$pid" 2>/dev/null; then
            running+=("$(basename "$pid_file" .pid):$pid")
        fi
    done
    if (( ${#running[@]} > 0 )); then
        error "Demo appears to already be running:"
        for entry in "${running[@]}"; do
            error "  ${entry%:*} (PID ${entry#*:})"
        done
        error "Run ./demo.sh teardown first to start fresh."
        exit 1
    fi

    # 0c. Reconcile pre-existing state. A previous cmd_start that crashed
    #     (or was Ctrl-C'd) leaves PID files behind whose processes have
    #     since exited (live ones were caught in 0b above). Clean them up
    #     before binding new processes — otherwise the new fake-services
    #     overwrite the old PID files (orphaning the originals) and the
    #     core port-binding later in this function aborts mid-start.
    info "Reconciling pre-existing PID files in $OUTPUT_DIR ..."
    for pid_file in "$OUTPUT_DIR"/fake-*.pid "$WORKERS_PID_FILE" "$CORE_PID_FILE"; do
        [[ -f "$pid_file" ]] || continue
        local name
        name="$(basename "$pid_file" .pid)"
        stop_pid_file "$pid_file" "$name"
    done

    # Port pre-flight (fail fast, before docker compose changes any state)
    if lsof -nP -iTCP:"$CORE_PORT" -sTCP:LISTEN &>/dev/null 2>&1; then
        error "Port $CORE_PORT is already in use — free it before running ./demo/demo.sh start"
        exit 1
    fi
    if grafana_port_taken; then
        error "Port $GRAFANA_PORT is already in use — the demo's Grafana publishes it; free it before running ./demo/demo.sh start"
        exit 1
    fi

    # 1. Output directory
    info "Creating $OUTPUT_DIR"
    mkdir -p "$OUTPUT_DIR"

    # 2. Recording rules from nthlayer-generate, written before Prometheus
    #    starts so its bind mount finds them [opensrm-oj7a].
    header "Generating Recording Rules and Dashboards (nthlayer-generate)"
    generate_rules || exit 1
    success "nthlayer-generate wrote rules for $(ls "$GENERATED_RULES_DIR" | wc -l | tr -d ' ') spec(s) to $GENERATED_RULES_DIR"
    generate_dashboards || exit 1
    success "nthlayer-generate wrote dashboards for $(ls "$GENERATED_DASHBOARDS_DIR" | wc -l | tr -d ' ') spec(s) to $GENERATED_DASHBOARDS_DIR"

    # 2b. Docker stack — prometheus + alertmanager + otel-collector (which
    #    counts the ai-gate fake-service's OTLP events into the nthlayer_*
    #    series, opensrm-s4ui) + grafana, half of the live view `demo`
    #    opens (opensrm-a5dh), so start waits for it below.
    header "Starting Docker Stack"
    info "Running: docker compose up -d ${DEMO_STACK_SERVICES[*]} (in $TEST_DIR)"
    start_docker_stack "${DEMO_STACK_SERVICES[@]}"
    success "Started: ${DEMO_STACK_SERVICES[*]}"

    # 3. Wait for Prometheus
    header "Waiting for Prometheus"
    info "Polling $PROMETHEUS_URL/-/ready ..."
    local attempts=0
    local max_attempts=30
    until curl -sf "$PROMETHEUS_URL/-/ready" &>/dev/null; do
        attempts=$((attempts + 1))
        if [[ $attempts -ge $max_attempts ]]; then
            error "Prometheus did not become ready after ${max_attempts}s — check Docker logs"
            exit 1
        fi
        info "  waiting... (${attempts}/${max_attempts})"
        sleep 1
    done
    success "Prometheus is ready"
    wait_generated_rules_loaded || exit 1
    local file count
    while read -r file count; do
        success "  ${file%.yaml}: $count recording rules loaded"
    done < <(loaded_generated_rules)

    # 3b. Wait for Grafana, the live view's dashboards [opensrm-a5dh]
    wait_grafana_ready || exit 1
    local loaded_dashboards dash_name dash_path
    loaded_dashboards="$(load_generated_dashboards)" || exit 1
    while read -r dash_name dash_path; do
        success "  dashboard ${dash_name}: $GRAFANA_URL$dash_path"
    done <<<"$loaded_dashboards"

    # 4. Fake services (8 services, ports 8001-8008)
    header "Starting Fake Services"

    # Resolve fake-service's environment once, before eight processes
    # contend for it.
    info "Resolving fake-service environment (nthlayer-common[otel] + prometheus-client)"
    $RUN_FAKE python -c "import nthlayer_common.telemetry, prometheus_client" \
        || { error "fake-service environment did not resolve"; exit 1; }

    for svc in "${DEMO_FAKE_SERVICES[@]}"; do
        local name type port
        name="${svc%%:*}"
        type="${svc#*:}"; type="${type%:*}"
        port="${svc##*:}"

        info "Starting $name ($type) on port $port"
        $RUN_FAKE python "$FAKE_SERVICE_SCRIPT" \
            --name "$name" \
            --type "$type" \
            --port "$port" \
            >> "$OUTPUT_DIR/fake-${name}.log" 2>&1 &
        echo $! > "$OUTPUT_DIR/fake-${name}.pid"
        success "  $name PID $(cat "$OUTPUT_DIR/fake-${name}.pid")"
    done

    info "Waiting for Prometheus to scrape every target ..."
    wait_scrape_targets_up || exit 1
    success "Prometheus is scraping every target"

    # 5. nthlayer-core (saun.3 — replaces direct verdict-store access).
    # Port-conflict check happened at cmd_start entry (fail-fast).
    header "Starting nthlayer-core (HTTP API on $CORE_PORT)"
    NTHLAYER_STORE_PATH="$STATE_DB" \
    NTHLAYER_MANIFESTS_DIR="$SPECS_DIR" \
    $RUN_CORE nthlayer-core serve --host 127.0.0.1 --port "$CORE_PORT" \
        >> "$OUTPUT_DIR/core.log" 2>&1 &
    echo $! > "$CORE_PID_FILE"
    success "core PID $(cat "$CORE_PID_FILE")"

    info "Waiting for core /health ..."
    local deadline=$(( $(date +%s) + 30 ))
    until curl -fsS "$CORE_URL/health" >/dev/null 2>&1; do
        [[ $(date +%s) -lt $deadline ]] || { error "core not healthy in 30s"; exit 1; }
        sleep 0.5
    done
    success "core ready"

    # 6. nthlayer-workers
    header "Starting nthlayer-workers"
    if [[ "${NTHLAYER_LLM_STUB:-}" == "canned" ]]; then
        info "LLM stub active (NTHLAYER_LLM_STUB=canned) — agents return deterministic canned responses"
    else
        info "LLM model: ${NTHLAYER_MODEL:-the nthlayer-common default (BUILT_IN_MODEL in its llm.py)}"
    fi
    serve_workers >> "$OUTPUT_DIR/workers.log" 2>&1 &
    echo $! > "$WORKERS_PID_FILE"
    success "workers PID $(cat "$WORKERS_PID_FILE")"

    info "Waiting for first worker heartbeat ..."
    $RUN_BENCH python "$ASSERTIONS" wait-heartbeat \
        --core-url "$CORE_URL" --timeout 30 --interval 1 >/dev/null \
        || { error "workers did not heartbeat in 30s"; exit 1; }
    success "workers heartbeating into core"

    success "Infrastructure ready (core + workers + fake-services)"
    echo ""
    info "Next step: ./demo/demo.sh demo (live view), then ./demo/demo.sh scenario in another terminal"
}

# ---------------------------------------------------------------------------
# demo — the live view: nthlayer-bench, Grafana, Prometheus [opensrm-a5dh]
# ---------------------------------------------------------------------------
#
# The running demo is shown through NthLayer's own interfaces: the operator
# TUI (nthlayer-bench) against the demo core, and the Prometheus and Grafana
# the stack runs, where generate's recording rules write the error budgets.
# nthlayer-site's walkthrough is example data, not this run (Rob, 2026-12-16).

# xdg-open first: on Linux `open` can be openvt, which does not open URLs.
# Detached: in its generic mode (no desktop environment, e.g. Hyprland)
# xdg-open runs the browser in the foreground, which would hold bench back
# until the browser closed.
open_url() {
    local opener
    if command -v xdg-open &>/dev/null; then
        opener=xdg-open
    elif command -v open &>/dev/null; then
        opener=open
    else
        return 0
    fi
    ( "$opener" "$1" >/dev/null 2>&1 </dev/null & )
}

cmd_demo() {
    header "NthLayer Demo — Live View"

    if ! curl -fsS "$CORE_URL/health" >/dev/null 2>&1; then
        error "core is not answering at $CORE_URL — run ./demo/demo.sh start first"
        return 1
    fi

    # The series nthlayer-common names ERROR_BUDGET_REMAINING. Its only
    # character a query string needs escaped is ':'.
    local budget_series="slo:error_budget_remaining:ratio"
    local budget_url="$PROMETHEUS_URL/graph?g0.expr=${budget_series//:/%3A}&g0.tab=0"
    info "Grafana:    $GRAFANA_URL"
    info "Prometheus: $budget_url"
    open_url "$GRAFANA_URL"
    open_url "$budget_url"

    # The demo core has no tokens, so the Bench takes an approve or a reject
    # only from a named operator [opensrm-b0pd0].
    local operator="${NTHLAYER_OPERATOR:-}"
    if [[ -z "${operator//[[:space:]]/}" ]]; then  # blank is no name to the Bench
        # A user in a container may have a uid and no name.
        operator="$(id -un 2>/dev/null)" || operator="uid-$(id -u)"
    fi

    # --operator=NAME, because a name that starts with a dash would otherwise
    # read as a flag.
    local -a bench_cmd=($RUN_BENCH nthlayer-bench --core-url "$CORE_URL" "--operator=$operator")
    if [[ -t 0 && -t 1 ]]; then
        info "Starting nthlayer-bench as $operator (set NTHLAYER_OPERATOR to change it) against $CORE_URL (q quits)"
        "${bench_cmd[@]}"
    else
        warn "No terminal here for nthlayer-bench; run it in one:$(printf ' %q' "${bench_cmd[@]}")"
    fi
}

# ---------------------------------------------------------------------------
# scenario — run the scripted incident (8-step trigger chain)
# ---------------------------------------------------------------------------
#
# Three-tier rewrite (saun.3): the 8-step chain narrative is preserved
# (operators learn the script's output cadence), but each step now
# observes the worker pipeline via core's HTTP API rather than running
# CLI tools. The legacy decision-record content-addressed chain hashes
# are replaced by core's verdict-ancestry chain (queryable via
# GET /verdicts/{id}/ancestors); workers don't currently write decision
# records — that's tracked separately.
#
# Re-running the scenario (opensrm-n5e): each scenario leaves residual
# error/reversal samples in Prometheus's TSDB. Service SLO PromQL uses
# rate() over [5m] windows, so a baseline portfolio captured immediately
# after a recovery can still show degraded services. To get a clean
# baseline between runs: ./demo/demo.sh teardown && ./demo/demo.sh start
# (no Prometheus volume is mounted, so docker compose down wipes the
# TSDB).
# The waits for a run's own rows (breach, snapshot, triage, case,
# deploy_gate) take only rows created since it began (RUN_STARTED), so a
# second run never reads the first run's [opensrm-gtdg]. That does not make
# a quick re-run work: measure emits a quality_breach only when an SLO
# moves into breach (nthlayer-workers measure/worker.py,
# _detect_transitions), so while fraud-detect's SLO is still in breach from
# the last run, this run's step 3 gets none and fails after 180s. Run
# teardown && start between runs, or wait until the SLO has recovered.

cmd_scenario() {
    header "NthLayer Demo — Running Scenario"

    if [[ ! -f "$SCENARIO_FILE" ]]; then
        error "Scenario file not found: $SCENARIO_FILE"
        exit 1
    fi

    local LOG="$OUTPUT_DIR/trigger-chain.log"
    mkdir -p "$OUTPUT_DIR"
    : > "$LOG"

    # Pacing between steps (seconds); override with DEMO_PAUSE=0 for fast runs
    local PAUSE="${DEMO_PAUSE:-3}"

    # Colored output prefixes
    local C_MEASURE=$'\033[35m'   # purple
    local C_CORRELATE=$'\033[33m' # yellow
    local C_RESPOND=$'\033[31m'   # red
    local C_LEARN=$'\033[32m'     # green
    local C_GENERATE=$'\033[36m'  # cyan
    local C_OBSERVE=$'\033[94m'   # bright blue
    local C_RESET=$'\033[0m'

    # A step whose output later steps need (a scenario-runner that never got
    # going, the breach, the correlation, the triage) fails the run at once:
    # there is nothing left to narrate. Any
    # other step that fails is recorded here and fails the run at the end, so
    # the narrative still completes but no caller reads it as a success
    # [opensrm-8lnu].
    local -a failed_steps=()
    step_failed() { warn "$1"; failed_steps+=("$1"); }

    clog() {
        local color="$1" tag="$2"; shift 2
        local padded
        padded=$(printf '%-12s' "[$tag]")
        echo "${color}${padded}${C_RESET} $*"
        echo "${padded} $*" >> "$LOG"
    }

    # show_lineage_tail prints the last few verdict types in a service's
    # ancestry chain via core's API. Replaces the legacy decision-record
    # show_record_hash function — same accountability narrative
    # (provenance is queryable, chain is auditable) over a different
    # primitive (verdict ancestry instead of content-addressed hash chain).
    show_lineage_tail() {
        local verdict_id="$1"
        if [[ -z "$verdict_id" ]]; then return; fi
        curl -fsS "$CORE_URL/verdicts/${verdict_id}/ancestors" 2>/dev/null \
            | jq -r '. | reverse | .[0:5] | .[] | "  ↳ \(.type): \(.id)"' 2>/dev/null \
            | while IFS= read -r line; do clog "$C_OBSERVE" "observe" "$line"; done
    }

    info "Scenario: $SCENARIO_FILE"
    info "Specs:    $SPECS_DIR"
    info "Core:     $CORE_URL"

    # What Prometheus is evaluating from generate's output, read back from
    # Prometheus [opensrm-oj7a]; none loaded means every budget is NO_DATA.
    local gen_file gen_count gen_loaded=0
    while read -r gen_file gen_count; do
        clog "$C_GENERATE" "generate" "${gen_file%.yaml}: $gen_count recording rules loaded in Prometheus"
        gen_loaded=$((gen_loaded + 1))
    done < <(loaded_generated_rules 2>/dev/null || true)
    (( gen_loaded > 0 )) \
        || step_failed "generate: Prometheus has no recording rules from nthlayer-generate (run ./demo/demo.sh start)"

    # Sanity: workers must be running
    curl -fsS "$CORE_URL/health" >/dev/null 2>&1 \
        || { error "core not reachable at $CORE_URL — run './demo/demo.sh start' first"; exit 1; }

    # ── Step 1: Portfolio Health (Baseline) ─────────────────
    header "Step 1: Portfolio Health (Baseline)"
    clog "$C_OBSERVE" "observe" "polling core for baseline portfolio_status assessment..."
    # The observe.collect worker module emits portfolio_status assessments
    # on its 10s cycle. Wait for one to land before showing it.
    #
    # eval-pattern: three_tier_assertions.py prints `KEY=value` lines on
    # stdout (e.g. ASSESSMENT_ID, VERDICT_ID, CASE_ID, CASE_PRIORITY,
    # VERDICT_CREATED_AT). `eval` surfaces them as bash globals available
    # to the rest of the step. Used throughout cmd_scenario.
    local portfolio
    portfolio=$($RUN_BENCH python "$ASSERTIONS" wait-assessment-kind portfolio_status \
        --core-url "$CORE_URL" --timeout 30 --interval 2 2>/dev/null) \
        || step_failed "step 1: no portfolio_status assessment in 30s"
    if [[ -n "$portfolio" ]]; then
        eval "$portfolio"
        clog "$C_OBSERVE" "observe" "portfolio assessment: $ASSESSMENT_ID"
    fi

    # Canonical portfolio table per opensrm-42y.3: services × overall status
    # × budget remaining (worst SLO), sourced from the worker-emitted
    # portfolio_status + slo_status assessments. Pattern (b) per the
    # 42y.16 audit — no on-demand CLI invocation.
    #
    # render-portfolio writes diagnostic notes (slo-fetch failures,
    # unreachable core) to stderr and a clean table to stdout. Its stderr
    # goes to $OUTPUT_DIR/render-portfolio.log, off the audience's terminal
    # but kept, since the helper exits 0 on any failure and an empty table
    # would otherwise say nothing about why [opensrm-4ex5].
    clog "$C_OBSERVE" "observe" "baseline portfolio:"
    $RUN_BENCH python "$ASSERTIONS" render-portfolio --core-url "$CORE_URL" 2>>"$OUTPUT_DIR/render-portfolio.log" \
        | while IFS= read -r line; do clog "$C_OBSERVE" "observe" "$line"; done
    sleep "$PAUSE"

    # ── Step 2: Trigger Incident ───────────────────────────
    header "Step 2: Triggering Incident"
    # The waits for this run's own rows (the breach, snapshot, triage, case
    # and deploy_gate) take only rows created since it began, so a second run
    # against one start never reads the first run's [opensrm-gtdg]. Steps 4
    # and 8 read the latest periodic slo_status and portfolio_status, which
    # are not any one run's.
    local RUN_STARTED
    RUN_STARTED=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
    clog "$C_GENERATE" "generate" "scenario-runner driving fake-services through cascading-failure scenario"
    $RUN_SCENARIO "$SCENARIO_RUNNER" \
        --scenario "$SCENARIO_FILE" \
        --base-url "http://localhost" >> "$OUTPUT_DIR/scenario-runner.log" 2>&1 &
    local SCENARIO_PID=$!

    info "Waiting for degradation to ramp..."
    sleep 35
    # A runner already gone here failed to start: say so now, not as a 180s
    # breach timeout in step 3 [opensrm-6qcb].
    _scenario_runner_exited_early "$SCENARIO_PID" "$OUTPUT_DIR/scenario-runner.log" && return 1

    # ── Step 3: Detect Breach ──────────────────────────────
    header "Step 3: Detect Breach"
    clog "$C_MEASURE" "measure" "waiting for measure worker to emit quality_breach for fraud-detect..."
    local breach_out
    breach_out=$($RUN_BENCH python "$ASSERTIONS" wait-verdict-type quality_breach \
        --service fraud-detect --created-after "$RUN_STARTED" --core-url "$CORE_URL" \
        --timeout 180 --interval 2) \
        || { clog "$C_MEASURE" "measure" "no quality_breach for fraud-detect in 180s since $RUN_STARTED (measure emits one when an SLO moves into breach)"; \
             wait $SCENARIO_PID 2>/dev/null || true; return 1; }
    eval "$breach_out"
    local QUALITY_BREACH_ID="$VERDICT_ID"
    clog "$C_MEASURE" "measure" "BREACH detected — verdict $QUALITY_BREACH_ID at $VERDICT_CREATED_AT"

    # ── Step 4: Budget Explanation ──────────────────────────
    header "Step 4: Budget Explanation"
    # Anchor the engine's render against a real assessment id so the
    # audience sees that the human-readable narrative traces back to a
    # specific record in core (opensrm-42y.7). The latest slo_status
    # for fraud-detect is whichever SLO last cycled — sufficient as a
    # "data lives here" pointer; engine itself joins all slo_status +
    # drift_signal for the service.
    clog "$C_OBSERVE" "observe" "polling core for latest fraud-detect slo_status..."
    local slo_anchor
    slo_anchor=$($RUN_BENCH python "$ASSERTIONS" wait-assessment-kind slo_status \
        --service fraud-detect --core-url "$CORE_URL" \
        --timeout 30 --interval 2 2>/dev/null) \
        || step_failed "step 4: no fraud-detect slo_status in 30s"
    if [[ -n "$slo_anchor" ]]; then
        eval "$slo_anchor"
        clog "$C_OBSERVE" "observe" "latest slo_status in chain: $ASSESSMENT_ID"
    fi
    clog "$C_OBSERVE" "observe" "running ExplanationEngine against fraud-detect's slo_status + drift_signal..."
    # Pattern (b) (audit 42y.16) — engine from 42y.4: ingest worker-emitted
    # assessments from core and run the in-process ExplanationEngine.
    # `$RUN_WORKERS` rather than `$RUN_BENCH` because the engine lives in
    # nthlayer-workers, not in the bench venv used by `$ASSERTIONS`.
    #
    # Its stderr is kept in a log for the same reason as render-portfolio's:
    # the helper writes operator diagnostics there (fetch failures,
    # malformed payloads) and exits 0 on any failure.
    $RUN_WORKERS python "$RENDER_EXPLANATION" \
        --core-url "$CORE_URL" --service fraud-detect 2>>"$OUTPUT_DIR/render-explanation.log" \
        | while IFS= read -r line; do clog "$C_OBSERVE" "observe" "$line"; done
    sleep "$PAUSE"

    # ── Step 5: Correlate ────────────────────────────────
    header "Step 5: Correlate"
    clog "$C_CORRELATE" "correlate" "waiting for correlation_snapshot from correlate worker..."
    local snap_out
    snap_out=$($RUN_BENCH python "$ASSERTIONS" wait-assessment-kind correlation_snapshot \
        --created-after "$RUN_STARTED" --core-url "$CORE_URL" --timeout 60 --interval 2) \
        || { clog "$C_CORRELATE" "correlate" "no correlation_snapshot in 60s"; \
             wait $SCENARIO_PID 2>/dev/null || true; return 1; }
    eval "$snap_out"
    local CORR_SNAPSHOT_ID="$ASSESSMENT_ID"
    clog "$C_CORRELATE" "correlate" "snapshot: $CORR_SNAPSHOT_ID"

    # ── Step 6: Respond + Learn ─────────────────────────
    header "Step 6: Respond + Learn"
    clog "$C_RESPOND" "respond" "waiting for triage verdict from respond worker..."
    local triage_out
    triage_out=$($RUN_BENCH python "$ASSERTIONS" wait-verdict-type triage \
        --created-after "$RUN_STARTED" --core-url "$CORE_URL" --timeout 60 --interval 1) \
        || { clog "$C_RESPOND" "respond" "no triage verdict in 60s"; \
             wait $SCENARIO_PID 2>/dev/null || true; return 1; }
    eval "$triage_out"
    local TRIAGE_ID="$VERDICT_ID"
    clog "$C_RESPOND" "respond" "triage: $TRIAGE_ID"

    # Case (operator queue entry) — created eagerly by respond at incident open
    local case_out
    # This run's case, in any state: one an earlier run left open or resolved
    # in the same core is older than RUN_STARTED [opensrm-478h, opensrm-gtdg],
    # and one the presenter has already claimed in Bench is leased, not
    # pending.
    case_out=$($RUN_BENCH python "$ASSERTIONS" wait-case \
        --service fraud-detect --created-after "$RUN_STARTED" --core-url "$CORE_URL" \
        --timeout 30 --interval 1) \
        || step_failed "step 6: no case visible in 30s"
    if [[ -n "$case_out" ]]; then
        eval "$case_out"
        clog "$C_RESPOND" "respond" "case (bench queue): $CASE_ID  priority=$CASE_PRIORITY"
    fi

    # Wait for scenario-runner to finish — its Recovery phase resets the
    # fake-services. A non-zero exit means a phase did not run as scripted:
    # the demo continues, but fails at the end.
    clog "$C_LEARN" "learn" "waiting for scenario recovery phase..."
    local runner_rc=0
    wait $SCENARIO_PID 2>/dev/null || runner_rc=$?
    [[ $runner_rc -eq 0 ]] \
        || step_failed "step 6: scenario-runner exited $runner_rc; see $OUTPUT_DIR/scenario-runner.log"

    # learn writes the retrospective only once no case is open on the
    # incident and its chain has gone quiet (workers' retrospective_closure),
    # so the operator closes the loop: in nthlayer-bench (`demo.sh demo`),
    # the case's x rejects respond's proposal, recording an override, and
    # resolves the case (opensrm-5rjv). Nothing here resolves it for them
    # [opensrm-478h, Rob 2026-12-17].
    if [[ -n "${CASE_ID:-}" ]]; then
        local resolve_wait="${CASE_RESOLVE_WAIT:-600}"
        case "$resolve_wait" in
            ''|*[!0-9]*)
                step_failed "step 6: CASE_RESOLVE_WAIT must be a whole number of seconds, got '$resolve_wait'"
                resolve_wait="" ;;
        esac
        if [[ -n "$resolve_wait" ]]; then
            clog "$C_LEARN" "learn" "operator: in nthlayer-bench, open case $CASE_ID and press x to reject the proposal and resolve the case"
            if $RUN_BENCH python "$ASSERTIONS" wait-case \
                    --where "id=$CASE_ID" --where state=resolved \
                    --core-url "$CORE_URL" --timeout "$((10#$resolve_wait))" --interval 2 \
                    >/dev/null 2>&1; then
                clog "$C_LEARN" "learn" "case $CASE_ID resolved"
                # The retrospective of this case's incident: respond anchors
                # the case on a trigger of the incident's snapshot (the first
                # breach verdict), which is how learn ties them too.
                local snap_of_case
                if snap_of_case=$($RUN_BENCH python "$ASSERTIONS" wait-assessment-kind correlation_snapshot \
                        --contains "data.parent_ids=${CASE_UNDERLYING_VERDICT:-}" \
                        --core-url "$CORE_URL" --timeout 10 --interval 1 2>/dev/null); then
                    eval "$snap_of_case"
                    local SNAPSHOT_ID="$ASSESSMENT_ID"
                    clog "$C_LEARN" "learn" "waiting for the retrospective of $SNAPSHOT_ID from learn worker..."
                    local retro_out
                    if retro_out=$($RUN_BENCH python "$ASSERTIONS" wait-retrospective \
                            --snapshot-id "$SNAPSHOT_ID" --closed-by quiet \
                            --core-url "$CORE_URL" \
                            --timeout "$(( RETRO_QUIET_MINUTES * 60 + 60 ))" --interval 2 2>/dev/null); then
                        eval "$retro_out"
                        clog "$C_LEARN" "learn" "retrospective: $RETRO_ID"
                    else
                        step_failed "step 6: no retrospective for $SNAPSHOT_ID $(( RETRO_QUIET_MINUTES * 60 + 60 ))s after the case was resolved"
                    fi
                else
                    step_failed "step 6: no correlation_snapshot has case $CASE_ID's verdict ${CASE_UNDERLYING_VERDICT:-<none>} among its triggers"
                fi
            else
                step_failed "step 6: case $CASE_ID not resolved in ${resolve_wait}s"
            fi
        fi
    else
        step_failed "step 6: no case to resolve, so no retrospective"
    fi

    # ── Step 7: Deployment Gate ─────────────────────────────
    header "Step 7: Deployment Gate"
    clog "$C_OBSERVE" "observe" "running deploy gate against payment-api..."
    # The workers package ships a `gate` subcommand (CLI-only per design,
    # not a worker module). Targets payment-api because fraud-detect's 2m
    # reversal_rate window heals before this step runs.
    local gate_out="$OUTPUT_DIR/gate-result.json"
    set +e
    $RUN_WORKERS nthlayer-workers gate \
        --service payment-api \
        --tier critical \
        --core-url "$CORE_URL" \
        > "$gate_out" 2>"$OUTPUT_DIR/gate.err"
    local GATE_EXIT=$?
    set -e

    if [[ -s "$gate_out" ]]; then
        # Read from file directly rather than `cat | while`; under pipefail
        # a broken pipe at the consumer side could otherwise abort.
        while IFS= read -r line; do clog "$C_OBSERVE" "observe" "$line"; done < "$gate_out"
    fi

    # The gate CLI's contract (nthlayer-workers cli.py _run_gate): it prints
    # JSON whose "decision" is APPROVED, WARNING or BLOCKED, and exits 0 for
    # the first two, 2 for BLOCKED, 1 when it could not evaluate. A verdict
    # needs both to agree: uv itself exits 2 when it cannot launch the gate,
    # with no JSON, which must not read as BLOCKED [opensrm-8lnu]. Only the
    # decision is echoed: the gate's own JSON, printed above, says why. The
    # demo adds no reason of its own (opensrm-81g7: it once printed "error
    # budget low" for a gate that had no budget data).
    local GATE_DECISION=""
    GATE_DECISION="$(jq -r '.decision // empty' "$gate_out" 2>/dev/null)" || true
    case "$GATE_EXIT:$GATE_DECISION" in
        2:BLOCKED)
            clog "$C_OBSERVE" "observe" "deploy BLOCKED" ;;
        0:WARNING)
            clog "$C_OBSERVE" "observe" "deploy WARNING" ;;
        0:APPROVED)
            clog "$C_OBSERVE" "observe" "deploy APPROVED" ;;
        1:*)
            clog "$C_OBSERVE" "observe" "deploy gate could not evaluate (exit 1)"
            step_failed "step 7: deploy gate evaluation error (exit 1); see $OUTPUT_DIR/gate.err" ;;
        *)
            clog "$C_OBSERVE" "observe" "deploy gate inconclusive (exit=$GATE_EXIT, decision='$GATE_DECISION')"
            step_failed "step 7: deploy gate inconclusive (exit $GATE_EXIT, decision '$GATE_DECISION'); see $OUTPUT_DIR/gate.err" ;;
    esac

    # Surface the deploy_gate assessment id the gate just emitted into
    # core (opensrm-42y.7). The gate CLI's stdout JSON omits the id
    # (gap also flagged in 42y.5's R5); pulling it from core's assessment
    # store keeps the change demo-side without modifying workers.
    local gate_anchor
    gate_anchor=$($RUN_BENCH python "$ASSERTIONS" wait-assessment-kind deploy_gate \
        --service payment-api --created-after "$RUN_STARTED" --core-url "$CORE_URL" \
        --timeout 15 --interval 1 2>/dev/null) \
        || step_failed "step 7: the gate's deploy_gate assessment not in core after 15s"
    if [[ -n "$gate_anchor" ]]; then
        eval "$gate_anchor"
        clog "$C_OBSERVE" "observe" "deploy_gate assessment: $ASSESSMENT_ID"
    fi
    sleep "$PAUSE"

    # ── Step 8: Portfolio Health (Post-Incident) ────────────
    header "Step 8: Portfolio Health (Post-Incident)"
    clog "$C_OBSERVE" "observe" "polling core for post-incident portfolio_status assessment..."
    # Same renderer as Step 1 (opensrm-42y.3) — pattern (b) per the
    # 42y.16 audit. The audience sees the table again with the same
    # shape, showing whatever core now reports; the before/after
    # comparison is in the matching output format, not in a caption
    # (opensrm-81g7: a fixed "budget exhausted" line once ran under a
    # table of NO_DATA services).
    local post_portfolio
    post_portfolio=$($RUN_BENCH python "$ASSERTIONS" wait-assessment-kind portfolio_status \
        --core-url "$CORE_URL" --timeout 30 --interval 2 2>/dev/null) \
        || step_failed "step 8: no portfolio_status assessment in 30s"
    if [[ -n "$post_portfolio" ]]; then
        eval "$post_portfolio"
        clog "$C_OBSERVE" "observe" "post-incident portfolio assessment: $ASSESSMENT_ID"
    fi
    clog "$C_OBSERVE" "observe" "rendering:"
    $RUN_BENCH python "$ASSERTIONS" render-portfolio --core-url "$CORE_URL" 2>>"$OUTPUT_DIR/render-portfolio.log" \
        | while IFS= read -r line; do clog "$C_OBSERVE" "observe" "$line"; done
    echo ""

    # Provenance via verdict ancestry chain (replaces legacy
    # decision-record content-addressed hashes).
    clog "$C_OBSERVE" "observe" "verdict ancestry chain from triage upward (provenance):"
    show_lineage_tail "$TRIAGE_ID"

    if (( ${#failed_steps[@]} > 0 )); then
        error "Scenario finished with ${#failed_steps[@]} failed step(s):"
        printf '  - %s\n' "${failed_steps[@]}" >&2
        return 1
    fi
    success "Scenario and 8-step trigger chain complete"
}

# ---------------------------------------------------------------------------
# teardown — stop everything and clean up
# ---------------------------------------------------------------------------

stop_pid_file() {
    # Stop a process tracked by a PID file. Uses `kill -0` polling rather
    # than `wait` because `wait` only works for children of the current
    # shell; cmd_teardown often runs in a different shell from cmd_start
    # so the PID is not a descendant. Polls for ~5s before giving up.
    local pid_file="$1" name="$2"
    [[ -f "$pid_file" ]] || return 0
    local pid
    pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
        kill -TERM "$pid" 2>/dev/null && success "  Stopped $name (PID $pid)" \
            || warn "  Could not stop $name (PID $pid)"
        local deadline=$(( $(date +%s) + 5 ))
        while kill -0 "$pid" 2>/dev/null; do
            [[ $(date +%s) -lt $deadline ]] || { warn "  $name (PID $pid) did not exit in 5s"; break; }
            sleep 0.2
        done
    else
        info "  $name (PID $pid) already stopped"
    fi
    rm -f "$pid_file"
}

cmd_teardown() {
    header "NthLayer Demo — Teardown"

    # 0. A verdict-feed sidecar or HTTP server from a start before
    #    opensrm-a5dh removed them: stop it before demo-output/ (its only
    #    PID record) goes.
    stop_pid_file "$OUTPUT_DIR/verdict-feed.pid" "verdict-feed (legacy)"
    stop_pid_file "$OUTPUT_DIR/http-server.pid" "HTTP server (legacy)"

    # 1. Workers + core (saun.3 — replaces individual CLI component
    #    teardown). Order matters: workers stop first so any in-flight
    #    cycles complete before core's API goes away.
    info "Stopping workers..."
    stop_pid_file "$WORKERS_PID_FILE" "workers"

    info "Stopping core..."
    stop_pid_file "$CORE_PID_FILE" "core"

    # 2. Fake services
    info "Stopping fake services..."
    for pid_file in "$OUTPUT_DIR"/fake-*.pid; do
        [[ -f "$pid_file" ]] || continue
        local name
        name="$(basename "$pid_file" .pid)"
        stop_pid_file "$pid_file" "$name"
    done

    # 3. Docker compose down
    if [[ -f "$TEST_DIR/docker-compose.yml" ]]; then
        info "Running docker compose down..."
        docker compose -f "$TEST_DIR/docker-compose.yml" down
        success "Docker stack stopped"
    fi

    # 4. demo-output/ cleanup
    if [[ -d "$OUTPUT_DIR" ]]; then
        info "Removing $OUTPUT_DIR"
        rm -rf "$OUTPUT_DIR"
        success "demo-output/ removed"
    fi

    success "Teardown complete"
}

# ---------------------------------------------------------------------------
# reviewer — the R5 gate's AI reviewer, measured as an ai-gate (opensrm-lw3j)
# ---------------------------------------------------------------------------
#
# Replays the archived R5 gate records as A1 §4.1 nthlayer.decision events
# (test/reviewer_adapter.py) into the collector `start` launched, then shows
# what NthLayer now measures about the reviewer (demo/specs/r5-gate.yaml):
# per lens, its decisions and its block share, as plain series; and the
# gate's outcomes judgment SLO, A1's ratio of incorrect over resolved
# outcomes, built by nthlayer-common's judgment_ratio_query as measure builds
# it. Only gate passes get outcomes, and none is emitted before the first
# escape Rob confirms, so the SLO reads NO_DATA until then (opensrm-qfdv).
# The ratio reads increase() over its window; the demo Prometheus counts a
# replay's first burst only because it ingests a zero at each series'
# created time (test/docker-compose.yml).
#
# The collector counts each event when it arrives, so the replay is paced
# (REVIEWER_RATE events a second, default 20) and its totals live for the
# collector's metric_expiration (60m). Replaying twice counts twice.
# R5_RECORDS_DIR overrides where the gate records are read (default: the
# workspace root's .claude/).

reviewer_promql() {
    # One instant query; prints "label value" lines, the label "-" when the
    # series has none.
    local query="$1" label="$2"
    curl -sf --get "$PROMETHEUS_URL/api/v1/query" --data-urlencode "query=$query" \
        | jq -r --arg l "$label" '.data.result[] | "\(.metric[$l] // "-") \(.value[1])"'
}

cmd_reviewer() {
    header "NthLayer Demo — Measuring the R5 Reviewer"

    local records_dir="${R5_RECORDS_DIR:-$WORKSPACE_ROOT/.claude}"
    local rate="${REVIEWER_RATE:-20}"
    local summary="$OUTPUT_DIR/reviewer-adapter.json"
    local svc='service="r5-gate"'

    if ! curl -sf "$CORE_URL/health" >/dev/null 2>&1; then
        error "core is not answering at $CORE_URL — run ./demo/demo.sh start first"
        exit 1
    fi
    if ! curl -sf "$PROMETHEUS_URL/-/ready" >/dev/null 2>&1; then
        error "Prometheus is not ready at $PROMETHEUS_URL — run ./demo/demo.sh start first"
        exit 1
    fi
    if ! compgen -G "$records_dir/r5-state-*-completed.json" >/dev/null; then
        error "no r5-state-*-completed.json under $records_dir (set R5_RECORDS_DIR)"
        exit 1
    fi
    mkdir -p "$OUTPUT_DIR"

    rm -f "$summary"
    # Counters are cumulative and outlive a replay by the collector's
    # metric_expiration (60m): wait for this replay's decisions and
    # outcomes on top of whatever an earlier one left.
    local events_q="sum(nthlayer_decisions_total{$svc}) + (sum(nthlayer_outcomes_total{$svc}) or vector(0))"
    local before
    before=$(reviewer_promql "$events_q" "-" | awk '{print int($2)}') || before=0
    before=${before:-0}
    info "Gate records: $records_dir"
    info "Replaying the reviewer's decisions at $rate a second ..."
    $RUN_REVIEWER python "$TEST_DIR/reviewer_adapter.py" \
        --records "$records_dir" --rate "$rate" --summary "$summary"
    local want
    want=$(jq '[.decisions[], .outcomes[]] | add // 0' "$summary")
    success "emitted $(jq '[.decisions[]] | add // 0' "$summary") decisions and $(jq '[.outcomes[]] | add // 0' "$summary") outcomes ($(jq -c .skipped "$summary") skipped)"

    info "Waiting for the collector's counts to reach Prometheus ..."
    local seen=0 i
    for i in $(seq 1 60); do
        # A failed poll is retried, not fatal under set -e.
        seen=$(reviewer_promql "$events_q" "-" | awk '{print int($2)}') || seen=0
        [[ "${seen:-0}" -ge $((before + want)) ]] && break
        sleep 2
    done
    if [[ "${seen:-0}" -lt $((before + want)) ]]; then
        error "Prometheus counts $(( ${seen:-0} - before )) of this replay's $want events after 120s"
        exit 1
    fi
    success "Prometheus counts all $want"
    if [[ "$before" -gt 0 ]]; then
        warn "the totals below include $before events from an earlier replay (they expire 60m after it)"
    fi

    echo ""
    info "Decisions per lens (nthlayer_decisions_total, plain series):"
    reviewer_promql "sum by (decision_type) (nthlayer_decisions_total{$svc})" decision_type \
        | sort | while read -r lens n; do info "  $(printf '%-12s %6d' "$lens" "$n")"; done
    info "Block share per lens (no SLO on it):"
    # A lens with no block has no block series: `or ... * 0` gives it 0%.
    reviewer_promql "(sum by (decision_type) (nthlayer_decisions_total{$svc,decision_value=\"block\"}) or sum by (decision_type) (nthlayer_decisions_total{$svc}) * 0) / sum by (decision_type) (nthlayer_decisions_total{$svc})" decision_type \
        | sort | while read -r lens v; do info "  $(awk -v l="$lens" -v v="$v" 'BEGIN { printf "%-12s %6.1f%%", l, v * 100 }')"; done

    echo ""
    # The SLO's window as core serves it; the ratio nthlayer-common builds
    # from it is the one measure evaluates for an outcomes judgment SLO.
    local window
    window=$(curl -sf "$CORE_URL/manifests" \
        | jq -r '.[] | select(.name=="r5-gate") | .slos[] | select(.judgment_type=="outcomes") | .window')
    if [[ -z "$window" || "$window" == "null" ]]; then
        error "core does not serve r5-gate's outcomes judgment SLO (demo/specs/r5-gate.yaml)"
        exit 1
    fi
    local query
    query=$($RUN_REVIEWER python -c 'import sys
from nthlayer_common.manifest.judgment_series import judgment_ratio_query
print(judgment_ratio_query("outcomes", "r5-gate", sys.argv[1]))' "$window")
    local ratio
    ratio=$(reviewer_promql "$query" "-" | awk '{print $2}')
    info "Clean gates that held up (r5-gate outcomes SLO over $window, target 95%):"
    if [[ -z "$ratio" ]]; then
        info "  NO_DATA (no resolved outcome yet: none is emitted before the first confirmed escape)"
    else
        info "  SLI $(awk -v v="$ratio" 'BEGIN { printf "%.1f", (1 - v) * 100 }')% — incorrect outcomes are escapes Rob confirmed"
    fi
    success "Reviewer measured. measure evaluates the SLO each cycle (60 s)."
}

# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------

usage() {
    echo ""
    echo "Usage: $(basename "$0") {start|demo|scenario|reviewer|teardown}"
    echo ""
    echo "  start     — pre-flight, Docker stack, fake services, core + workers"
    echo "  demo      — live view: nthlayer-bench here, Grafana + Prometheus in the browser"
    echo "  scenario  — run cascading failure scenario (8-step trigger chain)"
    echo "  reviewer  — replay the R5 gate records: NthLayer measuring an AI reviewer"
    echo "  teardown  — stop everything and clean up"
    echo ""
    echo "Note: to re-run the scenario from a clean baseline, run teardown"
    echo "then start again — Prometheus TSDB is not volume-mounted, so this"
    echo "wipes residual samples that can otherwise degrade the Step 1"
    echo "portfolio baseline (5m PromQL lookback)."
    echo ""
}

# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

# Only when run, not when sourced: test/test_demo_scenario_exit.sh sources this
# file to drive cmd_scenario against stubs [opensrm-8lnu].
[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0

COMMAND="${1:-}"

case "$COMMAND" in
    start)    cmd_start ;;
    demo)     cmd_demo ;;
    scenario) cmd_scenario ;;
    reviewer) cmd_reviewer ;;
    teardown) cmd_teardown ;;
    *)
        error "Unknown command: '${COMMAND}'"
        usage
        exit 1
        ;;
esac
