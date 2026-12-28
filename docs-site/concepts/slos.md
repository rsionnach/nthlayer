# SLOs and error budgets

A classical SLO is a target for the share of good events: 99.95% of checkout requests succeed, 99% finish within 300 ms. The error budget is what the target leaves over. At 99.95% over 30 days, 0.05% of requests may fail; once they have, the budget is spent.

This page covers classical SLOs: is the service up and fast. For whether a service's decisions are right, see [Judgment SLOs](judgment-slos.md).

## Declaring them

Classical SLOs are OpenSLO v1 documents under `spec.slo`, inline or by `$ref`. `checkout-api.yaml` has one of each:

```yaml
  slo:
    - apiVersion: openslo/v1
      kind: SLO
      metadata:
        name: checkout-availability
      spec:
        service: checkout-api
        objectives:
          - displayName: "99.95% of checkout sessions served successfully"
            target: 0.9995
    - $ref: "./slos/checkout-latency-p99.yaml"
```

The referenced latency SLO gives its own good and total queries, and states its bound in an annotation:

```yaml
  annotations:
    opensrm.nthlayer.io/latency-threshold: "300ms"
  ...
        good:
          ...
              query: sum(rate(http_request_duration_seconds_bucket{service="checkout-api",le="0.3"}[5m]))
        total:
          ...
              query: sum(rate(http_request_duration_seconds_count{service="checkout-api"}[5m]))
```

Targets are ratios: `0.9995`, not `99.95`. Field detail: [AUTHORING §4.3](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#43-slo--classical-slos). The tier does not set targets; see [Service tiers](tiers.md).

## What generate builds

`nthlayer apply checkout-api.yaml` (nthlayer-generate) writes three files that matter here. All excerpts below are its real output.

### Recording rules: the SLI and the budget

For the availability SLO, which declares no indicator, generate writes the queries itself over `http_requests_total`, counting non-5xx as good:

```yaml
  - record: slo:availability:ratio
    expr: slo:requests_success:30d{service="checkout-api",slo="checkout-availability"}
      / (slo:requests_total:30d{service="checkout-api",slo="checkout-availability"}
      > 0)
    labels:
      service: checkout-api
      slo: checkout-availability
      objective: '99.95'
  - record: slo:error_budget_remaining:ratio
    expr: 1 - ((1 - slo:availability:ratio{service="checkout-api",slo="checkout-availability"})
      / (1 - 0.9995))
    labels:
      service: checkout-api
      slo: checkout-availability
      objective: '99.95'
```

The latency SLO gets `slo:sli_good:rate`, `slo:sli_total:rate`, their 30-day ratio `slo:sli:ratio`, and its own `slo:error_budget_remaining:ratio` with `objective: '99.0'`.

`slo:error_budget_remaining:ratio` is the one series the rest of NthLayer depends on. Its name and labels (`service`, `slo`, `objective`) are defined once in nthlayer-common, and generate writes it from that definition. It is signed: `1.0` is a full budget, `0.0` is spent, below zero is overspent. If checkout availability sits at 99.97%, the budget remaining is `1 - 0.0003/0.0005 = 0.4`.

Generate writes it for availability, latency and error-rate SLOs. Throughput, freshness and lag SLOs get none.

### Sloth spec: burn-rate alerts

Burn-rate alerting is delegated to [Sloth](https://sloth.dev). Generate writes a Sloth spec, `sloth/checkout-api.yaml`, with the error and total queries templated on `{{.window}}`; Sloth turns it into multi-window burn-rate rules. Run Sloth on it yourself; generate does not.

```yaml
- name: checkout-availability
  objective: 99.95
  sli:
    events:
      error_query: (sum(rate(http_requests_total{service="checkout-api",status=~"5.."}[{{.window}}]))
        or (0 * sum(rate(http_requests_total{service="checkout-api"}[{{.window}}]))))
      total_query: sum(rate(http_requests_total{service="checkout-api"}[{{.window}}]))
  alerting:
    name: CheckoutApiCheckoutAvailability
    ...
```

Every tier gets a ticket alert; only `critical` gets a page alert ([tiers](tiers.md#what-tier-changes-in-generates-output)).

### Alerts: an SLO you cannot evaluate

`alerts.yaml` holds one `SLONotEvaluable` alert per SLO. It fires when the SLI has no value or is NaN for an hour, for example because the service gets no traffic or its metrics are missing. No data is not the same as meeting the objective:

```yaml
  - alert: SLONotEvaluable
    expr: absent(slo:availability:ratio{service="checkout-api",slo="checkout-availability"}) or (slo:availability:ratio{service="checkout-api",slo="checkout-availability"}
      != slo:availability:ratio{service="checkout-api",slo="checkout-availability"})
    for: 1h
    labels:
      slo: checkout-availability
      severity: info
      ...
```

## Who reads the budget

Once Prometheus evaluates the recording rules, `nthlayer-workers serve` (nthlayer-workers) reads `slo:error_budget_remaining:ratio`:

- **measure** evaluates each SLO from its budget, per service and SLO.
- **correlate** checks the service's worst budget, naming the SLO, when it looks for SLO breaches.
- **observe** drift finds which SLOs have a budget series, then tracks each budget over time.

`nthlayer-workers gate` then compares the budget with the tier's thresholds; see [Deployment gates](deployment-gates.md). Without the recording rules loaded, none of these has data.

## Sources

- Excerpts: `recording-rules.yaml`, `sloth/checkout-api.yaml`, `alerts.yaml` from `nthlayer apply docs-site/examples/checkout-api.yaml`, published nthlayer-generate 7.2.3, run 2026-12-28
- nthlayer-common: `src/nthlayer_common/manifest/slo_series.py:1-17` (the budget is the shared series; which SLO kinds get one), `:65-71` (`ERROR_BUDGET_REMAINING`, labels, sign)
- nthlayer-generate: `src/nthlayer_generate/recording_rules/manifest_builder.py:1180-1213` (budget rule from `ERROR_BUDGET_REMAINING`), `src/nthlayer_generate/generators/sloth.py:693-753` (Sloth alerting block), `src/nthlayer_generate/generators/slo_not_evaluable_alerts.py:1-30` (`SLONotEvaluable`)
- nthlayer-workers: `src/nthlayer_workers/measure/adapters/prometheus.py:249` (measure), `src/nthlayer_workers/correlate/prometheus.py:70` (correlate, `bottomk(1, ...)`), `src/nthlayer_workers/observe/drift/analyzer.py:165,201` (drift)
- opensrm: `spec/v2/AUTHORING.md` §4.3 (lines 289-355)
