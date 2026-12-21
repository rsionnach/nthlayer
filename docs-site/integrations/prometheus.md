# Prometheus

Prometheus is where NthLayer's SLOs become numbers. nthlayer-generate writes the rules at build time; you load them into Prometheus; nthlayer-workers reads the results back at runtime. NthLayer does not run Prometheus or load rules into it for you.

Commands below are from nthlayer-generate 5.0.14 (`nthlayer` is its CLI).

## What generate writes for Prometheus

`nthlayer apply` writes three things Prometheus can use, per service:

| File | What it holds | How it gets into Prometheus |
|---|---|---|
| `recording-rules.yaml` | The SLO series: ratios, error budgets, latency percentiles, judgment ratios | Load it as a rule file |
| `alerts.yaml` | One `SLONotEvaluable` alert per SLO | Load it as a rule file |
| `sloth/<service>.yaml` | A [Sloth](https://sloth.dev) spec for the burn-rate alerts | Run Sloth on it; load what Sloth writes |

```bash
nthlayer apply checkout-api.yaml --output-dir generated/checkout-api
```

What each file contains is covered in [SLOs](../concepts/slos.md) (classical) and [Judgment SLOs](../concepts/judgment-slos.md). In short, for [`checkout-api`](../examples/checkout-api.yaml) the recording rules include:

```yaml
groups:
- name: checkout-api_slo_metrics
  interval: 30s
  rules:
  - record: slo:requests_total:30d
    expr: sum(increase(http_requests_total{service="checkout-api"}[30d]))
  ...
  - record: slo:error_budget_remaining:ratio
    expr: 1 - ((1 - slo:availability:ratio{service="checkout-api",slo="checkout-availability"})
      / (1 - 0.9995))
    labels:
      service: checkout-api
      slo: checkout-availability
      objective: '99.95'
  ...
```

and for [`refund-approver`](../examples/refund-approver.yaml), an `ai-gate`, a second group for its judgment SLOs:

```yaml
- name: refund-approver_judgment_metrics
  interval: 30s
  rules:
  - record: ai_gate:decisions_total:7d
    expr: sum(increase(nthlayer_decisions_total{service="refund-approver"}[7d]))
  ...
  - record: ai_gate:reversal_rate:ratio
  ...
```

All four files from the two examples pass Prometheus 2.51's own check:

```
$ promtool check rules checkout-api/recording-rules.yaml checkout-api/alerts.yaml \
    refund-approver/recording-rules.yaml refund-approver/alerts.yaml
Checking checkout-api/recording-rules.yaml
  SUCCESS: 15 rules found
...
Checking refund-approver/recording-rules.yaml
  SUCCESS: 23 rules found
...
```

`alerts.yaml` has no burn-rate alerts. Those come from the Sloth spec: `sloth generate -i generated/checkout-api/sloth/checkout-api.yaml` (Sloth v0.11.0) wrote 34 rules for checkout-api, including a page and a ticket alert per SLO, and they also pass `promtool check rules`. Judgment SLOs are left out of the Sloth spec; their breach comes from the measure module, not from a Prometheus alert.

## Loading the rules

Put the files where Prometheus reads rule files and reload it:

```yaml
# prometheus.yml
rule_files:
  - /etc/prometheus/generated/*.yaml
```

Reload with `SIGHUP`, or `POST /-/reload` if Prometheus runs with `--web.enable-lifecycle`. Each service's rules carry a `service` label equal to the manifest's name, and the input metrics are selected on `service="<name>"`, so your services' metrics must carry that label.

## Worked example: the demo

`demo/demo.sh start` in the [nthlayer repository](https://github.com/rsionnach/nthlayer) does exactly this (see [Run locally](../getting-started/run-locally.md)):

1. For each spec in `demo/specs/`, it runs `nthlayer-generate generate-recording-rules <spec> --output demo-output/rules/<name>.yaml`, from a source checkout of nthlayer-generate. A spec generate refuses stops the start.
2. `test/docker-compose.yml` runs `prom/prometheus:v2.51.0` with that directory mounted at `/etc/prometheus/generated` (variable `NTHLAYER_GENERATED_RULES_DIR`) and `--web.enable-lifecycle`.
3. `test/prometheus.yml` lists `/etc/prometheus/generated/*.yaml` under `rule_files`.
4. The script calls `POST /-/reload`, then polls `GET /api/v1/rules?type=record` until every generated file shows up, and fails the start after 30 seconds if one does not.

The demo loads only the recording rules, not `alerts.yaml` or Sloth output.

## Who reads the series

The series names are a contract, defined once in nthlayer-common so the writer and the reader cannot drift:

- `slo:error_budget_remaining:ratio`, labels `service`, `slo`, `objective`: `ERROR_BUDGET_REMAINING` in `slo_series.py`. Generate writes it for every availability, latency and error-rate SLO. Signed: `1.0` is a full budget, `0` spent, below zero overspent.
- `nthlayer_decisions_total`, `nthlayer_reversals_total` and the other judgment counters: `judgment_series.py`, with the ratio PromQL both sides build from them.

`nthlayer-workers serve --prometheus-url <url>` (default `http://localhost:9090`) is the runtime reader:

- **observe** reads `slo:error_budget_remaining:ratio` every 60 seconds and posts it to core as `slo_status` assessments. The [deployment gate](../concepts/deployment-gates.md) decides from those, so without generate's recording rules loaded the gate has nothing to decide on.
- **measure** evaluates SLOs: classical ones from the same error-budget series, judgment ones by querying the raw counters directly with the shared ratio PromQL, not generate's `ai_gate:*` recording rules. See [Judgment SLOs](../concepts/judgment-slos.md).

If Prometheus needs basic auth, observe's collector reads `PROMETHEUS_USERNAME` and `PROMETHEUS_PASSWORD` (or `NTHLAYER_METRICS_USER` and `NTHLAYER_METRICS_PASSWORD`).

## Limits

- Generate does not load rules into Prometheus. For Mimir or Cortex, `--push-ruler` exists but does not work in 5.0.14; see [Mimir/Cortex](mimir.md).
- `--prometheus-url` on `apply` and `generate-dashboard` is for metric discovery when building dashboards. It does not push anything.

## Sources

- nthlayer-generate 5.0.14: `nthlayer apply` on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml` (excerpts above); `promtool check rules` from `prom/prometheus:v2.51.0` on the four rule files; `sloth generate` from `ghcr.io/slok/sloth:v0.11.0` on `sloth/checkout-api.yaml`, then `promtool check rules` on its output
- nthlayer-generate: `src/nthlayer_generate/demo.py:461-498` (`apply` flags), `src/nthlayer_generate/orchestration/handlers.py:23-58` (Sloth specs under `sloth/`)
- nthlayer-common: `src/nthlayer_common/manifest/slo_series.py:66-71` (`ERROR_BUDGET_REMAINING`), `src/nthlayer_common/manifest/judgment_series.py:1-20, 40-55, 167` (judgment series and `judgment_ratio_query`)
- nthlayer-workers: `src/nthlayer_workers/cli.py:38-39` (`--prometheus-url`), `:124-171` (modules given the URL); `src/nthlayer_workers/observe/slo/collector.py:199-204` (auth env vars); `src/nthlayer_workers/measure/adapters/prometheus.py:190-245` (`_query_for`: error budget for classical SLOs, `judgment_ratio_query` for judgment SLOs)
- nthlayer (front door): `demo/demo.sh:62-65, 79-81, 217-247` (`generate_rules`), `:301-336` (reload and wait), `:383-388` (`start_docker_stack`), `:604-648` (start sequence); `test/docker-compose.yml:2-27`; `test/prometheus.yml:5-9`
