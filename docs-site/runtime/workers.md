---
sources:
  path:
    - nthlayer-workers/docs/upgrading-9.0.md
    - nthlayer/docs/superpowers/decisions/workers-change-feed-consumers.md
    - nthlayer/docs/superpowers/decisions/workers-module-leases.md
  symbol:
    - nthlayer-workers/src/nthlayer_workers/cli.py::SERVE_MODULES
    - nthlayer-workers/src/nthlayer_workers/change_feed.py::ChangeFeed
    - nthlayer-workers/src/nthlayer_workers/change_feed.py::RESYNC_SECONDS
    - nthlayer-workers/src/nthlayer_workers/change_feed.py::PATIENCE_SECONDS
    - nthlayer-workers/src/nthlayer_workers/leases.py::ModuleLease
    - nthlayer-workers/src/nthlayer_workers/runner.py::ModuleRunner
    - nthlayer-workers/src/nthlayer_workers/respond/worker.py::PRUNED_TRIGGERS_KEPT
    - nthlayer-workers/src/nthlayer_workers/respond/config.py::RespondConfig
    - nthlayer-workers/src/nthlayer_workers/correlate/worker.py::CorrelateContractModule
  env:
    - nthlayer-workers:RESPOND_APPROVED_ACTIONS
    - nthlayer-workers:NTHLAYER_WEBHOOK_ALLOWLIST
    - nthlayer-common:NTHLAYER_CORE_TOKEN
  command:
    - nthlayer-workers:nthlayer-workers serve --core-url --instance-id --modules --prometheus-url --max-expiries-per-cycle
    - nthlayer-workers:nthlayer-learn retrospective --incident-verdict
    - nthlayer-workers:nthlayer-workers gate --service --max-evidence-age --allow-missing-evidence
---

# Workers

`nthlayer-workers serve` is tier 2 of the runtime. It runs five modules (observe, measure, correlate, respond and learn), in one process or shared between several. Every module reads and writes only through [core](core.md)'s HTTP API, and modules never call each other: one module's output reaches the next as a record in core. Workers never opens the verdict store, and respond never runs an action on its own: it proposes, a person decides in [bench](bench.md), and even an approved action runs only when you switch that on. For the picture, see the hub's [Inside nthlayer-workers](../architecture/inside-workers.html) deep dive.

## Install and start

The package is `nthlayer-workers` on PyPI; see [Installation](../getting-started/installation.md). It needs a running core, and Prometheus holding nthlayer-generate's recording rules.

```bash
nthlayer-workers serve --core-url http://core:8000 --prometheus-url http://prometheus:9090
```

It needs nthlayer-core 5.3.0 or later. Use 5.8.0 or later: [the change feed](#how-modules-get-their-work) needs 5.7.0, and with an older core than 5.8.0 learn can write a retrospective while the incident's case is still open. If core runs with a tokens file, put a `writer` token in `NTHLAYER_CORE_TOKEN`: workers checks it at startup and exits 1 when core refuses it.

Startup, from nthlayer-workers 9.5.0 against nthlayer-core 5.8.0 serving the two [example manifests](../examples/checkout-api.yaml):

```
[info     ] module_registered              interval=60 module=observe.collect
[info     ] module_registered              interval=1800 module=observe.drift
[info     ] module_registered              interval=86400 module=observe.topology
[info     ] module_registered              interval=10 module=correlate
[info     ] module_registered              interval=3600 module=correlate.topology
[info     ] module_registered              interval=3600 module=correlate.contract
[info     ] module_registered              interval=60 module=learn.outcome
[info     ] module_registered              interval=30 module=learn.retrospective
[info     ] module_registered              interval=60 module=measure
[info     ] module_registered              interval=30 module=respond
[info     ] core_identity                  auth=open principal=anonymous roles=['operator', 'reader', 'writer'] token_sent=False
[info     ] runner_starting                modules=['observe.collect', 'observe.drift', ...]
[info     ] lease_taken                    holder=workers-1/a0abb16f09ae module=observe.collect
...
[info     ] state_restored                 had_state=False keys=[] module=observe.collect
...
[info     ] topology_module_no_trace_backend
[info     ] cycle_complete                 duration_ms=0 module=correlate.topology
...
[info     ] feed_followed                  after=0 module=respond
[info     ] cycle_complete                 duration_ms=47 module=respond
...
```

The five modules register as ten jobs: observe, correlate and learn each run several. Each job runs in its own task, so a slow one does not hold up the others. It runs once it holds its lease, then on its interval.

## The modules

| Job | Interval flag (default) | Reads | Writes to core |
|---|---|---|---|
| `observe.collect` | `--collect-interval` (60s) | Manifests from core; `slo:error_budget_remaining:ratio` from Prometheus | One `slo_status` assessment per SLO, and a `portfolio_status` assessment for all services |
| `observe.drift` | `--drift-interval` (1800s) | Manifests; budget history from Prometheus | `drift_signal` assessments |
| `observe.topology` | `--topology-interval` (86400s) | Manifests; dependency metrics from Prometheus | `dependency_graph` assessments (blast radius per service) |
| `measure` | `--measure-interval` (60s) | Manifests; judgment series from Prometheus | `judgment_slo_evaluation` and `judgment_threshold_evaluation` assessments; `quality_breach` and `autonomy_change` verdicts |
| `correlate` | `--correlate-interval` (10s) | `quality_breach` and `autonomy_change` verdicts; `slo_status` and `drift_signal` assessments; recent changes | `correlation_snapshot` assessments, with a model-written summary |
| `correlate.topology` | `--topology-drift-interval` (3600s) | Manifests; traces from Tempo | `topology_drift` assessments. Does nothing without `--tempo-endpoint` |
| `correlate.contract` | `--contract-interval` (3600s) | Manifests; `slo:error_budget_remaining:ratio` from Prometheus | `contract_divergence` assessments, for a promised availability or latency that was not met (latency from 9.7.0, with core 5.9.0 or later). One it cannot judge is logged as `contract_promise_not_judged`. See [Contracts](../concepts/contracts.md#at-run-time-correlates-contract-module). |
| `respond` | `--respond-interval` (30s), and within about a second of a new snapshot or approval | `correlation_snapshot` assessments, falling back to `quality_breach` verdicts; approvals and overrides on its proposals | Cases for the operator queue; triage, investigation, communication and remediation verdicts; outcomes |
| `learn.outcome` | `--outcome-interval` (60s) | Pending verdicts and their descendants | Outcome resolutions, `calibration_signal` assessments, expiries |
| `learn.retrospective` | `--retrospective-interval` (30s) | `correlation_snapshot` assessments, their verdict chains and cases | One `retrospective` assessment per snapshot |

### How modules get their work

`correlate`, `respond` and `learn.retrospective` read new records from core's [change feed](core.md#the-change-feed). Each keeps its place in the feed and carries on from there after a restart, so a burst between two runs is read whole.

Only `respond` is woken by the feed: a new `correlation_snapshot` or `approval` starts it at once. Its interval still covers what depends on time, and a reject. The other two keep their intervals on purpose. `correlate` groups the breaches that land within one, so waking on the first would split one incident into several. `learn.retrospective` waits for an incident to go quiet, so there is nothing to gain by waking early.

Every five minutes, and after a restart, these jobs also list core's newest records, which finds records that a restored store holds under numbers they had already passed. All other jobs run on their timers alone.

The log says when a job cannot read this way. Each of these events names its `module` (from 9.4.0):

| Log event | What it means |
|---|---|
| `feed_not_served` | Core is older than 5.7.0. The job lists the newest 1000 records of each type on every run instead. |
| `feed_cursor_ahead` | Core's store was replaced by an older copy. The job goes on from what it holds. |
| `feed_cursor_given_up` | Core answered lists but not the feed, for 30 seconds (up to an hour if a list failed too). The job listed the newest 1000 of each type and follows from there; older ones waiting are missed. |
| `feed_list_shortened` | An older core failed to list a type for 15 minutes. The job reads its newest 100 at a time and may miss older ones. |
| `feed_backlog` | More than 10,000 rows were waiting. The rest are read in the next runs. |
| `feed_rows_without_record` | Core had no record to send for some rows: it was pruned, or cannot be sent. `first` names up to five of them. |
| `feed_list_failed` | Core did not list a type. Logged once, and again when the error changes. |
| `feed_read_recovered`, `feed_list_recovered` | The feed, or a type's list, is read again. `was` says what had failed. An outage long enough to cost the job its lease ends with `lease_taken` instead. |

How the records chain together: [Verdicts](../concepts/verdicts.md), [Outcomes](../concepts/outcomes.md) and [Judgment SLOs](../concepts/judgment-slos.md).

## Respond proposes, you approve

When respond's remediation step proposes an action, the incident waits for a decision. In bench, rejecting records an override on the remediation verdict; approving records an `approval` verdict as its child. Reject wins if both exist.

An approved action runs only if `RESPOND_APPROVED_ACTIONS` is on (`1`, `true`, `yes` or `on`). It is off by default: respond logs `respond_approval_execution_disabled` and the incident keeps waiting.

!!! warning "Not for production yet"
    Leave `RESPOND_APPROVED_ACTIONS` off in production. The rules below are in place as of nthlayer-workers 8.0.0, but the authentication work they rest on is not finished across the runtime (opensrm-1knc). There is also nothing to run yet: all five packaged actions (`rollback`, `scale_up`, `disable_feature_flag`, `reduce_autonomy`, `pause_pipeline`) are stubs, so approving one with the switch on escalates the incident (`stub_binding`).

### Who can approve

Only an authenticated operator. Core (5.1.0 or later) stores an `approval` only from a principal with the `operator` role and answers 403 to any other. It stamps each record with `recorded_by`, the principal that sent it, replacing any value in the body. Respond counts an approval only when it carries that stamp, and records the stamped name as the approver. An approval stored without one does not count: respond logs `respond_approval_unstamped` and keeps waiting. Bench cannot approve the same proposal twice, so reject it there and handle that incident by hand, or post an approval under a new id as an operator.

This holds only when core runs with a tokens file (`NTHLAYER_CORE_TOKENS_FILE`; see [core's authentication reference](https://github.com/rsionnach/nthlayer-core/blob/main/docs/deploying.md#authentication)). Without one, every caller is `anonymous` with every role, so anyone who can reach core can approve. Give workers a `writer` token, never `operator`, so it cannot approve its own proposal.

### What counts as success

With the switch on, respond runs the action from the packaged safe-action registry (`registry/safe-actions.yaml`), honoring each action's cooldown. Webhook calls go only to hosts in `NTHLAYER_WEBHOOK_ALLOWLIST`; with it unset, every webhook call fails closed. Each call carries the approval's id as its `Idempotency-Key`, and is tried once unless the binding asks for retries.

An action succeeds only when the call succeeded **and** its `verify_after` check then passed. The check is a PromQL query that must answer 1, so write it with a `bool` comparison (`... < bool 0.01`). Only then does respond resolve the incident and its case, and record `confirmed` on the remediation verdict.

Anything else escalates. The incident goes to an operator with the reason, its case stays open (unless a reject already closed it), the remediation verdict's outcome is not confirmed, and the action is never run again for that approval:

| Reason | What happened | Did the action run? |
|---|---|---|
| `verification_failed` | The call succeeded, but the check failed, could not run, returned no data, was not boolean, or is not configured | Yes |
| `execution_failed` | The call failed, its host is not in the allowlist, or a `{{variable}}` in the binding had no value | No, unless the endpoint acted before it failed |
| `execution_interrupted` | Workers restarted after the run started and before it had a result | Possibly |
| `rejected_during_run` | Someone rejected the proposal while the action was running | Yes |
| `stub_binding`, `unknown_action`, `no_proposed_action`, `cooldown` | Respond refused before calling anything | No |

Binding examples and the upgrade steps: workers' [7.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-7.0.md) and [8.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-8.0.md) upgrade notes.

### When an incident fails

When core cannot take an agent's verdict (no answer, a server error, a refused token), the incident waits. Respond logs `step_waits_for_core`, keeps the verdict and sends the same one on its next run, without asking the model again. There is no limit to that wait, so a `step_waits_for_core` that repeats means core needs attention. Before 9.1.3 the verdict was lost and the incident went on without it.

An agent that cannot answer writes a `degraded` verdict, tagged `human-takeover-required`, and the incident waits for a person. From 9.1.1, respond also writes that verdict for each agent that never got to answer, because its step took longer than 90 seconds or respond itself failed. Bench then [names the agents that failed](bench.md#case-detail) and asks for a person, where it used to wait for them for ever. From 9.1.3 a verdict that core refuses as invalid is replaced by a `degraded` one in the same way; `respond_verdict_submit_failed` gives core's reason in `detail`.

If core does not take such a verdict, respond tries again on every run for 24 hours. Then it drops the incident from its memory and logs `respond_handover_abandoned`, and bench goes on waiting for that agent. An incident that failed before the upgrade is not marked either, so look in bench for a case still waiting for an agent long after it opened.

Respond forgets every finished incident after 24 hours, but from 9.1.1 it remembers the breaches they were opened for (the newest 1000). So a late snapshot that names an old breach and a new one opens an incident for the new one only.

## Language model

Respond's four agents and correlate's snapshot summary call a model through nthlayer-common. One setting serves the whole process:

| Variable | Default | Meaning |
|---|---|---|
| `NTHLAYER_MODEL` | `anthropic/claude-sonnet-5`, from nthlayer-workers 9.3.0 | `provider/model`. `anthropic/*` uses the Anthropic API; any other provider uses an OpenAI-compatible API. |
| `ANTHROPIC_API_KEY` | none | Key for `anthropic/*` models. |
| `OPENAI_API_KEY` | `not-needed` | Key for OpenAI-compatible providers (local servers often need none). |
| `OPENAI_API_BASE` | per provider | Endpoint override for any OpenAI-compatible provider. |
| `AZURE_OPENAI_ENDPOINT` | none | Azure OpenAI resource URL. |
| `NTHLAYER_LLM_TIMEOUT` | `60` | Seconds per call, for a call with no limit of its own. Under `serve` every call has one: 15 to 60 seconds for each of respond's agents, 5 for the summary. |
| `NTHLAYER_LLM_STUB` | unset | `canned` returns canned responses with no model call, for deterministic local runs. |

Before 9.3.0 the default was `claude-sonnet-4-20250514`, which Anthropic has retired: upgrade, or set `NTHLAYER_MODEL`.

The correlate summary does not block a snapshot: if the call fails or times out, the snapshot is still written.

## Configuration

All `serve` flags, from `nthlayer-workers serve --help`:

| Flag | Default | Meaning |
|---|---|---|
| `--core-url` | `http://localhost:8000` | Core's address. |
| `--instance-id` | `workers-1` | This process's name in heartbeats and leases. Give each process its own. |
| `--modules` | all | Run only these jobs, comma-separated. `observe`, `correlate` or `learn` selects all of its jobs; `correlate.session` is the `correlate` job alone. |
| `--prometheus-url` | `http://localhost:9090` | Prometheus for observe, measure and correlate. |
| `--tempo-endpoint` | none | Tempo, for `correlate.topology`. |
| `--change-lookback-seconds` | `1800` | Attach deploy and config changes up to this long before a window's first breach to its snapshot. |
| `--change-skew-seconds` | `60` | Also attach changes up to this long after the first breach. |
| `--retrospective-quiet-minutes` | `10` | Write the retrospective once the incident's chain has been quiet this long and no open case anchors on it. |
| `--retrospective-max-age-hours` | `24` | Write it at this age regardless. |
| `--expiry-threshold-days` | `7` | Expire a verdict still without an outcome at this age. `0` expires none. |
| `--max-expiries-per-cycle` | `100` | Expire at most this many in one run of `learn.outcome` (from 9.5.0). Each is a write to core, and the rest follow in the next runs. A run reads at most 1000 verdicts for this, so a higher number does no more. |
| `--min-resolution-age-hours` | `1` | Look for a verdict's outcome once it is this old. |
| interval flags | see [The modules](#the-modules) | Seconds between runs of each job. |

Environment variables, besides the model settings above. Most are read once at startup, so change one and restart; `PROMETHEUS_URL` (safe-action post-run checks) and `NTHLAYER_LLM_STUB` (every model call) are read each time they are used.

| Variable | Default | Meaning |
|---|---|---|
| `NTHLAYER_CORE_TOKEN` | unset | The token workers sends to a core that runs with a tokens file. Give it one with the `writer` role. |
| `RESPOND_APPROVED_ACTIONS` | off | Run actions an operator approved. Not for production yet; see [Respond proposes, you approve](#respond-proposes-you-approve). |
| `NTHLAYER_WEBHOOK_ALLOWLIST` | empty (all webhooks refused) | Comma-separated `host` or `host:port` a safe action may call. |
| `PROMETHEUS_URL` | `http://localhost:9090` | Prometheus for a safe action's post-run check, when its binding names none. |
| `PROMETHEUS_USERNAME`, `PROMETHEUS_PASSWORD` | none | Basic auth for observe's Prometheus queries. `NTHLAYER_METRICS_USER` and `NTHLAYER_METRICS_PASSWORD` are read if these are unset. |
| `TEMPO_ORG_ID` | empty | Tempo tenant. |
| `MEASURE_SLO_AUTONOMY` | on | Judgment SLO breaches lower a service's autonomy. Off: still reported, autonomy unchanged. |
| `MEASURE_THRESHOLD_AUTONOMY` | off | Judgment threshold breaches lower autonomy too, as `high`. |
| `MEASURE_AUTONOMY_LOW`, `_HIGH`, `_CRITICAL`, `_MULTIPLE`, `_MULTIPLE_CRITICAL` | 1 level, 2 levels, `observer`, `advisor`, `observer` | How far each kind of breach lowers autonomy: a number of levels (0 to 4) or a level name. |
| `MEASURE_THRESHOLD_INTERVAL` | `900` | Seconds between judgment threshold evaluations. |
| `MEASURE_THRESHOLD_HEARTBEAT` | `3600` | Seconds between threshold evaluation records when nothing changes. |
| `MEASURE_RETENTION_CHECK` | on | Check Prometheus retention covers a threshold's window before measuring it. |
| `NTHLAYER_DEPLOYMENT_ID` | `default` | Deployment id on every record workers sends. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` (or `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT`) | none | Export events as OpenTelemetry logs. Needs `nthlayer-common[otel]`. |
| `OTEL_SDK_DISABLED` | unset | `true` turns that export off. |

## More than one process

From 9.0.0, several workers processes can share one core (5.3.0 or later; with an older one no job runs). Each job runs in one process at a time, the one that holds its lease in core, and the others stand by for it. A lease lasts 30 seconds and is renewed every 10. When the process holding it stops cleanly, a standby takes over within about 5 seconds; when it is killed, or core does not take its release, within 35. The standby goes on from the state saved in core. Work the first had not saved is done again. Correlate's snapshots and respond's cases and verdicts keep the same ids, so core still holds one of each, unless a model call fails the second time: respond then adds an escalation verdict beside the first. Other jobs can record the same thing twice: measure can write a second breach verdict, and a second autonomy change, for one breach.

A killed process that starts again waits for its own old leases in the same way. A job that hangs keeps its lease, so no standby takes over from it: watch `running_since` in the heartbeat. A process stops its jobs 25 seconds after its last good renewal, so an outage of core of 14 seconds can be enough, and takes them up again from the state in core once core answers and the leases are free.

The log says who has a job: `lease_taken` when this process takes it, `lease_held_elsewhere` when it stands by, and `lease_unsupported` when core is older than 5.3.0, or when something other than core answers at `--core-url` (`detail` has the answer). `lease_not_taken` and `lease_renewal_failed` say `connection_failed` or `timeout`.

Workers 8.x takes no lease, so stop it before you start 9.0. See [upgrading to 9.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-9.0.md).

## State, health and shutdown

Workers keeps no files. After each run, a job's state (its place in the change feed, open incidents, breach decisions) is saved to core, and restored from core once the process holds the job's lease. Core answers "nothing saved" for a fresh start; any other failure leaves the job paused, so it never saves blank state over core's copy, and it retries every 30 seconds until core answers.

Workers opens no port. Its health is its heartbeat, posted to core when a job's status changes and at least every 10 seconds. `GET /heartbeats` returns it (shortened here to one job):

```json
[{"component":"workers","instance_id":"workers-1","health":"healthy","state":{"module_status":{"respond":{"restored":true,"restore_failed":false,"last_success":"2026-12-28T12:32:55.636688+00:00","last_failure":null,"consecutive_failures":0,"running_since":null,"lease_held":true,"lease_holder":"workers-1/643bd58e9d0a"}, ...}, ...}, ...}]
```

Logs are one line per event (`cycle_complete`, `cycle_failed`, `state_restore_deferred`, ...). On SIGTERM or SIGINT, the jobs in flight get 10 seconds to finish, then the final save gets 10 more and the leases are given up. A second signal stops at once and skips both, and a final save that times out leaves the leases too: they then expire as after a kill. A clean stop logs:

```
[info     ] signal_received                signal=SIGTERM
[info     ] runner_shutting_down           not_saved={}
[info     ] runner_stopped                 final_save=True
```

## The deployment gate

`nthlayer-workers gate --service <name>` is a one-shot command, not a module. It reads the `slo_status` assessments `observe.collect` writes, compares the remaining budget with the service's tier thresholds, records a `deploy_gate` assessment, and exits `0` (deploy), `2` (blocked) or `1` (could not decide, which includes having no fresh reading). How it decides: [Deployment gates](../concepts/deployment-gates.md).

## nthlayer-learn

The package also installs `nthlayer-learn`, which answers questions about the verdicts core holds. Pass `--core-url` (from 9.2.0):

```
$ nthlayer-learn list --core-url http://127.0.0.1:18741
v2  2027-01-01 20:00  pending       conf=-  -  triage  -
v1  2027-01-01 20:00  pending       conf=0.70  demo  triage  checkout-api
```

| Command | What it does |
|---|---|
| `accuracy --producer <name>` | How often one producer's verdicts were confirmed, overridden or are still pending, and its mean confidence. |
| `list` | Verdicts, newest first. Filter by producer, type and status. |
| `retrospective --incident-verdict <id>` | Show the retrospective learn stored for an incident. |
| `recommendations --incident <id>` | Turn that retrospective's suggestions into a plan, which `--output` saves. `--apply-to <specs dir>` writes the changes into your manifests, from the incident or from a saved plan (`--from <plan>`); add `--pr` to open a GitHub pull request with them. |

For the last two, the id can be the incident's, its case's, its snapshot's, its retrospective's, or that of a breach in it. Both need nthlayer-core 5.7.0 or later. `recommendations --incident` reads core at `http://localhost:8000` unless you pass `--core-url`.

Without `--core-url`, the first three read a SQLite file (`--db`, default `verdicts.db`). `nthlayer-workers serve` does not write that file, and the command says so on stderr. An empty answer from it says nothing about core.

On a v2 manifest, a plan can only add a dependency, written as `service: component:default/<name>`. Recommendations for `spec.slos` and `spec.deployment`, which v2 does not have, are skipped with the reason. Every flag: [CLI reference](../reference/cli.md).

## Limits

- **A hung job blocks its standby.** It keeps its lease, so nothing takes over. Watch `running_since` in the heartbeat.
- **No notifications.** Respond's agents check `SLACK_WEBHOOK_URL`, but under `serve` they have no verdict store to read the verdict back from, so nothing is posted.
- **The observe CLI is hidden.** Drift, verify, portfolio and the other one-shot observe commands are reachable only as `python -m nthlayer_workers.observe`. See [Deploy protection](../protect/index.md).

## Sources

- nthlayer-workers `pyproject.toml` (console scripts `nthlayer-workers`, `nthlayer-learn`; the nthlayer-common range)
- nthlayer-workers 9.5.0: `src/nthlayer_workers/cli.py` (`build_parser`: `serve` and `gate` flags; `SERVE_MODULES`: jobs and intervals; `_run_gate`: exit codes)
- nthlayer-workers 9.5.0, change feed: `src/nthlayer_workers/change_feed.py` (`ChangeFeed`, its limits and log events), `respond/worker.py` (`wait_for_change`), `correlate/worker.py`, `learn/worker.py` (the types each reads), `runner.py` (one task per job; the token check at startup), `docs/upgrading-9.0.md` (9.1, 9.2.1, 9.4); decision `docs/superpowers/decisions/workers-change-feed-consumers.md`
- nthlayer-workers 9.5.0, failed, waiting and pruned incidents and contract promises: `src/nthlayer_workers/respond/worker.py` (`_hand_over_failed_incidents`, `_prune_terminal_incidents`, `PRUNED_TRIGGERS_KEPT`), `respond/config.py` (`step_timeout_seconds`, `terminal_retention_seconds`), `correlate/worker.py` (`CorrelateContractModule`), `docs/upgrading-9.0.md` (9.1.1 to 9.1.3)
- nthlayer-workers: `src/nthlayer_workers/observe/worker.py:39-140` (`slo_status`, `portfolio_status`), `:145-212` (`drift_signal`), `:223-288` (`dependency_graph`)
- nthlayer-workers: `src/nthlayer_workers/correlate/worker.py` (kinds read; changes, summary and `correlation_snapshot`; `topology_drift`; `contract_divergence`); `correlate/traces/tempo.py`
- nthlayer-workers: `src/nthlayer_workers/measure/worker.py:56-108`, `:112-160` (env settings), `:588`; `measure/thresholds/phase.py:39-40`, `:287`; `measure/thresholds/sampler.py:192-199`; `measure/governance/ratchet.py:85-112`, `:53-62`
- nthlayer-workers 9.3.0: `src/nthlayer_workers/respond/worker.py:1-12`, `:429-454` (agents built with no verdict store under `serve`), `respond/agents/base.py:724-757` (Slack needs it); model and time limits, `respond/config.py:20-25`, `correlate/summary.py` (`SUMMARY_TIMEOUT`)
- nthlayer-workers 8.0.0, approvals and success: `src/nthlayer_workers/respond/worker.py:144` (switch), `:149-164` (escalation reasons), `:836-1140` (`_settle_approvals` to `_write_run_outcome`); `respond/approval.py` (`read_decision`, the `recorded_by` stamp); `respond/safe_actions/webhook.py` (`execute`, `_call_webhook`, `_verify`); `registry/safe-actions.yaml` (every `binding: stub`, also read from the published 8.0.0 wheel)
- nthlayer-core 5.6.5: `src/nthlayer_core/auth.py:48-50` (roles), `server.py` (`post_verdict`); `docs/deploying.md` (Authentication)
- Decision: `docs/superpowers/decisions/actuation-authority.md` (D2)
- nthlayer-workers: `src/nthlayer_workers/learn/worker.py:206-250`, `:637`, `:854-897`, `:1120`; at 9.5.0, `learn/cli.py` (the four commands, `--core-url`), `docs/upgrading-9.0.md` (9.2)
- nthlayer-workers: `src/nthlayer_workers/observe/slo/collector.py:200-205` (Prometheus auth)
- nthlayer-workers 9.5.0, leases, heartbeat and shutdown: `src/nthlayer_workers/leases.py`, `runner.py`, `cli.py` (`--modules`), `docs/upgrading-9.0.md`; decision `docs/superpowers/decisions/workers-module-leases.md`; repeated work, `docs/superpowers/decisions/workers-derived-record-ids.md` and `test/test_takeover_seam.py` (correlate and respond)
- Output: two published nthlayer-workers 9.0.0 processes on published nthlayer-core 5.6.5, 2026-12-28, one stopped with SIGTERM and one with SIGKILL (`module_status` and the takeover times)
- nthlayer-common 6.7.1: `src/nthlayer_common/llm.py:18-45`, `:252`, `:324-327`, `:382`; `llm_stub.py:32-48`; `telemetry.py:240-291`; `cloudevents.py:27`
- Output: published nthlayer-core 5.8.0 with published nthlayer-workers 9.5.0 on the two example manifests, with no Prometheus to reach, run 2027-01-01: the startup lines, and `nthlayer-learn list` with two verdicts posted by hand; the refused token, 9.1.0 on 5.7.0, run 2026-12-30
