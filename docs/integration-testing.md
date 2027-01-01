# NthLayer integration testing

Seven test surfaces in `test/`, three of which share a boot/teardown
library. See script headers for invocation details; this file is the
cross-reference.

## Which checks test siblings at `main` (opensrm-nzs2.7)

The consumers test the nthlayer-common their floor declares
(`docs/superpowers/decisions/dependency-pinning-and-release-cadence.md`,
rule 1). The front door's seam checks do the opposite on purpose: they check
the siblings out at `main` (a checkout with no `ref:` is the default branch,
`main` too), so a seam break between unreleased trees shows here before
anyone releases it. Each one is a canary by design, not a version under
test. Decided 2026-12-23; every check keeps its ref.

| Workflow | Siblings at `main` | Required check |
|---|---|---|
| `change-ingestion-seam.yml` | common, core, workers | no |
| `component-state-seam.yml` | common, core, workers | no |
| `core-feed-lease-seam.yml` | common, core | no |
| `eval-harness.yml` | common, core, workers | no |
| `infra-case-seam.yml` | common, core, workers | no |
| `night-shift.yml` | common, core, workers, bench | no |
| `override-binding-smoke.yml` | common, core, override-adapter | no |
| `retrospective-seam.yml` | common, core | no |
| `slo-kind-seam.yml` | generate, workers, core, bench (source only) | no |
| `takeover-seam.yml` | common, core, workers | no |
| `docs-drift.yml` | every member (citations only) | no |
| `demo-generate.yml` | common, generate | yes |
| `demo-paths.yml` | common, core, bench | yes |

Not in the table: `error-budget-seam.yml` and `demo-specs.yml` test the
published packages; `integration-three-tier.yml` runs a `main` leg and a
`released` leg (`scripts/three_tier_refs.py`); `r5-record-curamoir.yml`
pins cúramóir and runs its `main` only nightly; `canary-watch.yml` reads
the consumers' own canaries, floor scripts and lock refreshes on `main` through the API,
testing nothing itself (opensrm-nzs2.10).

When one goes red because a sibling's `main` moved, the answer is a bead in
that sibling's lane (or in the front door, if the harness is what drifted),
as for a consumer's red common canary. It is never a pin to a release. The
two required ones block front-door PRs while red, which is intended: `demo.sh`
drives those siblings' `main`, and the demo breaking is the thing to fix.

## Test scripts

- `test/test_demo_paths.sh` — path-resolution regression guard
  (opensrm-oey5). Asserts `bash -n demo/demo.sh` passes and that
  `demo/_paths.sh` resolves `FRONTDOOR_ROOT` to this repo and
  `WORKSPACE_ROOT` to the parent dir containing
  `nthlayer-{core,workers,bench,common}`. Runs in <1s, no Docker.
  Test 4 checks demo.sh's core start commands against the scripts and
  subcommands core declares, read from `../nthlayer-core`
  (opensrm-92z3.1). CI: `.github/workflows/demo-paths.yml` (push/PR to
  main and nightly, with a sparse checkout of core's main).
- `test/test_demo_specs_load.py` — every manifest in `demo/specs` loads
  through the published nthlayer-common. Every SLO of an srm/v1 demo spec must declare
  `indicator.query`, and the loaded SLOs must be exactly the file's,
  each with that query unchanged as `indicator_query` (opensrm-gx3e).
  The live counterpart of nthlayer-common's snapshot test (opensrm-t93o).
  `r5-gate.yaml` is v2: its one SLO, an `outcomes` judgment SLO, loads
  with no query of its own, and its `outcome_signal.window` is the one
  `test/reviewer_adapter.py` reads (opensrm-qfdv). Runs in <1s, no Docker.
  CI: `.github/workflows/demo-specs.yml` (push/PR to main, nightly).
- `test/test_demo_specs_migrate.py` — every srm/v1 manifest in `demo/specs`
  migrates with the published nthlayer-generate (`nthlayer
  migrate-manifest`) to a v2 manifest that loads, with the same SLOs:
  a classical SLO keeps its name and query; a judgment SLO keeps its type
  and loads as `{service}-{type}`, the v2 parser's name for an inline
  judgment item (opensrm-jg1e, opensrm-a742). Runs in a few seconds, no Docker.
  CI: `.github/workflows/demo-specs.yml` (push/PR to main, nightly).

  Two sibling repos keep **copies** of `demo/specs` for their own tests:
  nthlayer-generate (`tests/fixtures/demo_specs/`) and nthlayer-common
  (`tests/fixtures/demo-specs/`). The two tests above check the live
  files, so a change here is caught here; the copies do not follow it.
  After changing a demo spec, refresh both copies and the source commit
  each one's README names.
- `test/test_demo_start_lock.sh` — concurrent-invocation start-lock
  regression guard (opensrm-36es). Exercises `cmd_start`'s 0a guard
  with a stub that skips the full boot, asserting: two concurrent
  invocations → exactly one wins; stale lock (PID 99999, owner-tag
  match) → reclaimed with `warn`; lock dir present but `pid`/`owner`
  missing → treated as stale; PID alive but owner-tag missing or
  mismatched → treated as stale (catches PID-recycle false
  positives); EXIT hook removes the lock on normal exit, on `exit 1`
  (0b refusal), and on SIGINT. Runs in ~5s, no Docker. CI:
  `.github/workflows/demo-start-lock.yml` (push/PR to main).
- `test/test_otel_collector.py` — the OTel Collector config
  (`test/otel-collector.yaml`, opensrm-s4ui) turns A1 §4.1-§4.3 log
  events into `nthlayer_decisions_total`, `nthlayer_reversals_total` and
  `nthlayer_outcomes_total` with the §4.5 labels, and the
  `nthlayer_decision_confidence` gauge (opensrm-taz2), and that the
  verdict-accuracy dashboard's reversal-rate panel reads the A1 series
  rather than the retired `nthlayer_verdict_reversal_rate` (opensrm-sz3a).
  Runs the otelcol-contrib image pinned in `test/docker-compose.yml`, sends fixed OTLP/HTTP JSON
  events, asserts names, labels, counts, gauge values and exclusions. Needs Docker and
  fails (never skips) without it. CI: `.github/workflows/otel-collector.yml`
  (push/PR to main).
- `test/test_jmy18_smoke.py` — the override-binding seam (opensrm-jmy.18):
  the real override-adapter sidecar against the real core app in one
  process over an ASGI transport. Asserts the binding counter increments,
  core's verdict reads `outcome.status=overridden`, and the sidecar reports
  the core binding `ok`. No Docker. CI:
  `.github/workflows/override-binding-smoke.yml`, siblings at `main`
  (nightly, and PRs touching it; opensrm-qgmy).
- `test/test_change_ingestion_seam.py` — the change-ingestion seam
  (opensrm-l6qh.4): a deploy and a quality breach posted to the real core
  app, workers' real correlate module run against it, and respond's
  investigation prompt built from the snapshot core returns, in one
  process over an ASGI transport. Asserts the deploy on the breached
  service's dependency is attached (`change_lookup.status` `ok`,
  `dependency_of` the breached service) and named in the prompt, and that
  an unrelated service's deploy, one older than the lookback, one after the
  skew allowance and one in another environment are not. No Docker. CI:
  `.github/workflows/change-ingestion-seam.yml`, siblings at `main`
  (nightly, and PRs touching the test, the workflow or `pyproject.toml`).
  It also asserts the breach's SLO, value and target reach the prompt
  (opensrm-pf17.1).
- `test/test_infra_case_seam.py` — the infrastructure-breach case seam
  (opensrm-jxp4, from opensrm-czlx): an observe `slo_status` breach posted
  to the real core app, workers' real correlate and respond modules run
  against it, in one process over an ASGI transport. Asserts correlate's
  snapshot has no `parent_ids`, and that respond's one case is anchored on
  the first verdict of its chain, triage's, which names the snapshot as
  context; that `GET /cases/{id}` is ok, the anchor's ancestors are a 200
  and its descendants are the rest of the chain; and, with triage's model
  call failing, the same of its degraded escalation. No Docker. CI:
  `.github/workflows/infra-case-seam.yml`, siblings at `main` (nightly, and
  PRs touching the test, the workflow or `pyproject.toml`).
- `test/test_takeover_seam.py` — the takeover seam (opensrm-hkcw): two
  workers runners, each with the real correlate and respond modules, against
  the real core app in one process over an ASGI transport, with core's lease
  times shortened to three seconds. Asserts that the second runs nothing while
  core says the first holds the leases, through a cycle longer than the
  lease; that after a kill it gets them only once they expire, and finishes
  the incident from the verdicts already stored; and that after a clean stop
  it goes on from the saved state without calling a model. Core ends with one
  snapshot, one case and one verdict per agent step. No Docker. CI:
  `.github/workflows/takeover-seam.yml`, siblings at `main` (nightly, and
  PRs touching the test, the workflow or `pyproject.toml`).
- `test/test_component_state_seam.py` — the component-state seam
  (opensrm-gjf0, from opensrm-youu): the runner `nthlayer-workers serve`
  builds, with every module it registers (a module with no entry in the
  test, or an entry for a module no longer registered, fails it). Each
  stateful module is given state shaped from its own `get_state()`, the
  runner's shutdown save PUTs it to the real core app, a second runner's
  restore GETs it into fresh modules, and their `get_state()` must equal
  what was saved; a stateless module must save `{}`. No Docker. CI:
  `.github/workflows/component-state-seam.yml`, siblings at `main`
  (nightly, and PRs touching the test, the workflow or `pyproject.toml`).
- `test/test_eval_harness.py` and `test/test_eval_grade.py` — the respond
  eval (opensrm-pf17.2, `eval/README.md`): case-file validation, decoys and
  change IDs; the sample cases run through the real core app and workers'
  real correlate and respond modules, every agent included, in one process;
  no provenance value in any core table afterwards; `eval/run_eval.py` end
  to end; and one grader test per scoring rule. On the canned LLM stub, so
  no model is called. No Docker. CI: `.github/workflows/eval-harness.yml`,
  siblings at `main` (nightly, and PRs touching `eval/`, the tests or the
  workflow).
- `test/test_sim_*.py` — Night Shift (epic opensrm-b845, `sim/README.md`).
  `test_sim_generator.py` and `test_sim_schedule.py` check the generated
  incidents and the cooldown; `test_sim_operator.py` drives generated
  incidents through the real core app, correlate and respond with scripted
  model answers, and compares the simulator's records with the Bench's own;
  `test_sim_report.py` checks the report's numbers. `test_sim_run_loop.py`
  (opensrm-xjgb.2) runs stub nights against a real core process over HTTP:
  one killed before each write to core or disk and resumed comes to what an
  uninterrupted one does, nothing in core's tables says what was injected,
  and the spend caps stop a night whose model is a fake transport. No model
  is called. No Docker. CI: `.github/workflows/night-shift.yml`, siblings at
  `main` (nightly, and PRs touching `sim/`, `eval/`, the tests or the
  workflow).
- `test/test_three_tier_content.py` — the content options of
  `three_tier_assertions.py`'s `wait-*` commands, heartbeat health and the
  bench case check, against the real core app in one process
  (opensrm-yze8). Each check is shown to accept the row workers writes and
  to refuse one with wrong content, the always-`critical` breach of
  opensrm-pa2w included. No Docker. CI: `retrospective-seam.yml`, with the
  test below.
- `test/test_three_tier_retrospective.py` — the retrospective commands of
  `three_tier_assertions.py` (`snapshot-of-verdict`,
  `assert-no-retrospective`, `resolve-cases-for-snapshot`,
  `wait-retrospective`) against the real core app in one process over an
  ASGI transport (opensrm-mtxr). Also pins core's half of the seam learn
  leans on: the descendants of a snapshot id are respond's chain, and
  resolving a case takes it out of the open states. No Docker. CI:
  `.github/workflows/retrospective-seam.yml`, siblings at `main` (nightly,
  and PRs touching the test or the helper). The same workflow runs
  `test/test_three_tier_lib.sh`, which checks `_three_tier_lib.sh`'s
  `tt_valid_quiet_minutes`: the quiet period given to workers must be a
  plain number of at least 0.5 minutes.
- `test/integration-three-tier.sh` — **canonical E2E** P5.1 three-tier
  ship-readiness test (real core API + workers + bench-via-API). Boots
  Docker stack, drives reversal_rate breach via fake-service, asserts
  verdict chain end-to-end. Sources `_three_tier_lib.sh` for
  preflight/boot/teardown (270 lines, down from 371). CI integration:
  `.github/workflows/integration-three-tier.yml` (workflow_dispatch +
  nightly cron 04:00 UTC, timeout 15 min). Supersedes
  `test/integration-chain.sh` (retired opensrm-u5dw).
- `test/integration-thresholds.sh` — judgment thresholds end to end
  (opensrm-x0r9). Sources `_three_tier_lib.sh` and boots the same stack,
  with core reading `test/fixtures/thresholds/specs/` (two ai-gate
  manifests with a calibration `judgment_threshold`, shape from opensrm's
  `spec/v2/examples/judgment-thresholds/calibration-both-bounds.yaml`) and a
  static exposition (`test/fixtures/thresholds/exposition/metrics`) served
  on a port `prometheus.yml`'s fake-services job scrapes. The exposition
  carries `nthlayer_calibration_ece` / `nthlayer_calibration_brier`, the
  A1 §4.5 names `THRESHOLD_SERIES` reads since nthlayer-common 5.15.0; the
  run checks the fixture against the installed `THRESHOLD_SERIES` before it
  waits, so a rename fails there rather than as a timeout (opensrm-v4aq).
  Workers run with
  `MEASURE_THRESHOLD_INTERVAL=5`, `MEASURE_THRESHOLD_AUTONOMY` unset
  (default off). Asserts via core's API: a `judgment_threshold_evaluation`
  for `calibration-breach-gate` with `maximum_expected_calibration_error`
  breach at the scraped 0.12; a `quality_breach` with `threshold_type`
  calibration, severity `high`, `breaching_bounds` naming exactly that
  bound, and a parent that is that breaching evaluation; and, as the
  negative control, a within evaluation and no `quality_breach` for
  `calibration-within-gate`. Defaults to its own ports (core 8100,
  fake-service 8006, exposition 8007, Prometheus 9190, collector
  4417/4418/8989) and compose project `nthlayer-thresholds`, so it does not
  collide with the three-tier test; it cannot run beside the demo, which
  holds 8001-8008, the only ports `test/prometheus.yml` scrapes. Runs in ~15s once
  environments are resolved. CI: the `thresholds` job of
  `.github/workflows/integration-three-tier.yml` (same triggers; checks out
  common, core and workers at `main`, no bench).
- `test/e2e-test.sh` — 9-step CLI-driven E2E test (opensrm-saun.2).
  Sources `_three_tier_lib.sh` for preflight/boot/teardown
  (391 lines, down from 458). See script header.
- `test/_three_tier_lib.sh` — shared boot/teardown library
  (opensrm-saun.2.1). Sourced by `integration-three-tier.sh`,
  `e2e-test.sh` and `integration-thresholds.sh`. Four helpers:
  - `preflight_required_commands [extra...]` (checks
    docker/uv/curl/python3/jq/lsof + optional extras).
  - `preflight_port_conflicts CORE_PORT FAKE_PORT` (EADDRINUSE
    catcher; skips Prometheus 9090 since that's inside Docker).
  - `boot_three_tier_stack ...` (Docker compose + Prometheus poll +
    fake-service + core + workers + heartbeat wait; sets globals
    CORE_PID / WORKERS_PID / FAKE_PID / DOCKER_UP). Host ports of the
    compose stack follow `NTHLAYER_TEST_PROMETHEUS_PORT`,
    `NTHLAYER_TEST_OTLP_GRPC_PORT`, `NTHLAYER_TEST_OTLP_HTTP_PORT` and
    `NTHLAYER_TEST_OTEL_METRICS_PORT` (defaults 9090 / 4317 / 4318 /
    8889), and fake-service sends its OTLP events to the gRPC one;
    `COMPOSE_PROJECT_NAME` separates concurrent stacks.
  - `teardown_three_tier_stack ...` (disarms INT/TERM trap to
    prevent recursive teardown, ordered SIGTERM
    workers → core → fake-service, `docker compose down
    --remove-orphans`; success removes WORK_DIR, failure preserves
    logs at `/tmp/<save-prefix>-debug-<ts>` and calls optional
    `tt_known_blockers` hook).

  Hook pattern: callers define
  `tt_log` / `tt_info` / `tt_pass` / `tt_fail` / `tt_known_blockers`
  before sourcing; fallbacks provided. Normalises two inconsistencies
  from the originals: trap-disarm for recursive teardown is now
  centralised; known-blocker text is an optional caller hook instead
  of hardcoded.

## Lint

Every Python file under `test/`, `demo/`, `scripts/` and `eval/` is linted by
the `python-lint` job in `.github/workflows/ci.yml` using the ecosystem
ruff floor (`py311`, `line-length=100`, the same `select` set as
`nthlayer-common`). Local invocation:

```bash
uvx ruff@0.15.15 check test/ demo/ scripts/ eval/
```

## `demo/demo.sh` — `cmd_start` guard sequence

Three ordered guards at the top of `cmd_start` (opensrm-m7su +
opensrm-36es):

- **0a — `.start.lock` concurrent-invocation mutex.** Lock dir at
  `$OUTPUT_DIR/.start.lock` holding `pid` (owning shell
  `${BASHPID:-$$}`) + `owner` (literal `demo.sh-start-lock`).
  The winner is whoever creates the `pid` file exclusively (bash
  noclobber, `O_EXCL`), after a `mkdir` of the lock dir. `mkdir`'s
  exit status alone is not a test-and-set on every host: uutils
  `mkdir` on Ubuntu 26.04 let 3 of 20 racers through (opensrm-s41c).
  (A shell `mv` into an existing directory moves *into* it rather
  than failing, so an `mv`-rename dance does not help either.) The
  owner tag is written right after the pid; a concurrent
  reader uses `_read_lock_state` to poll up to ~200ms for the
  metadata to appear before making a decision (tolerates the
  establish window). Stale-lock reclaim requires the recorded PID to
  fail `kill -0` AND the owner tag to match the literal — protects
  against PID recycling pointing the cleanup logic at the user's
  IDE. If the 200ms poll completes with empty pid or owner, the
  caller refuses with a manual-cleanup hint rather than
  auto-reclaiming (false refusal costs one `rm -rf`; false reclaim
  under load would produce concurrent boots — the exact bug this
  guard prevents). Cleanup via the `_demo_cleanup` registry
  (single EXIT trap, composable hooks) so future cleanup-needing
  code can append rather than clobber. A
  `_DEMO_START_LOCK_ESTABLISHING` sentinel lets the cleanup hook
  also rm a half-built lock when SIGINT lands between `mkdir` and
  the metadata `echo`s, but only while there is no pid file: a pid
  file that is not ours means another racer holds the lock, even
  while it is still empty (created, not yet written; opensrm-1c0f).
  For the same reason compare-and-rm removes nothing when the pid it
  was asked to match is empty. The cost: a holder interrupted between
  its own pid create and write leaves a lock that the next start
  refuses with the manual-cleanup hint.
  Refuses to run if `$OUTPUT_DIR` is a symlink.
- **0b — live-process refusal.** Walks the canonical PID files
  (`fake-*.pid`, `workers.pid`, `core.pid`); if
  any process is alive, refuse with the recovery hint to run
  `./demo.sh teardown` first.
- **0c — stale PID file reconciliation.** Same canonical PID files;
  for any PID file whose process is dead, clean up via
  `stop_pid_file` before binding new processes.

After the guards, `cmd_start` runs `nthlayer-generate
generate-recording-rules` over every spec in `demo/specs` into
`$OUTPUT_DIR/rules` before Prometheus starts, mounts that directory through
`test/docker-compose.yml`'s `NTHLAYER_GENERATED_RULES_DIR` (other compose
users get the empty tracked `test/generated-rules/`), reloads Prometheus and
waits until every file is loaded. A spec generate refuses, or a file
Prometheus does not load, fails the start. observe's error budgets come from
these rules and nothing else, so without them every SLO reads NO_DATA
(opensrm-oj7a; test: `test/test_demo_generate.sh`).

`cmd_start` also brings up Grafana (anonymous Viewer on :3000, or on
`NTHLAYER_TEST_GRAFANA_PORT`, which compose and demo.sh both read; the
Prometheus datasource provisioned) and waits up to `GRAFANA_WAIT` seconds
(default 30) for `/api/health`; when it gives up, `docker compose -f
test/docker-compose.yml logs grafana` says why. It then
loads nthlayer-generate's own dashboards: `generate-dashboard` over every
spec in `demo/specs`, each file POSTed as written to `/api/dashboards/db`
(it is that API's body, which file provisioning cannot read) as Grafana's
admin, whose password `test/docker-compose.yml` and demo.sh both take from
`NTHLAYER_GRAFANA_ADMIN_PASSWORD` (default `admin`). A spec generate refuses,
or a dashboard Grafana does not store, fails the start (opensrm-ama5; test:
`test/test_demo_dashboards.sh`). The live
view is `./demo/demo.sh demo`: it refuses unless core answers, prints and
opens Grafana and Prometheus's graph of `slo:error_budget_remaining:ratio`,
and runs `nthlayer-bench --core-url` against the demo core in the terminal
(with no terminal it prints the command instead). It passes `--operator`,
`$NTHLAYER_OPERATOR` or else the login name, because on a core without tokens
the Bench takes an approve or a reject only from a named operator
(opensrm-b0pd0). The demo no longer serves
nthlayer-site: the site's walkthrough is example data, not the running stack
(opensrm-a5dh; test: `test/test_demo_live_view.sh`).

Running `./demo/demo.sh scenario` again against one `start`: the waits for
the run's own rows (breach, snapshot, triage, case, deploy_gate) take
`--created-after` the run's start, so it never reads an earlier run's rows
(opensrm-gtdg). It still needs a fresh breach, and measure emits one only
when an SLO moves into breach: while fraud-detect's SLO is still in breach
from the last run, step 3 fails after 180s. Run `teardown && start` between
runs, or wait for the SLO to recover.

Once the fake services are up, `cmd_start` waits until Prometheus reports
every scrape target in `test/prometheus.yml` up (`/api/v1/targets`), for
up to `SCRAPE_TARGETS_WAIT` seconds (default 30), and fails naming each target still down and its last scrape error. Before this
the start said "Infrastructure ready" while Prometheus reached none of the
fake services, and every SLO read NO_DATA for the whole scenario with no
error (opensrm-adza; test: `test/test_demo_scrape_targets.sh`, and against
the pinned Prometheus in `test/test_demo_generate.sh`).

With `ANTHROPIC_API_KEY` and no `NTHLAYER_MODEL`, the demo names no model, so
the workers use nthlayer-common's default. That needs nthlayer-workers 9.3.0
or later: an older checkout's agents use a default of their own, which is
retired (opensrm-s6f4m; test: `test/test_demo_model.sh`).

Every `uv run` demo.sh points at a sibling component is `--frozen`, so the
demo never rewrites a sibling's `uv.lock`, however stale a common release has
made it (opensrm-rav4; test: `test/test_demo_frozen_locks.sh`).

The three-tier harnesses do the same by default (opensrm-ruhn): every `uv run`
that `integration-three-tier.sh`, `integration-thresholds.sh`, `e2e-test.sh`,
`learn-recommendations-integration.sh` and `_three_tier_lib.sh` aim at a
sibling is `--frozen`, through the lib's `TT_UV_RUN`, and each run prints its
mode. `THREE_TIER_RELOCK=1` drops `--frozen`; any value but `1`, `0` or unset
is refused. `integration-three-tier.yml` sets it on both its jobs, because the
`released` leg tests released components against the latest released
nthlayer-common by letting uv relock (opensrm-1uth), on fresh checkouts. Set
it locally only in a throwaway workspace: it rewrites the siblings' `uv.lock`.
The two harnesses no workflow runs (`e2e-test.sh`,
`learn-recommendations-integration.sh`) are always frozen: each refuses
`THREE_TIER_RELOCK` set to anything but unset or `0`, before it makes
anything, and prints its mode (opensrm-f96t). The same test checks all of
this, the workflow's two jobs included, and that each harness that boots the
stack aims its `uv` calls at the front door's siblings, not at directories
inside it (opensrm-f6t4). The frozen check itself is
`test/check_uv_frozen.py`, which tests its own reading of each `uv` spelling
first.

### Linux hosts

The fake services, core and workers run on the host; Prometheus runs in a
container on the compose network (`test_default`, its own `br-*` bridge) and
scrapes them at `host.docker.internal`, which compose maps to the host
gateway. A host firewall that allows Docker traffic only on `docker0` drops
those scrapes: on one Linux host, ufw's Docker rules covered `docker0` alone, and
every fake-service target was down until the bridge was allowed. Allow the
compose network's subnet to reach the host's ports 8001-8008:

```bash
subnet=$(docker network inspect test_default -f '{{(index .IPAM.Config 0).Subnet}}')
sudo ufw allow from "$subnet" to any port 8001:8008 proto tcp
```

`./demo/demo.sh start` names the down targets when this is the cause.

For worker pipeline architecture see
`docs/superpowers/specs/2026-04-25-p3-e1-respond-coordinator-worker-design.md`.
For demo orchestration see `demo/demo.sh` header and
`demo/scenario-cascading-failure.yaml`.

## `test/integration-three-tier.sh` — harness details

Boot/teardown logic (preflight, stack startup, trap disarm, log
preservation) is now in `test/_three_tier_lib.sh`. The details below
describe the full behaviour; the library owns the implementation.

Env overrides: `CORE_PORT` (default 8000), `FAKE_PORT` (default
8001), `PROMETHEUS_URL` (default `http://localhost:9090`),
`LATENCY_BUDGET_SECONDS` (default 30).

Repo resolution: `FRONTDOOR_ROOT` = this repo root; `WORKSPACE_ROOT`
= `FRONTDOOR_ROOT/..` — resolves sibling repos the same way in both
local sibling-repo layout and CI checkout layout.

`RUN_BENCH` (`uv run --directory nthlayer-bench`) is used for running
the assertions helper (not just bench commands) because
`test/three_tier_assertions.py` imports
`nthlayer_bench.sre.case_bench`.

`test/three_tier_assertions.py` surface — integration-test
subcommands `wait-heartbeat`, `wait-verdict-type`,
`wait-assessment-kind`, `wait-case`, `assert-lineage`,
`fetch-case-via-bench`, `assert-latency`, and for
`integration-thresholds.sh` `wait-threshold-evaluation`,
`wait-threshold-breach`, `assert-no-verdict` (all KEY=value-on-stdout
for `eval`-capture by `cmd_scenario`); plus the demo-only
`render-portfolio` (opensrm-42y.3) which prints the canonical Step 1
portfolio table by joining latest `portfolio_status` + per-service
`slo_status` assessments. `render-portfolio` is fail-open with exit
0 on any error — do not reuse in assertions.

Step 4 is rendered by `demo/render_explanation.py` (opensrm-42y.4),
a standalone helper invoked via `$RUN_WORKERS` rather than
`$RUN_BENCH` because the `ExplanationEngine` it drives lives in
`nthlayer-workers` and is not in the bench venv. Same fail-open /
stdout=narrative / stderr=diagnostic / not-for-assertions contract
as `render-portfolio`. Fetches `slo_status` + `drift_signal` via
core's HTTP API into a `MemoryAssessmentStore`, runs
`ExplanationEngine.explain_service(service, store)`, formats each
`BudgetExplanation` via
`nthlayer_common.explanation.format_explanation` table form.
Empty-`--service` guarded at the argparse boundary; `limit=200` on
the per-kind fetch caps results; `limit=0` is NOT a "fetch all"
sentinel for the core HTTP API — it returns zero rows (regression
introduced under 42y.4 R5 Pass 3, caught and fixed in 42y.9 E2E
sign-off, commit c1307a4).

### Boot sequence (always-fresh)

1. `docker compose up -d prometheus otel-collector` — the collector
   counts fake-service's OTLP events into the `nthlayer_*` series the
   fraud-detect manifest reads (opensrm-s4ui); Grafana/AlertManager
   omitted (flaky file-mount, not queried by assertions).
2. Poll Prometheus `/-/ready` (60s).
3. Start `fake-service.py --name fraud-detect --type ai-gate` under
   `uv run --directory nthlayer-common --extra otel --with
   prometheus-client` (15s health check, after the environment resolves).
4. Start `nthlayer-core serve` with `NTHLAYER_STORE_PATH` +
   `NTHLAYER_MANIFESTS_DIR`; poll `/health` (30s); sanity-check
   `GET /manifests` returns ≥1 manifest.
5. Start `nthlayer-workers serve` with `NTHLAYER_LLM_STUB=canned`
   and all cycle intervals 5s
   (`--collect-interval 5 --measure-interval 5
   --correlate-interval 5 --respond-interval 5`); poll for first
   heartbeat (30s).

Trigger:
`POST /control {"reversal_rate": 0.08, "rps": 100}` to fake-service.

### Verdict chain assertions

Timeouts chosen for the Prometheus 2m window:

1. `wait-verdict-type quality_breach --service fraud-detect` (180s).
2. `wait-assessment-kind correlation_snapshot --service fraud-detect` (30s).
3. `wait-verdict-type triage --service fraud-detect` (60s).
4. `wait-case --service fraud-detect` (60s).

Steps 1, 2 and 4 wait for a row with the right content, not for any row
(opensrm-yze8, from the opensrm-hyxa review). opensrm-pa2w was a breach
severity that was always `critical` while this test passed, because it
only asked whether a breach existed.

- The breach (1) is the `reversal_rate` SLO's, against the manifest's
  target of 98.5, and `--severity-by-budget` checks that its severity is
  the one nthlayer-workers' documented thresholds give for the target and
  value the same verdict reports (under 200% of the error budget low,
  200% to under 500% high, 500% and over critical). No one severity is expected: the
  first breach fires wherever the SLI is when it crosses the target, and a
  run on 2026-11-27 saw `low`. Both numbers must be percentages, so a
  ratio in either field fails. The breach's values are read with
  `--where payload.<key>`: `metadata.custom` when the verdict is in
  `Verdict.to_dict`'s shape (opensrm-bdpr), else the legacy top-level
  `data`, decided by the verdict's shape, never key by key (opensrm-ff9w).
  The threshold breach of `integration-thresholds.sh` is read the same way,
  with its summary from `subject.summary` and its assessment from its
  `evidence` relation in the new shape. The fallback goes once workers
  5.0.0 is the harness's floor.
- The snapshot (2) names this run's breach in `data.parent_ids`, is
  fraud-detect's, and counts at least one event.
- The case (4) is anchored on this run's breach (`underlying_verdict`).
  Its priority is printed and not asserted: what priority an AI-gate
  breach should get is not settled.
- The bench step asserts bench returns that case, not any case, and the
  boot waits for a heartbeat core reports `healthy`.

The options are `--where PATH=VALUE`, `--contains PATH=VALUE` and
`--at-least PATH=NUMBER` on the three `wait-*` commands. Rows that do not
match are skipped, so a newer unrelated row cannot be taken by mistake,
and a timeout names what the rows it saw carried. `demo/demo.sh` uses the
commands without them: it paces a demo and asserts nothing.

learn's retrospective is asserted last, after the bench and latency steps
(opensrm-mtxr), because it needs the case resolved and the bench step needs
it pending. learn writes an incident's retrospective once its verdict chain
has been quiet for `--retrospective-quiet-minutes` AND no unresolved case
anchors on it. With the canned LLM the remediation asks for approval, so
the incident stops at `AWAITING_APPROVAL` and respond leaves its case open:
the harness plays the operator. `_three_tier_lib.sh` starts workers with a
quiet period of `RETROSPECTIVE_QUIET_MINUTES` (default 0.5; not less, since
the latency budget is 30 s and a shorter one could close before respond's
case exists).

5. `wait-verdict-type remediation --service fraud-detect` (60s), then
   `snapshot-of-verdict`: the snapshot among whose descendants that verdict
   is, and a check that the remediation is the incident's last verdict.
6. Hold for the quiet period plus 15 s, then `assert-no-retrospective`:
   none exists while the case is open.
7. **Operator resolves the case via the API**: `resolve-cases-for-snapshot`
   calls `PUT /cases/{id}/resolve` for every open case anchored on one of
   the snapshot's trigger verdicts, with the remediation verdict as the
   resolution.
8. `wait-retrospective --closed-by quiet` (60s): one retrospective for the
   snapshot, closed by `quiet` (never `max_age`), whose timeline names every
   verdict that descends from the snapshot, the triage and the remediation
   among them.

This is the only test of that seam against the running tiers. The commands
themselves are tested on pull requests against a real core in one process
(`test/test_three_tier_retrospective.py`).

Strong lineage:
`assert-lineage TRIAGE_ID QUALITY_BREACH_ID` walks
`GET /verdicts/{id}/ancestors`. `correlation_snapshot` is an
assessment (not a verdict), so the ancestry is walked transitively
through verdicts.

Bench-via-API: `fetch-case-via-bench --state pending` directly
imports `nthlayer_bench.sre.case_bench.fetch_case_bench` — proves
the bench logic layer reads through core API.

Latency budget:
`assert-latency QUALITY_BREACH_AT CASE_AT LATENCY_BUDGET_SECONDS` —
defined as `quality_breach.created_at` → `case.created_at`; excludes
Prometheus window staleness and bench-fetch overhead.

### Runtime patterns

`run_assertion()` pattern: `output=$(...) || fail; eval
"${output}"` — the two-step form is load-bearing; the compact
`eval "$(…)"` silently swallows assertion failures when the helper
produces empty stdout.

Teardown trap (EXIT/INT/TERM): kills workers → core → fake-service
in order; runs `docker compose down --remove-orphans`; on failure
moves work dir to `/tmp/three-tier-debug-$(date +%s)`, and prints the
caller's `tt_known_blockers` text if it defines one (none does now: the
two blockers it named, opensrm-saun.1.2 and saun.1.3, are closed).

## `.github/workflows/integration-three-tier.yml`

- Triggers: `workflow_dispatch` (optional `refs` input) + cron
  `0 4 * * *` (nightly 04:00 UTC). NOT on push/PR (takes ~5 min, boots
  Docker).
- Two legs per job, side by side, `fail-fast: false` (opensrm-1uth):
  - `main`: `nthlayer-common`, `-core`, `-workers` and `-bench` at
    `main`, the early-warning signal for a cross-repo break.
  - `released`: each at its latest published release (drafts and
    prereleases excluded), resolved at run time by
    `scripts/three_tier_refs.py`. Core, workers and bench take
    nthlayer-common as a path source, so this leg runs released code
    against the latest released common.

  The front door (the harness) is at the workflow's own ref in both.
  `refs` (`component=ref` pairs, e.g. `workers=v4.4.0`) overrides single
  components in both legs.
- Reading a red: `main` red is a break on main. `released` red with a
  component's main ahead of its tag (the job summary's table says how
  far) means a release may be owed; with a tag off main (commits main
  lacks, the table's last column), main says nothing about that
  component; with neither, the released combination is broken. A
  component pinned by `refs` gets its own line: the harness stays at the
  workflow's ref, so an older release can fail on something it predates
  (workers 4.3.0 rejects the harness's `--retrospective-quiet-minutes`).
- Installs: `uv` via `astral-sh/setup-uv`; `jq` via apt.
  fake-service's deps (nthlayer-common's otel extra, prometheus-client)
  come from `uv run` against the nthlayer-common checkout.
- On failure: prints `core.log` (last 100 lines) and `workers.log`
  (last 200 lines) inline, then uploads `/tmp/three-tier-debug-*`
  as artifact `three-tier-debug-logs-<leg>` (7-day retention,
  `if-no-files-found: ignore`).
- Security: no GitHub event data flows into shell commands. The `refs`
  input reaches the resolver through an env var, and the resolver refuses
  unknown components and any ref that is not the exact name of a tag or
  branch of that component's repo: never a commit SHA, since GitHub serves
  a fork PR's commits from the base repo. setup-uv runs with
  `enable-cache: false`, so no run leaves a cache for the next (CodeQL
  actions/cache-poisoning, opensrm-1uth).
