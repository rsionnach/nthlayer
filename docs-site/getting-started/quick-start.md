# Quick start

Take an example manifest through the compiler: validate it, preview what it produces, then write the files. You need only nthlayer-generate (see [Installation](installation.md)); nothing has to be running.

## 1. Get the example

The example is `checkout-api.yaml`, an `api` service with two classical SLOs. Copy [`docs-site/examples/checkout-api.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/checkout-api.yaml) and the `slos/` directory beside it: its latency SLO is a separate OpenSLO file it pulls in by `$ref`.

```yaml
apiVersion: opensrm.nthlayer.io/v2
kind: ServiceManifest
metadata:
  name: checkout-api
  ...
  labels:
    domain: commerce
    tier: critical
spec:
  owner:
    group: "group:default/sre-checkout"
    ...
  service:
    name: checkout-api
    type: api
    description: "Creates and confirms customer checkout sessions"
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
  ...
```

The full file also declares contracts, dependencies and instrumentation. What each block means is in the spec's [AUTHORING guide](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#4-block-by-block).

## 2. Validate

```bash
nthlayer validate checkout-api.yaml
```

```
✓ Valid service definition

Service: checkout-api
Resources: 4

✓ Ready to generate SLOs
```

A manifest that does not load exits 1 and names the problem, for example:

```
✗ Invalid service definition

Errors:
  • metadata.labels.tier is required. Set to: critical, high, standard, or low
```

## 3. Plan

`plan` shows what `apply` would write, without writing anything.

```bash
nthlayer plan checkout-api.yaml
```

```
The following resources will be created:

  ✓ SLOs         2 defined
     └ checkout-availability (99.95%, 30d)
     └ checkout-latency-p99 (99.0%, 30d)

  ✓ Alerts       2 generated
     └ Unknown (2 alerts)

  ✓ Dashboard    1 generated
     └ checkout-api-dashboard (12+ panels)

  ✓ Recording    15 rules
     └ checkout-api_slo_metrics (11 rules)
     └ checkout-api_health_metrics (4 rules)

Total: 7 resources
```

## 4. Apply

```bash
nthlayer apply checkout-api.yaml
```

```
  ✓ SLOs         2 created
  ✓ Recording    15 rules
  ✓ Backstage    1 created
  ✓ Alerts       2 generated
  ✓ Dashboard    1 generated

Applied 21 resources in 0.0s → generated/checkout-api/
```

`apply` takes one manifest and writes to `generated/<service>/` unless you pass `--output-dir`:

```
generated/checkout-api/
├── alerts.yaml            # Prometheus alert rules
├── backstage.json         # Backstage entity
├── dashboard.json         # Grafana dashboard
├── recording-rules.yaml   # Prometheus recording rules
└── sloth/
    └── checkout-api.yaml  # Sloth SLO spec, one per service
```

## 5. Look at the output

The recording rules compute each SLO's ratio and remaining error budget:

```yaml
groups:
- name: checkout-api_slo_metrics
  interval: 30s
  rules:
  - record: slo:requests_total:30d
    expr: sum(increase(http_requests_total{service="checkout-api"}[30d]))
    ...
  - record: slo:availability:ratio
    ...
  - record: slo:error_budget_remaining:ratio
    expr: 1 - ((1 - slo:availability:ratio{service="checkout-api",slo="checkout-availability"})
      / (1 - 0.9995))
    ...
```

`alerts.yaml` holds one `SLONotEvaluable` alert per SLO, which fires when the SLO's ratio is missing or NaN for an hour. The burn-rate alerts are declared in the Sloth spec (`page_alert` and `ticket_alert` under each SLO's `alerting:`), for Sloth to compile. The dashboard's uid is `checkout-api-overview`.

Load the rule files into Prometheus and import the dashboard into Grafana. `apply --push-grafana` pushes the dashboard (needs `NTHLAYER_GRAFANA_URL`) and `apply --push-ruler` pushes the alerts to a Mimir or Cortex ruler (needs `MIMIR_RULER_URL`); see [apply](../commands/apply.md).

## Next steps

- [Your first service](first-service.md): write a manifest for your own service.
- [Adoption path](adoption-path.md): from build time to the runtime.
- [Judgment SLOs](../concepts/judgment-slos.md): the `refund-approver.yaml` example, an ai-gate.

## Sources

- nthlayer: `docs-site/examples/checkout-api.yaml`, `docs-site/examples/slos/checkout-latency-p99.yaml`
- All command output: `nthlayer validate|plan|apply` from nthlayer-generate 5.0.14, run on the example (the error is the same manifest with `metadata.labels` removed)
- nthlayer-generate: `src/nthlayer_generate/demo.py:440` (`plan`), `:461-498` (`apply`, `--output-dir`, `--push-grafana`, `--push-ruler`), `:600` (`validate`); `src/nthlayer_generate/orchestrator.py:97-98` (default `generated/<service>`); `src/nthlayer_generate/orchestration/handlers.py:52` (`sloth/`), `:92` (`alerts.yaml`), `:125` (`dashboard.json`), `:166` (`recording-rules.yaml`), `:336` (`backstage.json`)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:209-215` (`metadata.labels.tier` required)
